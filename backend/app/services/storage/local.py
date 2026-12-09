"""Local filesystem storage provider for Phase 3 evidence files.

Stores videos and snapshots on disk outside of SQLite database,
prevents path traversal, and computes storage footprint.
"""

import logging
import shutil
from pathlib import Path, PurePosixPath, PureWindowsPath

from app.core.config import settings
from app.services.storage.base import StorageProvider

logger = logging.getLogger("fleet.storage.local")
BACKEND_DIR = Path(__file__).resolve().parents[3]


class LocalStorageProvider(StorageProvider):

    @staticmethod
    def resolve_base_dir(directory: Path | str) -> Path:
        return (BACKEND_DIR / Path(directory)).resolve()

    def __init__(self, base_dir: Path | str | None = None):
        self.base_dir = self.resolve_base_dir(base_dir or settings.evidence_storage_dir)
        self.base_dir.mkdir(parents=True, exist_ok=True)

    def _resolve_safe_path(self, relative_or_abs_path: str) -> Path:
        """Resolves path and enforces that it stays strictly within base_dir."""
        if not relative_or_abs_path or "\x00" in relative_or_abs_path:
            raise ValueError("Invalid evidence storage reference")
        normalized = relative_or_abs_path.replace("\\", "/")
        parts = PurePosixPath(normalized).parts
        windows = PureWindowsPath(relative_or_abs_path)
        if ".." in parts or normalized.startswith("//"):
            raise ValueError("Unsafe evidence storage reference")
        raw_path = Path(normalized)
        if not raw_path.is_absolute() and (windows.drive or windows.root):
            raise ValueError("Foreign absolute evidence path")
        if any(":" in part for part in raw_path.parts if part != raw_path.anchor):
            raise ValueError("Invalid evidence storage reference")
        resolved = (self.base_dir / raw_path).resolve()
        resolved.relative_to(self.base_dir)
        if resolved == self.base_dir:
            raise ValueError("Expected a file inside the evidence directory")
        return resolved

    def storage_key(self, reference: str) -> str:
        """Convert a path inside the storage directory to a portable key."""
        path = self._resolve_safe_path(reference)
        parts = PurePosixPath(reference.replace("\\", "/")).parts
        if parts[:2] == ("data", "evidence") and len(parts) > 2:
            legacy_path = self.path_for_key(PurePosixPath(*parts[2:]).as_posix())
            if not path.is_file():
                path = legacy_path
            elif legacy_path.is_file() and path != legacy_path:
                raise ValueError("Multiple files match the legacy evidence path")
        return path.relative_to(self.base_dir).as_posix()

    def path_for_key(self, key: str) -> Path:
        """Resolve a portable output key before writing."""
        if Path(key).is_absolute() or PureWindowsPath(key).anchor:
            raise ValueError("Expected a relative evidence storage key")
        return self._resolve_safe_path(key)

    def store_file(self, source_path: Path, destination_name: str) -> str:
        dest_path = self.path_for_key(destination_name)
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if source_path.resolve() != dest_path:
            shutil.copy2(source_path, dest_path)
        return self.storage_key(str(dest_path))

    def get_file_path(self, storage_reference: str) -> Path | None:
        try:
            path = self._resolve_safe_path(storage_reference)
            parts = PurePosixPath(storage_reference.replace("\\", "/")).parts
            if parts[:2] == ("data", "evidence") and len(parts) > 2:
                legacy_path = self.path_for_key(PurePosixPath(*parts[2:]).as_posix())
                if legacy_path.is_file():
                    return None if path != legacy_path and path.is_file() else legacy_path
            return path if path.is_file() else None
        except (ValueError, OSError, RuntimeError):
            return None

    def delete_file(self, storage_reference: str) -> bool:
        try:
            path = self.get_file_path(storage_reference)
            if path is not None:
                path.unlink()
                logger.info("Deleted evidence file: %s", path)
                return True
            return False
        except Exception as e:
            logger.warning("Error deleting evidence file '%s': %s", storage_reference, e)
            return False

    def exists(self, storage_reference: str) -> bool:
        return self.get_file_path(storage_reference) is not None

    def get_total_usage_bytes(self) -> int:
        total = 0
        if not self.base_dir.exists():
            return 0
        for entry in self.base_dir.rglob("*"):
            try:
                if not entry.is_symlink() and entry.is_file():
                    total += entry.stat().st_size
            except OSError:
                pass
        return total
