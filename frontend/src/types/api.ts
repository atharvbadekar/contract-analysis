export type PresenceStatus =
  | 'present'
  | 'not_found'
  | 'ambiguous'
  | 'conflicting'
  | 'not_applicable'
  | 'unprocessed';

export type VerificationStatus =
  | 'source_matched'
  | 'semantically_supported'
  | 'partially_supported'
  | 'conflicting_evidence'
  | 'insufficient_evidence'
  | 'human_review_required';

export type SeverityLevel = 'Critical' | 'High' | 'Medium' | 'Low' | 'Informational';

export interface Contract {
  id: string;
  organization_id: string;
  title: string;
  original_filename: string;
  contract_type: string;
  reviewing_party?: string;
  business_role?: string;
  governing_jurisdiction?: string;
  tags: string[];
  status: string;
  latest_version_id?: string;
  latest_analysis_run_id?: string;
  is_archived: boolean;
  created_at: string;
  updated_at?: string;
}

export interface EvidenceSpan {
  id: string;
  chunk_id?: string;
  page_number?: number;
  paragraph_ref?: string;
  char_start?: number;
  char_end?: number;
  quote: string;
  is_exact_match: boolean;
  match_method: string;
}

export interface ClauseFinding {
  id: string;
  taxonomy: 'CUAD_41' | 'CUSTOM_EXTENDED';
  category_id: string;
  category_name: string;
  presence_status: PresenceStatus;
  contractual_fact?: string;
  plain_english_explanation?: string;
  business_implications?: string;
  relevant_parties: string[];
  conditions: string[];
  exceptions: string[];
  evidence_span_ids: string[];
  verification_status: VerificationStatus;
  requires_human_review: boolean;
}

export interface RiskFinding {
  id: string;
  risk_category: string;
  risk_title: string;
  severity: SeverityLevel;
  affected_party: string;
  plain_english_explanation: string;
  business_impact: string;
  conditions: string[];
  exceptions: string[];
  suggested_review_question?: string;
  negotiation_recommendation?: string;
  applicable_playbook_rule?: string;
  evidence_span_ids: string[];
  verification_status: VerificationStatus;
  requires_human_review: boolean;
}

export interface ObligationItem {
  id: string;
  contract_id?: string;
  contract_title?: string;
  responsible_party: string;
  beneficiary?: string;
  required_action: string;
  trigger_event?: string;
  deadline_text?: string;
  due_date?: string;
  is_relative_deadline: boolean;
  recurrence?: string;
  conditions: string[];
  exceptions: string[];
  consequences?: string;
  evidence_span_ids: string[];
  verification_status: VerificationStatus;
}

export interface AnalysisJob {
  id: string;
  contract_id: string;
  analysis_mode: 'fast' | 'balanced' | 'deep';
  status: string;
  current_stage: string;
  completed_stages: number;
  total_stages: number;
  progress_percent: number;
  error_message?: string;
  created_at: string;
}

export interface AnalysisStage {
  id: string;
  stage_name: string;
  stage_order: number;
  status: string;
  latency_ms?: number;
  error_message?: string;
}

export interface AnalysisRun {
  id: string;
  job_id: string;
  analysis_mode: string;
  predicted_contract_type?: string;
  reviewing_party?: string;
  primary_model?: string;
  fast_model?: string;
  verifier_model?: string;
  independent_verifier_used: boolean;
  risk_score?: number | null;
  risk_score_breakdown?: {
    score: number | null;
    indicator_label: string;
    coverage_percent: number;
    severity_counts: Record<string, number>;
    verified_findings: number;
    uncertain_findings: number;
    pending_review_findings: number;
    disclaimer: string;
  };
  coverage_percent: number;
  executive_summary?: string;
  plain_english_summary?: string;
  detailed_legal_review?: string;
  status: string;
  created_at: string;
}

export interface BusinessPlaybook {
  id: string;
  organization_id?: string | null;
  name: string;
  description?: string;
  is_default: boolean;
  is_illustrative: boolean;
  target_role: string;
  preferred_payment_days: number;
  acceptable_liability_cap_months: number;
  preferred_termination_notice_days: number;
  allow_auto_renewal: boolean;
  required_clauses: string[];
}

export interface EvaluationRun {
  id: string;
  experiment_name: string;
  dataset_name: string;
  configuration_name: string;
  sample_count: number;
  metrics: Record<string, any>;
  per_category_metrics: Record<string, any>;
  ablation_details: Record<string, any>;
  error_taxonomy: Record<string, any>;
  created_at: string;
}
