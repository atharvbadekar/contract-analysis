import React from 'react';
import { AlertTriangle, CheckCircle2, HelpCircle, ShieldAlert, ShieldCheck } from 'lucide-react';
import type { SeverityLevel, VerificationStatus } from '../../types/api';

export function cn(...classes: Array<string | false | null | undefined>) {
  return classes.filter(Boolean).join(' ');
}

export const Button: React.FC<
  React.ButtonHTMLAttributes<HTMLButtonElement> & {
    variant?: 'primary' | 'secondary' | 'outline' | 'danger' | 'ghost';
    size?: 'sm' | 'md' | 'lg';
  }
> = ({ variant = 'primary', size = 'md', className, children, ...props }) => {
  const variants = {
    primary: 'bg-[#7C3AED] hover:bg-[#6D28D9] text-white shadow-sm',
    secondary: 'bg-[#14B8A6] hover:bg-[#0D9488] text-slate-950 font-semibold',
    outline:
      'border border-slate-300 dark:border-[#253249] bg-transparent hover:bg-slate-100 dark:hover:bg-[#182235] text-slate-900 dark:text-[#F8FAFC]',
    danger: 'bg-[#EF4444] hover:bg-red-600 text-white',
    ghost: 'bg-transparent hover:bg-slate-100 dark:hover:bg-[#182235] text-slate-700 dark:text-[#94A3B8]',
  };
  const sizes = {
    sm: 'px-2.5 py-1.5 text-xs',
    md: 'px-4 py-2 text-sm',
    lg: 'px-5 py-2.5 text-base',
  };
  return (
    <button
      className={cn(
        'inline-flex items-center justify-center gap-2 rounded-lg font-medium transition-colors focus:outline-none focus:ring-2 focus:ring-[#7C3AED]/60 disabled:opacity-50 disabled:pointer-events-none',
        variants[variant],
        sizes[size],
        className
      )}
      {...props}
    >
      {children}
    </button>
  );
};

export const Card: React.FC<{ className?: string; children: React.ReactNode }> = ({ className, children }) => (
  <div className={cn('aegis-card p-5', className)}>{children}</div>
);

export const Badge: React.FC<{ className?: string; children: React.ReactNode }> = ({ className, children }) => (
  <span
    className={cn(
      'inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium border',
      className
    )}
  >
    {children}
  </span>
);

export const SeverityBadge: React.FC<{ severity: SeverityLevel | string }> = ({ severity }) => {
  const map: Record<string, string> = {
    Critical: 'bg-red-500/15 text-red-400 border-red-500/30',
    High: 'bg-orange-500/15 text-orange-400 border-orange-500/30',
    Medium: 'bg-amber-500/15 text-amber-400 border-amber-500/30',
    Low: 'bg-blue-500/15 text-blue-400 border-blue-500/30',
    Informational: 'bg-slate-500/15 text-slate-400 border-slate-500/30',
  };
  return <Badge className={map[severity] || map.Informational}>{severity}</Badge>;
};

export const VerificationBadge: React.FC<{ status: VerificationStatus | string }> = ({ status }) => {
  const map: Record<string, { cls: string; label: string; Icon: any }> = {
    source_matched: { cls: 'bg-emerald-500/15 text-emerald-400 border-emerald-500/30', label: 'Source Matched', Icon: CheckCircle2 },
    semantically_supported: { cls: 'bg-teal-500/15 text-teal-400 border-teal-500/30', label: 'Semantically Supported', Icon: ShieldCheck },
    partially_supported: { cls: 'bg-amber-500/15 text-amber-400 border-amber-500/30', label: 'Partially Supported', Icon: AlertTriangle },
    conflicting_evidence: { cls: 'bg-red-500/15 text-red-400 border-red-500/30', label: 'Conflicting Evidence', Icon: ShieldAlert },
    insufficient_evidence: { cls: 'bg-slate-500/15 text-slate-400 border-slate-500/30', label: 'Insufficient Evidence', Icon: HelpCircle },
    human_review_required: { cls: 'bg-violet-500/15 text-violet-400 border-violet-500/30', label: 'Review Required', Icon: HelpCircle },
  };
  const cfg = map[status] || map.human_review_required;
  const Icon = cfg.Icon;
  return (
    <Badge className={cfg.cls}>
      <Icon className="h-3 w-3" />
      {cfg.label}
    </Badge>
  );
};

export const Skeleton: React.FC<{ className?: string }> = ({ className }) => (
  <div className={cn('animate-pulse rounded-md bg-slate-200 dark:bg-[#182235]', className)} />
);

export const EmptyState: React.FC<{
  icon: React.ReactNode;
  title: string;
  description: string;
  action?: React.ReactNode;
}> = ({ icon, title, description, action }) => (
  <div className="aegis-card flex flex-col items-center justify-center py-12 px-6 text-center">
    <div className="mb-3 rounded-xl bg-[#7C3AED]/10 p-3 text-[#7C3AED]">{icon}</div>
    <h3 className="text-base font-semibold">{title}</h3>
    <p className="mt-1 max-w-md text-sm text-slate-500 dark:text-[#94A3B8]">{description}</p>
    {action && <div className="mt-5">{action}</div>}
  </div>
);
