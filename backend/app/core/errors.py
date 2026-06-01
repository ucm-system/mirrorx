"""Typed error hierarchy for MirrorX application.

All domain-specific errors inherit from MirrorXError base class,
providing consistent error codes, status codes, and messages.
"""

from typing import Any


class MirrorXError(Exception):
    """Base error class for all MirrorX exceptions.

    Attributes:
        message: Human-readable error message
        code: Machine-readable error code for API responses
        status_code: HTTP status code to return
        details: Additional context about the error
    """

    def __init__(
        self,
        message: str,
        code: str,
        status_code: int,
        details: dict[str, Any] | None = None,
    ):
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


# ── Task Errors ──────────────────────────────────────────────


class TaskNotFoundError(MirrorXError):
    """Task not found in database."""

    def __init__(self, task_id: int):
        super().__init__(
            message=f"Task {task_id} not found",
            code="TASK_NOT_FOUND",
            status_code=404,
            details={"task_id": task_id},
        )


class InvalidCronError(MirrorXError):
    """Invalid cron expression."""

    def __init__(self, cron_expr: str):
        super().__init__(
            message=f"Invalid cron expression: {cron_expr}",
            code="INVALID_CRON",
            status_code=400,
            details={"cron_expression": cron_expr},
        )


class TaskAlreadyPausedError(MirrorXError):
    """Task is already paused."""

    def __init__(self, task_id: int):
        super().__init__(
            message=f"Task {task_id} is already paused",
            code="TASK_ALREADY_PAUSED",
            status_code=400,
            details={"task_id": task_id},
        )


class TaskAlreadyActiveError(MirrorXError):
    """Task is already active."""

    def __init__(self, task_id: int):
        super().__init__(
            message=f"Task {task_id} is already active",
            code="TASK_ALREADY_ACTIVE",
            status_code=400,
            details={"task_id": task_id},
        )


class TaskCannotRunError(MirrorXError):
    """Task cannot be run (e.g., completed one-time task)."""

    def __init__(self, task_id: int, reason: str):
        super().__init__(
            message=f"Task {task_id} cannot run: {reason}",
            code="TASK_CANNOT_RUN",
            status_code=400,
            details={"task_id": task_id, "reason": reason},
        )


# ── Sync Errors ───────────────────────────────────────────────


class SkopeoNotFoundError(MirrorXError):
    """skopeo binary not found on system."""

    def __init__(self, skopeo_path: str):
        super().__init__(
            message=f"skopeo not found at '{skopeo_path}'. Ensure it is installed.",
            code="SKOPEO_NOT_FOUND",
            status_code=500,
            details={"skopeo_path": skopeo_path},
        )


class SyncTimeoutError(MirrorXError):
    """Sync operation timed out."""

    def __init__(self, timeout_seconds: int):
        super().__init__(
            message=f"Sync operation timed out after {timeout_seconds} seconds",
            code="SYNC_TIMEOUT",
            status_code=500,
            details={"timeout_seconds": timeout_seconds},
        )


class SyncFailedError(MirrorXError):
    """Sync operation failed after retries."""

    def __init__(self, task_id: int, error_message: str):
        super().__init__(
            message=f"Sync failed for task {task_id}: {error_message}",
            code="SYNC_FAILED",
            status_code=500,
            details={"task_id": task_id, "error": error_message},
        )


# ── Validation Errors ─────────────────────────────────────────


class ValidationError(MirrorXError):
    """General validation error."""

    def __init__(self, message: str, field: str | None = None):
        super().__init__(
            message=message,
            code="VALIDATION_ERROR",
            status_code=400,
            details={"field": field} if field else {},
        )


class ImageReferenceError(ValidationError):
    """Invalid container image reference."""

    def __init__(self, image: str, field: str):
        super().__init__(
            message=f"Invalid image reference: {image}",
            field=field,
        )


# ── Error Code to Status Code Mapping ──────────────────────────

ERROR_STATUS_MAP: dict[str, int] = {
    "TASK_NOT_FOUND": 404,
    "INVALID_CRON": 400,
    "TASK_ALREADY_PAUSED": 400,
    "TASK_ALREADY_ACTIVE": 400,
    "TASK_CANNOT_RUN": 400,
    "SKOPEO_NOT_FOUND": 500,
    "SYNC_TIMEOUT": 500,
    "SYNC_FAILED": 500,
    "VALIDATION_ERROR": 400,
}