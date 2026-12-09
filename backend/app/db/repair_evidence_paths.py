"""Inspect or repair SQLite evidence references without modifying media."""

import argparse
import json
import sqlite3
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath, PureWindowsPath

from app.services.storage.local import BACKEND_DIR, LocalStorageProvider
from app.services.video_service import verify_sha256


def repair_evidence_paths(database: Path, provider: LocalStorageProvider, *, apply: bool = False) -> dict:
    database = database.resolve(strict=True)
    uri = database.as_uri()
    report = dict(inspected=0, valid=0, invalid_paths=0, repairable_paths=0, repaired_paths=0,
                  missing_videos=0, unresolved_records=0, backup=None, records=[])
    candidates = defaultdict(list)
    for file in provider.base_dir.rglob("*"):
        if not file.is_symlink() and file.is_file():
            path = provider.get_file_path(file.relative_to(provider.base_dir).as_posix())
            if path is not None:
                candidates[file.name.casefold()].append(path)

    mode = "rw" if apply else "ro"
    with closing(sqlite3.connect(f"{uri}?mode={mode}", uri=True)) as db, db:
        if apply:
            db.execute("BEGIN IMMEDIATE")
            stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
            backup = database.with_name(f"{database.name}.before-evidence-repair-{stamp}.bak")
            with closing(sqlite3.connect(f"{uri}?mode=ro", uri=True)) as source, closing(sqlite3.connect(backup)) as dest:
                source.backup(dest)
                if dest.execute("PRAGMA quick_check").fetchone() != ("ok",):
                    raise RuntimeError("SQLite backup did not pass quick_check")
            report["backup"] = str(backup)
        rows = db.execute(
            "SELECT e.id, e.incident_id, e.file_path, e.snapshot_path, e.sha256_hash, "
            "e.status, i.id IS NOT NULL FROM evidence e LEFT JOIN incidents i ON i.id = e.incident_id"
        ).fetchall()
        for evidence_id, incident_id, video, snapshot, digest, status, linked in rows:
            report["inspected"] += 1
            changes = {}
            issues = {}
            video_missing = not video
            for column, reference in (("file_path", video), ("snapshot_path", snapshot)):
                if not reference:
                    continue
                path = provider.get_file_path(reference)
                if column == "file_path" and path and digest and not verify_sha256(path, digest):
                    path = None
                name = PurePosixPath(reference.replace("\\", "/")).name.casefold()
                matches = sorted(set(candidates.get(name, [])))
                # An old absolute path is only re-associated by unique verified content.
                foreign = PureWindowsPath(reference).anchor or PurePosixPath(reference).is_absolute()
                if path is None and foreign and column == "file_path" and digest:
                    verified = [candidate for candidate in matches if verify_sha256(candidate, digest)]
                    if len(verified) == 1 and ".." not in PurePosixPath(reference.replace("\\", "/")).parts:
                        path = verified[0]
                if column == "file_path":
                    video_missing = path is None and not matches
                if path is None:
                    report["invalid_paths"] += 1
                    issues[column] = "no matching file" if not matches else "file identity or safe location could not be verified"
                else:
                    key = provider.storage_key(str(path))
                    if reference != key:
                        report["invalid_paths"] += 1
                        changes[column] = key
            if video_missing:
                report["missing_videos"] += 1
                if not video:
                    issues["file_path"] = "no video reference was recorded"
            if not linked:
                issues["incident_id"] = "linked incident is missing"
            if issues:
                report["unresolved_records"] += 1
            else:
                report["valid"] += not changes
            if changes:
                report["repairable_paths"] += len(changes)
                if apply:
                    db.execute(
                        "UPDATE evidence SET file_path = ?, snapshot_path = ? WHERE id = ?",
                        (changes.get("file_path", video), changes.get("snapshot_path", snapshot), evidence_id),
                    )
                    report["repaired_paths"] += len(changes)
            report["records"].append({
                "evidence_id": evidence_id, "incident_id": incident_id, "status": status,
                "video": video, "snapshot": snapshot, "changes": changes, "issues": issues,
            })
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", type=Path, default=BACKEND_DIR / "fleet.db")
    parser.add_argument("--storage-dir", type=Path)
    parser.add_argument("--apply", action="store_true", help="Back up SQLite, then update verified references")
    args = parser.parse_args()
    report = repair_evidence_paths(args.database, LocalStorageProvider(args.storage_dir), apply=args.apply)
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
