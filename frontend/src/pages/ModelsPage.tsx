import React from 'react';
import { useQuery } from '@tanstack/react-query';
import { CheckCircle2, Cpu, RefreshCw, XCircle } from 'lucide-react';
import { aegisApi } from '../services/api';
import { Button, Card, Skeleton } from '../components/ui/Primitives';

export const ModelsPage: React.FC = () => {
  const { data, isLoading, refetch, isFetching } = useQuery({
    queryKey: ['models-status'],
    queryFn: () => aegisApi.getModelsStatus(false),
  });

  const handleRefresh = async () => {
    await aegisApi.getModelsStatus(true);
    refetch();
  };

  if (isLoading) return <Skeleton className="h-64" />;

  const models = Object.values(data?.models || {}) as any[];

  return (
    <div className="space-y-6">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">AI Provider & Model Registry</h1>
          <p className="text-sm text-slate-500 dark:text-[#94A3B8]">
            Live model discovery via Groq Cloud API. Paid inference fallback is strictly disabled ({String(data?.allow_paid_inference)}).
          </p>
        </div>
        <Button variant="outline" onClick={handleRefresh} disabled={isFetching}>
          <RefreshCw className={`h-4 w-4 ${isFetching ? 'animate-spin' : ''}`} /> Refresh Model Discovery
        </Button>
      </div>

      {data?.discovery_error && (
        <Card className="border-amber-500/40 bg-amber-500/10 text-xs text-amber-300">
          Model discovery notice: {data.discovery_error}
        </Card>
      )}

      <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
        {models.map((m) => (
          <Card key={m.role} className="space-y-3">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Cpu className="h-4 w-4 text-[#7C3AED]" />
                <span className="text-xs font-semibold uppercase text-slate-400">{m.role} Model</span>
              </div>
              {m.available ? (
                <span className="inline-flex items-center gap-1 text-xs text-emerald-400">
                  <CheckCircle2 className="h-3.5 w-3.5" /> Available
                </span>
              ) : (
                <span className="inline-flex items-center gap-1 text-xs text-red-400">
                  <XCircle className="h-3.5 w-3.5" /> Unavailable
                </span>
              )}
            </div>
            <div className="text-sm font-bold break-all">{m.model_id}</div>
            <div className="text-xs text-slate-400 space-y-1">
              <div>Context Window: <strong>{m.context_window ? m.context_window.toLocaleString() : 'Unknown'}</strong></div>
              <div>Provider Owner: <strong>{m.owned_by || 'N/A'}</strong></div>
              {m.role === 'verifier' && (
                <div>Independent Family: <strong>{m.is_independent_family ? 'Yes' : 'No (cross-prompted)'}</strong></div>
              )}
            </div>
            {m.notes && <p className="text-xs text-slate-400 border-t border-[#253249] pt-2">{m.notes}</p>}
          </Card>
        ))}
      </div>
    </div>
  );
};
