import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ExternalLink, Search, Trash2 } from "lucide-react";
import { Badge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { EmptyState } from "../components/ui/States";
import { useRepoStore } from "../store/useRepoStore";

export function HistoryPage() {
  const repositories = useRepoStore((s) => s.repositories);
  const activeRepoId = useRepoStore((s) => s.activeRepoId);
  const setActiveRepo = useRepoStore((s) => s.setActiveRepo);
  const removeFromHistory = useRepoStore((s) => s.removeFromHistory);
  const [filter, setFilter] = useState("");
  const navigate = useNavigate();

  const filtered = repositories.filter((r) =>
    r.metadata.full_name.toLowerCase().includes(filter.trim().toLowerCase())
  );

  return (
    <div className="space-y-5">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-semibold text-white">Analysis History</h1>
          <p className="text-xs text-zinc-400">
            Previously analyzed and indexed GitHub repositories.
          </p>
        </div>

        <div className="relative w-full sm:w-64">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-500" />
          <input
            type="text"
            value={filter}
            onChange={(e) => setFilter(e.target.value)}
            placeholder="Search repositories..."
            className="w-full rounded-lg border border-zinc-800 bg-zinc-900 py-2 pl-9 pr-3 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>
      </div>

      {filtered.length === 0 ? (
        <EmptyState
          title="No matching analysis records"
          description="Analyze a new GitHub repository or clear your search filter."
          action={
            <Link
              to="/"
              className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
            >
              Analyze Repository
            </Link>
          }
        />
      ) : (
        <Card className="overflow-hidden">
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-zinc-800 bg-zinc-950/60 text-xs uppercase text-zinc-500">
                <tr>
                  <th className="px-4 py-3 font-medium">Repository</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 font-medium">Files / Chunks</th>
                  <th className="px-4 py-3 font-medium">Analyzed</th>
                  <th className="px-4 py-3 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-800/70">
                {filtered.map((repo) => {
                  const isActive = repo.id === activeRepoId;
                  return (
                    <tr key={repo.id} className="hover:bg-zinc-900/40">
                      <td className="px-4 py-3">
                        <div className="flex items-center gap-2">
                          <span className="font-mono text-xs font-medium text-zinc-100">
                            {repo.metadata.full_name}
                          </span>
                          {isActive ? <Badge variant="info">active</Badge> : null}
                        </div>
                        <p className="mt-0.5 text-xs text-zinc-500">
                          {repo.metadata.language ?? "Unknown"} · {repo.metadata.default_branch}
                        </p>
                      </td>
                      <td className="px-4 py-3">
                        <Badge variant={repo.status === "completed" ? "success" : "warning"}>
                          {repo.status}
                        </Badge>
                      </td>
                      <td className="px-4 py-3 font-mono text-xs text-zinc-300">
                        {repo.processed_files} files · {repo.total_chunks} chunks
                      </td>
                      <td className="px-4 py-3 text-xs text-zinc-400">
                        {new Date(repo.analyzed_at).toLocaleString()}
                      </td>
                      <td className="px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => {
                              setActiveRepo(repo.id);
                              navigate("/dashboard");
                            }}
                            className="rounded-md border border-zinc-700 bg-zinc-900 px-2.5 py-1 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
                          >
                            Open
                          </button>
                          <a
                            href={repo.metadata.html_url}
                            target="_blank"
                            rel="noreferrer"
                            className="rounded-md p-1.5 text-zinc-400 hover:bg-zinc-800 hover:text-white"
                            aria-label={`Open ${repo.metadata.full_name} on GitHub`}
                          >
                            <ExternalLink className="h-3.5 w-3.5" />
                          </a>
                          <button
                            type="button"
                            onClick={() => removeFromHistory(repo.id)}
                            className="rounded-md p-1.5 text-zinc-400 hover:bg-rose-500/15 hover:text-rose-300"
                            aria-label={`Remove ${repo.metadata.full_name}`}
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </Card>
      )}
    </div>
  );
}
