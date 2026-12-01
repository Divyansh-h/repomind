from typing import Any

from fastapi import FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.config import get_settings
from app.core.logging import get_logger
from app.core.security import redact_secrets
from app.schemas.common import ErrorDetail, ErrorResponse

logger = get_logger(__name__)


class AppException(Exception):
    """Base application exception for structured API error responses."""

    def __init__(
        self,
        message: str,
        status_code: int = status.HTTP_500_INTERNAL_SERVER_ERROR,
        code: str = "INTERNAL_ERROR",
        details: Any = None,
    ) -> None:
        self.message = message
        self.status_code = status_code
        self.code = code
        self.details = details
        super().__init__(message)


class BadRequestError(AppException):
    """Raised when a client sends an invalid request."""

    def __init__(self, message: str = "Bad request", details: Any = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_400_BAD_REQUEST,
            code="BAD_REQUEST",
            details=details,
        )


class UnauthorizedError(AppException):
    """Raised when upstream or client authentication fails."""

    def __init__(self, message: str = "Unauthorized", details: Any = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="UNAUTHORIZED",
            details=details,
        )


class ForbiddenError(AppException):
    """Raised when access to a resource is forbidden."""

    def __init__(self, message: str = "Forbidden", details: Any = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
            details=details,
        )


class NotFoundError(AppException):
    """Raised when a requested resource is not found."""

    def __init__(self, message: str = "Resource not found", details: Any = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_404_NOT_FOUND,
            code="NOT_FOUND",
            details=details,
        )


class ConflictError(AppException):
    """Raised when an operation conflicts with existing state."""

    def __init__(self, message: str = "Resource conflict", details: Any = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_409_CONFLICT,
            code="CONFLICT",
            details=details,
        )


class ExternalServiceError(AppException):
    """Raised when an upstream service (e.g., GitHub or Gemini API) fails."""

    def __init__(self, message: str = "External service error", details: Any = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_502_BAD_GATEWAY,
            code="EXTERNAL_SERVICE_ERROR",
            details=details,
        )


class RateLimitError(AppException):
    """Raised when an upstream API rate limit is exceeded."""

    def __init__(self, message: str = "Upstream rate limit exceeded", details: Any = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code="RATE_LIMIT_EXCEEDED",
            details=details,
        )


class ConfigurationError(AppException):
    """Raised when required application or API configuration is missing."""

    def __init__(self, message: str = "Missing required configuration", details: Any = None) -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            code="CONFIGURATION_ERROR",
            details=details,
        )


def _build_error_response(
    request: Request,
    status_code: int,
    code: str,
    message: str,
    details: Any = None,
) -> JSONResponse:
    payload = ErrorResponse(
        error=ErrorDetail(code=code, message=message, details=details),
        path=request.url.path,
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump(mode="json"))


async def _handle_app_exception(request: Request, exc: AppException) -> JSONResponse:
    logger.warning(
        "Application exception",
        extra={"code": exc.code, "status_code": exc.status_code, "path": request.url.path},
    )
    return _build_error_response(
        request=request,
        status_code=exc.status_code,
        code=exc.code,
        message=exc.message,
        details=exc.details,
    )


async def _handle_http_exception(request: Request, exc: StarletteHTTPException) -> JSONResponse:
    logger.warning(
        "HTTP exception",
        extra={"status_code": exc.status_code, "path": request.url.path},
    )
    return _build_error_response(
        request=request,
        status_code=exc.status_code,
        code=f"HTTP_{exc.status_code}",
        message=str(exc.detail),
    )


async def _handle_validation_exception(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    logger.warning(
        "Request validation error",
        extra={"path": request.url.path, "errors": exc.errors()},
    )
    return _build_error_response(
        request=request,
        status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        code="VALIDATION_ERROR",
        message="Request validation failed",
        details=exc.errors(),
    )


async def _handle_unhandled_exception(request: Request, exc: Exception) -> JSONResponse:
    settings = get_settings()
    logger.exception(
        "Unhandled server exception",
        extra={"path": request.url.path, "method": request.method},
    )
    details = redact_secrets(str(exc)) if settings.DEBUG else None
    return _build_error_response(
        request=request,
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        code="INTERNAL_SERVER_ERROR",
        message="An unexpected internal error occurred",
        details=details,
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Register centralized exception handlers on the FastAPI application."""
    app.add_exception_handler(AppException, _handle_app_exception)
    app.add_exception_handler(StarletteHTTPException, _handle_http_exception)
    app.add_exception_handler(RequestValidationError, _handle_validation_exception)
    app.add_exception_handler(Exception, _handle_unhandled_exception)
