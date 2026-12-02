import React, { useEffect, useMemo, useState } from 'react';
import { useParams, useSearchParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import {
  AlertTriangle,
  Check,
  Download,
  FileText,
  MessageSquare,
  PauseCircle,
  Play,
  RefreshCw,
  Search,
  Send,
  ShieldCheck,
  X,
} from 'lucide-react';
import { toast } from 'sonner';
import { aegisApi } from '../services/api';
import { DocumentViewer } from '../components/DocumentViewer';
import {
  Button,
  Card,
  SeverityBadge,
  Skeleton,
  VerificationBadge,
  cn,
} from '../components/ui/Primitives';
import type { EvidenceSpan } from '../types/api';

type WorkspaceTab =
  | 'overview'
  | 'clauses'
  | 'risks'
  | 'obligations'
  | 'missing'
  | 'contradictions'
  | 'assistant'
  | 'reports'
  | 'audit';

export const AnalysisWorkspacePage: React.FC = () => {
  const { id: contractId = '' } = useParams<{ id: string }>();
  const [searchParams] = useSearchParams();
  const qc = useQueryClient();

  const [activeTab, setActiveTab] = useState<WorkspaceTab>('overview');
  const [activePage, setActivePage] = useState<number>(1);
  const [highlightedQuote, setHighlightedQuote] = useState<string | null>(null);
  const [outlineSearch, setOutlineSearch] = useState('');
  const [presenceFilter, setPresenceFilter] = useState('all');
  const [questionInput, setQuestionInput] = useState('');
  const [advancing, setAdvancing] = useState(false);
  const [advanceFailures, setAdvanceFailures] = useState(0);
  const [advancePausedError, setAdvancePausedError] = useState<string | null>(null);
  const [rateLimitCountdown, setRateLimitCountdown] = useState<number | null>(null);
  const [autoResumeRateLimit, setAutoResumeRateLimit] = useState(true);

  const { data: contractDetail, isLoading: loadingDetail } = useQuery({
    queryKey: ['contract', contractId],
    queryFn: () => aegisApi.getContract(contractId),
    enabled: Boolean(contractId),
  });

  const { data: docContent } = useQuery({
    queryKey: ['contract-content', contractId],
    queryFn: () => aegisApi.getDocumentContent(contractId),
    enabled: Boolean(contractId),
  });

  const { data: docUrlData } = useQuery({
    queryKey: ['contract-doc-url', contractId],
    queryFn: () => aegisApi.getDocumentUrl(contractId),
    enabled: Boolean(contractId),
  });

  const { data: analysisData, refetch: refetchAnalysis } = useQuery({
    queryKey: ['contract-analysis', contractId],
    queryFn: () => aegisApi.getAnalysis(contractId),
    enabled: Boolean(contractId),
  });

  const { data: chatData, refetch: refetchChat } = useQuery({
    queryKey: ['contract-chat', contractId],
    queryFn: () => aegisApi.getChatHistory(contractId),
    enabled: Boolean(contractId),
  });

  const { data: reportsData, refetch: refetchReports } = useQuery({
    queryKey: ['contract-reports', contractId],
    queryFn: () => aegisApi.listReports(contractId),
    enabled: Boolean(contractId),
  });

  const latestJob = useMemo(() => {
    const queryJobId = searchParams.get('job');
    const jobs = contractDetail?.jobs || [];
    if (queryJobId) {
      return jobs.find((j: any) => j.id === queryJobId) || jobs[0] || null;
    }
    return jobs[0] || null;
  }, [contractDetail, searchParams]);

  const { data: jobSnapshot, refetch: refetchJob } = useQuery({
    queryKey: ['job', latestJob?.id],
    queryFn: () => aegisApi.getJob(latestJob.id),
    enabled: Boolean(latestJob?.id),
  });

  const currentJob = jobSnapshot?.job || latestJob;

  // Bounded cooperative job advancement with backoff while workspace is open
  useEffect(() => {
    if (!currentJob) return;
    const terminal = ['completed', 'failed', 'cancelled', 'rate_limited', 'partially_completed'];
    if (terminal.includes(currentJob.status) || advancing || advancePausedError) return;

    const delayMs = advanceFailures === 0 ? 2200 : Math.min(10000, 3000 * advanceFailures);
    const timer = window.setTimeout(async () => {
      setAdvancing(true);
      try {
        const res = await aegisApi.advanceJob(currentJob.id, 1);
        setAdvanceFailures(0);
        setAdvancePausedError(null);
        await refetchJob();
        if (res?.job?.status === 'completed' || (res?.job?.completed_stages || 0) >= 4) {
          await refetchAnalysis();
        }
      } catch (err: any) {
        const msg = err?.message || 'Stage execution interrupted; job checkpoint saved.';
        const nextFails = advanceFailures + 1;
        setAdvanceFailures(nextFails);
        if (nextFails >= 3) {
          setAdvancePausedError(msg);
          toast.error(msg);
        }
      } finally {
        setAdvancing(false);
      }
    }, delayMs);

    return () => window.clearTimeout(timer);
  }, [currentJob, advancing, advanceFailures, advancePausedError, refetchJob, refetchAnalysis]);

  const resumeMut = useMutation({
    mutationFn: (jobId: string) => aegisApi.resumeJob(jobId),
    onSuccess: () => {
      setRateLimitCountdown(null);
      toast.success('Resuming analysis from persisted checkpoint...');
      refetchJob();
    },
    onError: (e: any) => toast.error(e.message),
  });

  // Cooldown timer when Groq free-tier rate limit is hit
  useEffect(() => {
    if (!currentJob || currentJob.status !== 'rate_limited' || !autoResumeRateLimit) {
      setRateLimitCountdown(null);
      return;
    }
    const match = String(currentJob.error_message || '').match(/~(\d+)s/);
    const initialSec = match ? Math.min(45, Math.max(15, Number(match[1]) + 3)) : 25;
    setRateLimitCountdown(initialSec);
  }, [currentJob?.id, currentJob?.status, currentJob?.error_message, autoResumeRateLimit]);

  useEffect(() => {
    if (rateLimitCountdown === null || !currentJob || currentJob.status !== 'rate_limited' || !autoResumeRateLimit) {
      return;
    }
    if (rateLimitCountdown <= 0) {
      if (!resumeMut.isPending) {
        resumeMut.mutate(currentJob.id);
      }
      return;
    }
    const t = window.setTimeout(() => {
      setRateLimitCountdown((prev) => (prev !== null ? prev - 1 : null));
    }, 1000);
    return () => window.clearTimeout(t);
  }, [rateLimitCountdown, currentJob, autoResumeRateLimit, resumeMut]);

  const cancelMut = useMutation({
    mutationFn: (jobId: string) => aegisApi.cancelJob(jobId),
    onSuccess: () => {
      toast.info('Analysis job cancelled.');
      refetchJob();
    },
  });

  const reviewMut = useMutation({
    mutationFn: ({ findingId, findingType, decision }: { findingId: string; findingType: string; decision: string }) =>
      aegisApi.reviewFinding(findingId, { finding_type: findingType, decision }),
    onSuccess: () => {
      toast.success('Human review decision saved.');
      refetchAnalysis();
    },
    onError: (e: any) => toast.error(e.message),
  });

  const chatMut = useMutation({
    mutationFn: (q: string) => aegisApi.sendChatQuestion(contractId, q, chatData?.session?.id),
    onSuccess: () => {
      setQuestionInput('');
      refetchChat();
    },
    onError: (e: any) => toast.error(e.message),
  });

  const reportMut = useMutation({
    mutationFn: ({ reportType, format }: { reportType: string; format: string }) =>
      aegisApi.generateReport(contractId, reportType, format),
    onSuccess: () => {
      toast.success('Report generated from persisted findings.');
      refetchReports();
    },
    onError: (e: any) => toast.error(e.message),
  });

  const startNewRunMut = useMutation({
    mutationFn: () =>
      aegisApi.startAnalysis(contractId, {
        analysis_mode: 'balanced',
        consent_confirmed: true,
      }),
    onSuccess: () => {
      toast.success('New analysis job started.');
      qc.invalidateQueries({ queryKey: ['contract', contractId] });
    },
    onError: (e: any) => toast.error(e.message),
  });

  const spansById = useMemo(() => {
    const map: Record<string, EvidenceSpan> = {};
    for (const s of analysisData?.evidence_spans || []) {
      map[s.id] = s;
    }
    return map;
  }, [analysisData]);

  const navigateToEvidence = (span?: EvidenceSpan | { page_number?: number; quote?: string }) => {
    if (!span) return;
    if (span.page_number) {
      setActivePage(span.page_number);
    }
    if (span.quote) {
      setHighlightedQuote(span.quote);
    }
  };

  const handleDownloadReport = async (reportId: string, filename: string) => {
    try {
      const blob = await aegisApi.downloadReportBlob(reportId);
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = filename;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err: any) {
      toast.error(err?.message || 'Download failed');
    }
  };

  const exportObligationsCsv = () => {
    const rows = analysisData?.obligations || [];
    const header = 'responsible_party,beneficiary,required_action,deadline_text,due_date,verification_status\n';
    const body = rows
      .map((o: any) =>
        [o.responsible_party, o.beneficiary || '', o.required_action, o.deadline_text || '', o.due_date || '', o.verification_status]
          .map((v) => `"${String(v).replace(/"/g, '""')}"`)
          .join(',')
      )
      .join('\n');
    const blob = new Blob([header + body], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `obligations_${contractId.slice(0, 8)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (loadingDetail) {
    return <Skeleton className="h-[75vh]" />;
  }

  const contract = contractDetail?.contract;
  const run = analysisData?.run;
  const sections = docContent?.sections || [];
  const clauses = analysisData?.clauses || [];
  const risks = analysisData?.risks || [];
  const obligations = analysisData?.obligations || [];
  const missingProvisions = analysisData?.missing_provisions || [];
  const contradictions = analysisData?.contradictions || [];

  const filteredClauses = clauses.filter((c: any) => {
    const matchSearch =
      !outlineSearch ||
      c.category_name.toLowerCase().includes(outlineSearch.toLowerCase()) ||
      (c.contractual_fact || '').toLowerCase().includes(outlineSearch.toLowerCase());
    const matchStatus = presenceFilter === 'all' || c.presence_status === presenceFilter;
    return matchSearch && matchStatus;
  });

  const tabs: Array<{ id: WorkspaceTab; label: string }> = [
    { id: 'overview', label: 'Overview' },
    { id: 'clauses', label: `Clauses (${clauses.length})` },
    { id: 'risks', label: `Risks (${risks.length})` },
    { id: 'obligations', label: `Obligations (${obligations.length})` },
    { id: 'missing', label: 'Missing' },
    { id: 'contradictions', label: `Conflicts (${contradictions.length})` },
    { id: 'assistant', label: 'Assistant' },
    { id: 'reports', label: 'Reports' },
    { id: 'audit', label: 'Audit Trail' },
  ];

  return (
    <div className="space-y-4">
      {/* Header & Job Progress */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold tracking-tight">{contract?.title || 'Contract Analysis Workspace'}</h1>
          <div className="text-xs text-slate-500 dark:text-[#94A3B8] flex flex-wrap items-center gap-2 mt-0.5">
            <span>{contract?.contract_type}</span>
            <span>•</span>
            <span>Reviewing Party: {contract?.reviewing_party || 'Customer'}</span>
            {docContent?.extraction_quality && (
              <>
                <span>•</span>
                <span>Extraction: {docContent.extraction_quality}</span>
              </>
            )}
          </div>
        </div>

        <div className="flex items-center gap-2">
          {!currentJob && (
            <Button size="sm" onClick={() => startNewRunMut.mutate()} disabled={startNewRunMut.isPending}>
              <Play className="h-3.5 w-3.5" /> Run Analysis
            </Button>
          )}
          {advancePausedError && currentJob && !['completed', 'failed', 'cancelled'].includes(currentJob.status) && (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setAdvanceFailures(0);
                setAdvancePausedError(null);
                refetchJob();
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" /> Retry Stage
            </Button>
          )}
          {currentJob && ['rate_limited', 'partially_completed', 'failed'].includes(currentJob.status) && (
            <Button
              size="sm"
              variant="secondary"
              onClick={() => {
                setAdvanceFailures(0);
                setAdvancePausedError(null);
                resumeMut.mutate(currentJob.id);
              }}
            >
              <RefreshCw className="h-3.5 w-3.5" /> Resume from Checkpoint
            </Button>
          )}
          {currentJob && !['completed', 'failed', 'cancelled'].includes(currentJob.status) && (
            <Button size="sm" variant="outline" onClick={() => cancelMut.mutate(currentJob.id)}>
              <PauseCircle className="h-3.5 w-3.5" /> Cancel Job
            </Button>
          )}
        </div>
      </div>

      {/* Real Progress Bar (computed strictly from completed_stages / total_stages) */}
      {currentJob && currentJob.status !== 'completed' && (
        <Card className="p-3 bg-[#0D1424] border-[#253249]">
          <div className="flex items-center justify-between text-xs mb-1.5">
            <span className="font-medium">
              Stage: <span className="text-[#14B8A6]">{currentJob.current_stage}</span> ({currentJob.completed_stages}/{currentJob.total_stages} completed)
            </span>
            <span>{currentJob.progress_percent}%</span>
          </div>
          <div className="w-full h-2 rounded-full bg-[#182235] overflow-hidden">
            <div
              className="h-full bg-[#7C3AED] transition-all duration-300"
              style={{ width: `${currentJob.progress_percent}%` }}
            />
          </div>
          {(advancePausedError || currentJob.error_message) && (
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2 text-xs text-amber-400">
              <span>{advancePausedError || currentJob.error_message}</span>
              {currentJob.status === 'rate_limited' && (
                <div className="flex items-center gap-2">
                  {autoResumeRateLimit && rateLimitCountdown !== null && (
                    <span className="text-teal-300 font-medium">
                      Auto-resuming in {rateLimitCountdown}s...
                    </span>
                  )}
                  <button
                    type="button"
                    onClick={() => setAutoResumeRateLimit((v) => !v)}
                    className="underline text-slate-300 hover:text-white"
                  >
                    {autoResumeRateLimit ? 'Pause Auto-Resume' : 'Enable Auto-Resume'}
                  </button>
                </div>
              )}
            </div>
          )}
        </Card>
      )}

      {/* Three-Panel Desktop Layout */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 lg:h-[calc(100vh-12.5rem)]">
        {/* LEFT PANEL: Outline & Filters */}
        <div className="lg:col-span-3 aegis-card p-3 flex flex-col overflow-hidden">
          <div className="relative mb-2">
            <Search className="h-3.5 w-3.5 absolute left-2.5 top-2.5 text-slate-400" />
            <input
              value={outlineSearch}
              onChange={(e) => setOutlineSearch(e.target.value)}
              placeholder="Filter sections or clauses..."
              className="w-full pl-8 pr-2 py-1.5 text-xs rounded-md bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
            />
          </div>

          <select
            value={presenceFilter}
            onChange={(e) => setPresenceFilter(e.target.value)}
            className="mb-3 px-2 py-1.5 text-xs rounded-md bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
          >
            <option value="all">All Clause Statuses</option>
            <option value="present">Present</option>
            <option value="ambiguous">Ambiguous</option>
            <option value="conflicting">Conflicting</option>
            <option value="not_found">Not Found</option>
            <option value="unprocessed">Unprocessed</option>
          </select>

          <div className="flex-1 overflow-y-auto space-y-3 pr-1">
            <div>
              <div className="text-[11px] font-semibold uppercase text-slate-400 mb-1.5">Contract Outline</div>
              <div className="space-y-1">
                {sections.map((s: any) => (
                  <button
                    key={s.id}
                    onClick={() => {
                      if (s.page_start) setActivePage(s.page_start);
                      setHighlightedQuote(s.heading);
                    }}
                    className="w-full text-left px-2 py-1.5 rounded text-xs hover:bg-slate-100 dark:hover:bg-[#182235] truncate flex items-center justify-between"
                  >
                    <span className="truncate">{s.heading}</span>
                    {s.page_start && <span className="text-[10px] text-slate-400 ml-1">p.{s.page_start}</span>}
                  </button>
                ))}
              </div>
            </div>

            {clauses.length > 0 && (
              <div>
                <div className="text-[11px] font-semibold uppercase text-slate-400 mb-1.5">Clause Quick Jump</div>
                <div className="space-y-1">
                  {filteredClauses.slice(0, 30).map((c: any) => (
                    <button
                      key={c.id}
                      onClick={() => {
                        setActiveTab('clauses');
                        const sp = c.evidence_span_ids?.[0] ? spansById[c.evidence_span_ids[0]] : undefined;
                        if (sp) navigateToEvidence(sp);
                      }}
                      className="w-full text-left px-2 py-1 rounded text-xs hover:bg-slate-100 dark:hover:bg-[#182235] flex items-center justify-between gap-2"
                    >
                      <span className="truncate">{c.category_name}</span>
                      <span
                        className={cn(
                          'text-[10px] px-1.5 py-0.5 rounded shrink-0',
                          c.presence_status === 'present'
                            ? 'bg-emerald-500/15 text-emerald-400'
                            : 'bg-slate-500/15 text-slate-400'
                        )}
                      >
                        {c.presence_status}
                      </span>
                    </button>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>

        {/* CENTER PANEL: Original Document Viewer */}
        <div className="lg:col-span-4 min-h-[420px] h-full overflow-hidden">
          <DocumentViewer
            signedUrl={docUrlData?.signed_url}
            mimeType={docContent?.mime_type}
            pages={docContent?.pages || []}
            normalizedText={docContent?.normalized_text || ''}
            activePage={activePage}
            onPageChange={setActivePage}
            highlightedQuote={highlightedQuote}
          />
        </div>

        {/* RIGHT PANEL: Tabs & Verified Findings */}
        <div className="lg:col-span-5 aegis-card p-0 flex flex-col overflow-hidden">
          <div className="flex items-center gap-1 px-2 pt-2 border-b border-slate-200 dark:border-[#253249] overflow-x-auto">
            {tabs.map((t) => (
              <button
                key={t.id}
                onClick={() => setActiveTab(t.id)}
                className={cn(
                  'px-2.5 py-2 text-xs font-medium whitespace-nowrap border-b-2 transition-colors',
                  activeTab === t.id
                    ? 'border-[#7C3AED] text-[#7C3AED] dark:text-violet-300'
                    : 'border-transparent text-slate-500 dark:text-[#94A3B8] hover:text-slate-900 dark:hover:text-white'
                )}
              >
                {t.label}
              </button>
            ))}
          </div>

          <div className="flex-1 overflow-y-auto p-4 space-y-4">
            {/* OVERVIEW TAB */}
            {activeTab === 'overview' && (
              <div className="space-y-4">
                {run?.risk_score_breakdown && (
                  <div className="aegis-elevated rounded-lg p-3 space-y-2">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold uppercase text-slate-400">Business Risk Indicator</span>
                      <span className="text-lg font-bold text-[#7C3AED]">
                        {run.risk_score !== null && run.risk_score !== undefined ? `${run.risk_score} / 100` : 'Unscored'}
                      </span>
                    </div>
                    <div className="text-xs font-medium">{run.risk_score_breakdown.indicator_label}</div>
                    <div className="grid grid-cols-3 gap-2 text-[11px] pt-1">
                      <div>Coverage: <strong>{run.coverage_percent}%</strong></div>
                      <div>Verified: <strong>{run.risk_score_breakdown.verified_findings}</strong></div>
                      <div>Pending Review: <strong>{run.risk_score_breakdown.pending_review_findings}</strong></div>
                    </div>
                    <p className="text-[11px] text-slate-500 dark:text-[#94A3B8]">
                      {run.risk_score_breakdown.disclaimer}
                    </p>
                  </div>
                )}

                <div>
                  <h3 className="text-sm font-semibold mb-1">Executive Summary</h3>
                  <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                    {run?.executive_summary || 'Run analysis to generate an evidence-grounded executive summary.'}
                  </p>
                </div>

                {run?.plain_english_summary && (
                  <div>
                    <h3 className="text-sm font-semibold mb-1">Plain-English Summary</h3>
                    <p className="text-xs leading-relaxed text-slate-600 dark:text-slate-300">
                      {run.plain_english_summary}
                    </p>
                  </div>
                )}

                <div>
                  <h3 className="text-sm font-semibold mb-2">Extracted Commercial Entities</h3>
                  <div className="space-y-1.5">
                    {(analysisData?.entities || [])
                      .filter((e: any) => e.status !== 'not_found')
                      .map((e: any) => (
                        <div key={e.id} className="aegis-elevated rounded p-2 text-xs flex items-start justify-between gap-2">
                          <div>
                            <span className="font-semibold capitalize">{e.entity_type.replace(/_/g, ' ')}:</span>{' '}
                            <span>{e.entity_value}</span>
                            {e.validation_notes && (
                              <div className="text-[11px] text-slate-400">{e.validation_notes}</div>
                            )}
                          </div>
                          {e.evidence_span_ids?.[0] && spansById[e.evidence_span_ids[0]] && (
                            <button
                              onClick={() => navigateToEvidence(spansById[e.evidence_span_ids[0]])}
                              className="text-[11px] text-[#14B8A6] hover:underline shrink-0"
                            >
                              Cite
                            </button>
                          )}
                        </div>
                      ))}
                  </div>
                </div>
              </div>
            )}

            {/* CLAUSES TAB */}
            {activeTab === 'clauses' && (
              <div className="space-y-3">
                {filteredClauses.map((c: any) => (
                  <div key={c.id} className="aegis-elevated rounded-lg p-3 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className="text-sm font-semibold">{c.category_name}</span>
                        <span className="ml-2 text-[10px] px-1.5 py-0.5 rounded bg-slate-700/40 text-slate-300">
                          {c.taxonomy}
                        </span>
                      </div>
                      <VerificationBadge status={c.verification_status} />
                    </div>
                    <div className="text-xs text-slate-300">{c.contractual_fact || c.plain_english_explanation || `Status: ${c.presence_status}`}</div>
                    {c.exceptions?.length > 0 && (
                      <div className="text-[11px] text-amber-300">Exceptions: {c.exceptions.join('; ')}</div>
                    )}
                    <div className="flex flex-wrap gap-2 pt-1">
                      {(c.evidence_span_ids || []).map((sid: string) => {
                        const sp = spansById[sid];
                        if (!sp) return null;
                        return (
                          <button
                            key={sid}
                            onClick={() => navigateToEvidence(sp)}
                            className="text-left text-[11px] px-2 py-1 rounded bg-[#7C3AED]/15 border border-[#7C3AED]/30 text-violet-200 hover:bg-[#7C3AED]/25"
                          >
                            {sp.page_number ? `Page ${sp.page_number}` : sp.paragraph_ref || 'Source'}: "{sp.quote.slice(0, 90)}..."
                          </button>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* RISKS TAB */}
            {activeTab === 'risks' && (
              <div className="space-y-3">
                {risks.map((r: any) => (
                  <div key={r.id} className="aegis-elevated rounded-lg p-3 space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="flex items-center gap-2">
                        <SeverityBadge severity={r.severity} />
                        <span className="text-sm font-semibold">{r.risk_title}</span>
                      </div>
                      <VerificationBadge status={r.verification_status} />
                    </div>
                    <p className="text-xs text-slate-300">{r.plain_english_explanation}</p>
                    <p className="text-xs text-slate-400">
                      <strong>Business Impact:</strong> {r.business_impact}
                    </p>
                    {r.negotiation_recommendation && (
                      <p className="text-xs text-[#14B8A6]">
                        <strong>Negotiation Option:</strong> {r.negotiation_recommendation}
                      </p>
                    )}
                    {(r.evidence_span_ids || []).map((sid: string) => {
                      const sp = spansById[sid];
                      return sp ? (
                        <button
                          key={sid}
                          onClick={() => navigateToEvidence(sp)}
                          className="block w-full text-left text-[11px] p-2 rounded bg-[#080D19] border border-[#253249] hover:border-[#7C3AED]"
                        >
                          Click to jump ({sp.page_number ? `Page ${sp.page_number}` : sp.paragraph_ref || 'Source'}): "{sp.quote}"
                        </button>
                      ) : null;
                    })}

                    <div className="flex items-center gap-2 pt-1 border-t border-[#253249]">
                      <span className="text-[11px] text-slate-400">Human Review:</span>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => reviewMut.mutate({ findingId: r.id, findingType: 'risk', decision: 'approved' })}
                      >
                        <Check className="h-3 w-3 text-emerald-400" /> Approve
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => reviewMut.mutate({ findingId: r.id, findingType: 'risk', decision: 'needs_edit' })}
                      >
                        Needs Edit
                      </Button>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => reviewMut.mutate({ findingId: r.id, findingType: 'risk', decision: 'rejected' })}
                      >
                        <X className="h-3 w-3 text-red-400" /> Dismiss
                      </Button>
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* OBLIGATIONS TAB */}
            {activeTab === 'obligations' && (
              <div className="space-y-3">
                <div className="flex justify-end">
                  <Button size="sm" variant="outline" onClick={exportObligationsCsv}>
                    <Download className="h-3.5 w-3.5" /> Export CSV
                  </Button>
                </div>
                {obligations.map((o: any) => (
                  <div key={o.id} className="aegis-elevated rounded-lg p-3 space-y-1.5 text-xs">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold text-[#14B8A6]">{o.responsible_party}</span>
                      <VerificationBadge status={o.verification_status} />
                    </div>
                    <div>{o.required_action}</div>
                    <div className="text-slate-400">
                      Deadline: <strong>{o.deadline_text || 'Not specified'}</strong>
                      {o.due_date ? ` (Resolved Date: ${o.due_date})` : ''}
                    </div>
                    {(o.evidence_span_ids || []).map((sid: string) => {
                      const sp = spansById[sid];
                      return sp ? (
                        <button
                          key={sid}
                          onClick={() => navigateToEvidence(sp)}
                          className="text-[11px] text-violet-300 hover:underline block"
                        >
                          Source: "{sp.quote.slice(0, 100)}..."
                        </button>
                      ) : null;
                    })}
                  </div>
                ))}
              </div>
            )}

            {/* MISSING PROVISIONS TAB */}
            {activeTab === 'missing' && (
              <div className="space-y-2.5">
                {missingProvisions.map((m: any) => (
                  <div key={m.id} className="aegis-elevated rounded-lg p-3 text-xs space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-semibold">{m.provision_name}</span>
                      <span
                        className={cn(
                          'px-2 py-0.5 rounded text-[11px] capitalize',
                          m.status === 'found' ? 'bg-emerald-500/15 text-emerald-400' : 'bg-amber-500/15 text-amber-400'
                        )}
                      >
                        {m.status.replace('_', ' ')}
                      </span>
                    </div>
                    <p className="text-slate-400">{m.practical_relevance}</p>
                  </div>
                ))}
              </div>
            )}

            {/* CONTRADICTIONS TAB */}
            {activeTab === 'contradictions' && (
              <div className="space-y-3">
                {contradictions.length === 0 ? (
                  <p className="text-xs text-slate-400">No potential inconsistencies detected in analyzed passages.</p>
                ) : (
                  contradictions.map((ct: any) => (
                    <div key={ct.id} className="aegis-elevated rounded-lg p-3 text-xs space-y-2">
                      <div className="flex items-center justify-between">
                        <span className="font-semibold flex items-center gap-1.5">
                          <AlertTriangle className="h-3.5 w-3.5 text-amber-400" />
                          {ct.topic}
                        </span>
                        <span className="px-2 py-0.5 rounded bg-amber-500/15 text-amber-300 text-[11px]">
                          {ct.conflict_status.replace(/_/g, ' ')}
                        </span>
                      </div>
                      <p className="text-slate-300">{ct.description}</p>
                      {ct.precedence_note && <p className="text-teal-300">Precedence Note: {ct.precedence_note}</p>}
                    </div>
                  ))
                )}
              </div>
            )}

            {/* CONTRACT ASSISTANT TAB */}
            {activeTab === 'assistant' && (
              <div className="flex flex-col h-full space-y-3">
                <div className="flex-1 space-y-3 overflow-y-auto">
                  {(chatData?.messages || []).length === 0 && (
                    <div className="text-xs text-slate-400 space-y-2">
                      <p>Ask document-specific questions grounded in retrieved contract passages:</p>
                      <div className="flex flex-wrap gap-1.5">
                        {[
                          'Can I terminate this contract early?',
                          'Is there a liability cap?',
                          'Does the contract renew automatically?',
                          'Who owns the intellectual property?',
                        ].map((q) => (
                          <button
                            key={q}
                            onClick={() => setQuestionInput(q)}
                            className="px-2 py-1 rounded bg-[#182235] border border-[#253249] hover:border-[#7C3AED] text-[11px]"
                          >
                            {q}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}

                  {(chatData?.messages || []).map((msg: any) => {
                    const sr = msg.structured_response;
                    return (
                      <div
                        key={msg.id}
                        className={cn(
                          'rounded-lg p-3 text-xs space-y-1.5',
                          msg.role === 'user'
                            ? 'bg-[#7C3AED]/15 border border-[#7C3AED]/30 ml-6'
                            : 'aegis-elevated mr-2'
                        )}
                      >
                        <div className="font-semibold flex items-center justify-between">
                          <span>{msg.role === 'user' ? 'You' : 'AEGIS Contract Assistant'}</span>
                          {msg.verification_status && <VerificationBadge status={msg.verification_status} />}
                        </div>
                        <p>{msg.content}</p>
                        {sr?.detailed_explanation && <p className="text-slate-400">{sr.detailed_explanation}</p>}
                        {sr?.source_quotation && (
                          <button
                            onClick={() => navigateToEvidence(sr.evidence?.[0])}
                            className="block text-left text-[11px] text-[#14B8A6] hover:underline"
                          >
                            {sr.section_or_page_ref}: "{sr.source_quotation}"
                          </button>
                        )}
                      </div>
                    );
                  })}
                </div>

                <form
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (questionInput.trim()) chatMut.mutate(questionInput.trim());
                  }}
                  className="flex gap-2 pt-2 border-t border-[#253249]"
                >
                  <input
                    value={questionInput}
                    onChange={(e) => setQuestionInput(e.target.value)}
                    placeholder="Ask a question about this contract..."
                    className="flex-1 px-3 py-2 text-xs rounded-lg bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
                  />
                  <Button type="submit" size="sm" disabled={chatMut.isPending}>
                    <Send className="h-3.5 w-3.5" />
                  </Button>
                </form>
              </div>
            )}

            {/* REPORTS TAB */}
            {activeTab === 'reports' && (
              <div className="space-y-4">
                <div className="grid grid-cols-2 gap-2">
                  <Button size="sm" onClick={() => reportMut.mutate({ reportType: 'executive', format: 'pdf' })} disabled={reportMut.isPending}>
                    <FileText className="h-3.5 w-3.5" /> Executive PDF
                  </Button>
                  <Button size="sm" variant="secondary" onClick={() => reportMut.mutate({ reportType: 'detailed_audit', format: 'pdf' })} disabled={reportMut.isPending}>
                    <ShieldCheck className="h-3.5 w-3.5" /> Detailed Audit PDF
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => reportMut.mutate({ reportType: 'detailed_audit', format: 'docx' })} disabled={reportMut.isPending}>
                    Download DOCX
                  </Button>
                  <Button size="sm" variant="outline" onClick={() => reportMut.mutate({ reportType: 'detailed_audit', format: 'json' })} disabled={reportMut.isPending}>
                    Export JSON
                  </Button>
                </div>

                <div className="space-y-2">
                  <h3 className="text-xs font-semibold uppercase text-slate-400">Generated Reports</h3>
                  {(reportsData?.reports || []).map((rep: any) => (
                    <div key={rep.id} className="aegis-elevated rounded p-2.5 flex items-center justify-between text-xs">
                      <div>
                        <div className="font-medium uppercase">{rep.report_type.replace('_', ' ')} ({rep.file_format})</div>
                        <div className="text-[11px] text-slate-400">{new Date(rep.created_at).toLocaleString()}</div>
                      </div>
                      <Button
                        size="sm"
                        variant="outline"
                        onClick={() => handleDownloadReport(rep.id, `AEGIS_${rep.report_type}.${rep.file_format}`)}
                      >
                        <Download className="h-3.5 w-3.5" /> Download
                      </Button>
                    </div>
                  ))}
                </div>
              </div>
            )}

            {/* AUDIT TRAIL TAB */}
            {activeTab === 'audit' && (
              <div className="space-y-3 text-xs">
                <h3 className="font-semibold">Claim Verification Log</h3>
                {(analysisData?.verifications || []).map((v: any) => (
                  <div key={v.id} className="aegis-elevated rounded p-2.5 space-y-1">
                    <div className="flex items-center justify-between">
                      <span className="font-medium capitalize">{v.finding_type} check ({v.verifier_model})</span>
                      <VerificationBadge status={v.final_status} />
                    </div>
                    <p className="text-slate-400">{v.verifier_rationale}</p>
                  </div>
                ))}

                <h3 className="font-semibold pt-2">Audit Events</h3>
                {(analysisData?.audits || []).map((ev: any) => (
                  <div key={ev.id} className="border-b border-[#253249] py-1.5 flex justify-between">
                    <span>{ev.event_type}</span>
                    <span className="text-slate-400">{new Date(ev.created_at).toLocaleString()}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
};
