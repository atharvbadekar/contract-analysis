from collections import OrderedDict
from datetime import datetime, timezone
import hashlib
import json
import re
import time
from typing import Any, Optional

from groq import APIStatusError, APITimeoutError, Groq, RateLimitError

from ai_engine.providers.base import AIProvider, AIResponse, ModelDescriptor
from app.core.config import Settings, get_settings
from app.core.exceptions import ExternalServiceError, QuotaExhaustedError, RateLimitExceededError


def _extract_json_block(text: str) -> Optional[dict[str, Any]]:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        loaded = json.loads(cleaned)
        if isinstance(loaded, dict):
            return loaded
        if isinstance(loaded, list):
            return {"items": loaded}
    except json.JSONDecodeError:
        pass

    # Bounded substring repair: locate outermost JSON object
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        candidate = cleaned[start : end + 1]
        try:
            loaded = json.loads(candidate)
            if isinstance(loaded, dict):
                return loaded
        except json.JSONDecodeError:
            pass
    return None


class GroqProvider(AIProvider):
    """Centralized Groq Cloud API client, model registry, rate-limit handler, and bounded cache."""

    def __init__(self, settings: Optional[Settings] = None, db_provider: Any = None) -> None:
        self.settings = settings or get_settings()
        self.db_provider = db_provider
        self._client: Optional[Groq] = None
        self._cache: OrderedDict[str, AIResponse] = OrderedDict()
        self._max_cache_items = 256
        self._model_registry: dict[str, ModelDescriptor] = {}
        self._discovered_models: list[dict[str, Any]] = []
        self._last_discovery_at: Optional[str] = None
        self._discovery_error: Optional[str] = None
        self._last_live_call_ts: float = 0.0
        self._model_cooldowns: dict[str, float] = {}

    @property
    def client(self) -> Groq:
        if not self.settings.groq_api_key:
            raise ExternalServiceError(
                "GROQ_API_KEY is not configured. Configure your free Groq API key before running AI inference.",
                code="groq_not_configured",
                status_code=503,
            )
        if self._client is None:
            self._client = Groq(api_key=self.settings.groq_api_key, timeout=45.0, max_retries=0)
        return self._client

    def discover_and_validate_models(self) -> dict[str, ModelDescriptor]:
        if not self.settings.groq_api_key:
            self._discovery_error = "GROQ_API_KEY not set"
            self._model_registry = {
                "primary": ModelDescriptor(
                    model_id=self.settings.primary_model,
                    role="primary",
                    available=False,
                    notes="GROQ_API_KEY missing",
                ),
                "fast": ModelDescriptor(
                    model_id=self.settings.fast_model,
                    role="fast",
                    available=False,
                    notes="GROQ_API_KEY missing",
                ),
                "verifier": ModelDescriptor(
                    model_id=self.settings.verifier_model or self.settings.primary_model,
                    role="verifier",
                    available=False,
                    is_independent_family=False,
                    notes="GROQ_API_KEY missing",
                ),
            }
            return self._model_registry

        try:
            resp = self.client.models.list()
            models_data = getattr(resp, "data", []) or []
            available_map: dict[str, Any] = {}
            self._discovered_models = []
            for m in models_data:
                mid = getattr(m, "id", "")
                ctx = getattr(m, "context_window", None)
                owner = getattr(m, "owned_by", None)
                active = getattr(m, "active", True)
                if mid and active:
                    available_map[mid] = {"id": mid, "context_window": ctx, "owned_by": owner}
                    self._discovered_models.append(available_map[mid])

            self._last_discovery_at = datetime.now(timezone.utc).isoformat()
            self._discovery_error = None

            primary_id = self.settings.primary_model
            fast_id = self.settings.fast_model
            primary_meta = available_map.get(primary_id)
            fast_meta = available_map.get(fast_id)

            # Discover independent verifier model (prefer Qwen family when available)
            configured_verifier = self.settings.verifier_model.strip()
            verifier_id = ""
            is_independent = False
            verifier_note = ""

            if configured_verifier and configured_verifier in available_map:
                verifier_id = configured_verifier
                is_independent = not verifier_id.startswith("openai/")
                verifier_note = "Configured verifier model verified via Groq API."
            else:
                qwen_candidates = [
                    mid for mid in available_map if "qwen" in mid.lower()
                ]
                llama_candidates = [
                    mid for mid in available_map
                    if "llama" in mid.lower() and "guard" not in mid.lower()
                ]
                if qwen_candidates:
                    # Prefer 32b/instruct Qwen if present
                    qwen_candidates.sort(key=lambda x: ("32b" not in x.lower(), x))
                    verifier_id = qwen_candidates[0]
                    is_independent = True
                    verifier_note = f"Auto-discovered independent Qwen family verifier model ({verifier_id})."
                elif llama_candidates:
                    llama_candidates.sort(key=lambda x: ("70b" not in x.lower(), x))
                    verifier_id = llama_candidates[0]
                    is_independent = True
                    verifier_note = f"Auto-discovered independent Llama family verifier model ({verifier_id})."
                else:
                    verifier_id = primary_id
                    is_independent = False
                    verifier_note = (
                        "No independent model family discovered; falling back to separately prompted "
                        "verification pass (not independent-model verification)."
                    )

            verifier_meta = available_map.get(verifier_id)
            self._model_registry = {
                "primary": ModelDescriptor(
                    model_id=primary_id,
                    role="primary",
                    available=primary_meta is not None,
                    context_window=primary_meta.get("context_window") if primary_meta else None,
                    owned_by=primary_meta.get("owned_by") if primary_meta else None,
                    notes="Verified available" if primary_meta else f"Model '{primary_id}' not found in provider listing",
                ),
                "fast": ModelDescriptor(
                    model_id=fast_id,
                    role="fast",
                    available=fast_meta is not None,
                    context_window=fast_meta.get("context_window") if fast_meta else None,
                    owned_by=fast_meta.get("owned_by") if fast_meta else None,
                    notes="Verified available" if fast_meta else f"Model '{fast_id}' not found in provider listing",
                ),
                "verifier": ModelDescriptor(
                    model_id=verifier_id,
                    role="verifier",
                    available=verifier_meta is not None,
                    context_window=verifier_meta.get("context_window") if verifier_meta else None,
                    owned_by=verifier_meta.get("owned_by") if verifier_meta else None,
                    is_independent_family=is_independent,
                    notes=verifier_note,
                ),
            }
            return self._model_registry
        except Exception as exc:
            self._discovery_error = str(exc)
            return self._model_registry

    def _is_model_cooling_down(self, model_id: str) -> bool:
        until = self._model_cooldowns.get(model_id, 0.0)
        return until > time.monotonic()

    def _select_fallback_groq_model(self, excluded_ids: set[str], model_role: str) -> Optional[str]:
        non_chat_keywords = ("whisper", "guard", "tts", "orpheus", "safeguard", "prompt-guard", "playai")
        preferred_order = [
            "llama-3.3-70b-versatile",
            "qwen/qwen3-32b",
            "meta-llama/llama-4-scout-17b-16e-instruct",
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "llama-3.1-8b-instant",
            "gemma2-9b-it",
        ]
        if model_role == "fast":
            preferred_order = [
                "openai/gpt-oss-20b",
                "llama-3.1-8b-instant",
                "meta-llama/llama-4-scout-17b-16e-instruct",
                "qwen/qwen3-32b",
                "llama-3.3-70b-versatile",
                "openai/gpt-oss-120b",
            ]

        active_ids = [
            m["id"]
            for m in self._discovered_models
            if m.get("id")
            and m["id"] not in excluded_ids
            and not self._is_model_cooling_down(m["id"])
            and not any(k in m["id"].lower() for k in non_chat_keywords)
        ]
        if not active_ids:
            return None
        for pref in preferred_order:
            if pref in active_ids:
                return pref
        return active_ids[0]

    def resolve_model(self, model_role: str) -> ModelDescriptor:
        if not self._model_registry:
            self.discover_and_validate_models()
        desc = self._model_registry.get(model_role) or self._model_registry.get("fast")
        if desc:
            if self._is_model_cooling_down(desc.model_id):
                alt = self._select_fallback_groq_model({desc.model_id}, model_role)
                if alt:
                    return ModelDescriptor(
                        model_id=alt,
                        role=model_role,
                        available=True,
                        notes=f"Auto-switched from cooling-down {desc.model_id}",
                    )
            return desc
        fallback_id = self.settings.primary_model if model_role == "primary" else self.settings.fast_model
        return ModelDescriptor(model_id=fallback_id, role=model_role, available=bool(self.settings.groq_api_key))

    def _check_budget(self, organization_id: Optional[str]) -> None:
        if self.settings.allow_paid_inference:
            return
        if not self.db_provider or not organization_id:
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
                    "provider": "groq",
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
        desc = self.resolve_model(model_role)
        model_id = desc.model_id

        cache_key = hashlib.sha256(f"{model_id}|{system_prompt}|{user_prompt}".encode("utf-8")).hexdigest()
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

        max_attempts = 4
        last_error: Optional[Exception] = None
        tried_models: set[str] = {model_id}

        for attempt in range(1, max_attempts + 1):
            # Respectful pacing between live Groq API calls to reduce free-tier TPM/RPM bursts
            elapsed_since_last = time.monotonic() - self._last_live_call_ts
            if self._last_live_call_ts > 0 and elapsed_since_last < 1.5:
                time.sleep(1.5 - elapsed_since_last)

            t0 = time.perf_counter()
            try:
                is_gpt_oss = "gpt-oss" in model_id.lower()
                effective_max_tokens = max(max_tokens, 2048) if is_gpt_oss else max_tokens
                kwargs: dict[str, Any] = {
                    "model": model_id,
                    "messages": [
                        {"role": "system", "content": system_prompt},
                        {"role": "user", "content": user_prompt},
                    ],
                    "temperature": temperature,
                    "max_tokens": effective_max_tokens,
                    "response_format": {"type": "json_object"},
                }
                completion = self.client.chat.completions.create(**kwargs)
                self._last_live_call_ts = time.monotonic()
                latency_ms = int((time.perf_counter() - t0) * 1000)
                content = (completion.choices[0].message.content or "").strip()
                usage = getattr(completion, "usage", None)
                in_tok = int(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
                out_tok = int(getattr(usage, "completion_tokens", 0) or 0) if usage else 0
                tot_tok = int(getattr(usage, "total_tokens", in_tok + out_tok) or 0) if usage else 0

                parsed = _extract_json_block(content)
                self._log_usage(
                    organization_id, job_id, model_id, operation,
                    in_tok, out_tok, tot_tok, latency_ms, "success"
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
                    raw_usage_available=usage is not None,
                )
                self._cache[cache_key] = ai_resp
                if len(self._cache) > self._max_cache_items:
                    self._cache.popitem(last=False)
                return ai_resp

            except RateLimitError as exc:
                self._last_live_call_ts = time.monotonic()
                latency_ms = int((time.perf_counter() - t0) * 1000)
                retry_after: Optional[int] = None
                resp = getattr(exc, "response", None)
                if resp is not None and hasattr(resp, "headers"):
                    ra = resp.headers.get("retry-after")
                    if ra:
                        try:
                            retry_after = max(1, int(float(ra)) + 1)
                        except ValueError:
                            pass
                if retry_after is None:
                    m = re.search(r"try again in\s+([0-9]+(?:\.[0-9]+)?)\s*(ms|s)", str(exc), re.IGNORECASE)
                    if m:
                        val = float(m.group(1))
                        unit = m.group(2).lower()
                        retry_after = max(1, int(val / 1000.0) + 1 if unit == "ms" else int(val) + 1)

                self._log_usage(
                    organization_id, job_id, model_id, operation,
                    0, 0, 0, latency_ms, "rate_limited", "429"
                )
                wait_sec = retry_after if retry_after is not None else min(12, 4 * attempt)
                self._model_cooldowns[model_id] = time.monotonic() + wait_sec

                alt_model = self._select_fallback_groq_model(tried_models, model_role)
                if attempt < max_attempts and alt_model:
                    model_id = alt_model
                    tried_models.add(alt_model)
                    last_error = exc
                    continue

                if attempt < max_attempts and wait_sec <= 22:
                    time.sleep(wait_sec)
                    last_error = exc
                    continue
                raise RateLimitExceededError(
                    f"Groq free-tier rate limit reached (suggested wait ~{wait_sec}s). Completed stages are persisted and ready to resume.",
                    retry_after_seconds=wait_sec,
                ) from exc

            except APITimeoutError as exc:
                latency_ms = int((time.perf_counter() - t0) * 1000)
                self._log_usage(
                    organization_id, job_id, model_id, operation,
                    0, 0, 0, latency_ms, "error", "timeout"
                )
                last_error = exc
                if attempt < max_attempts:
                    time.sleep(2 ** attempt)
                    continue
                raise ExternalServiceError(f"Groq inference timed out after {max_attempts} attempts.") from exc

            except APIStatusError as exc:
                latency_ms = int((time.perf_counter() - t0) * 1000)
                code = str(getattr(exc, "status_code", "status_error"))
                self._log_usage(
                    organization_id, job_id, model_id, operation,
                    0, 0, 0, latency_ms, "error", code
                )
                # If response_format or reasoning_effort rejected by model, retry once with base chat params
                err_lower = str(exc).lower()
                if attempt == 1 and (
                    "response_format" in err_lower
                    or "reasoning_effort" in err_lower
                    or "json" in err_lower
                ):
                    try:
                        t1 = time.perf_counter()
                        completion = self.client.chat.completions.create(
                            model=model_id,
                            messages=[
                                {"role": "system", "content": system_prompt},
                                {"role": "user", "content": user_prompt},
                            ],
                            temperature=temperature,
                            max_tokens=max(max_tokens, 2048) if "gpt-oss" in model_id.lower() else max_tokens,
                        )
                        lat2 = int((time.perf_counter() - t1) * 1000)
                        content = (completion.choices[0].message.content or "").strip()
                        usage = getattr(completion, "usage", None)
                        in_tok = int(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
                        out_tok = int(getattr(usage, "completion_tokens", 0) or 0) if usage else 0
                        tot_tok = int(getattr(usage, "total_tokens", in_tok + out_tok) or 0) if usage else 0
                        parsed = _extract_json_block(content)
                        self._log_usage(
                            organization_id, job_id, model_id, operation,
                            in_tok, out_tok, tot_tok, lat2, "success"
                        )
                        return AIResponse(
                            content=content,
                            parsed_json=parsed,
                            model_id=model_id,
                            input_tokens=in_tok,
                            output_tokens=out_tok,
                            total_tokens=tot_tok,
                            latency_ms=lat2,
                            cached=False,
                            raw_usage_available=usage is not None,
                        )
                    except Exception as inner_exc:
                        last_error = inner_exc
                else:
                    last_error = exc
                if attempt < max_attempts:
                    time.sleep(min(4, attempt * 2))
                    continue
                raise ExternalServiceError(f"Groq API error ({code}): {exc}") from exc

            except Exception as exc:
                latency_ms = int((time.perf_counter() - t0) * 1000)
                self._log_usage(
                    organization_id, job_id, model_id, operation,
                    0, 0, 0, latency_ms, "error", "unexpected"
                )
                raise ExternalServiceError(f"AI inference failed: {exc}") from exc

        raise ExternalServiceError(f"AI inference exhausted retries: {last_error}")

    def get_model_status_summary(self) -> dict[str, Any]:
        if not self._model_registry:
            self.discover_and_validate_models()
        return {
            "provider": "groq",
            "credentials_configured": bool(self.settings.groq_api_key),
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
