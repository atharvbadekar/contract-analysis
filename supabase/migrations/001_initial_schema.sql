-- AEGIS AI Cloud Contract Intelligence - Initial Supabase Schema
-- Covers all 28 core tables, UUID primary keys, foreign keys, indexes, RLS policies, and private storage buckets.

CREATE EXTENSION IF NOT EXISTS "pgcrypto";

-- ============================================================
-- Utility: updated_at trigger
-- ============================================================
CREATE OR REPLACE FUNCTION public.set_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

-- ============================================================
-- 1. profiles
-- ============================================================
CREATE TABLE IF NOT EXISTS public.profiles (
    id UUID PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    email TEXT NOT NULL,
    full_name TEXT,
    avatar_url TEXT,
    default_organization_id UUID,
    ai_processing_consent BOOLEAN NOT NULL DEFAULT FALSE,
    ai_consent_updated_at TIMESTAMPTZ,
    preferences JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================
-- 2. organizations
-- ============================================================
CREATE TABLE IF NOT EXISTS public.organizations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    name TEXT NOT NULL,
    slug TEXT NOT NULL UNIQUE,
    retention_days INTEGER NOT NULL DEFAULT 90,
    daily_token_budget INTEGER NOT NULL DEFAULT 150000,
    monthly_request_budget INTEGER NOT NULL DEFAULT 10000,
    settings JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- ============================================================
-- 3. organization_members
-- ============================================================
CREATE TABLE IF NOT EXISTS public.organization_members (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES public.profiles(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('Owner', 'Administrator', 'Analyst', 'Reviewer', 'Viewer')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (organization_id, user_id)
);

CREATE INDEX IF NOT EXISTS idx_org_members_user ON public.organization_members(user_id);
CREATE INDEX IF NOT EXISTS idx_org_members_org ON public.organization_members(organization_id);

-- ============================================================
-- RLS Helper Functions
-- ============================================================
CREATE OR REPLACE FUNCTION public.is_org_member(org_id UUID)
RETURNS BOOLEAN AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.organization_members
        WHERE organization_id = org_id AND user_id = auth.uid()
    );
$$ LANGUAGE sql SECURITY DEFINER STABLE;

CREATE OR REPLACE FUNCTION public.has_org_role(org_id UUID, allowed_roles TEXT[])
RETURNS BOOLEAN AS $$
    SELECT EXISTS (
        SELECT 1 FROM public.organization_members
        WHERE organization_id = org_id
          AND user_id = auth.uid()
          AND role = ANY(allowed_roles)
    );
$$ LANGUAGE sql SECURITY DEFINER STABLE;

-- ============================================================
-- Auto-create profile and personal organization on signup
-- ============================================================
CREATE OR REPLACE FUNCTION public.handle_new_user()
RETURNS TRIGGER AS $$
DECLARE
    new_org_id UUID;
    org_slug TEXT;
BEGIN
    INSERT INTO public.profiles (id, email, full_name)
    VALUES (
        NEW.id,
        COALESCE(NEW.email, ''),
        COALESCE(NEW.raw_user_meta_data->>'full_name', split_part(COALESCE(NEW.email, 'user'), '@', 1))
    )
    ON CONFLICT (id) DO NOTHING;

    org_slug := 'org-' || substr(replace(NEW.id::text, '-', ''), 1, 12);
    INSERT INTO public.organizations (name, slug, created_by)
    VALUES (
        COALESCE(NEW.raw_user_meta_data->>'organization_name', 'Personal Workspace'),
        org_slug,
        NEW.id
    )
    RETURNING id INTO new_org_id;

    INSERT INTO public.organization_members (organization_id, user_id, role)
    VALUES (new_org_id, NEW.id, 'Owner');

    UPDATE public.profiles SET default_organization_id = new_org_id WHERE id = NEW.id;
    RETURN NEW;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;

DROP TRIGGER IF EXISTS on_auth_user_created ON auth.users;
CREATE TRIGGER on_auth_user_created
    AFTER INSERT ON auth.users
    FOR EACH ROW EXECUTE FUNCTION public.handle_new_user();

-- ============================================================
-- 4. business_playbooks (referenced by contracts/analysis_runs)
-- ============================================================
CREATE TABLE IF NOT EXISTS public.business_playbooks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES public.organizations(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT,
    is_default BOOLEAN NOT NULL DEFAULT FALSE,
    is_illustrative BOOLEAN NOT NULL DEFAULT TRUE,
    target_role TEXT NOT NULL DEFAULT 'Customer',
    preferred_payment_days INTEGER DEFAULT 30,
    acceptable_liability_cap_months INTEGER DEFAULT 12,
    preferred_termination_notice_days INTEGER DEFAULT 30,
    allow_auto_renewal BOOLEAN NOT NULL DEFAULT FALSE,
    required_clauses JSONB NOT NULL DEFAULT '[]'::jsonb,
    risk_rules JSONB NOT NULL DEFAULT '{}'::jsonb,
    severity_weights JSONB NOT NULL DEFAULT '{"Critical": 25, "High": 15, "Medium": 7, "Low": 3, "Informational": 0}'::jsonb,
    created_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_playbooks_org ON public.business_playbooks(organization_id);

-- ============================================================
-- 5. contracts
-- ============================================================
CREATE TABLE IF NOT EXISTS public.contracts (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    uploaded_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    original_filename TEXT NOT NULL,
    contract_type TEXT NOT NULL DEFAULT 'Other',
    reviewing_party TEXT DEFAULT 'Customer',
    business_role TEXT DEFAULT 'Buyer',
    governing_jurisdiction TEXT,
    tags TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    status TEXT NOT NULL DEFAULT 'uploaded' CHECK (status IN ('uploaded', 'processing', 'completed', 'partially_completed', 'failed', 'archived', 'ocr_required')),
    latest_version_id UUID,
    latest_analysis_run_id UUID,
    is_archived BOOLEAN NOT NULL DEFAULT FALSE,
    retention_expires_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_contracts_org ON public.contracts(organization_id);
CREATE INDEX IF NOT EXISTS idx_contracts_status ON public.contracts(status);
CREATE INDEX IF NOT EXISTS idx_contracts_type ON public.contracts(contract_type);

-- ============================================================
-- 6. contract_versions
-- ============================================================
CREATE TABLE IF NOT EXISTS public.contract_versions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contract_id UUID NOT NULL REFERENCES public.contracts(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    version_number INTEGER NOT NULL DEFAULT 1,
    storage_bucket TEXT NOT NULL DEFAULT 'contracts-private',
    storage_path TEXT NOT NULL,
    mime_type TEXT NOT NULL,
    file_extension TEXT NOT NULL,
    file_size_bytes BIGINT NOT NULL,
    sha256_checksum TEXT NOT NULL,
    page_count INTEGER,
    char_count INTEGER DEFAULT 0,
    word_count INTEGER DEFAULT 0,
    extraction_quality TEXT NOT NULL DEFAULT 'pending' CHECK (extraction_quality IN ('pending', 'good', 'partial', 'ocr_required', 'failed')),
    quality_notes TEXT,
    normalized_text TEXT,
    uploaded_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_versions_contract ON public.contract_versions(contract_id);
CREATE INDEX IF NOT EXISTS idx_versions_checksum ON public.contract_versions(sha256_checksum);

-- ============================================================
-- 7. document_pages
-- ============================================================
CREATE TABLE IF NOT EXISTS public.document_pages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contract_version_id UUID NOT NULL REFERENCES public.contract_versions(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    text_content TEXT NOT NULL,
    char_start INTEGER NOT NULL,
    char_end INTEGER NOT NULL,
    char_count INTEGER NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_doc_pages_version ON public.document_pages(contract_version_id, page_number);

-- ============================================================
-- 8. document_sections
-- ============================================================
CREATE TABLE IF NOT EXISTS public.document_sections (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contract_version_id UUID NOT NULL REFERENCES public.contract_versions(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    parent_section_id UUID REFERENCES public.document_sections(id) ON DELETE SET NULL,
    section_number TEXT,
    heading TEXT NOT NULL,
    level INTEGER NOT NULL DEFAULT 1,
    page_start INTEGER,
    page_end INTEGER,
    char_start INTEGER NOT NULL,
    char_end INTEGER NOT NULL,
    paragraph_ref TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_doc_sections_version ON public.document_sections(contract_version_id);

-- ============================================================
-- 9. document_chunks
-- ============================================================
CREATE TABLE IF NOT EXISTS public.document_chunks (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    contract_version_id UUID NOT NULL REFERENCES public.contract_versions(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    section_id UUID REFERENCES public.document_sections(id) ON DELETE SET NULL,
    parent_chunk_id UUID REFERENCES public.document_chunks(id) ON DELETE SET NULL,
    chunk_index INTEGER NOT NULL,
    chunk_type TEXT NOT NULL DEFAULT 'child' CHECK (chunk_type IN ('parent', 'child', 'table', 'definition', 'annexure')),
    heading TEXT,
    section_number TEXT,
    page_start INTEGER,
    page_end INTEGER,
    paragraph_ref TEXT,
    char_start INTEGER NOT NULL,
    char_end INTEGER NOT NULL,
    token_estimate INTEGER NOT NULL DEFAULT 0,
    content TEXT NOT NULL,
    cross_references TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    metadata JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_doc_chunks_version ON public.document_chunks(contract_version_id, chunk_index);
CREATE INDEX IF NOT EXISTS idx_doc_chunks_org ON public.document_chunks(organization_id);

-- ============================================================
-- 10. analysis_jobs
-- ============================================================
CREATE TABLE IF NOT EXISTS public.analysis_jobs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    contract_id UUID NOT NULL REFERENCES public.contracts(id) ON DELETE CASCADE,
    contract_version_id UUID NOT NULL REFERENCES public.contract_versions(id) ON DELETE CASCADE,
    playbook_id UUID REFERENCES public.business_playbooks(id) ON DELETE SET NULL,
    initiated_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    idempotency_key TEXT NOT NULL,
    analysis_mode TEXT NOT NULL DEFAULT 'balanced' CHECK (analysis_mode IN ('fast', 'balanced', 'deep')),
    status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN (
        'queued', 'validating', 'extracting_text', 'indexing', 'extracting_entities',
        'analyzing_clauses', 'analyzing_risks', 'extracting_obligations',
        'checking_contradictions', 'verifying_evidence', 'generating_summary',
        'completed', 'partially_completed', 'rate_limited', 'failed', 'cancelled'
    )),
    current_stage TEXT NOT NULL DEFAULT 'queued',
    completed_stages INTEGER NOT NULL DEFAULT 0,
    total_stages INTEGER NOT NULL DEFAULT 10,
    progress_percent NUMERIC(5,2) NOT NULL DEFAULT 0.0,
    retry_count INTEGER NOT NULL DEFAULT 0,
    max_retries INTEGER NOT NULL DEFAULT 3,
    lease_owner TEXT,
    lease_expires_at TIMESTAMPTZ,
    error_message TEXT,
    checkpoint_data JSONB NOT NULL DEFAULT '{}'::jsonb,
    consent_confirmed BOOLEAN NOT NULL DEFAULT FALSE,
    redact_pii BOOLEAN NOT NULL DEFAULT FALSE,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (organization_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_jobs_contract ON public.analysis_jobs(contract_id);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON public.analysis_jobs(status);
CREATE INDEX IF NOT EXISTS idx_jobs_org ON public.analysis_jobs(organization_id);

-- ============================================================
-- 11. analysis_stages
-- ============================================================
CREATE TABLE IF NOT EXISTS public.analysis_stages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID NOT NULL REFERENCES public.analysis_jobs(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    stage_name TEXT NOT NULL,
    stage_order INTEGER NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'running', 'completed', 'skipped', 'rate_limited', 'failed')),
    attempt_count INTEGER NOT NULL DEFAULT 0,
    tokens_used INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    error_message TEXT,
    output_summary JSONB NOT NULL DEFAULT '{}'::jsonb,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (job_id, stage_name)
);

CREATE INDEX IF NOT EXISTS idx_stages_job ON public.analysis_stages(job_id, stage_order);

-- ============================================================
-- 12. analysis_runs
-- ============================================================
CREATE TABLE IF NOT EXISTS public.analysis_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    job_id UUID NOT NULL REFERENCES public.analysis_jobs(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    contract_id UUID NOT NULL REFERENCES public.contracts(id) ON DELETE CASCADE,
    contract_version_id UUID NOT NULL REFERENCES public.contract_versions(id) ON DELETE CASCADE,
    playbook_id UUID REFERENCES public.business_playbooks(id) ON DELETE SET NULL,
    analysis_mode TEXT NOT NULL,
    predicted_contract_type TEXT,
    reviewing_party TEXT,
    primary_model TEXT,
    fast_model TEXT,
    verifier_model TEXT,
    independent_verifier_used BOOLEAN NOT NULL DEFAULT FALSE,
    risk_score NUMERIC(5,2),
    risk_score_breakdown JSONB NOT NULL DEFAULT '{}'::jsonb,
    coverage_percent NUMERIC(5,2) NOT NULL DEFAULT 0.0,
    executive_summary TEXT,
    plain_english_summary TEXT,
    detailed_legal_review TEXT,
    summary_citations JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL DEFAULT 'in_progress',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_runs_contract ON public.analysis_runs(contract_id);
CREATE INDEX IF NOT EXISTS idx_runs_job ON public.analysis_runs(job_id);

-- ============================================================
-- 13. evidence_spans
-- ============================================================
CREATE TABLE IF NOT EXISTS public.evidence_spans (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    contract_version_id UUID NOT NULL REFERENCES public.contract_versions(id) ON DELETE CASCADE,
    chunk_id UUID REFERENCES public.document_chunks(id) ON DELETE SET NULL,
    page_number INTEGER,
    paragraph_ref TEXT,
    char_start INTEGER,
    char_end INTEGER,
    quote TEXT NOT NULL,
    is_exact_match BOOLEAN NOT NULL DEFAULT FALSE,
    match_method TEXT NOT NULL DEFAULT 'unverified',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_evidence_version ON public.evidence_spans(contract_version_id);
CREATE INDEX IF NOT EXISTS idx_evidence_chunk ON public.evidence_spans(chunk_id);

-- ============================================================
-- 14. extracted_entities
-- ============================================================
CREATE TABLE IF NOT EXISTS public.extracted_entities (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    analysis_run_id UUID NOT NULL REFERENCES public.analysis_runs(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL,
    entity_value TEXT,
    normalized_value TEXT,
    status TEXT NOT NULL DEFAULT 'present' CHECK (status IN ('present', 'not_found', 'ambiguous')),
    deterministic_valid BOOLEAN,
    validation_notes TEXT,
    evidence_span_ids UUID[] NOT NULL DEFAULT ARRAY[]::UUID[],
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_entities_run ON public.extracted_entities(analysis_run_id);

-- ============================================================
-- 15. clause_findings
-- ============================================================
CREATE TABLE IF NOT EXISTS public.clause_findings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    analysis_run_id UUID NOT NULL REFERENCES public.analysis_runs(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    taxonomy TEXT NOT NULL DEFAULT 'CUAD_41' CHECK (taxonomy IN ('CUAD_41', 'CUSTOM_EXTENDED')),
    category_id TEXT NOT NULL,
    category_name TEXT NOT NULL,
    presence_status TEXT NOT NULL DEFAULT 'unprocessed' CHECK (presence_status IN ('present', 'not_found', 'ambiguous', 'conflicting', 'not_applicable', 'unprocessed')),
    contractual_fact TEXT,
    plain_english_explanation TEXT,
    business_implications TEXT,
    relevant_parties TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    conditions TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    exceptions TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    evidence_span_ids UUID[] NOT NULL DEFAULT ARRAY[]::UUID[],
    verification_status TEXT NOT NULL DEFAULT 'human_review_required' CHECK (verification_status IN (
        'source_matched', 'semantically_supported', 'partially_supported',
        'conflicting_evidence', 'insufficient_evidence', 'human_review_required'
    )),
    requires_human_review BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_clauses_run ON public.clause_findings(analysis_run_id);
CREATE INDEX IF NOT EXISTS idx_clauses_category ON public.clause_findings(category_id);

-- ============================================================
-- 16. risk_findings
-- ============================================================
CREATE TABLE IF NOT EXISTS public.risk_findings (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    analysis_run_id UUID NOT NULL REFERENCES public.analysis_runs(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    risk_category TEXT NOT NULL,
    risk_title TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('Critical', 'High', 'Medium', 'Low', 'Informational')),
    affected_party TEXT NOT NULL DEFAULT 'Reviewing Party',
    plain_english_explanation TEXT NOT NULL,
    business_impact TEXT NOT NULL,
    conditions TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    exceptions TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    suggested_review_question TEXT,
    negotiation_recommendation TEXT,
    applicable_playbook_rule TEXT,
    evidence_span_ids UUID[] NOT NULL DEFAULT ARRAY[]::UUID[],
    verification_status TEXT NOT NULL DEFAULT 'human_review_required',
    requires_human_review BOOLEAN NOT NULL DEFAULT TRUE,
    dedup_key TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_risks_run ON public.risk_findings(analysis_run_id);
CREATE INDEX IF NOT EXISTS idx_risks_severity ON public.risk_findings(severity);

-- ============================================================
-- 17. obligations
-- ============================================================
CREATE TABLE IF NOT EXISTS public.obligations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    analysis_run_id UUID NOT NULL REFERENCES public.analysis_runs(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    responsible_party TEXT NOT NULL,
    beneficiary TEXT,
    required_action TEXT NOT NULL,
    trigger_event TEXT,
    deadline_text TEXT,
    due_date DATE,
    is_relative_deadline BOOLEAN NOT NULL DEFAULT FALSE,
    recurrence TEXT,
    conditions TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    exceptions TEXT[] NOT NULL DEFAULT ARRAY[]::TEXT[],
    consequences TEXT,
    evidence_span_ids UUID[] NOT NULL DEFAULT ARRAY[]::UUID[],
    verification_status TEXT NOT NULL DEFAULT 'human_review_required',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_obligations_run ON public.obligations(analysis_run_id);
CREATE INDEX IF NOT EXISTS idx_obligations_due ON public.obligations(due_date);

-- ============================================================
-- 18. missing_provisions
-- ============================================================
CREATE TABLE IF NOT EXISTS public.missing_provisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    analysis_run_id UUID NOT NULL REFERENCES public.analysis_runs(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    provision_name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('found', 'not_found', 'ambiguous', 'not_applicable', 'requires_review')),
    practical_relevance TEXT NOT NULL,
    evidence_span_ids UUID[] NOT NULL DEFAULT ARRAY[]::UUID[],
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_missing_run ON public.missing_provisions(analysis_run_id);

-- ============================================================
-- 19. contradictions
-- ============================================================
CREATE TABLE IF NOT EXISTS public.contradictions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    analysis_run_id UUID NOT NULL REFERENCES public.analysis_runs(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    topic TEXT NOT NULL,
    conflict_status TEXT NOT NULL DEFAULT 'potential_conflict' CHECK (conflict_status IN ('potential_conflict', 'reconciled_by_exception', 'confirmed_discrepancy', 'uncertain')),
    description TEXT NOT NULL,
    precedence_note TEXT,
    evidence_a_span_ids UUID[] NOT NULL DEFAULT ARRAY[]::UUID[],
    evidence_b_span_ids UUID[] NOT NULL DEFAULT ARRAY[]::UUID[],
    verification_status TEXT NOT NULL DEFAULT 'human_review_required',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_contradictions_run ON public.contradictions(analysis_run_id);

-- ============================================================
-- 20. claim_verifications
-- ============================================================
CREATE TABLE IF NOT EXISTS public.claim_verifications (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    analysis_run_id UUID NOT NULL REFERENCES public.analysis_runs(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    finding_type TEXT NOT NULL CHECK (finding_type IN ('clause', 'risk', 'obligation', 'entity', 'summary', 'chat')),
    finding_id UUID NOT NULL,
    claim_text TEXT NOT NULL,
    exact_quote_matched BOOLEAN NOT NULL DEFAULT FALSE,
    deterministic_check_passed BOOLEAN,
    verifier_model TEXT,
    independent_model_used BOOLEAN NOT NULL DEFAULT FALSE,
    verifier_label TEXT NOT NULL CHECK (verifier_label IN ('supported', 'contradicted', 'insufficient_evidence', 'ambiguous', 'unverified')),
    verifier_rationale TEXT,
    final_status TEXT NOT NULL CHECK (final_status IN (
        'source_matched', 'semantically_supported', 'partially_supported',
        'conflicting_evidence', 'insufficient_evidence', 'human_review_required'
    )),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_verifications_run ON public.claim_verifications(analysis_run_id);
CREATE INDEX IF NOT EXISTS idx_verifications_finding ON public.claim_verifications(finding_id);

-- ============================================================
-- 21. review_decisions
-- ============================================================
CREATE TABLE IF NOT EXISTS public.review_decisions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    finding_type TEXT NOT NULL,
    finding_id UUID NOT NULL,
    reviewer_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    decision TEXT NOT NULL CHECK (decision IN ('approved', 'rejected', 'needs_edit', 'escalated')),
    reviewer_notes TEXT,
    edited_content JSONB,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_reviews_finding ON public.review_decisions(finding_id);

-- ============================================================
-- 22. chat_sessions
-- ============================================================
CREATE TABLE IF NOT EXISTS public.chat_sessions (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    contract_id UUID NOT NULL REFERENCES public.contracts(id) ON DELETE CASCADE,
    user_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    title TEXT NOT NULL DEFAULT 'Contract Assistant Session',
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_chat_sessions_contract ON public.chat_sessions(contract_id);

-- ============================================================
-- 23. chat_messages
-- ============================================================
CREATE TABLE IF NOT EXISTS public.chat_messages (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    session_id UUID NOT NULL REFERENCES public.chat_sessions(id) ON DELETE CASCADE,
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    role TEXT NOT NULL CHECK (role IN ('user', 'assistant')),
    content TEXT NOT NULL,
    structured_response JSONB,
    evidence_span_ids UUID[] NOT NULL DEFAULT ARRAY[]::UUID[],
    verification_status TEXT,
    requires_human_review BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_chat_messages_session ON public.chat_messages(session_id, created_at);

-- ============================================================
-- 24. reports
-- ============================================================
CREATE TABLE IF NOT EXISTS public.reports (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID NOT NULL REFERENCES public.organizations(id) ON DELETE CASCADE,
    contract_id UUID NOT NULL REFERENCES public.contracts(id) ON DELETE CASCADE,
    analysis_run_id UUID NOT NULL REFERENCES public.analysis_runs(id) ON DELETE CASCADE,
    report_type TEXT NOT NULL CHECK (report_type IN ('executive', 'detailed_audit')),
    file_format TEXT NOT NULL CHECK (file_format IN ('pdf', 'docx', 'csv', 'json')),
    storage_bucket TEXT NOT NULL DEFAULT 'reports-private',
    storage_path TEXT NOT NULL,
    file_size_bytes BIGINT,
    generated_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_reports_contract ON public.reports(contract_id);

-- ============================================================
-- 25. api_usage
-- ============================================================
CREATE TABLE IF NOT EXISTS public.api_usage (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES public.organizations(id) ON DELETE CASCADE,
    user_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    job_id UUID REFERENCES public.analysis_jobs(id) ON DELETE SET NULL,
    provider TEXT NOT NULL DEFAULT 'groq',
    model_id TEXT NOT NULL,
    operation TEXT NOT NULL,
    input_tokens INTEGER NOT NULL DEFAULT 0,
    output_tokens INTEGER NOT NULL DEFAULT 0,
    total_tokens INTEGER NOT NULL DEFAULT 0,
    latency_ms INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('success', 'rate_limited', 'error', 'cached')),
    error_code TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_api_usage_org_time ON public.api_usage(organization_id, created_at DESC);

-- ============================================================
-- 26. model_configurations
-- ============================================================
CREATE TABLE IF NOT EXISTS public.model_configurations (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    provider TEXT NOT NULL,
    model_id TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('primary', 'fast', 'verifier', 'embedding')),
    context_window INTEGER,
    is_available BOOLEAN NOT NULL DEFAULT FALSE,
    supports_structured_output BOOLEAN NOT NULL DEFAULT TRUE,
    last_checked_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    notes TEXT,
    UNIQUE (provider, model_id, role)
);

-- ============================================================
-- 27. evaluation_runs
-- ============================================================
CREATE TABLE IF NOT EXISTS public.evaluation_runs (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES public.organizations(id) ON DELETE CASCADE,
    experiment_name TEXT NOT NULL,
    dataset_name TEXT NOT NULL,
    configuration_name TEXT NOT NULL,
    sample_count INTEGER NOT NULL DEFAULT 0,
    metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    per_category_metrics JSONB NOT NULL DEFAULT '{}'::jsonb,
    ablation_details JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_taxonomy JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_by UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_eval_runs_org ON public.evaluation_runs(organization_id, created_at DESC);

-- ============================================================
-- 28. audit_events
-- ============================================================
CREATE TABLE IF NOT EXISTS public.audit_events (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    organization_id UUID REFERENCES public.organizations(id) ON DELETE CASCADE,
    user_id UUID REFERENCES public.profiles(id) ON DELETE SET NULL,
    event_type TEXT NOT NULL,
    resource_type TEXT NOT NULL,
    resource_id UUID,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    ip_address TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_audit_org_time ON public.audit_events(organization_id, created_at DESC);

-- ============================================================
-- Triggers for updated_at
-- ============================================================
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'profiles', 'organizations', 'organization_members',
        'business_playbooks', 'contracts', 'analysis_jobs',
        'analysis_runs', 'clause_findings', 'risk_findings', 'chat_sessions'
    ]
    LOOP
        EXECUTE format('DROP TRIGGER IF EXISTS trg_%I_updated_at ON public.%I;', tbl, tbl);
        EXECUTE format('CREATE TRIGGER trg_%I_updated_at BEFORE UPDATE ON public.%I FOR EACH ROW EXECUTE FUNCTION public.set_updated_at();', tbl, tbl);
    END LOOP;
END $$;

-- ============================================================
-- Enable Row Level Security on all tables
-- ============================================================
ALTER TABLE public.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.organizations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.organization_members ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.business_playbooks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.contracts ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.contract_versions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_pages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_sections ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.document_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.analysis_jobs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.analysis_stages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.analysis_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.evidence_spans ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.extracted_entities ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.clause_findings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.risk_findings ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.obligations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.missing_provisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.contradictions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.claim_verifications ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.review_decisions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.chat_sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.chat_messages ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.reports ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.api_usage ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.model_configurations ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.evaluation_runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE public.audit_events ENABLE ROW LEVEL SECURITY;

-- Profiles policies
CREATE POLICY "profiles_select_own" ON public.profiles FOR SELECT USING (id = auth.uid());
CREATE POLICY "profiles_update_own" ON public.profiles FOR UPDATE USING (id = auth.uid());

-- Organizations policies
CREATE POLICY "orgs_select_member" ON public.organizations FOR SELECT USING (public.is_org_member(id));
CREATE POLICY "orgs_update_admin" ON public.organizations FOR UPDATE USING (public.has_org_role(id, ARRAY['Owner', 'Administrator']));
CREATE POLICY "orgs_insert_auth" ON public.organizations FOR INSERT WITH CHECK (auth.uid() IS NOT NULL);

-- Organization members policies
CREATE POLICY "org_members_select" ON public.organization_members FOR SELECT USING (public.is_org_member(organization_id));
CREATE POLICY "org_members_manage" ON public.organization_members FOR ALL USING (public.has_org_role(organization_id, ARRAY['Owner', 'Administrator']));

-- Playbooks policies (system default playbooks have organization_id IS NULL and are readable by authenticated users)
CREATE POLICY "playbooks_select" ON public.business_playbooks FOR SELECT USING (organization_id IS NULL OR public.is_org_member(organization_id));
CREATE POLICY "playbooks_write" ON public.business_playbooks FOR ALL USING (organization_id IS NOT NULL AND public.has_org_role(organization_id, ARRAY['Owner', 'Administrator', 'Analyst']));

-- Model configurations (read-only for authenticated users)
CREATE POLICY "models_select_auth" ON public.model_configurations FOR SELECT USING (auth.uid() IS NOT NULL);

-- Standard org-scoped read/write policies
DO $$
DECLARE
    tbl TEXT;
BEGIN
    FOREACH tbl IN ARRAY ARRAY[
        'contracts', 'contract_versions', 'document_pages', 'document_sections',
        'document_chunks', 'analysis_jobs', 'analysis_stages', 'analysis_runs',
        'evidence_spans', 'extracted_entities', 'clause_findings', 'risk_findings',
        'obligations', 'missing_provisions', 'contradictions', 'claim_verifications',
        'review_decisions', 'chat_sessions', 'chat_messages', 'reports',
        'api_usage', 'evaluation_runs', 'audit_events'
    ]
    LOOP
        EXECUTE format('CREATE POLICY "%s_org_select" ON public.%I FOR SELECT USING (public.is_org_member(organization_id));', tbl, tbl);
        EXECUTE format('CREATE POLICY "%s_org_insert" ON public.%I FOR INSERT WITH CHECK (public.has_org_role(organization_id, ARRAY[''Owner'', ''Administrator'', ''Analyst'', ''Reviewer'']));', tbl, tbl);
        EXECUTE format('CREATE POLICY "%s_org_update" ON public.%I FOR UPDATE USING (public.has_org_role(organization_id, ARRAY[''Owner'', ''Administrator'', ''Analyst'', ''Reviewer'']));', tbl, tbl);
        EXECUTE format('CREATE POLICY "%s_org_delete" ON public.%I FOR DELETE USING (public.has_org_role(organization_id, ARRAY[''Owner'', ''Administrator'']));', tbl, tbl);
    END LOOP;
END $$;

-- ============================================================
-- Private Storage Buckets
-- ============================================================
INSERT INTO storage.buckets (id, name, public, file_size_limit, allowed_mime_types)
VALUES
    ('contracts-private', 'contracts-private', FALSE, 10485760, ARRAY[
        'application/pdf',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'text/plain'
    ]),
    ('reports-private', 'reports-private', FALSE, 20971520, ARRAY[
        'application/pdf',
        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'text/csv',
        'application/json'
    ])
ON CONFLICT (id) DO NOTHING;

-- Storage RLS: paths follow `<organization_id>/<contract_id>/...`
CREATE POLICY "contracts_storage_select" ON storage.objects
    FOR SELECT USING (
        bucket_id IN ('contracts-private', 'reports-private')
        AND public.is_org_member((storage.foldername(name))[1]::uuid)
    );

CREATE POLICY "contracts_storage_insert" ON storage.objects
    FOR INSERT WITH CHECK (
        bucket_id IN ('contracts-private', 'reports-private')
        AND public.has_org_role((storage.foldername(name))[1]::uuid, ARRAY['Owner', 'Administrator', 'Analyst'])
    );

CREATE POLICY "contracts_storage_delete" ON storage.objects
    FOR DELETE USING (
        bucket_id IN ('contracts-private', 'reports-private')
        AND public.has_org_role((storage.foldername(name))[1]::uuid, ARRAY['Owner', 'Administrator'])
    );
