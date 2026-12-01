-- Atomic job claiming function for cloud-compatible bounded job execution
CREATE OR REPLACE FUNCTION public.claim_analysis_job(
    p_job_id UUID,
    p_worker_id TEXT,
    p_lease_seconds INTEGER DEFAULT 120
)
RETURNS SETOF public.analysis_jobs AS $$
BEGIN
    RETURN QUERY
    UPDATE public.analysis_jobs
    SET
        lease_owner = p_worker_id,
        lease_expires_at = NOW() + (p_lease_seconds || ' seconds')::INTERVAL,
        started_at = COALESCE(started_at, NOW()),
        updated_at = NOW()
    WHERE id = p_job_id
      AND status NOT IN ('completed', 'failed', 'cancelled')
      AND (lease_expires_at IS NULL OR lease_expires_at < NOW() OR lease_owner = p_worker_id)
    RETURNING *;
END;
$$ LANGUAGE plpgsql SECURITY DEFINER;
