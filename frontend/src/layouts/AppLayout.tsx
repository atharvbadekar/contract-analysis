import React from 'react';
import { Link, NavLink, Outlet, useNavigate } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  BookOpen,
  Calendar,
  Cpu,
  FileCheck2,
  FileDiff,
  FolderOpen,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Settings,
  Shield,
  Sun,
  Upload,
} from 'lucide-react';
import { useAuth } from '../hooks/useAuth';
import { useUIStore } from '../stores/uiStore';
import { cn } from '../components/ui/Primitives';

const navItems = [
  { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
  { to: '/contracts', label: 'Contract Library', icon: FolderOpen },
  { to: '/upload', label: 'Upload Workspace', icon: Upload },
  { to: '/compare', label: 'Compare Versions', icon: FileDiff },
  { to: '/playbooks', label: 'Business Playbooks', icon: BookOpen },
  { to: '/obligations', label: 'Obligation Calendar', icon: Calendar },
  { to: '/research', label: 'Research & Eval', icon: BarChart3 },
  { to: '/models', label: 'AI Model Settings', icon: Cpu },
  { to: '/usage', label: 'API Usage & Quotas', icon: Activity },
  { to: '/settings', label: 'Settings & Privacy', icon: Settings },
];

export const AppLayout: React.FC = () => {
  const { user, signOut } = useAuth();
  const { theme, toggleTheme, sidebarCollapsed, toggleSidebar, coldStartActive } = useUIStore();
  const navigate = useNavigate();

  const handleSignOut = async () => {
    await signOut();
    navigate('/login');
  };

  return (
    <div className="min-h-screen flex bg-slate-50 dark:bg-[#080D19] text-slate-900 dark:text-[#F8FAFC]">
      {/* Sidebar */}
      <aside
        aria-label="Primary Navigation"
        className={cn(
          'flex flex-col border-r border-slate-200 dark:border-[#253249] bg-white dark:bg-[#0D1424] transition-all duration-200 shrink-0',
          sidebarCollapsed ? 'w-16' : 'w-64'
        )}
      >
        <div className="h-16 flex items-center justify-between px-4 border-b border-slate-200 dark:border-[#253249]">
          <Link to="/dashboard" className="flex items-center gap-2.5 overflow-hidden">
            <div className="h-8 w-8 rounded-lg bg-[#7C3AED] flex items-center justify-center shrink-0">
              <Shield className="h-4 w-4 text-white" />
            </div>
            {!sidebarCollapsed && (
              <div className="truncate">
                <div className="text-sm font-bold tracking-tight">AEGIS AI</div>
                <div className="text-[10px] text-slate-500 dark:text-[#94A3B8]">Cloud Contract Intelligence</div>
              </div>
            )}
          </Link>
          <button
            onClick={toggleSidebar}
            aria-label="Toggle sidebar"
            className="p-1.5 rounded-md hover:bg-slate-100 dark:hover:bg-[#182235] text-slate-500"
          >
            <Menu className="h-4 w-4" />
          </button>
        </div>

        <nav className="flex-1 py-4 px-2 space-y-1 overflow-y-auto">
          {navItems.map((item) => {
            const Icon = item.icon;
            return (
              <NavLink
                key={item.to}
                to={item.to}
                className={({ isActive }) =>
                  cn(
                    'flex items-center gap-3 px-3 py-2 rounded-lg text-sm font-medium transition-colors',
                    isActive
                      ? 'bg-[#7C3AED]/15 text-[#7C3AED] dark:text-violet-300 border border-[#7C3AED]/30'
                      : 'text-slate-600 dark:text-[#94A3B8] hover:bg-slate-100 dark:hover:bg-[#182235] hover:text-slate-900 dark:hover:text-[#F8FAFC]'
                  )
                }
              >
                <Icon className="h-4 w-4 shrink-0" />
                {!sidebarCollapsed && <span className="truncate">{item.label}</span>}
              </NavLink>
            );
          })}
        </nav>

        <div className="p-3 border-t border-slate-200 dark:border-[#253249] space-y-2">
          <button
            onClick={toggleTheme}
            className="w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm text-slate-600 dark:text-[#94A3B8] hover:bg-slate-100 dark:hover:bg-[#182235]"
          >
            {theme === 'dark' ? <Sun className="h-4 w-4 shrink-0" /> : <Moon className="h-4 w-4 shrink-0" />}
            {!sidebarCollapsed && <span>{theme === 'dark' ? 'Light Theme' : 'Dark Theme'}</span>}
          </button>

          {!sidebarCollapsed && user && (
            <div className="px-3 py-1.5 text-xs text-slate-500 dark:text-[#94A3B8] truncate">
              {user.email}
            </div>
          )}

          <button
            onClick={handleSignOut}
            className="w-full flex items-center gap-3 px-3 py-2 rounded-lg text-sm text-red-500 hover:bg-red-500/10"
          >
            <LogOut className="h-4 w-4 shrink-0" />
            {!sidebarCollapsed && <span>Sign Out</span>}
          </button>
        </div>
      </aside>

      {/* Main Content */}
      <div className="flex-1 flex flex-col min-w-0">
        {coldStartActive && (
          <div
            role="status"
            className="bg-amber-500/15 border-b border-amber-500/30 px-4 py-2 text-xs text-amber-300 flex items-center gap-2"
          >
            <FileCheck2 className="h-4 w-4 shrink-0 animate-pulse" />
            <span>Connecting to the analysis server. Free hosting may require a short startup delay.</span>
          </div>
        )}

        <main className="flex-1 p-4 md:p-6 max-w-[1600px] w-full mx-auto">
          <Outlet />
        </main>
      </div>
    </div>
  );
};
