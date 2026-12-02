from collections import OrderedDict
from datetime import datetime, timezone
import hashlib
import time
from typing import Any, Optional

import httpx

from ai_engine.providers.base import AIProvider, AIResponse, ModelDescriptor
from ai_engine.providers.groq_provider import _extract_json_block
from app.core.config import Settings, get_settings
from app.core.exceptions import ExternalServiceError, QuotaExhaustedError, RateLimitExceededError


GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"


class GeminiProvider(AIProvider):
    """
    Google AI Studio Gemini free-tier provider via lightweight HTTPX REST calls
    (no heavy SDK dependencies; generous 250K+ TPM free-tier quota on Flash models).
    """

    def __init__(self, settings: Optional[Settings] = None, db_provider: Any = None) -> None:
        self.settings = settings or get_settings()
        self.db_provider = db_provider
        self._cache: OrderedDict[str, AIResponse] = OrderedDict()
        self._max_cache_items = 256
        self._model_registry: dict[str, ModelDescriptor] = {}
        self._discovered_models: list[dict[str, Any]] = []
        self._last_discovery_at: Optional[str] = None
        self._discovery_error: Optional[str] = None
        self._last_live_call_ts: float = 0.0

    def discover_and_validate_models(self) -> dict[str, ModelDescriptor]:
        primary_id = self.settings.gemini_primary_model
        fast_id = self.settings.gemini_fast_model
        if not self.settings.gemini_api_key:
            self._discovery_error = "GEMINI_API_KEY not set"
            self._model_registry = {
                "primary": ModelDescriptor(model_id=primary_id, role="primary", available=False, notes="GEMINI_API_KEY missing"),
                "fast": ModelDescriptor(model_id=fast_id, role="fast", available=False, notes="GEMINI_API_KEY missing"),
                "verifier": ModelDescriptor(
                    model_id=primary_id,
                    role="verifier",
                    available=False,
                    is_independent_family=False,
                    notes="GEMINI_API_KEY missing",
                ),
            }
            return self._model_registry

        try:
            with httpx.Client(timeout=15.0) as client:
                resp = client.get(f"{GEMINI_API_BASE}/models", params={"key": self.settings.gemini_api_key})
                resp.raise_for_status()
                models_data = resp.json().get("models", []) or []

            available_map: dict[str, dict[str, Any]] = {}
            self._discovered_models = []
            for m in models_data:
                raw_name = str(m.get("name") or "")
                mid = raw_name.removeprefix("models/")
                methods = m.get("supportedGenerationMethods") or []
                if mid and "generateContent" in methods:
                    meta = {
                        "id": mid,
                        "context_window": m.get("inputTokenLimit"),
                        "owned_by": "Google",
                    }
                    available_map[mid] = meta
                    self._discovered_models.append(meta)

            self._last_discovery_at = datetime.now(timezone.utc).isoformat()
            self._discovery_error = None

            if primary_id not in available_map:
                for cand in ("gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"):
                    if cand in available_map:
                        primary_id = cand
                        break
            if fast_id not in available_map:
                for cand in ("gemini-2.5-flash-lite", "gemini-2.0-flash-lite", "gemini-2.0-flash", "gemini-2.5-flash"):
                    if cand in available_map:
                        fast_id = cand
                        break

            p_meta = available_map.get(primary_id)
            f_meta = available_map.get(fast_id)
            self._model_registry = {
                "primary": ModelDescriptor(
                    model_id=primary_id,
                    role="primary",
                    available=p_meta is not None,
                    context_window=p_meta.get("context_window") if p_meta else None,
                    owned_by="Google",
                    notes="Verified available via Gemini API",
                ),
                "fast": ModelDescriptor(
                    model_id=fast_id,
                    role="fast",
                    available=f_meta is not None,
                    context_window=f_meta.get("context_window") if f_meta else None,
                    owned_by="Google",
                    notes="Verified available via Gemini API",
                ),
                "verifier": ModelDescriptor(
                    model_id=primary_id,
                    role="verifier",
                    available=p_meta is not None,
                    context_window=p_meta.get("context_window") if p_meta else None,
                    owned_by="Google",
                    is_independent_family=False,
                    notes="Separately prompted verification pass on Gemini free tier.",
                ),
            }
            return self._model_registry
        except Exception as exc:
            self._discovery_error = str(exc)
            self._model_registry = {
                "primary": ModelDescriptor(model_id=primary_id, role="primary", available=True, owned_by="Google", notes="Fallback assumed available"),
                "fast": ModelDescriptor(model_id=fast_id, role="fast", available=True, owned_by="Google", notes="Fallback assumed available"),
                "verifier": ModelDescriptor(model_id=primary_id, role="verifier", available=True, owned_by="Google", is_independent_family=False),
            }
            return self._model_registry

    def resolve_model(self, model_role: str) -> ModelDescriptor:
        if not self._model_registry:
            self.discover_and_validate_models()
        return self._model_registry.get(model_role) or self._model_registry["fast"]

    def _check_budget(self, organization_id: Optional[str]) -> None:
        if self.settings.allow_paid_inference or not self.db_provider or not organization_id:
            return
        try:
            org = self.db_provider.get_by_id("organizations", organization_id, organization_id)
            token_budget = (org or {}).get("daily_token_budget", self.settings.daily_token_budget_default)
            today_prefix = datetime.now(timezone.utc).date().isoformat()
            usage_rows = self.db_provider.select("api_usage", organization_id, limit=500)
            today_tokens = sum(
                int(r.get("total_tokens", 0))
                for r in usage_rows
                if str(r.get("created_at", "")).startswith(today_prefix) and r.get("status") == "success"
            )
            if today_tokens >= token_budget:
                raise QuotaExhaustedError(
                    f"Daily organization token budget ({token_budget} tokens) reached. "
                    "Completed stages are preserved; resume tomorrow or adjust the organization budget."
                )
        except QuotaExhaustedError:
            raise
        except Exception:
            pass

    def _log_usage(
        self,
        organization_id: Optional[str],
        job_id: Optional[str],
        model_id: str,
        operation: str,
        input_tokens: int,
        output_tokens: int,
        total_tokens: int,
        latency_ms: int,
        status: str,
        error_code: Optional[str] = None,
    ) -> None:
        if not self.db_provider or not organization_id:
            return
        try:
            self.db_provider.insert(
                "api_usage",
                {
                    "organization_id": organization_id,
                    "job_id": job_id,
                    "provider": "gemini",
                    "model_id": model_id,
                    "operation": operation,
                    "input_tokens": input_tokens,
                    "output_tokens": output_tokens,
                    "total_tokens": total_tokens,
                    "latency_ms": latency_ms,
                    "status": status,
                    "error_code": error_code,
                },
            )
        except Exception:
            pass

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        model_role: str = "fast",
        temperature: float = 0.0,
        max_tokens: int = 2048,
        organization_id: Optional[str] = None,
        job_id: Optional[str] = None,
        operation: str = "inference",
    ) -> AIResponse:
        if not self.settings.gemini_api_key:
            raise ExternalServiceError(
                "GEMINI_API_KEY is not configured.",
                code="gemini_not_configured",
                status_code=503,
            )

        desc = self.resolve_model(model_role)
        model_id = desc.model_id
        cache_key = hashlib.sha256(f"gemini|{model_id}|{system_prompt}|{user_prompt}".encode("utf-8")).hexdigest()
        if cache_key in self._cache:
            cached = self._cache[cache_key]
            self._cache.move_to_end(cache_key)
            self._log_usage(organization_id, job_id, model_id, operation, 0, 0, 0, 0, "cached")
            return AIResponse(
                content=cached.content,
                parsed_json=cached.parsed_json,
                model_id=model_id,
                input_tokens=0,
                output_tokens=0,
                total_tokens=0,
                latency_ms=0,
                cached=True,
                raw_usage_available=True,
            )

        self._check_budget(organization_id)

        max_attempts = 3
        last_error: Optional[Exception] = None
        for attempt in range(1, max_attempts + 1):
            elapsed = time.monotonic() - self._last_live_call_ts
            if self._last_live_call_ts > 0 and elapsed < 1.0:
                time.sleep(1.0 - elapsed)

            t0 = time.perf_counter()
            try:
                payload = {
                    "systemInstruction": {"parts": [{"text": system_prompt}]},
                    "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
                    "generationConfig": {
                        "temperature": temperature,
                        "maxOutputTokens": max(max_tokens, 2048),
                        "responseMimeType": "application/json",
                    },
                }
                with httpx.Client(timeout=45.0) as client:
                    resp = client.post(
                        f"{GEMINI_API_BASE}/models/{model_id}:generateContent",
                        params={"key": self.settings.gemini_api_key},
                        json=payload,
                    )
                self._last_live_call_ts = time.monotonic()
                latency_ms = int((time.perf_counter() - t0) * 1000)

                if resp.status_code == 429:
                    self._log_usage(organization_id, job_id, model_id, operation, 0, 0, 0, latency_ms, "rate_limited", "429")
                    wait_sec = min(15, 5 * attempt)
                    if attempt < max_attempts:
                        time.sleep(wait_sec)
                        continue
                    raise RateLimitExceededError(
                        f"Gemini free-tier RPM limit reached (wait ~{wait_sec}s). Completed stages are persisted and ready to resume.",
                        retry_after_seconds=wait_sec,
                    )

                if resp.status_code >= 400:
                    self._log_usage(
                        organization_id, job_id, model_id, operation, 0, 0, 0, latency_ms, "error", str(resp.status_code)
                    )
                    raise ExternalServiceError(f"Gemini API error ({resp.status_code}): {resp.text[:400]}")

                body = resp.json()
                candidates = body.get("candidates") or []
                parts = (((candidates[0] if candidates else {}).get("content") or {}).get("parts") or [])
                content = "".join(str(p.get("text") or "") for p in parts).strip()

                usage_meta = body.get("usageMetadata") or {}
                in_tok = int(usage_meta.get("promptTokenCount", 0) or 0)
                out_tok = int(usage_meta.get("candidatesTokenCount", 0) or 0)
                tot_tok = int(usage_meta.get("totalTokenCount", in_tok + out_tok) or 0)

                parsed = _extract_json_block(content)
                self._log_usage(
                    organization_id, job_id, model_id, operation, in_tok, out_tok, tot_tok, latency_ms, "success"
                )
                ai_resp = AIResponse(
                    content=content,
                    parsed_json=parsed,
                    model_id=model_id,
                    input_tokens=in_tok,
                    output_tokens=out_tok,
                    total_tokens=tot_tok,
                    latency_ms=latency_ms,
                    cached=False,
                    raw_usage_available=bool(usage_meta),
                )
                self._cache[cache_key] = ai_resp
                if len(self._cache) > self._max_cache_items:
                    self._cache.popitem(last=False)
                return ai_resp

            except (RateLimitExceededError, QuotaExhaustedError):
                raise
            except httpx.HTTPError as exc:
                last_error = exc
                if attempt < max_attempts:
                    time.sleep(2 * attempt)
                    continue
                raise ExternalServiceError(f"Gemini HTTP error: {exc}") from exc

        raise ExternalServiceError(f"Gemini inference exhausted retries: {last_error}")

    def get_model_status_summary(self) -> dict[str, Any]:
        if not self._model_registry:
            self.discover_and_validate_models()
        return {
            "provider": "gemini",
            "credentials_configured": bool(self.settings.gemini_api_key),
            "allow_paid_inference": self.settings.allow_paid_inference,
            "last_checked_at": self._last_discovery_at,
            "discovery_error": self._discovery_error,
            "models": {
                role: {
                    "model_id": d.model_id,
                    "role": d.role,
                    "available": d.available,
                    "context_window": d.context_window,
                    "owned_by": d.owned_by,
                    "is_independent_family": d.is_independent_family,
                    "notes": d.notes,
                }
                for role, d in self._model_registry.items()
            },
            "discovered_model_count": len(self._discovered_models),
        }


