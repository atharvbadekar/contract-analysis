import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { AlertCircle, FileUp, ShieldAlert, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { aegisApi } from '../services/api';
import { Button, Card } from '../components/ui/Primitives';

const CONTRACT_TYPES = [
  'Other',
  'Non-disclosure agreement',
  'Service agreement',
  'Master service agreement',
  'SaaS agreement',
  'Software license agreement',
  'Employment agreement',
  'Vendor agreement',
  'Consulting agreement',
  'Independent contractor agreement',
  'Partnership agreement',
  'Lease agreement',
  'Purchase agreement',
  'Loan agreement',
  'Distribution agreement',
  'Merger and acquisition agreement',
];

export const UploadPage: React.FC = () => {
  const navigate = useNavigate();
  const [file, setFile] = useState<File | null>(null);
  const [title, setTitle] = useState('');
  const [contractType, setContractType] = useState('Other');
  const [reviewingParty, setReviewingParty] = useState('Customer');
  const [businessRole, setBusinessRole] = useState('Buyer');
  const [jurisdiction, setJurisdiction] = useState('');
  const [tags, setTags] = useState('');
  const [analysisMode, setAnalysisMode] = useState<'fast' | 'balanced' | 'deep'>('balanced');
  const [playbookId, setPlaybookId] = useState('');
  const [redactPii, setRedactPii] = useState(false);
  const [consentConfirmed, setConsentConfirmed] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const { data: pbData } = useQuery({
    queryKey: ['playbooks'],
    queryFn: aegisApi.listPlaybooks,
  });
  const playbooks = pbData?.playbooks || [];

  const handleFileSelect = (selected: File | null) => {
    setErrorMsg(null);
    if (!selected) return;
    const ext = '.' + (selected.name.split('.').pop() || '').toLowerCase();
    if (!['.pdf', '.docx', '.txt'].includes(ext)) {
      setErrorMsg('Unsupported file format. Only PDF, DOCX, and TXT are accepted.');
      return;
    }
    if (selected.size > 10 * 1024 * 1024) {
      setErrorMsg('File exceeds the 10 MB initial free-tier limit.');
      return;
    }
    setFile(selected);
    if (!title) setTitle(selected.name.replace(/\.[^.]+$/, ''));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!file) {
      setErrorMsg('Please select a PDF, DOCX, or TXT contract file.');
      return;
    }
    if (!consentConfirmed) {
      setErrorMsg('Please confirm external AI processing consent before starting analysis.');
      return;
    }

    setUploading(true);
    setErrorMsg(null);
    try {
      const fd = new FormData();
      fd.append('file', file);
      if (title.trim()) fd.append('title', title.trim());
      fd.append('contract_type', contractType);
      fd.append('reviewing_party', reviewingParty);
      fd.append('business_role', businessRole);
      if (jurisdiction.trim()) fd.append('governing_jurisdiction', jurisdiction.trim());
      if (tags.trim()) fd.append('tags', tags.trim());

      const uploaded = await aegisApi.uploadContract(fd);
      const cid = uploaded.contract.id;
      toast.success('Contract uploaded & segmented. Starting analysis job...');

      const started = await aegisApi.startAnalysis(cid, {
        analysis_mode: analysisMode,
        playbook_id: playbookId || null,
        reviewing_party: reviewingParty,
        business_role: businessRole,
        governing_jurisdiction: jurisdiction.trim() || null,
        contract_type: contractType,
        consent_confirmed: true,
        redact_pii: redactPii,
      });

      navigate(`/contracts/${cid}?job=${started.job.id}`);
    } catch (err: any) {
      const msg = err?.message || 'Upload or analysis failed.';
      setErrorMsg(msg);
      toast.error(msg);
    } finally {
      setUploading(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Upload & Configure Analysis</h1>
        <p className="text-sm text-slate-500 dark:text-[#94A3B8]">
          Upload PDF, DOCX, or TXT contracts (up to 10 MB, 100 PDF pages) to private Supabase Storage.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-6">
        <Card>
          <label
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              handleFileSelect(e.dataTransfer.files?.[0] || null);
            }}
            className="flex flex-col items-center justify-center border-2 border-dashed border-slate-300 dark:border-[#253249] hover:border-[#7C3AED] rounded-xl p-8 cursor-pointer transition-colors"
          >
            <FileUp className="h-8 w-8 text-[#7C3AED] mb-2" />
            <span className="text-sm font-medium">
              {file ? `${file.name} (${(file.size / 1024).toFixed(1)} KB)` : 'Drag & drop PDF, DOCX, or TXT here, or click to browse'}
            </span>
            <span className="text-xs text-slate-500 dark:text-[#94A3B8] mt-1">
              Scanned image-only PDFs are detected automatically and require OCR.
            </span>
            <input
              type="file"
              accept=".pdf,.docx,.txt"
              className="hidden"
              onChange={(e) => handleFileSelect(e.target.files?.[0] || null)}
            />
          </label>
        </Card>

        <Card className="grid grid-cols-1 md:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-medium mb-1">Contract Title</label>
            <input
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Master Service Agreement"
              className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
            />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">Contract Type</label>
            <select
              value={contractType}
              onChange={(e) => setContractType(e.target.value)}
              className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
            >
              {CONTRACT_TYPES.map((ct) => (
                <option key={ct} value={ct}>{ct}</option>
              ))}
            </select>
          </div>

          <div>
            <label className="block text-xs font-medium mb-1">Reviewing Party</label>
            <input
              value={reviewingParty}
              onChange={(e) => setReviewingParty(e.target.value)}
              placeholder="e.g. Customer, Vendor, Employer"
              className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
            />
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">Governing Jurisdiction (Optional — never inferred)</label>
            <input
              value={jurisdiction}
              onChange={(e) => setJurisdiction(e.target.value)}
              placeholder="e.g. State of New York, India, England & Wales"
              className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
            />
          </div>

          <div>
            <label className="block text-xs font-medium mb-1">Analysis Depth Mode</label>
            <select
              value={analysisMode}
              onChange={(e) => setAnalysisMode(e.target.value as any)}
              className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
            >
              <option value="fast">Fast (Core 18 CUAD clauses, entities & major risks)</option>
              <option value="balanced">Balanced (All 41 CUAD clauses, obligations & verification)</option>
              <option value="deep">Deep (Full CUAD + extra AI verifier checks)</option>
            </select>
          </div>
          <div>
            <label className="block text-xs font-medium mb-1">Business Playbook</label>
            <select
              value={playbookId}
              onChange={(e) => setPlaybookId(e.target.value)}
              className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
            >
              <option value="">Default Illustrative Policy</option>
              {playbooks.map((pb: any) => (
                <option key={pb.id} value={pb.id}>
                  {pb.name} {pb.is_illustrative ? '(Illustrative)' : ''}
                </option>
              ))}
            </select>
          </div>

          <div className="md:col-span-2">
            <label className="block text-xs font-medium mb-1">Tags (comma-separated)</label>
            <input
              value={tags}
              onChange={(e) => setTags(e.target.value)}
              placeholder="synthetic, procurement, 2026"
              className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
            />
          </div>
        </Card>

        {/* Privacy & External AI Inference Consent */}
        <Card className="border-amber-500/30 bg-amber-500/5 space-y-3">
          <div className="flex items-start gap-2.5">
            <ShieldAlert className="h-5 w-5 text-amber-400 shrink-0 mt-0.5" />
            <div className="text-xs text-slate-600 dark:text-slate-300 leading-relaxed">
              <strong>External AI Inference Disclosure:</strong> Retrieved contract excerpts are transmitted to the
              configured remote inference provider (Groq Cloud API). This free research prototype is intended for
              synthetic, public, or authorized non-confidential contracts only.
            </div>
          </div>

          <label className="flex items-center gap-2 text-xs cursor-pointer">
            <input type="checkbox" checked={redactPii} onChange={(e) => setRedactPii(e.target.checked)} />
            <span>Redact detected email addresses and phone numbers before sending excerpts to Groq</span>
          </label>

          <label className="flex items-center gap-2 text-xs font-medium cursor-pointer">
            <input
              type="checkbox"
              checked={consentConfirmed}
              onChange={(e) => setConsentConfirmed(e.target.checked)}
            />
            <span>I confirm explicit consent to transmit retrieved excerpts for remote AI analysis.</span>
          </label>
        </Card>

        {errorMsg && (
          <div className="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-xs text-red-300 flex items-center gap-2">
            <AlertCircle className="h-4 w-4 shrink-0" />
            <span>{errorMsg}</span>
          </div>
        )}

        <Button type="submit" size="lg" disabled={uploading}>
          <Upload className="h-4 w-4" />
          {uploading ? 'Uploading & Initializing Pipeline...' : 'Upload & Start Evidence-Grounded Analysis'}
        </Button>
      </form>
    </div>
  );
};
