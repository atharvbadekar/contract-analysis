import React, { useRef } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BarChart3, Download, Upload } from 'lucide-react';
import { Bar, BarChart, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { toast } from 'sonner';
import { aegisApi } from '../services/api';
import { Button, Card, EmptyState, Skeleton } from '../components/ui/Primitives';

export const ResearchDashboardPage: React.FC = () => {
  const qc = useQueryClient();
  const fileRef = useRef<HTMLInputElement | null>(null);

  const { data, isLoading } = useQuery({
    queryKey: ['evaluation-results'],
    queryFn: aegisApi.getEvaluationResults,
  });

  const importMut = useMutation({
    mutationFn: (f: File) => aegisApi.importEvaluationResult(f),
    onSuccess: (res) => {
      toast.success(`Imported ${res.imported} evaluation run(s).`);
      qc.invalidateQueries({ queryKey: ['evaluation-results'] });
    },
    onError: (e: any) => toast.error(e.message),
  });

  const runs = data?.results || [];

  const chartData = runs.map((r: any) => ({
    name: `${r.configuration_name} (${r.dataset_name})`,
    token_f1: Number(r.metrics?.token_f1 || 0),
    exact_match: Number(r.metrics?.exact_match || 0),
    answerable_f1: Number(r.metrics?.answerable_only_f1 || 0),
    evidence_validity: Number(r.metrics?.evidence_validity_rate || 0),
    unsupported_rate: Number(r.metrics?.unsupported_claim_rate || 0),
  }));

  const exportJson = () => {
    const blob = new Blob([JSON.stringify(runs, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'aegis_evaluation_results.json';
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Research & Evaluation Dashboard</h1>
          <p className="text-sm text-slate-500 dark:text-[#94A3B8]">
            Displays imported experimental benchmarks from Colab/Kaggle or CLI runs. No synthetic/fabricated benchmark numbers are shown.
          </p>
        </div>
        <div className="flex items-center gap-2">
          <input
            ref={fileRef}
            type="file"
            accept=".json"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) importMut.mutate(f);
            }}
          />
          <Button onClick={() => fileRef.current?.click()} disabled={importMut.isPending}>
            <Upload className="h-4 w-4" /> Import Experiment JSON
          </Button>
          {runs.length > 0 && (
            <Button variant="outline" onClick={exportJson}>
              <Download className="h-4 w-4" /> Export JSON
            </Button>
          )}
        </div>
      </div>

      {isLoading ? (
        <Skeleton className="h-64" />
      ) : runs.length === 0 ? (
        <EmptyState
          icon={<BarChart3 className="h-6 w-6" />}
          title="No evaluation results imported yet"
          description="Run pilot benchmarks in research/evaluation/run_benchmark.py or Google Colab (research/notebooks/aegis_colab_research_experiments.ipynb) and import the output JSON here."
        />
      ) : (
        <>
          <Card>
            <h2 className="text-sm font-semibold mb-4">Model & Pipeline Comparison (F1, EM & Evidence Validity)</h2>
            <div className="h-72">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chartData}>
                  <XAxis dataKey="name" stroke="#94A3B8" fontSize={11} />
                  <YAxis stroke="#94A3B8" fontSize={11} domain={[0, 1]} />
                  <Tooltip contentStyle={{ backgroundColor: '#111827', borderColor: '#253249', fontSize: 12 }} />
                  <Legend />
                  <Bar dataKey="token_f1" name="Token F1" fill="#7C3AED" />
                  <Bar dataKey="exact_match" name="Exact Match" fill="#3B82F6" />
                  <Bar dataKey="answerable_f1" name="Answerable F1" fill="#14B8A6" />
                  <Bar dataKey="evidence_validity" name="Evidence Validity" fill="#10B981" />
                  <Bar dataKey="unsupported_rate" name="Unsupported Rate" fill="#EF4444" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>

          <Card className="p-0 overflow-hidden">
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 dark:bg-[#0D1424] uppercase text-slate-400 border-b border-[#253249]">
                  <tr>
                    <th className="px-4 py-3">Experiment</th>
                    <th className="px-4 py-3">Dataset</th>
                    <th className="px-4 py-3">Configuration</th>
                    <th className="px-4 py-3">Samples</th>
                    <th className="px-4 py-3">Token F1</th>
                    <th className="px-4 py-3">EM</th>
                    <th className="px-4 py-3">Unsupported Rate</th>
                    <th className="px-4 py-3">Avg Latency</th>
                    <th className="px-4 py-3">Tokens</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[#253249]">
                  {runs.map((r: any) => (
                    <tr key={r.id}>
                      <td className="px-4 py-3 font-medium">{r.experiment_name}</td>
                      <td className="px-4 py-3">{r.dataset_name}</td>
                      <td className="px-4 py-3">{r.configuration_name}</td>
                      <td className="px-4 py-3">{r.sample_count}</td>
                      <td className="px-4 py-3">{r.metrics?.token_f1 ?? '—'}</td>
                      <td className="px-4 py-3">{r.metrics?.exact_match ?? '—'}</td>
                      <td className="px-4 py-3">{r.metrics?.unsupported_claim_rate ?? '—'}</td>
                      <td className="px-4 py-3">{r.metrics?.avg_latency_ms ? `${r.metrics.avg_latency_ms} ms` : '—'}</td>
                      <td className="px-4 py-3">{r.metrics?.total_tokens ?? '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </div>
  );
};
