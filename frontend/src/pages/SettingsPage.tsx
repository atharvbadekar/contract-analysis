import React from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Lock, Trash2, Users } from 'lucide-react';
import { toast } from 'sonner';
import { useNavigate } from 'react-router-dom';
import { aegisApi } from '../services/api';
import { useAuth } from '../hooks/useAuth';
import { Button, Card, Skeleton } from '../components/ui/Primitives';

export const SettingsPage: React.FC = () => {
  const qc = useQueryClient();
  const navigate = useNavigate();
  const { signOut } = useAuth();

  const { data: me, isLoading } = useQuery({ queryKey: ['me'], queryFn: aegisApi.me });
  const { data: orgData } = useQuery({ queryKey: ['org'], queryFn: aegisApi.getOrganization });

  const consentMut = useMutation({
    mutationFn: (consent: boolean) => aegisApi.updateConsent(consent),
    onSuccess: () => {
      toast.success('AI processing consent preference updated.');
      qc.invalidateQueries({ queryKey: ['me'] });
    },
    onError: (e: any) => toast.error(e.message),
  });

  const deleteAcctMut = useMutation({
    mutationFn: aegisApi.deleteAccount,
    onSuccess: async () => {
      toast.success('Account deleted.');
      await signOut();
      navigate('/');
    },
    onError: (e: any) => toast.error(e.message),
  });

  if (isLoading) return <Skeleton className="h-64" />;

  return (
    <div className="max-w-4xl space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight">User, Organization & Privacy Settings</h1>
        <p className="text-sm text-slate-500 dark:text-[#94A3B8]">
          Manage organization isolation, remote AI consent, and account retention controls.
        </p>
      </div>

      <Card className="space-y-2 text-sm">
        <h2 className="font-semibold text-base">Account & Role</h2>
        <div>Email: <strong>{me?.email}</strong></div>
        <div>Organization: <strong>{me?.organization_name}</strong></div>
        <div>Assigned Role: <strong>{me?.role}</strong></div>
      </Card>

      <Card className="space-y-3">
        <div className="flex items-center gap-2 font-semibold text-base">
          <Users className="h-4 w-4 text-[#14B8A6]" /> Organization Members
        </div>
        <div className="space-y-1.5 text-xs">
          {(orgData?.members || []).map((m: any) => (
            <div key={m.id} className="aegis-elevated rounded p-2.5 flex items-center justify-between">
              <span>User ID: {m.user_id}</span>
              <span className="px-2 py-0.5 rounded bg-[#7C3AED]/15 text-violet-300">{m.role}</span>
            </div>
          ))}
        </div>
      </Card>

      <Card className="space-y-3">
        <div className="flex items-center gap-2 font-semibold text-base">
          <Lock className="h-4 w-4 text-[#7C3AED]" /> Privacy & External AI Consent
        </div>
        <p className="text-xs text-slate-400">
          This free research deployment sends retrieved contract excerpts to Groq Cloud API only when explicit consent
          is granted. Do not upload confidential enterprise agreements to the free prototype.
        </p>
        <div className="flex items-center justify-between pt-2">
          <span className="text-xs">
            Current Status: <strong>{me?.ai_processing_consent ? 'Consent Granted' : 'Consent Not Granted'}</strong>
          </span>
          <Button
            size="sm"
            variant={me?.ai_processing_consent ? 'outline' : 'primary'}
            onClick={() => consentMut.mutate(!me?.ai_processing_consent)}
          >
            {me?.ai_processing_consent ? 'Revoke Consent' : 'Grant Consent'}
          </Button>
        </div>
      </Card>

      <Card className="border-red-500/30 space-y-3">
        <h2 className="font-semibold text-base text-red-400 flex items-center gap-2">
          <Trash2 className="h-4 w-4" /> Delete Account
        </h2>
        <p className="text-xs text-slate-400">
          Permanently delete your Supabase Auth user and revoke access to workspace data.
        </p>
        <Button
          variant="danger"
          size="sm"
          onClick={() => {
            if (window.confirm('Are you sure you want to permanently delete your account?')) {
              deleteAcctMut.mutate();
            }
          }}
        >
          Delete My Account
        </Button>
      </Card>
    </div>
  );
};