class FallbackAIProvider(AIProvider):
    """Uses primary free-tier provider and automatically fails over to secondary free-tier provider on 429/outage."""

    def __init__(self, primary: AIProvider, fallback: AIProvider) -> None:
        self.primary = primary
        self.fallback = fallback

    def discover_and_validate_models(self) -> dict[str, ModelDescriptor]:
        primary_models = self.primary.discover_and_validate_models()
        self.fallback.discover_and_validate_models()
        return primary_models

    def resolve_model(self, model_role: str) -> ModelDescriptor:
        if hasattr(self.primary, "resolve_model"):
            return self.primary.resolve_model(model_role)
        return ModelDescriptor(model_id="primary", role=model_role, available=True)

    def generate_json(
        self,
        system_prompt: str,
        user_prompt: str,
        model_role: str = "fast",
        temperature: float = 0.0,
        max_tokens: int = 2048,
        organization_id: Optional[str] = None,
        job_id: Optional[str] = None,
        operation: str = "inference",
    ) -> AIResponse:
        try:
            return self.primary.generate_json(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                model_role=model_role,
                temperature=temperature,
                max_tokens=max_tokens,
                organization_id=organization_id,
                job_id=job_id,
                operation=operation,
            )
        except (RateLimitExceededError, ExternalServiceError):
            return self.fallback.generate_json(
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                model_role=model_role,
                temperature=temperature,
                max_tokens=max_tokens,
                organization_id=organization_id,
                job_id=job_id,
                operation=operation,
            )

    def get_model_status_summary(self) -> dict[str, Any]:
        summary = self.primary.get_model_status_summary()
        fb_summary = self.fallback.get_model_status_summary()
        summary["fallback_provider"] = fb_summary.get("provider")
        summary["fallback_configured"] = fb_summary.get("credentials_configured")
        return summary
