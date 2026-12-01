from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Optional


@dataclass
class ModelDescriptor:
    model_id: str
    role: str  # primary, fast, verifier
    available: bool
    context_window: Optional[int] = None
    owned_by: Optional[str] = None
    supports_json_mode: bool = True
    is_independent_family: bool = False
    notes: Optional[str] = None


@dataclass
class AIResponse:
    content: str
    parsed_json: Optional[dict[str, Any]]
    model_id: str
    input_tokens: int
    output_tokens: int
    total_tokens: int
    latency_ms: int
    cached: bool = False
    raw_usage_available: bool = True


class AIProvider(ABC):
    """Provider abstraction interface allowing Groq or future remote providers to be swapped cleanly."""

    @abstractmethod
    def discover_and_validate_models(self) -> dict[str, ModelDescriptor]:
        pass

    @abstractmethod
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
        pass

    @abstractmethod
    def get_model_status_summary(self) -> dict[str, Any]:
        pass
