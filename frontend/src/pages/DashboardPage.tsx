import React from 'react';
import { Link } from 'react-router-dom';
import { useQuery } from '@tanstack/react-query';
import {
  AlertTriangle,
  CalendarClock,
  CheckCircle2,
  Clock,
  FileText,
  Upload,
} from 'lucide-react';
import {
  Bar,
  BarChart,
  Cell,
  Pie,
  PieChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from 'recharts';
import { aegisApi } from '../services/api';
import { Button, Card, EmptyState, Skeleton } from '../components/ui/Primitives';

const PIE_COLORS = ['#7C3AED', '#14B8A6', '#3B82F6', '#F59E0B', '#EF4444', '#64748B'];

export const DashboardPage: React.FC = () => {
  const { data, isLoading, error, refetch } = useQuery({
    queryKey: ['dashboard'],
    queryFn: aegisApi.dashboard,
  });

  if (isLoading) {
    return (
      <div className="space-y-6">
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
          {[1, 2, 3, 4, 5].map((n) => (
            <Skeleton key={n} className="h-24" />
          ))}
        </div>
        <Skeleton className="h-72" />
      </div>
    );
  }

  if (error) {
    return (
      <EmptyState
        icon={<AlertTriangle className="h-6 w-6" />}
        title="Unable to load dashboard"
        description={(error as Error).message}
        action={<Button onClick={() => refetch()}>Retry Connection</Button>}
      />
    );
  }

  const metrics = data?.metrics || {
    total_contracts: 0,
    completed_analyses: 0,
    pending_analyses: 0,
    high_priority_findings: 0,
    upcoming_obligations_count: 0,
  };

  const statCards = [
    { label: 'Total Contracts', value: metrics.total_contracts, icon: FileText, color: 'text-[#3B82F6]' },
    { label: 'Completed Analyses', value: metrics.completed_analyses, icon: CheckCircle2, color: 'text-[#10B981]' },
    { label: 'Pending / Active Jobs', value: metrics.pending_analyses, icon: Clock, color: 'text-[#F59E0B]' },
    { label: 'Critical & High Risks', value: metrics.high_priority_findings, icon: AlertTriangle, color: 'text-[#EF4444]' },
    { label: 'Upcoming Deadlines', value: metrics.upcoming_obligations_count, icon: CalendarClock, color: 'text-[#14B8A6]' },
  ];

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Contract Intelligence Dashboard</h1>
          <p className="text-sm text-slate-500 dark:text-[#94A3B8]">
            Real-time metrics derived from persisted database records.
          </p>
        </div>
        <Link to="/upload">
          <Button>
            <Upload className="h-4 w-4" /> Upload Contract
          </Button>
        </Link>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-4">
        {statCards.map(({ label, value, icon: Icon, color }) => (
          <Card key={label} className="flex items-center justify-between p-4">
            <div>
              <div className="text-xs text-slate-500 dark:text-[#94A3B8]">{label}</div>
              <div className="mt-1 text-2xl font-bold">{value}</div>
            </div>
            <Icon className={`h-6 w-6 ${color}`} />
          </Card>
        ))}
      </div>

      {metrics.total_contracts === 0 ? (
        <EmptyState
          icon={<FileText className="h-6 w-6" />}
          title="No contracts uploaded yet"
          description="Upload a synthetic or authorized PDF, DOCX, or TXT contract to run evidence-grounded clause extraction and risk analysis."
          action={
            <Link to="/upload">
              <Button>Upload Your First Contract</Button>
            </Link>
          }
        />
      ) : (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <Card>
            <h2 className="text-sm font-semibold mb-4">Risk Severity Distribution</h2>
            <div className="h-60">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={data?.risk_distribution || []}>
                  <XAxis dataKey="name" stroke="#94A3B8" fontSize={12} />
                  <YAxis stroke="#94A3B8" fontSize={12} allowDecimals={false} />
                  <Tooltip contentStyle={{ backgroundColor: '#111827', borderColor: '#253249', fontSize: 12 }} />
                  <Bar dataKey="value" fill="#7C3AED" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </Card>

          <Card>
            <h2 className="text-sm font-semibold mb-4">Contract Type Distribution</h2>
            <div className="h-60">
              <ResponsiveContainer width="100%" height="100%">
                <PieChart>
                  <Pie
                    data={data?.contract_type_distribution || []}
                    dataKey="value"
                    nameKey="name"
                    cx="50%"
                    cy="50%"
                    outerRadius={80}
                    label
                  >
                    {(data?.contract_type_distribution || []).map((_: any, i: number) => (
                      <Cell key={i} fill={PIE_COLORS[i % PIE_COLORS.length]} />
                    ))}
                  </Pie>
                  <Tooltip contentStyle={{ backgroundColor: '#111827', borderColor: '#253249', fontSize: 12 }} />
                </PieChart>
              </ResponsiveContainer>
            </div>
          </Card>

          <Card>
            <h2 className="text-sm font-semibold mb-3">Recent Contracts</h2>
            <div className="divide-y divide-slate-200 dark:divide-[#253249]">
              {(data?.recent_contracts || []).map((c: any) => (
                <Link
                  key={c.id}
                  to={`/contracts/${c.id}`}
                  className="flex items-center justify-between py-2.5 hover:bg-slate-50 dark:hover:bg-[#182235] px-2 rounded transition-colors"
                >
                  <div className="min-w-0">
                    <div className="text-sm font-medium truncate">{c.title}</div>
                    <div className="text-xs text-slate-500 dark:text-[#94A3B8]">{c.contract_type}</div>
                  </div>
                  <span className="text-xs px-2 py-0.5 rounded bg-[#7C3AED]/15 text-violet-300 capitalize">
                    {c.status.replace('_', ' ')}
                  </span>
                </Link>
              ))}
            </div>
          </Card>

          <Card>
            <h2 className="text-sm font-semibold mb-3">Recent Audit Activity</h2>
            {(data?.recent_activity || []).length === 0 ? (
              <p className="text-xs text-slate-500 dark:text-[#94A3B8]">No audit events logged yet.</p>
            ) : (
              <div className="space-y-2">
                {(data?.recent_activity || []).slice(0, 8).map((ev: any) => (
                  <div key={ev.id} className="flex items-center justify-between text-xs border-b border-slate-200 dark:border-[#253249] pb-1.5">
                    <span className="font-medium capitalize">{String(ev.event_type).replace(/_/g, ' ')}</span>
                    <span className="text-slate-500 dark:text-[#94A3B8]">{new Date(ev.created_at).toLocaleString()}</span>
                  </div>
                ))}
              </div>
            )}
          </Card>
        </div>
      )}
    </div>
  );
};
