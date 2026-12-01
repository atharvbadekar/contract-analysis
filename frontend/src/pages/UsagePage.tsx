import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Activity } from 'lucide-react';
import { toast } from 'sonner';
import { aegisApi } from '../services/api';
import { Button, Card, Skeleton } from '../components/ui/Primitives';

export const UsagePage: React.FC = () => {
  const qc = useQueryClient();
  const { data, isLoading } = useQuery({ queryKey: ['api-usage'], queryFn: aegisApi.getUsage });
  const summary = data?.summary;

  const [tokenBudget, setTokenBudget] = useState<number>(summary?.daily_token_budget || 150000);
  const [reqBudget, setReqBudget] = useState<number>(summary?.monthly_request_budget || 10000);

  const budgetMut = useMutation({
    mutationFn: () => aegisApi.updateBudget(tokenBudget, reqBudget),
    onSuccess: () => {
      toast.success('Organization usage budgets updated.');
      qc.invalidateQueries({ queryKey: ['api-usage'] });
    },
    onError: (e: any) => toast.error(e.message),
  });

  if (isLoading) return <Skeleton className="h-64" />;

  const byModel = Object.entries(summary?.by_model || {}) as Array<[string, any]>;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">API Usage & Free-Tier Quota Dashboard</h1>
        <p className="text-sm text-slate-500 dark:text-[#94A3B8]">
          Actual token usage metadata reported by Groq Cloud API. When daily budgets are reached, jobs pause cleanly without paid fallbacks.
        </p>
      </div>

      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <Card className="p-4">
          <div className="text-xs text-slate-400">Requests Made</div>
          <div className="text-2xl font-bold mt-1">{summary?.requests_made ?? 0}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-slate-400">Total Tokens (In / Out)</div>
          <div className="text-2xl font-bold mt-1">{(summary?.total_tokens ?? 0).toLocaleString()}</div>
          <div className="text-[11px] text-slate-400">
            In: {(summary?.input_tokens ?? 0).toLocaleString()} • Out: {(summary?.output_tokens ?? 0).toLocaleString()}
          </div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-slate-400">Jobs Completed</div>
          <div className="text-2xl font-bold mt-1 text-[#10B981]">{summary?.analysis_jobs_completed ?? 0}</div>
        </Card>
        <Card className="p-4">
          <div className="text-xs text-slate-400">Rate Limits / Failures</div>
          <div className="text-2xl font-bold mt-1 text-[#F59E0B]">
            {summary?.rate_limit_events ?? 0} / {summary?.failed_requests ?? 0}
          </div>
        </Card>
      </div>

      <Card className="space-y-4">
        <h2 className="text-sm font-semibold flex items-center gap-2">
          <Activity className="h-4 w-4 text-[#7C3AED]" /> Configure Organization Budgets
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 items-end">
          <div>
            <label className="block text-xs mb-1">Daily Token Budget</label>
            <input
              type="number"
              value={tokenBudget}
              onChange={(e) => setTokenBudget(Number(e.target.value))}
              className="w-full px-3 py-2 text-sm rounded-lg bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
            />
          </div>
          <div>
            <label className="block text-xs mb-1">Monthly Request Budget</label>
            <input
              type="number"
              value={reqBudget}
              onChange={(e) => setReqBudget(Number(e.target.value))}
              className="w-full px-3 py-2 text-sm rounded-lg bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
            />
          </div>
          <Button onClick={() => budgetMut.mutate()} disabled={budgetMut.isPending}>
            Save Budget Limits
          </Button>
        </div>
      </Card>

      <Card>
        <h2 className="text-sm font-semibold mb-3">Usage Breakdown by Model</h2>
        {byModel.length === 0 ? (
          <p className="text-xs text-slate-400">No AI requests recorded yet.</p>
        ) : (
          <div className="space-y-2 text-xs">
            {byModel.map(([mid, stats]) => (
              <div key={mid} className="aegis-elevated rounded p-3 flex flex-wrap items-center justify-between gap-2">
                <span className="font-semibold">{mid}</span>
                <span>
                  Requests: <strong>{stats.requests}</strong> | Input: <strong>{stats.input_tokens}</strong> | Output:{' '}
                  <strong>{stats.output_tokens}</strong> | Total: <strong>{stats.total_tokens}</strong>
                </span>
              </div>
            ))}
          </div>
        )}
      </Card>
    </div>
  );
};
