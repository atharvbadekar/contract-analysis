import React, { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BookOpen, Plus } from 'lucide-react';
import { toast } from 'sonner';
import { aegisApi } from '../services/api';
import { Button, Card } from '../components/ui/Primitives';

export const PlaybooksPage: React.FC = () => {
  const qc = useQueryClient();
  const [name, setName] = useState('');
  const [targetRole, setTargetRole] = useState('Customer');
  const [paymentDays, setPaymentDays] = useState(30);
  const [capMonths, setCapMonths] = useState(12);
  const [noticeDays, setNoticeDays] = useState(30);
  const [allowAutoRenew, setAllowAutoRenew] = useState(false);

  const { data } = useQuery({ queryKey: ['playbooks'], queryFn: aegisApi.listPlaybooks });
  const playbooks = data?.playbooks || [];

  const createMut = useMutation({
    mutationFn: () =>
      aegisApi.createPlaybook({
        name,
        target_role: targetRole,
        preferred_payment_days: paymentDays,
        acceptable_liability_cap_months: capMonths,
        preferred_termination_notice_days: noticeDays,
        allow_auto_renewal: allowAutoRenew,
        required_clauses: ['Payment Terms', 'Limitation of Liability', 'Termination', 'Confidentiality'],
      }),
    onSuccess: () => {
      toast.success('Custom business playbook created.');
      setName('');
      qc.invalidateQueries({ queryKey: ['playbooks'] });
    },
    onError: (e: any) => toast.error(e.message),
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">Business Playbooks</h1>
        <p className="text-sm text-slate-500 dark:text-[#94A3B8]">
          Default playbooks are illustrative policy configurations for review heuristics, not universal legal standards.
        </p>
      </div>

      <Card className="space-y-4">
        <h2 className="text-sm font-semibold flex items-center gap-2">
          <Plus className="h-4 w-4 text-[#7C3AED]" /> Create Custom Organization Playbook
        </h2>
        <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-5 gap-3">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="Playbook name"
            className="px-3 py-2 text-sm rounded-lg bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
          />
          <input
            value={targetRole}
            onChange={(e) => setTargetRole(e.target.value)}
            placeholder="Target Role (Customer/Vendor)"
            className="px-3 py-2 text-sm rounded-lg bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
          />
          <input
            type="number"
            value={paymentDays}
            onChange={(e) => setPaymentDays(Number(e.target.value))}
            placeholder="Payment days"
            className="px-3 py-2 text-sm rounded-lg bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
          />
          <input
            type="number"
            value={capMonths}
            onChange={(e) => setCapMonths(Number(e.target.value))}
            placeholder="Liability cap (months)"
            className="px-3 py-2 text-sm rounded-lg bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
          />
          <input
            type="number"
            value={noticeDays}
            onChange={(e) => setNoticeDays(Number(e.target.value))}
            placeholder="Termination notice days"
            className="px-3 py-2 text-sm rounded-lg bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249]"
          />
        </div>
        <div className="flex items-center justify-between">
          <label className="flex items-center gap-2 text-xs">
            <input type="checkbox" checked={allowAutoRenew} onChange={(e) => setAllowAutoRenew(e.target.checked)} />
            <span>Allow automatic renewal clauses without flagging</span>
          </label>
          <Button disabled={!name.trim() || createMut.isPending} onClick={() => createMut.mutate()}>
            Save Playbook
          </Button>
        </div>
      </Card>

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
        {playbooks.map((pb: any) => (
          <Card key={pb.id} className="space-y-2">
            <div className="flex items-start justify-between gap-2">
              <div className="flex items-center gap-2">
                <BookOpen className="h-4 w-4 text-[#14B8A6]" />
                <h3 className="font-semibold text-sm">{pb.name}</h3>
              </div>
              {pb.is_illustrative && (
                <span className="text-[10px] px-2 py-0.5 rounded bg-slate-700/40 text-slate-300">Illustrative</span>
              )}
            </div>
            <p className="text-xs text-slate-400">{pb.description || `Target Role: ${pb.target_role}`}</p>
            <div className="grid grid-cols-2 gap-1.5 text-xs pt-2 border-t border-[#253249]">
              <div>Payment: <strong>{pb.preferred_payment_days}d</strong></div>
              <div>Cap: <strong>{pb.acceptable_liability_cap_months}mo</strong></div>
              <div>Notice: <strong>{pb.preferred_termination_notice_days}d</strong></div>
              <div>Auto-Renew: <strong>{pb.allow_auto_renewal ? 'Allowed' : 'Flagged'}</strong></div>
            </div>
          </Card>
        ))}
      </div>
    </div>
  );
};
