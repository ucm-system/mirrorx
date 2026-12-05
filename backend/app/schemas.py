"""Shared API schemas and backward-compatible task schema imports."""

from typing import Any

from pydantic import BaseModel, Field

from app.features.tasks.schemas import (
    TaskStatus, TaskType, LogStatus,
    TaskCreate, TaskUpdate, TaskResponse,
    LogResponse, PaginatedTasks, ActionResponse, SyncProgress,
)


class ErrorDetail(BaseModel):
    """Machine-readable error information returned by MirrorX handlers."""

    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class ErrorResponse(BaseModel):
    """Domain, rate-limit and unexpected error response envelope.

    FastAPI's built-in 404 and request validation responses may still use its
    standard ``detail`` field; this model describes MirrorX's own handlers.
    """

    error: ErrorDetail
    request_id: str = ""


ERROR_RESPONSES = {
    400: {"model": ErrorResponse, "description": "Invalid request or task state"},
    404: {"model": ErrorResponse, "description": "Task not found"},
    429: {"model": ErrorResponse, "description": "Rate limit exceeded"},
    500: {"model": ErrorResponse, "description": "Unexpected server error"},
}


class HealthResponse(BaseModel):
    status: str = Field(examples=["ok"])
    version: str = Field(examples=["1.1.0"])
    default_target_registry: str = Field(
        description="Default target registry prefix for the UI form and Agent API fallback",
    )


class ReadinessCheck(BaseModel):
    status: str = Field(description="ok, stopped, not_found, or failed")
    version: str | None = None
    error: str | None = None


class ReadinessResponse(BaseModel):
    status: str = Field(description="ok when every dependency is ready, otherwise degraded")
    version: str
    checks: dict[str, ReadinessCheck]


class ApiLinks(BaseModel):
    swagger_ui: str = "/docs"
    redoc: str = "/redoc"
    openapi: str = "/openapi.json"
    llms: str = "/llms.txt"
    llms_full: str = "/llms-full.txt"
    agent_health: str = "/api/agent/health"


class ApiDiscoveryResponse(BaseModel):
    service: str = "MirrorX"
    version: str
    links: ApiLinks = Field(default_factory=ApiLinks)


__all__ = [
    "TaskStatus", "TaskType", "LogStatus",
    "TaskCreate", "TaskUpdate", "TaskResponse",
    "LogResponse", "PaginatedTasks", "ActionResponse", "SyncProgress",
    "ErrorDetail", "ErrorResponse", "ERROR_RESPONSES",
    "HealthResponse", "ReadinessCheck", "ReadinessResponse",
    "ApiLinks", "ApiDiscoveryResponse",
]
