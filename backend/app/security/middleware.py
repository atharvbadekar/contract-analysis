from collections import defaultdict, deque
import time
from fastapi import Request, Response
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        response.headers["X-XSS-Protection"] = "1; mode=block"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response


class SimpleRateLimitMiddleware(BaseHTTPMiddleware):
    """Lightweight sliding-window API rate limiter suitable for 512MB RAM single-worker deployment."""

    def __init__(self, app, max_requests_per_minute: int = 120) -> None:
        super().__init__(app)
        self.max_requests = max_requests_per_minute
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.url.path in ("/health", "/ready"):
            return await call_next(request)

        # Enforce bounded request body size on uploads / JSON
        cfg = get_settings()
        content_length = request.headers.get("content-length")
        if content_length and content_length.isdigit():
            max_allowed = cfg.max_upload_bytes + 512 * 1024  # upload limit + multipart overhead
            if int(content_length) > max_allowed:
                return Response(
                    content='{"detail":"Request payload exceeds maximum allowed size."}',
                    status_code=413,
                    media_type="application/json",
                )

        client_ip = request.client.host if request.client else "unknown"
        now = time.time()
        window = self._hits[client_ip]
        while window and now - window[0] > 60.0:
            window.popleft()
        if len(window) >= self.max_requests:
            return Response(
                content='{"detail":"API request rate limit exceeded. Please wait briefly."}',
                status_code=429,
                media_type="application/json",
                headers={"Retry-After": "15"},
            )
        window.append(now)

        # Bound tracked IP keys to prevent memory growth
        if len(self._hits) > 2000:
            self._hits.clear()

        return await call_next(request)
