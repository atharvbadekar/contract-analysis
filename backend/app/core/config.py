from functools import lru_cache
from typing import List
from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    app_name: str = Field(default="AEGIS AI")
    app_env: str = Field(default="development")
    log_level: str = Field(default="INFO")

    # AI inference settings
    ai_provider: str = Field(default="groq")
    groq_api_key: str = Field(default="")
    primary_model: str = Field(default="openai/gpt-oss-120b")
    fast_model: str = Field(default="openai/gpt-oss-20b")
    verifier_model: str = Field(default="")

    # Optional Google Gemini free-tier provider (250K+ TPM on Flash models)
    gemini_api_key: str = Field(default="")
    gemini_primary_model: str = Field(default="gemini-2.5-flash")
    gemini_fast_model: str = Field(default="gemini-2.5-flash-lite")

    # Supabase settings
    supabase_url: str = Field(default="")
    supabase_anon_key: str = Field(default="")
    supabase_service_role_key: str = Field(default="")

    # CORS & Networking
    allowed_origins: str = Field(default="http://localhost:5173")

    # Resource & upload constraints (Free hosting 512MB RAM budget)
    max_upload_mb: int = Field(default=10, ge=1, le=50)
    max_document_pages: int = Field(default=100, ge=1, le=500)
    max_concurrent_analyses: int = Field(default=1, ge=1, le=5)

    # Free-tier & external capability guards
    allow_paid_inference: bool = Field(default=False)
    enable_remote_embeddings: bool = Field(default=False)
    enable_external_ocr: bool = Field(default=False)

    # Chunking defaults
    child_chunk_target_tokens: int = Field(default=480)
    child_chunk_min_tokens: int = Field(default=350)
    child_chunk_max_tokens: int = Field(default=650)
    chunk_overlap_tokens: int = Field(default=100)

    # Quota safeguards
    daily_token_budget_default: int = Field(default=150000)
    daily_request_budget_default: int = Field(default=900)

    @field_validator(
        "ai_provider",
        "groq_api_key",
        "gemini_api_key",
        "supabase_anon_key",
        "supabase_service_role_key",
        "primary_model",
        "fast_model",
        "verifier_model",
        "gemini_primary_model",
        "gemini_fast_model",
    )
    @classmethod
    def clean_secret_or_model(cls, v: str) -> str:
        return v.strip().strip('"').strip("'").strip()

    @field_validator("allowed_origins")
    @classmethod
    def normalize_origins(cls, v: str) -> str:
        return v.strip().strip('"').strip("'")

    @field_validator("supabase_url")
    @classmethod
    def normalize_supabase_url(cls, v: str) -> str:
        cleaned = v.strip().strip('"').strip("'").strip().rstrip("/")
        for suffix in ("/rest/v1", "/auth/v1", "/storage/v1"):
            if cleaned.lower().endswith(suffix):
                cleaned = cleaned[: -len(suffix)]
        return cleaned.rstrip("/")

    @property
    def cors_origins(self) -> List[str]:
        origins = [
            o.strip().strip('"').strip("'").rstrip("/")
            for o in self.allowed_origins.split(",")
            if o.strip()
        ]
        return origins or ["http://localhost:5173"]

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    @property
    def is_supabase_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_anon_key)

    @property
    def is_groq_configured(self) -> bool:
        return bool(self.groq_api_key)

    @property
    def is_gemini_configured(self) -> bool:
        return bool(self.gemini_api_key)

    def missing_credentials(self) -> List[str]:
        missing = []
        if not self.groq_api_key and not self.gemini_api_key:
            missing.append("GROQ_API_KEY or GEMINI_API_KEY")
        if not self.supabase_url:
            missing.append("SUPABASE_URL")
        if not self.supabase_anon_key:
            missing.append("SUPABASE_ANON_KEY")
        if not self.supabase_service_role_key:
            missing.append("SUPABASE_SERVICE_ROLE_KEY")
        return missing


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings()
