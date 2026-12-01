import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Archive, ExternalLink, FolderOpen, Search, Trash2, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { aegisApi } from '../services/api';
import { Button, Card, EmptyState, Skeleton } from '../components/ui/Primitives';

export const ContractsPage: React.FC = () => {
  const qc = useQueryClient();
  const [search, setSearch] = useState('');
  const [typeFilter, setTypeFilter] = useState('');
  const [statusFilter, setStatusFilter] = useState('');

  const { data, isLoading } = useQuery({
    queryKey: ['contracts', search, typeFilter, statusFilter],
    queryFn: () =>
      aegisApi.listContracts({
        search: search || undefined,
        contract_type: typeFilter || undefined,
        status: statusFilter || undefined,
      }),
  });

  const deleteMut = useMutation({
    mutationFn: (id: string) => aegisApi.deleteContract(id),
    onSuccess: () => {
      toast.success('Contract deleted permanently.');
      qc.invalidateQueries({ queryKey: ['contracts'] });
      qc.invalidateQueries({ queryKey: ['dashboard'] });
    },
    onError: (e: any) => toast.error(e.message),
  });

  const archiveMut = useMutation({
    mutationFn: (id: string) => aegisApi.updateContract(id, { is_archived: true }),
    onSuccess: () => {
      toast.success('Contract archived.');
      qc.invalidateQueries({ queryKey: ['contracts'] });
    },
    onError: (e: any) => toast.error(e.message),
  });

  const contracts = data?.contracts || [];

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Contract Library</h1>
          <p className="text-sm text-slate-500 dark:text-[#94A3B8]">
            Manage uploaded contracts, versions, and analysis statuses.
          </p>
        </div>
        <Link to="/upload">
          <Button>
            <Upload className="h-4 w-4" /> Upload Contract
          </Button>
        </Link>
      </div>

      {/* Filters */}
      <Card className="p-3 flex flex-wrap items-center gap-3">
        <div className="relative flex-1 min-w-[200px]">
          <Search className="h-4 w-4 absolute left-3 top-2.5 text-slate-400" />
          <input
            type="text"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search by title, filename, or tag..."
            className="w-full pl-9 pr-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249] focus:outline-none focus:ring-2 focus:ring-[#7C3AED]"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
        >
          <option value="">All Statuses</option>
          <option value="uploaded">Uploaded</option>
          <option value="processing">Processing</option>
          <option value="completed">Completed</option>
          <option value="partially_completed">Partially Completed</option>
          <option value="failed">Failed</option>
        </select>
        <input
          type="text"
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          placeholder="Filter type (e.g. Service agreement)"
          className="px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
        />
      </Card>

      {isLoading ? (
        <Skeleton className="h-64" />
      ) : contracts.length === 0 ? (
        <EmptyState
          icon={<FolderOpen className="h-6 w-6" />}
          title="No matching contracts"
          description="Upload a contract to begin analyzing clauses, risks, obligations, and verified citations."
          action={
            <Link to="/upload">
              <Button>Go to Upload Workspace</Button>
            </Link>
          }
        />
      ) : (
        <Card className="p-0 overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-sm text-left">
              <thead className="bg-slate-50 dark:bg-[#0D1424] text-xs uppercase text-slate-500 dark:text-[#94A3B8] border-b border-slate-200 dark:border-[#253249]">
                <tr>
                  <th className="px-4 py-3">Title & File</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Reviewing Party</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Uploaded</th>
                  <th className="px-4 py-3 text-right">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-[#253249]">
                {contracts.map((c: any) => (
                  <tr key={c.id} className="hover:bg-slate-50 dark:hover:bg-[#182235]/60">
                    <td className="px-4 py-3">
                      <Link to={`/contracts/${c.id}`} className="font-medium text-[#7C3AED] dark:text-violet-300 hover:underline">
                        {c.title}
                      </Link>
                      <div className="text-xs text-slate-500 dark:text-[#94A3B8]">{c.original_filename}</div>
                    </td>
                    <td className="px-4 py-3">{c.contract_type}</td>
                    <td className="px-4 py-3">{c.reviewing_party || '—'}</td>
                    <td className="px-4 py-3">
                      <span className="px-2 py-0.5 rounded-full text-xs bg-[#7C3AED]/15 text-violet-300 capitalize">
                        {String(c.status).replace('_', ' ')}
                      </span>
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-500 dark:text-[#94A3B8]">
                      {new Date(c.created_at).toLocaleDateString()}
                    </td>
                    <td className="px-4 py-3 text-right space-x-1">
                      <Link to={`/contracts/${c.id}`}>
                        <Button size="sm" variant="outline">
                          <ExternalLink className="h-3.5 w-3.5" /> Open
                        </Button>
                      </Link>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => archiveMut.mutate(c.id)}
                        title="Archive contract"
                      >
                        <Archive className="h-3.5 w-3.5" />
                      </Button>
                      <Button
                        size="sm"
                        variant="ghost"
                        onClick={() => {
                          if (window.confirm(`Permanently delete "${c.title}"?`)) deleteMut.mutate(c.id);
                        }}
                        title="Delete contract"
                      >
                        <Trash2 className="h-3.5 w-3.5 text-red-400" />
                      </Button>
                    </td>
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
