class ArcherError(Exception):
    """Base class for expected Archer errors."""


class StoreError(ArcherError):
    """Base error for storage-layer failures."""


class MissingDataError(StoreError):
    """Raised when expected data or manifest files are missing."""


class IntegrityError(StoreError):
    """Raised when a file does not match its manifest hash."""
