"""Storage service package."""

from app.services.storage.base import StorageProvider
from app.services.storage.local import LocalStorageProvider
from app.services.storage.cloud_stub import CloudStorageProvider
from app.core.config import settings

_local_provider: LocalStorageProvider | None = None


def get_storage_provider() -> LocalStorageProvider:
    global _local_provider
    base_dir = LocalStorageProvider.resolve_base_dir(settings.evidence_storage_dir)
    if _local_provider is None or _local_provider.base_dir != base_dir:
        _local_provider = LocalStorageProvider(base_dir)
    return _local_provider


__all__ = [
    "StorageProvider",
    "LocalStorageProvider",
    "CloudStorageProvider",
    "get_storage_provider",
]
