import { create } from 'zustand';

interface UIState {
  theme: 'dark' | 'light';
  sidebarCollapsed: boolean;
  coldStartActive: boolean;
  toggleTheme: () => void;
  setTheme: (t: 'dark' | 'light') => void;
  toggleSidebar: () => void;
  setColdStartActive: (active: boolean) => void;
}

const getInitialTheme = (): 'dark' | 'light' => {
  if (typeof window !== 'undefined') {
    const saved = localStorage.getItem('aegis-theme');
    if (saved === 'light' || saved === 'dark') return saved;
  }
  return 'dark';
};

export const useUIStore = create<UIState>((set) => ({
  theme: getInitialTheme(),
  sidebarCollapsed: false,
  coldStartActive: false,
  toggleTheme: () =>
    set((s) => {
      const next = s.theme === 'dark' ? 'light' : 'dark';
      document.documentElement.classList.toggle('dark', next === 'dark');
      localStorage.setItem('aegis-theme', next);
      return { theme: next };
    }),
  setTheme: (t) =>
    set(() => {
      document.documentElement.classList.toggle('dark', t === 'dark');
      localStorage.setItem('aegis-theme', t);
      return { theme: t };
    }),
  toggleSidebar: () => set((s) => ({ sidebarCollapsed: !s.sidebarCollapsed })),
  setColdStartActive: (active) => set({ coldStartActive: active }),
}));
