from typing import Any, Optional


class AegisError(Exception):
    def __init__(
        self,
        message: str,
        code: str = "internal_error",
        status_code: int = 500,
        details: Optional[dict[str, Any]] = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}


class ValidationError(AegisError):
    def __init__(self, message: str, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(message, code="validation_error", status_code=400, details=details)


class AuthenticationError(AegisError):
    def __init__(self, message: str = "Authentication required or invalid token") -> None:
        super().__init__(message, code="authentication_error", status_code=401)


class AuthorizationError(AegisError):
    def __init__(self, message: str = "You do not have permission to access this resource") -> None:
        super().__init__(message, code="authorization_error", status_code=403)


class NotFoundError(AegisError):
    def __init__(self, message: str = "Requested resource not found") -> None:
        super().__init__(message, code="not_found", status_code=404)


class OCRRequiredError(AegisError):
    def __init__(self, message: str = "Document contains insufficient extractable text; OCR is required.") -> None:
        super().__init__(message, code="ocr_required", status_code=422)


class RateLimitExceededError(AegisError):
    def __init__(
        self,
        message: str = "AI provider rate limit reached. Completed work has been saved and can be resumed.",
        retry_after_seconds: Optional[int] = None,
    ) -> None:
        super().__init__(
            message,
            code="rate_limited",
            status_code=429,
            details={"retry_after_seconds": retry_after_seconds},
        )
        self.retry_after_seconds = retry_after_seconds


class QuotaExhaustedError(AegisError):
    def __init__(self, message: str = "Configured analysis token or request budget exhausted.") -> None:
        super().__init__(message, code="quota_exhausted", status_code=429)


class ExternalServiceError(AegisError):
    def __init__(self, message: str, code: str = "external_service_error", status_code: int = 503) -> None:
        super().__init__(message, code=code, status_code=status_code)
