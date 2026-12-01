import {
  Code2,
  ExternalLink,
  FolderTree,
  GitBranch,
  GitFork,
  MessageSquareCode,
  RefreshCw,
  Star,
  User,
} from "lucide-react";
import { Link } from "react-router-dom";
import type { RepositoryAnalysisRecord } from "../../types/repomind";
import { Badge } from "../ui/Badge";

interface RepoHeaderCardProps {
  repo: RepositoryAnalysisRecord;
  dataSource: "api" | "mock";
  isRefreshing: boolean;
  onRefresh: () => void;
}

export function RepoHeaderCard({
  repo,
  dataSource,
  isRefreshing,
  onRefresh,
}: RepoHeaderCardProps) {
  const { metadata } = repo;

  return (
    <div className="flex flex-col justify-between gap-5 rounded-xl border border-zinc-800/80 bg-zinc-900/45 p-5 sm:flex-row sm:items-start">
      <div className="min-w-0 space-y-3">
        <div className="flex flex-wrap items-center gap-2.5">
          <h1 className="font-mono text-2xl font-bold tracking-tight text-white">
            {metadata.name}
          </h1>
          <Badge variant={repo.status === "completed" ? "success" : "warning"}>
            {repo.status}
          </Badge>
          <Badge variant={dataSource === "api" ? "info" : "default"}>
            {dataSource === "api" ? "Live API" : "Preview"}
          </Badge>
        </div>

        <p className="max-w-2xl text-sm leading-relaxed text-zinc-300">
          {metadata.description || "No repository description provided."}
        </p>

        <div className="flex flex-wrap items-center gap-x-5 gap-y-2 text-xs text-zinc-400">
          <a
            href={metadata.owner.html_url || `https://github.com/${metadata.owner.login}`}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1.5 text-zinc-200 transition-colors hover:text-indigo-300"
          >
            {metadata.owner.avatar_url ? (
              <img
                src={metadata.owner.avatar_url}
                alt={metadata.owner.login}
                className="h-4 w-4 rounded-full ring-1 ring-zinc-700"
              />
            ) : (
              <User className="h-3.5 w-3.5 text-zinc-400" />
            )}
            <span className="font-medium">{metadata.owner.login}</span>
          </a>

          <span className="inline-flex items-center gap-1.5">
            <Star className="h-3.5 w-3.5 text-amber-400" />
            <span className="font-mono text-zinc-200">
              {metadata.stars.toLocaleString()}
            </span>
            <span>stars</span>
          </span>

          <span className="inline-flex items-center gap-1.5">
            <GitFork className="h-3.5 w-3.5 text-zinc-400" />
            <span className="font-mono text-zinc-200">
              {metadata.forks.toLocaleString()}
            </span>
            <span>forks</span>
          </span>

          <span className="inline-flex items-center gap-1.5">
            <Code2 className="h-3.5 w-3.5 text-indigo-400" />
            <span className="text-zinc-200">
              {metadata.language || "Unspecified"}
            </span>
          </span>

          <span className="inline-flex items-center gap-1.5">
            <GitBranch className="h-3.5 w-3.5 text-emerald-400" />
            <span className="font-mono text-zinc-200">
              {metadata.default_branch}
            </span>
          </span>

          <a
            href={metadata.html_url}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-indigo-400 transition-colors hover:text-indigo-300"
          >
            <span>GitHub</span>
            <ExternalLink className="h-3 w-3" />
          </a>
        </div>
      </div>

      <div className="flex shrink-0 flex-wrap gap-2">
        <button
          type="button"
          onClick={onRefresh}
          disabled={isRefreshing}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-2 text-xs font-medium text-zinc-200 transition-colors hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-60"
        >
          <RefreshCw className={`h-3.5 w-3.5 ${isRefreshing ? "animate-spin" : ""}`} />
          <span>{isRefreshing ? "Syncing..." : "Sync API"}</span>
        </button>
        <Link
          to="/explorer"
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3.5 py-2 text-xs font-medium text-zinc-200 transition-colors hover:bg-zinc-800"
        >
          <FolderTree className="h-3.5 w-3.5" />
          <span>Explore Files</span>
        </Link>
        <Link
          to="/chat"
          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white transition-colors hover:bg-indigo-500"
        >
          <MessageSquareCode className="h-3.5 w-3.5" />
          <span>Ask AI</span>
        </Link>
      </div>
    </div>
  );
}
