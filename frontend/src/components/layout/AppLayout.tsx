import { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import {
  BookOpen,
  Bot,
  Bug,
  FolderTree,
  GitBranch,
  History,
  LayoutDashboard,
  Menu,
  MessageSquareCode,
  Network,
  Package,
  X,
} from "lucide-react";
import { useRepoStore } from "../../store/useRepoStore";
import { Badge } from "../ui/Badge";

const NAV_ITEMS = [
  { to: "/dashboard", label: "Overview", icon: LayoutDashboard },
  { to: "/explorer", label: "Files", icon: FolderTree },
  { to: "/chat", label: "AI Chat", icon: MessageSquareCode },
  { to: "/architecture", label: "Architecture", icon: Network },
  { to: "/bugs", label: "Bug Analysis", icon: Bug },
  { to: "/dependencies", label: "Dependencies", icon: Package },
  { to: "/documentation", label: "Documentation", icon: BookOpen },
];

export function AppLayout() {
  const [mobileOpen, setMobileOpen] = useState(false);
  const activeRepo = useRepoStore((s) => s.getActiveRepo());
  const location = useLocation();

  const isNavItemActive = (to: string) => {
    const [path, query] = to.split("?");
    if (!query) {
      return location.pathname === path && !location.search;
    }
    return location.pathname === path && location.search === `?${query}`;
  };

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between">
      <div>
        <NavLink
          to="/"
          onClick={() => setMobileOpen(false)}
          className="flex items-center gap-2.5 border-b border-zinc-800/80 px-4 py-4 transition-colors hover:bg-zinc-900/50"
        >
          <div className="flex h-8 w-8 items-center justify-center rounded-lg border border-indigo-500/30 bg-indigo-500/15 text-indigo-400">
            <Bot className="h-4 w-4" />
          </div>
          <div>
            <p className="text-sm font-semibold tracking-tight text-white">RepoMind</p>
            <p className="text-[11px] text-zinc-400">AI Codebase Analyst</p>
          </div>
        </NavLink>

        <nav className="space-y-1 p-3" aria-label="Primary navigation">
          {NAV_ITEMS.map(({ to, label, icon: Icon }) => {
            const active = isNavItemActive(to);
            return (
              <NavLink
                key={to}
                to={to}
                onClick={() => setMobileOpen(false)}
                className={`flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                  active
                    ? "bg-zinc-800/90 text-white"
                    : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" />
                <span>{label}</span>
              </NavLink>
            );
          })}
        </nav>
      </div>

      <div className="space-y-2 border-t border-zinc-800/80 p-3">
        <NavLink
          to="/history"
          onClick={() => setMobileOpen(false)}
          className={({ isActive }) =>
            `flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
              isActive
                ? "bg-zinc-800/90 text-white"
                : "text-zinc-400 hover:bg-zinc-900 hover:text-zinc-200"
            }`
          }
        >
          <History className="h-3.5 w-3.5" />
          <span>Analysis History</span>
        </NavLink>
        {activeRepo ? (
          <div className="rounded-lg border border-zinc-800 bg-zinc-900/70 p-3">
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                Active Repo
              </span>
              <Badge variant={activeRepo.status === "completed" ? "success" : "warning"}>
                {activeRepo.status}
              </Badge>
            </div>
            <p className="mt-1.5 truncate font-mono text-xs font-medium text-zinc-200">
              {activeRepo.metadata.full_name}
            </p>
            <div className="mt-1.5 flex items-center gap-1.5 text-[11px] text-zinc-400">
              <GitBranch className="h-3 w-3" />
              <span>{activeRepo.metadata.default_branch}</span>
            </div>
          </div>
        ) : (
          <p className="px-2 text-xs text-zinc-500">No repository selected</p>
        )}
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-zinc-950 text-zinc-100">
      {/* Desktop Sidebar */}
      <aside className="hidden w-60 shrink-0 border-r border-zinc-800/80 bg-zinc-950 md:block">
        <div className="sticky top-0 h-screen">{sidebarContent}</div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen ? (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/70"
            onClick={() => setMobileOpen(false)}
          />
          <aside className="relative z-10 w-64 border-r border-zinc-800 bg-zinc-950">
            <button
              type="button"
              onClick={() => setMobileOpen(false)}
              className="absolute right-3 top-3.5 rounded-md p-1 text-zinc-400 hover:bg-zinc-800 hover:text-white"
              aria-label="Close navigation"
            >
              <X className="h-4 w-4" />
            </button>
            {sidebarContent}
          </aside>
        </div>
      ) : null}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between border-b border-zinc-800/80 bg-zinc-950/90 px-4 backdrop-blur md:px-6">
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileOpen(true)}
              className="rounded-md p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white md:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </button>
            <span className="text-xs font-medium text-zinc-400">
              {activeRepo ? (
                <span className="font-mono text-zinc-200">{activeRepo.metadata.full_name}</span>
              ) : (
                "Ready to analyze a GitHub repository"
              )}
            </span>
          </div>

          <div className="flex items-center gap-2">
            <Badge variant="info">Phase 4 Preview</Badge>
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 p-4 md:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}
