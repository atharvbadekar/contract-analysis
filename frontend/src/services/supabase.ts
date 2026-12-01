import { createClient, SupabaseClient } from '@supabase/supabase-js';

function cleanEnvValue(raw: unknown): string {
  if (typeof raw !== 'string') return '';
  return raw.trim().replace(/^["']|["']$/g, '').trim();
}

function normalizeSupabaseUrl(raw: string): { url: string; error: string | null } {
  const cleaned = cleanEnvValue(raw);
  if (!cleaned) {
    return { url: '', error: null };
  }
  if (cleaned.includes('your-supabase-url')) {
    return {
      url: '',
      error: 'VITE_SUPABASE_URL still contains the placeholder value. Replace it with your Supabase Project URL (https://<project-ref>.supabase.co).',
    };
  }

  let parsed: URL;
  try {
    parsed = new URL(cleaned);
  } catch {
    return {
      url: '',
      error: 'VITE_SUPABASE_URL is not a valid URL. Expected format: https://<project-ref>.supabase.co',
    };
  }

  if (parsed.hostname === 'supabase.com' && parsed.pathname.includes('/dashboard/project/')) {
    const match = parsed.pathname.match(/\/dashboard\/project\/([a-z0-9_-]+)/i);
    const refHint = match?.[1] ? `https://${match[1]}.supabase.co` : 'https://<project-ref>.supabase.co';
    return {
      url: '',
      error: `VITE_SUPABASE_URL points to the Supabase Dashboard instead of the API Project URL. Use ${refHint} from Project Settings -> Data API.`,
    };
  }

  // Strip accidental /rest/v1, /auth/v1, /storage/v1, or trailing paths on *.supabase.co
  const path = parsed.pathname.replace(/\/+$/, '');
  if (
    (parsed.hostname.endsWith('.supabase.co') || parsed.hostname.endsWith('.supabase.in')) &&
    path &&
    path !== '/'
  ) {
    return { url: parsed.origin, error: null };
  }
  if (/\/(rest|auth|storage|functions)\/v\d+$/i.test(path)) {
    return {
      url: `${parsed.origin}${path.replace(/\/(rest|auth|storage|functions)\/v\d+$/i, '')}`,
      error: null,
    };
  }

  return { url: `${parsed.origin}${path === '/' ? '' : path}`, error: null };
}

const rawUrl = import.meta.env.VITE_SUPABASE_URL;
const rawAnonKey = cleanEnvValue(import.meta.env.VITE_SUPABASE_ANON_KEY);
const normalized = normalizeSupabaseUrl(typeof rawUrl === 'string' ? rawUrl : '');

const supabaseUrl = normalized.url;
const supabaseAnonKey = rawAnonKey === 'your-anon-key' ? '' : rawAnonKey;

export const supabaseConfigError: string | null =
  normalized.error ||
  (rawAnonKey === 'your-anon-key'
    ? 'VITE_SUPABASE_ANON_KEY still contains the placeholder value.'
    : null);

export const isSupabaseConfigured = Boolean(supabaseUrl && supabaseAnonKey && !supabaseConfigError);

export const supabase: SupabaseClient | null = isSupabaseConfigured
  ? createClient(supabaseUrl, supabaseAnonKey, {
      auth: {
        persistSession: true,
        autoRefreshToken: true,
      },
    })
  : null;
