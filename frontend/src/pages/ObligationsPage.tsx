import React from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import { Calendar, Download } from 'lucide-react';
import { aegisApi } from '../services/api';
import { Button, Card, EmptyState, Skeleton, VerificationBadge } from '../components/ui/Primitives';

export const ObligationsPage: React.FC = () => {
  const { data, isLoading } = useQuery({
    queryKey: ['all-obligations'],
    queryFn: aegisApi.listAllObligations,
  });

  const obligations = data?.obligations || [];

  const exportCsv = () => {
    const header = 'contract,responsible_party,required_action,deadline_text,due_date,verification_status\n';
    const body = obligations
      .map((o: any) =>
        [o.contract_title, o.responsible_party, o.required_action, o.deadline_text || '', o.due_date || '', o.verification_status]
          .map((v) => `"${String(v || '').replace(/"/g, '""')}"`)
          .join(',')
      )
      .join('\n');
    const blob = new Blob([header + body], { type: 'text/csv' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = 'aegis_obligations_calendar.csv';
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Obligations & Deadline Calendar</h1>
          <p className="text-sm text-slate-500 dark:text-[#94A3B8]">
            Calendar due dates are populated deterministically only when triggering dates are explicitly known.
          </p>
        </div>
        {obligations.length > 0 && (
          <Button variant="outline" onClick={exportCsv}>
            <Download className="h-4 w-4" /> Export CSV
          </Button>
        )}
      </div>

      {isLoading ? (
        <Skeleton className="h-64" />
      ) : obligations.length === 0 ? (
        <EmptyState
          icon={<Calendar className="h-6 w-6" />}
          title="No obligations extracted yet"
          description="Analyze a contract to extract party duties, triggers, recurring deliverables, and deadlines."
        />
      ) : (
        <Card className="p-0 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 dark:bg-[#0D1424] uppercase text-slate-400 border-b border-[#253249]">
                <tr>
                  <th className="px-4 py-3">Contract</th>
                  <th className="px-4 py-3">Responsible Party</th>
                  <th className="px-4 py-3">Required Action</th>
                  <th className="px-4 py-3">Deadline / Trigger</th>
                  <th className="px-4 py-3">Resolved Date</th>
                  <th className="px-4 py-3">Verification</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[#253249]">
                {obligations.map((o: any) => (
                  <tr key={o.id}>
                    <td className="px-4 py-3">
                      {o.contract_id ? (
                        <Link to={`/contracts/${o.contract_id}`} className="text-[#7C3AED] hover:underline font-medium">
                          {o.contract_title}
                        </Link>
                      ) : (
                        o.contract_title
                      )}
                    </td>
                    <td className="px-4 py-3 font-medium">{o.responsible_party}</td>
                    <td className="px-4 py-3">{o.required_action}</td>
                    <td className="px-4 py-3">{o.deadline_text || o.trigger_event || '—'}</td>
                    <td className="px-4 py-3">{o.due_date || (o.is_relative_deadline ? 'Relative (trigger pending)' : '—')}</td>
                    <td className="px-4 py-3"><VerificationBadge status={o.verification_status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
};
