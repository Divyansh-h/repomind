import { ArrowRight, GitBranch, History, LayoutDashboard } from "lucide-react";
import { Link } from "react-router-dom";

export function LandingNavbar() {
  return (
    <header className="sticky top-0 z-40 border-b border-zinc-800/80 bg-zinc-950/80 backdrop-blur-md">
      <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3.5 sm:px-6 lg:px-8">
        <Link to="/" className="group flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-gradient-to-br from-indigo-500/25 to-violet-500/20 text-indigo-400 ring-1 ring-indigo-500/40 transition-transform duration-200 group-hover:scale-105">
            <GitBranch className="h-4.5 w-4.5" />
          </div>
          <div className="flex items-baseline gap-2">
            <span className="text-base font-semibold tracking-tight text-zinc-100">
              RepoMind
            </span>
            <span className="hidden rounded-full border border-zinc-800 bg-zinc-900 px-2 py-0.5 text-[10px] font-medium text-zinc-400 sm:inline-block">
              AI Code Intelligence
            </span>
          </div>
        </Link>

        <nav
          aria-label="Primary"
          className="hidden items-center gap-7 text-sm font-medium text-zinc-400 md:flex"
        >
          <a
            href="#features"
            className="transition-colors hover:text-zinc-100"
          >
            Features
          </a>
          <a
            href="#how-it-works"
            className="transition-colors hover:text-zinc-100"
          >
            How It Works
          </a>
          <a
            href="#tech-stack"
            className="transition-colors hover:text-zinc-100"
          >
            Tech Stack
          </a>
        </nav>

        <div className="flex items-center gap-2.5">
          <Link
            to="/history"
            className="hidden items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900/70 px-3 py-1.5 text-xs font-medium text-zinc-300 transition-colors hover:border-zinc-700 hover:bg-zinc-900 hover:text-zinc-100 sm:inline-flex"
          >
            <History className="h-3.5 w-3.5 text-zinc-400" />
            History
          </Link>
          <Link
            to="/dashboard"
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-1.5 text-xs font-medium text-white shadow-sm shadow-indigo-500/20 transition-all hover:bg-indigo-500"
          >
            <LayoutDashboard className="h-3.5 w-3.5" />
            Workspace
            <ArrowRight className="h-3 w-3 opacity-80" />
          </Link>
        </div>
      </div>
    </header>
  );
}
