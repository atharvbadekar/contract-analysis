/// <reference types="vite/client" />

interface ImportMetaEnv {
  VITE_APP_NAME: string;
  VITE_API_BASE_URL: string;
  VITE_SUPABASE_URL: string;
  VITE_SUPABASE_ANON_KEY: string;
}

interface ImportMeta {
  readonly env: ImportMetaEnv;
}
