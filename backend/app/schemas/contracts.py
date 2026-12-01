from datetime import date, datetime
from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


PresenceStatus = Literal["present", "not_found", "ambiguous", "conflicting", "not_applicable", "unprocessed"]
VerificationStatus = Literal[
    "source_matched",
    "semantically_supported",
    "partially_supported",
    "conflicting_evidence",
    "insufficient_evidence",
    "human_review_required",
]
AnalysisMode = Literal["fast", "balanced", "deep"]
SeverityLevel = Literal["Critical", "High", "Medium", "Low", "Informational"]
ReviewDecisionType = Literal["approved", "rejected", "needs_edit", "escalated"]


class EvidenceRef(BaseModel):
    evidence_id: Optional[str] = None
    chunk_id: str
    page_number: Optional[int] = None
    paragraph_ref: Optional[str] = None
    char_start: Optional[int] = None
    char_end: Optional[int] = None
    quote: str
    is_exact_match: bool = False
    match_method: str = "unverified"


class AnalyzeRequest(BaseModel):
    analysis_mode: AnalysisMode = "balanced"
    playbook_id: Optional[str] = None
    reviewing_party: Optional[str] = None
    business_role: Optional[str] = None
    governing_jurisdiction: Optional[str] = None
    contract_type: Optional[str] = None
    consent_confirmed: bool = Field(..., description="Explicit user consent for remote AI inference")
    redact_pii: bool = False
    idempotency_key: Optional[str] = None


class ChatRequest(BaseModel):
    question: str = Field(..., min_length=2, max_length=2000)
    session_id: Optional[str] = None
    consent_confirmed: bool = True


class ChatResponse(BaseModel):
    session_id: str
    direct_answer: str
    detailed_explanation: str
    source_quotation: Optional[str] = None
    section_or_page_ref: Optional[str] = None
    conditions_and_exceptions: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    verification_status: VerificationStatus
    requires_human_review: bool = True
    insufficient_evidence: bool = False


class CompareRequest(BaseModel):
    contract_a_id: str
    contract_b_id: str
    version_a_id: Optional[str] = None
    version_b_id: Optional[str] = None
    explain_with_ai: bool = False
    consent_confirmed: bool = False


class ReviewDecisionRequest(BaseModel):
    finding_type: Literal["clause", "risk", "obligation", "contradiction", "missing_provision"]
    decision: ReviewDecisionType
    reviewer_notes: Optional[str] = Field(default=None, max_length=2000)
    edited_content: Optional[dict[str, Any]] = None


class ReportRequest(BaseModel):
    report_type: Literal["executive", "detailed_audit"] = "executive"
    file_format: Literal["pdf", "docx", "csv", "json"] = "pdf"


class PlaybookCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=500)
    target_role: str = "Customer"
    preferred_payment_days: int = Field(default=30, ge=0, le=365)
    acceptable_liability_cap_months: int = Field(default=12, ge=0, le=120)
    preferred_termination_notice_days: int = Field(default=30, ge=0, le=365)
    allow_auto_renewal: bool = False
    required_clauses: list[str] = Field(default_factory=list)
    risk_rules: dict[str, Any] = Field(default_factory=dict)
    severity_weights: dict[str, int] = Field(
        default_factory=lambda: {"Critical": 25, "High": 15, "Medium": 7, "Low": 3, "Informational": 0}
    )


class ContractUpdateRequest(BaseModel):
    title: Optional[str] = None
    contract_type: Optional[str] = None
    reviewing_party: Optional[str] = None
    business_role: Optional[str] = None
    governing_jurisdiction: Optional[str] = None
    tags: Optional[list[str]] = None
    is_archived: Optional[bool] = None


class JobAdvanceRequest(BaseModel):
    max_stages: int = Field(default=1, ge=1, le=5)


class BudgetUpdateRequest(BaseModel):
    daily_token_budget: int = Field(..., ge=1000, le=5000000)
    monthly_request_budget: int = Field(..., ge=50, le=500000)


class ConsentUpdateRequest(BaseModel):
    ai_processing_consent: bool


class ExtractedEntityDTO(BaseModel):
    entity_type: str
    entity_value: Optional[str] = None
    normalized_value: Optional[str] = None
    status: Literal["present", "not_found", "ambiguous"]
    deterministic_valid: Optional[bool] = None
    validation_notes: Optional[str] = None
    evidence: list[EvidenceRef] = Field(default_factory=list)


class ClauseFindingDTO(BaseModel):
    id: Optional[str] = None
    taxonomy: Literal["CUAD_41", "CUSTOM_EXTENDED"] = "CUAD_41"
    category_id: str
    category_name: str
    presence_status: PresenceStatus
    contractual_fact: Optional[str] = None
    plain_english_explanation: Optional[str] = None
    business_implications: Optional[str] = None
    relevant_parties: list[str] = Field(default_factory=list)
    conditions: list[str] = Field(default_factory=list)
    exceptions: list[str] = Field(default_factory=list)
    evidence: list[EvidenceRef] = Field(default_factory=list)
    verification_status: VerificationStatus = "human_review_required"
    requires_human_review: bool = True


class RiskFindingDTO(BaseModel):
    id: Optional[str] = None
    risk_category: str
    risk_title: str
    severity: SeverityLevel
    affected_party: str = "Reviewing Party"
    plain_english_explanation: str
    business_impact: str
    conditions: list[str] = Field(default_factory=list)
    exceptions: list[str] = Field(default_factory=list)
    suggested_review_question: Optional[str] = None
    negotiation_recommendation: Optional[str] = None
    applicable_playbook_rule: Optional[str] = None
    evidence: list[EvidenceRef] = Field(default_factory=list)
    verification_status: VerificationStatus = "human_review_required"
    requires_human_review: bool = True


class ObligationDTO(BaseModel):
    id: Optional[str] = None
    responsible_party: str
    beneficiary: Optional[str] = None
    required_action: str
    trigger_event: Optional[str] = None
    deadline_text: Optional[str] = None
    due_date: Optional[date] = None
    is_relative_deadline: bool = False
    recurrence: Optional[str] = None
    conditions: list[str] = Field(default_factory=list)
    exceptions: list[str] = Field(default_factory=list)
    consequences: Optional[str] = None
    evidence: list[EvidenceRef] = Field(default_factory=list)
    verification_status: VerificationStatus = "human_review_required"


class ApiUsageSummary(BaseModel):
    requests_made: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    total_tokens: int = 0
    rate_limit_events: int = 0
    failed_requests: int = 0
    by_model: dict[str, dict[str, int]] = Field(default_factory=dict)
    daily_token_budget: int = 150000
    monthly_request_budget: int = 10000
    last_updated: Optional[datetime] = None
