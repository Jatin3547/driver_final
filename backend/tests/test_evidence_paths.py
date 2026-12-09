import sqlite3
import tempfile
import unittest
from contextlib import closing
from hashlib import sha256
from pathlib import Path

from app.db.repair_evidence_paths import repair_evidence_paths
from app.services.storage import LocalStorageProvider


class TestEvidencePaths(unittest.TestCase):
    def test_repairs_only_verified_transferred_files(self):
        with tempfile.TemporaryDirectory() as root:
            self.exercise_repair(Path(root))

    def exercise_repair(self, root: Path):
        provider = LocalStorageProvider(root / "media")
        payload = b"original recording"
        digest = sha256(payload).hexdigest()
        for key, contents in [
            ("videos/clip.mp4", payload),
            ("another/clip.mp4", b"unrelated recording"),
            ("already.mp4", b"already portable"),
            ("snapshots/clip.jpg", b"snapshot"),
        ]:
            target = provider.path_for_key(key)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(contents)
        original_path = r"C:\Users\Former\FleetGuard\backend\data\evidence\videos\clip.mp4"
        database = root / "fleet.db"
        with closing(sqlite3.connect(database)) as db, db:
            db.execute("CREATE TABLE incidents (id TEXT PRIMARY KEY)")
            db.execute("INSERT INTO incidents VALUES ('incident')")
            db.execute("CREATE TABLE evidence (id TEXT, incident_id TEXT, file_path TEXT, "
                       "snapshot_path TEXT, sha256_hash TEXT, status TEXT)")
            db.executemany("INSERT INTO evidence VALUES (?, 'incident', ?, ?, ?, 'available')", [
                ("transfer", original_path, r"data\evidence\snapshots\clip.jpg", digest),
                ("valid", "already.mp4", None, None),
                ("missing", "missing.mp4", None, None),
                ("unverified", r"C:\old\clip.mp4", None, None),
            ])

        before = repair_evidence_paths(database, provider)
        self.assertEqual(before["valid"], 1)
        self.assertEqual(before["repairable_paths"], 2)
        self.assertEqual(before["repaired_paths"], 0)
        self.assertEqual(before["missing_videos"], 1)
        self.assertEqual(provider.storage_key(r"data\evidence\missing.mp4"), "missing.mp4")
        result = repair_evidence_paths(database, provider, apply=True)
        self.assertEqual(result["repaired_paths"], 2)
        self.assertEqual(result["unresolved_records"], 2)
        with closing(sqlite3.connect(result["backup"])) as backup:
            self.assertEqual(backup.execute("SELECT file_path FROM evidence WHERE id='transfer'").fetchone()[0], original_path)
        with closing(sqlite3.connect(database)) as db:
            row = db.execute("SELECT file_path, snapshot_path, sha256_hash FROM evidence WHERE id='transfer'").fetchone()
            self.assertEqual(row, ("videos/clip.mp4", "snapshots/clip.jpg", digest))
        self.assertEqual(repair_evidence_paths(database, provider)["repairable_paths"], 0)

        for unsafe in ("../outside.mp4", "videos/../../outside.mp4", r"C:outside.mp4",
                       r"\server\outside.mp4", "videos/clip.mp4:stream", "", "."):
            with self.subTest(unsafe=unsafe):
                self.assertIsNone(provider.get_file_path(unsafe))
                with self.assertRaises(ValueError):
                    provider.path_for_key(unsafe)
