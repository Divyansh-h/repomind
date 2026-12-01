import { GitBranch } from "lucide-react";
import { Link } from "react-router-dom";

export function LandingFooter() {
  return (
    <footer className="border-t border-zinc-800/80 bg-zinc-950/90">
      <div className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-6 px-4 py-8 sm:flex-row sm:items-center sm:px-6 lg:px-8">
        <div className="flex items-center gap-2.5">
          <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-indigo-500/15 text-indigo-400 ring-1 ring-indigo-500/30">
            <GitBranch className="h-4 w-4" />
          </div>
          <div>
            <div className="text-sm font-semibold text-zinc-100">RepoMind</div>
            <p className="text-xs text-zinc-500">
              AI-powered GitHub repository understanding with grounded citations.
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-5 text-xs text-zinc-400">
          <Link to="/dashboard" className="transition-colors hover:text-zinc-100">
            Dashboard
          </Link>
          <Link to="/explorer" className="transition-colors hover:text-zinc-100">
            Explorer
          </Link>
          <Link to="/chat" className="transition-colors hover:text-zinc-100">
            AI Chat
          </Link>
          <Link to="/history" className="transition-colors hover:text-zinc-100">
            History
          </Link>
        </div>
      </div>
    </footer>
  );
}
