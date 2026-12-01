import { supabase } from './supabase';
import { useUIStore } from '../stores/uiStore';

const rawApiBase = (import.meta.env.VITE_API_BASE_URL as string | undefined) || 'http://localhost:8000';
const API_BASE = rawApiBase.trim().replace(/^["']|["']$/g, '').trim().replace(/\/+$/, '');

export class ApiError extends Error {
  status: number;
  code?: string;
  constructor(message: string, status: number, code?: string) {
    super(message);
    this.status = status;
    this.code = code;
  }
}

async function getAuthHeader(): Promise<Record<string, string>> {
  if (!supabase) return {};
  const { data } = await supabase.auth.getSession();
  const token = data.session?.access_token;
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export async function apiFetch<T = any>(path: string, options: RequestInit = {}): Promise<T> {
  const authHeaders = await getAuthHeader();
  const isFormData = options.body instanceof FormData;
  const headers: Record<string, string> = {
    ...authHeaders,
    ...(isFormData ? {} : { 'Content-Type': 'application/json' }),
    ...((options.headers as Record<string, string>) || {}),
  };

  const isLocalHostPage =
    window.location.hostname === 'localhost' || window.location.hostname === '127.0.0.1';
  if (!isLocalHostPage && /^https?:\/\/(localhost|127\.0\.0\.1)(:\d+)?$/i.test(API_BASE)) {
    throw new ApiError(
      `VITE_API_BASE_URL is not configured for production (currently ${API_BASE}). Set VITE_API_BASE_URL to your Render backend URL in Vercel Environment Variables and redeploy.`,
      0,
      'missing_api_base_url'
    );
  }

  // Honest Render free-tier cold-start detector (triggers only after 2.5s delay, never fakes progress)
  const coldStartTimer = window.setTimeout(() => {
    useUIStore.getState().setColdStartActive(true);
  }, 2500);

  try {
    const res = await fetch(`${API_BASE}${path}`, { ...options, headers });
    window.clearTimeout(coldStartTimer);
    useUIStore.getState().setColdStartActive(false);

    if (!res.ok) {
      let msg = `Request failed (${res.status})`;
      let code: string | undefined;
      try {
        const errJson = await res.json();
        msg = errJson?.error?.message || errJson?.detail?.message || errJson?.detail || msg;
        code = errJson?.error?.code || errJson?.detail?.code;
      } catch {
        // ignore json parse failure
      }
      throw new ApiError(typeof msg === 'string' ? msg : JSON.stringify(msg), res.status, code);
    }

    const contentType = res.headers.get('content-type') || '';
    if (contentType.includes('application/json')) {
      return (await res.json()) as T;
    }
    return (await res.blob()) as unknown as T;
  } catch (err: any) {
    window.clearTimeout(coldStartTimer);
    useUIStore.getState().setColdStartActive(false);
    if (err instanceof ApiError) {
      throw err;
    }
    throw new ApiError(
      `Cannot reach backend API at ${API_BASE}. Render free-tier services may take 30–60s to wake up or finish redeploying; wait briefly and retry. Otherwise check VITE_API_BASE_URL and Render ALLOWED_ORIGINS (${window.location.origin}).`,
      0,
      'network_or_cors_error'
    );
  }
}

export const aegisApi = {
  health: () => apiFetch('/health'),
  ready: () => apiFetch('/ready'),
  me: () => apiFetch('/api/v1/me'),
  updateConsent: (ai_processing_consent: boolean) =>
    apiFetch('/api/v1/me/consent', { method: 'PATCH', body: JSON.stringify({ ai_processing_consent }) }),
  deleteAccount: () => apiFetch('/api/v1/me', { method: 'DELETE' }),
  dashboard: () => apiFetch('/api/v1/dashboard'),
  taxonomies: () => apiFetch('/api/v1/taxonomies'),

  listContracts: (params?: { search?: string; contract_type?: string; status?: string }) => {
    const sp = new URLSearchParams();
    if (params?.search) sp.set('search', params.search);
    if (params?.contract_type) sp.set('contract_type', params.contract_type);
    if (params?.status) sp.set('status', params.status);
    const q = sp.toString();
    return apiFetch(`/api/v1/contracts${q ? `?${q}` : ''}`);
  },
  uploadContract: (formData: FormData) =>
    apiFetch('/api/v1/contracts/upload', { method: 'POST', body: formData }),
  getContract: (id: string) => apiFetch(`/api/v1/contracts/${id}`),
  updateContract: (id: string, data: Record<string, any>) =>
    apiFetch(`/api/v1/contracts/${id}`, { method: 'PATCH', body: JSON.stringify(data) }),
  deleteContract: (id: string) => apiFetch(`/api/v1/contracts/${id}`, { method: 'DELETE' }),
  getDocumentUrl: (id: string) => apiFetch(`/api/v1/contracts/${id}/document-url`),
  getDocumentContent: (id: string) => apiFetch(`/api/v1/contracts/${id}/content`),

  startAnalysis: (id: string, payload: Record<string, any>) =>
    apiFetch(`/api/v1/contracts/${id}/analyze`, { method: 'POST', body: JSON.stringify(payload) }),
  getAnalysis: (id: string) => apiFetch(`/api/v1/contracts/${id}/analysis`),
  getJob: (jobId: string) => apiFetch(`/api/v1/jobs/${jobId}`),
  advanceJob: (jobId: string, max_stages = 1) =>
    apiFetch(`/api/v1/jobs/${jobId}/advance`, { method: 'POST', body: JSON.stringify({ max_stages }) }),
  resumeJob: (jobId: string) => apiFetch(`/api/v1/jobs/${jobId}/resume`, { method: 'POST' }),
  cancelJob: (jobId: string) => apiFetch(`/api/v1/jobs/${jobId}/cancel`, { method: 'POST' }),

  getChatHistory: (contractId: string) => apiFetch(`/api/v1/contracts/${contractId}/chat`),
  sendChatQuestion: (contractId: string, question: string, session_id?: string) =>
    apiFetch(`/api/v1/contracts/${contractId}/chat`, {
      method: 'POST',
      body: JSON.stringify({ question, session_id, consent_confirmed: true }),
    }),

  reviewFinding: (findingId: string, payload: Record<string, any>) =>
    apiFetch(`/api/v1/findings/${findingId}/review`, { method: 'POST', body: JSON.stringify(payload) }),

  compareContracts: (payload: Record<string, any>) =>
    apiFetch('/api/v1/contracts/compare', { method: 'POST', body: JSON.stringify(payload) }),

  listReports: (contractId: string) => apiFetch(`/api/v1/contracts/${contractId}/reports`),
  generateReport: (contractId: string, report_type: string, file_format: string) =>
    apiFetch(`/api/v1/contracts/${contractId}/reports`, {
      method: 'POST',
      body: JSON.stringify({ report_type, file_format }),
    }),
  downloadReportBlob: async (reportId: string): Promise<Blob> => {
    const authHeaders = await getAuthHeader();
    const res = await fetch(`${API_BASE}/api/v1/reports/${reportId}/download`, { headers: authHeaders });
    if (!res.ok) throw new ApiError('Report download failed', res.status);
    return await res.blob();
  },

  listPlaybooks: () => apiFetch('/api/v1/playbooks'),
  createPlaybook: (payload: Record<string, any>) =>
    apiFetch('/api/v1/playbooks', { method: 'POST', body: JSON.stringify(payload) }),

  listAllObligations: () => apiFetch('/api/v1/obligations/all'),
  getModelsStatus: (refresh = false) => apiFetch(`/api/v1/models/status?refresh=${refresh}`),
  getUsage: () => apiFetch('/api/v1/usage'),
  getOrganization: () => apiFetch('/api/v1/organization'),
  updateBudget: (daily_token_budget: number, monthly_request_budget: number) =>
    apiFetch('/api/v1/organization/budget', {
      method: 'PATCH',
      body: JSON.stringify({ daily_token_budget, monthly_request_budget }),
    }),

  getEvaluationResults: () => apiFetch('/api/v1/evaluation/results'),
  importEvaluationResult: (file: File) => {
    const fd = new FormData();
    fd.append('file', file);
    return apiFetch('/api/v1/evaluation/import', { method: 'POST', body: fd });
  },
};
