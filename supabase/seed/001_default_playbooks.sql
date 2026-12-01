-- Illustrative Default Business Playbooks
-- NOTE: These are illustrative configurations for demonstration and research, NOT universal legal standards.

INSERT INTO public.business_playbooks (
    id, organization_id, name, description, is_default, is_illustrative, target_role,
    preferred_payment_days, acceptable_liability_cap_months, preferred_termination_notice_days,
    allow_auto_renewal, required_clauses, risk_rules, severity_weights
)
VALUES
(
    '10000000-0000-0000-0000-000000000001',
    NULL,
    'Customer / Buyer Standard (Illustrative)',
    'Illustrative playbook favoring balanced buyer protections, capped liability, and clear termination rights.',
    TRUE, TRUE, 'Customer', 30, 12, 30, FALSE,
    '["Scope of Work", "Payment Terms", "Confidentiality", "Limitation of Liability", "Termination", "Intellectual Property", "Dispute Resolution"]'::jsonb,
    '{"flag_uncapped_liability": true, "flag_auto_renewal": true, "max_notice_days": 60, "flag_unilateral_amendment": true}'::jsonb,
    '{"Critical": 25, "High": 15, "Medium": 7, "Low": 3, "Informational": 0}'::jsonb
),
(
    '10000000-0000-0000-0000-000000000002',
    NULL,
    'Software / SaaS Vendor (Illustrative)',
    'Illustrative configuration for SaaS providers prioritizing IP retention, usage limits, and predictable recurring billing.',
    FALSE, TRUE, 'Service Provider', 30, 12, 60, TRUE,
    '["License Grant", "Payment Terms", "Limitation of Liability", "IP Ownership", "Data Protection", "Termination"]'::jsonb,
    '{"flag_uncapped_liability": true, "flag_ip_assignment_to_customer": true, "flag_source_code_escrow": true}'::jsonb,
    '{"Critical": 25, "High": 15, "Medium": 7, "Low": 3, "Informational": 0}'::jsonb
),
(
    '10000000-0000-0000-0000-000000000003',
    NULL,
    'Procurement Team (Illustrative)',
    'Illustrative procurement policy emphasizing SLA accountability, audit rights, price protections, and exit flexibility.',
    FALSE, TRUE, 'Customer', 45, 24, 30, FALSE,
    '["Acceptance Criteria", "Audit Rights", "Price Restrictions", "Insurance", "Termination for Convenience", "Data Protection"]'::jsonb,
    '{"flag_uncapped_liability": true, "flag_auto_renewal": true, "flag_price_escalation": true, "flag_vendor_lock_in": true}'::jsonb,
    '{"Critical": 25, "High": 15, "Medium": 7, "Low": 3, "Informational": 0}'::jsonb
),
(
    '10000000-0000-0000-0000-000000000004',
    NULL,
    'HR Department (Illustrative)',
    'Illustrative HR policy for reviewing employment and contractor agreements for IP clarity, confidentiality, and restrictive covenants.',
    FALSE, TRUE, 'Employer', 15, 12, 30, FALSE,
    '["Confidentiality", "IP Ownership Assignment", "Termination", "Dispute Resolution"]'::jsonb,
    '{"flag_broad_non_compete": true, "flag_ambiguous_ip": true, "flag_missing_notice_period": true}'::jsonb,
    '{"Critical": 25, "High": 15, "Medium": 7, "Low": 3, "Informational": 0}'::jsonb
),
(
    '10000000-0000-0000-0000-000000000005',
    NULL,
    'Small Business Protective (Illustrative)',
    'Illustrative policy for small businesses seeking straightforward exit clauses, low financial exposure, and no hidden renewals.',
    FALSE, TRUE, 'Customer', 30, 12, 30, FALSE,
    '["Payment Terms", "Termination", "Limitation of Liability", "Confidentiality"]'::jsonb,
    '{"flag_auto_renewal": true, "flag_uncapped_liability": true, "flag_exclusivity": true, "flag_liquidated_damages": true}'::jsonb,
    '{"Critical": 25, "High": 15, "Medium": 7, "Low": 3, "Informational": 0}'::jsonb
),
(
    '10000000-0000-0000-0000-000000000006',
    NULL,
    'Service Provider Balanced (Illustrative)',
    'Illustrative configuration for consulting and professional service providers managing scope, acceptance, and liability caps.',
    FALSE, TRUE, 'Service Provider', 30, 12, 30, FALSE,
    '["Scope of Work", "Acceptance Criteria", "Payment Terms", "Limitation of Liability", "Indemnification"]'::jsonb,
    '{"flag_uncapped_liability": true, "flag_broad_indemnification": true, "flag_unclear_acceptance": true}'::jsonb,
    '{"Critical": 25, "High": 15, "Medium": 7, "Low": 3, "Informational": 0}'::jsonb
)
ON CONFLICT (id) DO NOTHING;
