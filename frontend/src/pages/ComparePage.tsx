import React, { useState } from 'react';
import { useMutation, useQuery } from '@tanstack/react-query';
import { FileDiff } from 'lucide-react';
import { toast } from 'sonner';
import { aegisApi } from '../services/api';
import { Button, Card, cn } from '../components/ui/Primitives';

export const ComparePage: React.FC = () => {
  const [contractA, setContractA] = useState('');
  const [contractB, setContractB] = useState('');
  const [explainWithAi, setExplainWithAi] = useState(false);

  const { data: contractsData } = useQuery({
    queryKey: ['contracts'],
    queryFn: () => aegisApi.listContracts(),
  });
  const contracts = contractsData?.contracts || [];

  const compareMut = useMutation({
    mutationFn: () =>
      aegisApi.compareContracts({
        contract_a_id: contractA,
        contract_b_id: contractB,
        explain_with_ai: explainWithAi,
        consent_confirmed: explainWithAi,
      }),
    onError: (e: any) => toast.error(e.message),
  });

  const result = compareMut.data;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Contract Version Comparison</h1>
        <p className="text-sm text-slate-500 dark:text-[#94A3B8]">
          Deterministic section alignment and textual diff (green = added, red = removed, amber = modified).
        </p>
      </div>

      <Card className="grid grid-cols-1 md:grid-cols-3 gap-4 items-end">
        <div>
          <label className="block text-xs font-medium mb-1">Baseline Contract (Version A)</label>
          <select
            value={contractA}
            onChange={(e) => setContractA(e.target.value)}
            className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
          >
            <option value="">Select Contract A...</option>
            {contracts.map((c: any) => (
              <option key={c.id} value={c.id}>{c.title}</option>
            ))}
          </select>
        </div>

        <div>
          <label className="block text-xs font-medium mb-1">Revised Contract (Version B)</label>
          <select
            value={contractB}
            onChange={(e) => setContractB(e.target.value)}
            className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
          >
            <option value="">Select Contract B...</option>
            {contracts.map((c: any) => (
              <option key={c.id} value={c.id}>{c.title}</option>
            ))}
          </select>
        </div>

        <div className="flex flex-col gap-2">
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={explainWithAi} onChange={(e) => setExplainWithAi(e.target.checked)} />
            <span>Explain material changes with AI (consent)</span>
          </label>
          <Button
            disabled={!contractA || !contractB || compareMut.isPending}
            onClick={() => compareMut.mutate()}
          >
            <FileDiff className="h-4 w-4" />
            {compareMut.isPending ? 'Comparing...' : 'Run Comparison'}
          </Button>
        </div>
      </Card>

      {result && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 sm:grid-cols-4 gap-3">
            <Card className="p-3 border-emerald-500/30 bg-emerald-500/5">
              <div className="text-xs text-emerald-400">Added Sections</div>
              <div className="text-xl font-bold">{result.summary_counts.added}</div>
            </Card>
            <Card className="p-3 border-red-500/30 bg-red-500/5">
              <div className="text-xs text-red-400">Removed Sections</div>
              <div className="text-xl font-bold">{result.summary_counts.removed}</div>
            </Card>
            <Card className="p-3 border-amber-500/30 bg-amber-500/5">
              <div className="text-xs text-amber-400">Modified Sections</div>
              <div className="text-xl font-bold">{result.summary_counts.modified}</div>
            </Card>
            <Card className="p-3">
              <div className="text-xs text-slate-400">Unchanged</div>
              <div className="text-xl font-bold">{result.summary_counts.unchanged}</div>
            </Card>
          </div>

          {result.ai_explanation?.overall_summary && (
            <Card className="border-[#7C3AED]/40">
              <div className="text-xs font-semibold text-[#7C3AED] uppercase mb-1">
                AI-Inferred Implications (Distinct from Deterministic Textual Diff)
              </div>
              <p className="text-sm">{result.ai_explanation.overall_summary}</p>
            </Card>
          )}

          <div className="space-y-3">
            {(result.sections || [])
              .filter((s: any) => s.change_type !== 'unchanged')
              .map((s: any, idx: number) => {
                const badgeCls =
                  s.change_type === 'added'
                    ? 'border-emerald-500/40 bg-emerald-500/10 text-emerald-300'
                    : s.change_type === 'removed'
                    ? 'border-red-500/40 bg-red-500/10 text-red-300'
                    : 'border-amber-500/40 bg-amber-500/10 text-amber-300';
                return (
                  <Card key={idx} className="space-y-3">
                    <div className="flex items-center justify-between">
                      <h3 className="font-semibold text-sm">{s.heading}</h3>
                      <span className={cn('px-2 py-0.5 rounded text-xs border capitalize', badgeCls)}>
                        {s.change_type}
                      </span>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
                      <div className="p-3 rounded bg-[#080D19] border border-[#253249]">
                        <div className="text-[11px] text-slate-400 mb-1">Version A</div>
                        <pre className="whitespace-pre-wrap font-sans">{s.text_a || '— Not present —'}</pre>
                      </div>
                      <div className="p-3 rounded bg-[#080D19] border border-[#253249]">
                        <div className="text-[11px] text-slate-400 mb-1">Version B</div>
                        <pre className="whitespace-pre-wrap font-sans">{s.text_b || '— Removed —'}</pre>
                      </div>
                    </div>
                  </Card>
                );
              })}
          </div>
        </div>
      )}
    </div>
  );
};
