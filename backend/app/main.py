from contextlib import asynccontextmanager
import logging
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes import get_ai_provider, router
from app.core.config import get_settings
from app.core.exceptions import AegisError
from app.security.middleware import SecurityHeadersMiddleware, SimpleRateLimitMiddleware
from app.services.supabase_client import get_db_provider_for_settings


settings = get_settings()
logging.basicConfig(level=getattr(logging, settings.log_level.upper(), logging.INFO))
logger = logging.getLogger("aegis_ai")


@asynccontextmanager
async def lifespan(app: FastAPI):
    missing = settings.missing_credentials()
    if missing:
        logger.warning(
            "Startup notice: missing cloud credentials (%s). "
            "Configure backend/.env for live Supabase & Groq connectivity.",
            ", ".join(missing),
        )
    else:
        try:
            db = get_db_provider_for_settings(settings)
            ai = get_ai_provider(settings, db)
            ai.discover_and_validate_models()
            logger.info("Startup AI model discovery completed.")
        except Exception as exc:
            logger.warning("Startup model discovery skipped/failed: %s", exc)
    yield


app = FastAPI(
    title="AEGIS AI — Cloud Contract Intelligence API",
    description="Evidence-grounded contract analysis, verification, risk assessment, and research evaluation API.",
    version="1.0.0",
    lifespan=lifespan,
)

class CatchUnhandledExceptionMiddleware:
    """ASGI middleware inside CORSMiddleware so unexpected exceptions return JSON with CORS headers."""

    def __init__(self, app) -> None:
        self.app = app

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        try:
            await self.app(scope, receive, send)
        except Exception as exc:
            logger.exception("Unhandled backend exception on %s %s", scope.get("method"), scope.get("path"))
            resp = JSONResponse(
                status_code=500,
                content={
                    "error": {
                        "code": "internal_server_error",
                        "message": f"Internal server error: {exc}",
                        "details": {},
                    }
                },
            )
            await resp(scope, receive, send)


app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(SimpleRateLimitMiddleware, max_requests_per_minute=120)
app.add_middleware(CatchUnhandledExceptionMiddleware)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Organization-ID"],
)


@app.exception_handler(AegisError)
async def aegis_error_handler(request: Request, exc: AegisError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={
            "error": {
                "code": exc.code,
                "message": exc.message,
                "details": exc.details,
            }
        },
    )


app.include_router(router)
