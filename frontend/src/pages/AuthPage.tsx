import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useForm } from 'react-hook-form';
import { zodResolver } from '@hookform/resolvers/zod';
import { z } from 'zod';
import { toast } from 'sonner';
import { Shield } from 'lucide-react';
import { isSupabaseConfigured, supabase, supabaseConfigError } from '../services/supabase';
import { Button, Card } from '../components/ui/Primitives';

const authSchema = z.object({
  email: z.string().email('Enter a valid email address'),
  password: z.string().min(6, 'Password must be at least 6 characters').optional(),
  fullName: z.string().optional(),
});

type AuthFormValues = z.infer<typeof authSchema>;

export const AuthPage: React.FC<{ mode: 'login' | 'register' | 'reset' }> = ({ mode }) => {
  const navigate = useNavigate();
  const [submitting, setSubmitting] = useState(false);
  const [infoMessage, setInfoMessage] = useState<string | null>(null);
  const [errorDetail, setErrorDetail] = useState<string | null>(null);

  const {
    register,
    handleSubmit,
    formState: { errors },
  } = useForm<AuthFormValues>({ resolver: zodResolver(authSchema) });

  const onSubmit = async (values: AuthFormValues) => {
    if (!supabase || !isSupabaseConfigured) {
      toast.error(supabaseConfigError || 'Supabase credentials (VITE_SUPABASE_URL / VITE_SUPABASE_ANON_KEY) are not configured.');
      return;
    }

    setSubmitting(true);
    setInfoMessage(null);
    setErrorDetail(null);
    try {
      if (mode === 'login') {
        const { error } = await supabase.auth.signInWithPassword({
          email: values.email,
          password: values.password || '',
        });
        if (error) throw error;
        toast.success('Signed in successfully');
        navigate('/dashboard');
      } else if (mode === 'register') {
        const { data, error } = await supabase.auth.signUp({
          email: values.email,
          password: values.password || '',
          options: {
            data: { full_name: values.fullName || values.email.split('@')[0] },
            emailRedirectTo: `${window.location.origin}/login`,
          },
        });
        if (error) throw error;
        if (data.session) {
          toast.success('Account created and signed in');
          navigate('/dashboard');
        } else {
          setInfoMessage('Verification email sent. Please check your inbox and verify your email before signing in.');
          toast.success('Registration submitted — check email for verification.');
        }
      } else {
        const { error } = await supabase.auth.resetPasswordForEmail(values.email, {
          redirectTo: `${window.location.origin}/login`,
        });
        if (error) throw error;
        setInfoMessage('Password reset email dispatched if an account exists for that address.');
      }
    } catch (err: any) {
      const msg = err?.message || 'Authentication error';
      if (/invalid path/i.test(msg)) {
        setErrorDetail(
          `${msg}. Verify that VITE_SUPABASE_URL is set strictly to your root Project URL (https://<project-ref>.supabase.co) without /rest/v1, /auth/v1, or trailing paths, and redeploy Vercel after updating env vars.`
        );
      } else {
        setErrorDetail(msg);
      }
      toast.error(msg);
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-50 dark:bg-[#080D19] px-4">
      <Card className="w-full max-w-md space-y-6">
        <div className="flex items-center gap-2.5">
          <div className="h-9 w-9 rounded-lg bg-[#7C3AED] flex items-center justify-center">
            <Shield className="h-5 w-5 text-white" />
          </div>
          <div>
            <h1 className="text-lg font-bold">
              {mode === 'login' ? 'Sign in to AEGIS AI' : mode === 'register' ? 'Create AEGIS AI Account' : 'Reset Password'}
            </h1>
            <p className="text-xs text-slate-500 dark:text-[#94A3B8]">
              Authenticated via Supabase Auth
            </p>
          </div>
        </div>

        {!isSupabaseConfigured && (
          <div className="rounded-lg border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-700 dark:text-amber-300">
            {supabaseConfigError || (
              <>
                Frontend environment variables <code>VITE_SUPABASE_URL</code> and <code>VITE_SUPABASE_ANON_KEY</code> are not set yet.
              </>
            )}
          </div>
        )}

        {errorDetail && (
          <div className="rounded-lg border border-red-500/40 bg-red-500/10 p-3 text-xs text-red-600 dark:text-red-300">
            {errorDetail}
          </div>
        )}

        {infoMessage && (
          <div className="rounded-lg border border-teal-500/40 bg-teal-500/10 p-3 text-xs text-teal-700 dark:text-teal-300">
            {infoMessage}
          </div>
        )}

        <form onSubmit={handleSubmit(onSubmit)} className="space-y-4">
          {mode === 'register' && (
            <div>
              <label className="block text-xs font-medium mb-1">Full Name</label>
              <input
                {...register('fullName')}
                placeholder="Dr. A. Researcher"
                className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249] focus:outline-none focus:ring-2 focus:ring-[#7C3AED]"
              />
            </div>
          )}

          <div>
            <label className="block text-xs font-medium mb-1">Email Address</label>
            <input
              type="email"
              {...register('email')}
              placeholder="you@organization.org"
              className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249] focus:outline-none focus:ring-2 focus:ring-[#7C3AED]"
            />
            {errors.email && <p className="text-xs text-red-400 mt-1">{errors.email.message}</p>}
          </div>

          {mode !== 'reset' && (
            <div>
              <label className="block text-xs font-medium mb-1">Password</label>
              <input
                type="password"
                {...register('password')}
                placeholder="••••••••"
                className="w-full px-3 py-2 rounded-lg text-sm bg-white dark:bg-[#080D19] border border-slate-300 dark:border-[#253249] focus:outline-none focus:ring-2 focus:ring-[#7C3AED]"
              />
              {errors.password && <p className="text-xs text-red-400 mt-1">{errors.password.message}</p>}
            </div>
          )}

          <Button type="submit" className="w-full" disabled={submitting}>
            {submitting
              ? 'Please wait...'
              : mode === 'login'
              ? 'Sign In'
              : mode === 'register'
              ? 'Create Account'
              : 'Send Reset Link'}
          </Button>
        </form>

        <div className="flex items-center justify-between text-xs text-slate-500 dark:text-[#94A3B8]">
          {mode === 'login' ? (
            <>
              <Link to="/register" className="text-[#7C3AED] hover:underline">Create an account</Link>
              <Link to="/reset-password" className="hover:underline">Forgot password?</Link>
            </>
          ) : (
            <Link to="/login" className="text-[#7C3AED] hover:underline">Back to Sign In</Link>
          )}
        </div>
      </Card>
    </div>
  );
};
