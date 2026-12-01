import React from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
  ArrowRight,
  BookOpen,
  CheckCircle2,
  FileSearch,
  Lock,
  Scale,
  Shield,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { Button, Card } from '../components/ui/Primitives';

export const LandingPage: React.FC = () => {
  return (
    <div className="min-h-screen bg-[#080D19] text-[#F8FAFC]">
      {/* Header */}
      <header className="border-b border-[#253249] bg-[#0D1424]/80 backdrop-blur sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-6 h-16 flex items-center justify-between">
          <div className="flex items-center gap-2.5">
            <div className="h-8 w-8 rounded-lg bg-[#7C3AED] flex items-center justify-center">
              <Shield className="h-4 w-4 text-white" />
            </div>
            <span className="font-bold tracking-tight">AEGIS AI</span>
            <span className="hidden sm:inline text-xs text-[#94A3B8] border-l border-[#253249] pl-2.5">
              Cloud Contract Intelligence
            </span>
          </div>
          <div className="flex items-center gap-3">
            <Link to="/login">
              <Button variant="ghost" size="sm">Sign In</Button>
            </Link>
            <Link to="/register">
              <Button size="sm">
                Get Started <ArrowRight className="h-3.5 w-3.5" />
              </Button>
            </Link>
          </div>
        </div>
      </header>

      {/* Hero */}
      <section className="max-w-7xl mx-auto px-6 pt-16 pb-14">
        <motion.div
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.4 }}
          className="max-w-3xl"
        >
          <div className="inline-flex items-center gap-2 rounded-full border border-[#7C3AED]/40 bg-[#7C3AED]/10 px-3 py-1 text-xs text-violet-300 mb-5">
            <Sparkles className="h-3.5 w-3.5" />
            Evidence-Grounded Legal NLP & Trustworthiness Research Platform
          </div>
          <h1 className="text-4xl md:text-5xl font-bold tracking-tight leading-tight">
            Understand Every Clause. <span className="text-[#14B8A6]">Verify Every Insight.</span>
          </h1>
          <p className="mt-4 text-base md:text-lg text-[#94A3B8] leading-relaxed">
            AEGIS AI is a cloud-native contract intelligence platform combining structure-aware parsing,
            BM25 hybrid retrieval, 41-category CUAD clause extraction, deterministic validation, and
            claim-level evidence verification.
          </p>
          <div className="mt-8 flex flex-wrap gap-3">
            <Link to="/register">
              <Button size="lg">
                Start Free Research Workspace <ArrowRight className="h-4 w-4" />
              </Button>
            </Link>
            <Link to="/login">
              <Button variant="outline" size="lg">Sign In to Account</Button>
            </Link>
          </div>
        </motion.div>

        {/* Interface Preview Mock */}
        <div className="mt-12 rounded-xl border border-[#253249] bg-[#0D1424] p-4 shadow-2xl">
          <div className="flex items-center justify-between border-b border-[#253249] pb-3 mb-4 text-xs text-[#94A3B8]">
            <span>Three-Panel Contract Analysis Workspace Preview</span>
            <span className="text-[#14B8A6]">Source-Matched Citations • Deterministic Checks • Human Review</span>
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="rounded-lg border border-[#253249] bg-[#111827] p-4 space-y-2">
              <div className="text-xs font-semibold text-[#94A3B8] uppercase">1. Structure & CUAD Outline</div>
              <div className="text-sm font-medium">Section 6 — Limitation of Liability</div>
              <div className="text-xs text-[#94A3B8]">41 CUAD Categories • Extended Clauses • Cross-References</div>
            </div>
            <div className="rounded-lg border border-[#253249] bg-[#111827] p-4 space-y-2">
              <div className="text-xs font-semibold text-[#94A3B8] uppercase">2. Original Document Viewer</div>
              <div className="text-xs leading-relaxed text-slate-300 bg-[#182235] p-2.5 rounded border border-[#7C3AED]/40">
                "6.2 Notwithstanding Section 6.1, each party's liability shall be uncapped for breaches of Confidentiality..."
              </div>
            </div>
            <div className="rounded-lg border border-[#253249] bg-[#111827] p-4 space-y-2">
              <div className="text-xs font-semibold text-[#94A3B8] uppercase">3. Verified Risk & Evidence</div>
              <div className="flex items-center gap-2">
                <span className="px-2 py-0.5 text-[11px] rounded-full bg-orange-500/20 text-orange-300">High Risk</span>
                <span className="px-2 py-0.5 text-[11px] rounded-full bg-teal-500/20 text-teal-300">Source Matched</span>
              </div>
              <div className="text-xs text-[#94A3B8]">Playbook rule triggered • Review decision ready</div>
            </div>
          </div>
        </div>
      </section>

      {/* Capabilities & Trustworthiness */}
      <section className="max-w-7xl mx-auto px-6 py-12 border-t border-[#253249]">
        <h2 className="text-2xl font-bold mb-6">Core Platform Capabilities</h2>
        <div className="grid grid-cols-1 md:grid-cols-3 gap-5">
          {[
            {
              Icon: ShieldCheck,
              title: 'Trustworthiness Verification Engine',
              desc: 'Every extracted claim undergoes exact substring matching, deterministic date/amount/negation checks, and independent or cross-prompted claim verification.',
            },
            {
              Icon: FileSearch,
              title: 'All 41 CUAD Categories & Risks',
              desc: 'Grouped evidence retrieval evaluates all 41 official CUAD categories alongside playbook-driven risk analysis, obligations, missing clauses, and potential contradictions.',
            },
            {
              Icon: Scale,
              title: 'Resumable Cloud Job Pipeline',
              desc: 'Analysis runs in bounded, database-checkpointed stages so free-tier restarts or API rate limits never lose completed progress.',
            },
            {
              Icon: BookOpen,
              title: 'Grounded Research Foundation',
              desc: 'Built on established Legal NLP literature including CUAD, ContractNLI, Legal-BERT, Contracts-BERT, LegalBench-RAG, BM25+RRF, and Selective Prediction.',
            },
            {
              Icon: CheckCircle2,
              title: 'Audit-Ready PDF & DOCX Reports',
              desc: 'Export executive or detailed contract audit reports compiled strictly from persisted findings with SHA-256 document checksums.',
            },
            {
              Icon: Lock,
              title: 'Privacy & Consent Controls',
              desc: 'Private Supabase Storage buckets, organization-level Row Level Security, explicit remote AI consent, optional PII redaction, and prompt-injection isolation.',
            },
          ].map(({ Icon, title, desc }) => (
            <Card key={title} className="bg-[#111827] border-[#253249]">
              <Icon className="h-5 w-5 text-[#7C3AED] mb-3" />
              <h3 className="font-semibold text-base mb-1.5">{title}</h3>
              <p className="text-sm text-[#94A3B8] leading-relaxed">{desc}</p>
            </Card>
          ))}
        </div>
      </section>

      {/* Workflow & Privacy Notice */}
      <section className="max-w-7xl mx-auto px-6 py-12 border-t border-[#253249] grid grid-cols-1 md:grid-cols-2 gap-6">
        <Card className="bg-[#111827] border-[#253249]">
          <h3 className="text-lg font-semibold mb-3">Contract Analysis Workflow</h3>
          <ol className="space-y-2 text-sm text-[#94A3B8] list-decimal list-inside">
            <li>Upload PDF, DOCX, or TXT with SHA-256 verification and scanned-PDF detection.</li>
            <li>Segment headings, definitions, numbered clauses, and hierarchical chunks.</li>
            <li>Retrieve relevant passages via BM25 + legal synonyms + cross-references.</li>
            <li>Extract entities, 41 CUAD clauses, risks, obligations, and contradictions.</li>
            <li>Verify quotations and numbers, review in 3-panel workspace, and export reports.</li>
          </ol>
        </Card>
        <Card className="bg-[#111827] border-[#253249]">
          <h3 className="text-lg font-semibold mb-3">Research & Privacy Disclosure</h3>
          <p className="text-sm text-[#94A3B8] leading-relaxed">
            This cloud deployment is an M.Tech Computer Science research and demonstration prototype running on
            free-tier infrastructure (Vercel, Render, Supabase, Groq). External AI inference is performed only after
            explicit user consent. Use synthetic, public, or authorized non-confidential contracts in the free
            research environment. AEGIS AI provides decision support and does not constitute formal legal advice.
          </p>
        </Card>
      </section>
    </div>
  );
};
