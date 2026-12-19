from enum import StrEnum


class Reason(StrEnum):
    UNINITIALISED = "uninitialised"
    MISSING = "missing_database"
    IN_USE = "in_use"
    CONFIGURATION = "configuration_error"
    UNAVAILABLE = "storage_unavailable"
    UNIDENTIFIED = "schema_unidentified"
    INVALID = "schema_invalid"
    NEWER = "schema_newer"
    MIGRATE = "migration_required"
    STOPPING = "stopping"


class StorageError(Exception):
    def __init__(self, reason: Reason) -> None:
        self.reason = reason
        super().__init__(reason.value)
