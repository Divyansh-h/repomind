import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ExternalLink,
  FileCode2,
  GitBranch,
  Info,
  Package,
  RefreshCw,
  Search,
} from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/Card";
import { EmptyState, ErrorBanner, LoadingSkeleton } from "../components/ui/States";
import {
  fetchDependencyAnalysis,
  isNetworkOfflineError,
} from "../services/repositoryApi";
import { useRepoStore } from "../store/useRepoStore";
import type { DependencyAnalysisData, DependencyItem } from "../types/repomind";

function formatCategoryLabel(category: string): string {
  return category
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function isUncertainVersion(version?: string | null): boolean {
  if (!version) return true;
  const v = version.trim().toLowerCase();
  return v === "" || v === "*" || v === "latest" || v === "unspecified" || v === "unknown";
}

export function DependencyAnalysisPage() {
  const repo = useRepoStore((s) => s.getActiveRepo());
  const setSelectedFilePath = useRepoStore((s) => s.setSelectedFilePath);
  const navigate = useNavigate();

  const [report, setReport] = useState<DependencyAnalysisData | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [scopeFilter, setScopeFilter] = useState<"all" | "production" | "development">("all");
  const [searchQuery, setSearchQuery] = useState("");

  const loadDependencies = useCallback(async () => {
    if (!repo) return;
    const [owner, repoName] = repo.metadata.full_name.split("/");
    if (!owner || !repoName) return;

    setIsLoading(true);
    setError(null);

    try {
      const data = await fetchDependencyAnalysis(owner, repoName);
      setReport(data);
    } catch (err) {
      setReport(null);
      setError(
        isNetworkOfflineError(err)
          ? "FastAPI backend is unreachable. Start the backend server to inspect repository dependency manifests."
          : err instanceof Error
            ? err.message
            : "Failed to analyze repository dependencies."
      );
    } finally {
      setIsLoading(false);
    }
  }, [repo]);

  useEffect(() => {
    void loadDependencies();
  }, [loadDependencies]);

  const handleOpenFile = (filePath: string) => {
    setSelectedFilePath(filePath);
    navigate("/explorer");
  };

  const filteredDeps = useMemo(() => {
    if (!report) return [];
    const q = searchQuery.trim().toLowerCase();
    return report.dependencies.filter((dep) => {
      if (scopeFilter === "production" && dep.is_dev) return false;
      if (scopeFilter === "development" && !dep.is_dev) return false;
      if (
        q &&
        !dep.name.toLowerCase().includes(q) &&
        !dep.category.toLowerCase().includes(q) &&
        !(dep.purpose ?? "").toLowerCase().includes(q)
      ) {
        return false;
      }
      return true;
    });
  }, [report, scopeFilter, searchQuery]);

  const groupedEntries = useMemo(() => {
    const map = new Map<string, DependencyItem[]>();
    for (const dep of filteredDeps) {
      const cat = dep.category || "other";
      const list = map.get(cat) ?? [];
      list.push(dep);
      map.set(cat, list);
    }
    return Array.from(map.entries()).sort(([a], [b]) => a.localeCompare(b));
  }, [filteredDeps]);

  if (!repo) {
    return (
      <EmptyState
        title="No active repository"
        description="Analyze and index a GitHub repository first to inspect its dependencies."
        action={
          <Link
            to="/"
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
          >
            Analyze a Repository
          </Link>
        }
      />
    );
  }

  if (isLoading) {
    return (
      <div className="space-y-4">
        <div className="flex items-center justify-between">
          <h1 className="text-xl font-semibold text-white">Dependency Analysis</h1>
          <Badge variant="info">Extracting manifest dependencies...</Badge>
        </div>
        <LoadingSkeleton rows={5} />
      </div>
    );
  }

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold text-white">Dependency Analysis</h1>
            <Badge variant="default" className="font-mono">
              {repo.metadata.full_name}
            </Badge>
            <Badge variant="info" className="gap-1 font-mono">
              <GitBranch className="h-3 w-3" />
              {repo.metadata.default_branch}
            </Badge>
          </div>
          <p className="mt-0.5 text-xs text-zinc-400">
            Extracted directly from repository manifest files (`package.json`,
            `requirements.txt`, `pyproject.toml`, `go.mod`, `pom.xml`, `Cargo.toml`).
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadDependencies()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 transition-colors hover:bg-zinc-800"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Refresh</span>
        </button>
      </div>

      {error ? (
        <div className="space-y-3">
          <ErrorBanner message={error} onDismiss={() => setError(null)} />
          <button
            type="button"
            onClick={() => void loadDependencies()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Retry Analysis</span>
          </button>
        </div>
      ) : null}

      {report ? (
        <>
          {/* Summary Cards */}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <Card className="bg-zinc-900/50">
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-400">Total Dependencies</p>
                <p className="mt-1.5 font-mono text-2xl font-bold text-white">
                  {report.total_dependencies}
                </p>
              </CardContent>
            </Card>
            <Card className="bg-zinc-900/50">
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-400">Production / Direct</p>
                <p className="mt-1.5 font-mono text-2xl font-bold text-emerald-400">
                  {report.direct_count}
                </p>
              </CardContent>
            </Card>
            <Card className="bg-zinc-900/50">
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-400">Development</p>
                <p className="mt-1.5 font-mono text-2xl font-bold text-sky-400">
                  {report.dev_count}
                </p>
              </CardContent>
            </Card>
            <Card className="bg-zinc-900/50">
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-400">Manifests Found</p>
                <p className="mt-1.5 font-mono text-2xl font-bold text-indigo-400">
                  {report.manifest_files.length}
                </p>
              </CardContent>
            </Card>
          </div>

          {/* Outdated check note */}
          {report.outdated_note ? (
            <div className="flex items-start gap-2.5 rounded-xl border border-zinc-800 bg-zinc-900/60 px-4 py-3 text-xs text-zinc-400">
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-zinc-400" />
              <span>{report.outdated_note}</span>
            </div>
          ) : null}

          {/* Manifest Files */}
          {report.manifest_files.length > 0 ? (
            <div className="flex flex-wrap items-center gap-2">
              <span className="text-xs font-medium text-zinc-500">Manifests:</span>
              {report.manifest_files.map((mf) => (
                <button
                  key={mf}
                  type="button"
                  onClick={() => handleOpenFile(mf)}
                  className="inline-flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-950 px-2.5 py-1 font-mono text-[11px] text-indigo-300 transition-colors hover:border-indigo-500/40 hover:text-indigo-200"
                >
                  <FileCode2 className="h-3 w-3" />
                  <span>{mf}</span>
                  <ExternalLink className="h-2.5 w-2.5 text-zinc-500" />
                </button>
              ))}
            </div>
          ) : null}

          {/* Scope & Search Controls */}
          <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
            <div className="flex flex-wrap gap-2">
              {(
                [
                  { id: "all", label: `All (${report.total_dependencies})` },
                  { id: "production", label: `Production (${report.direct_count})` },
                  { id: "development", label: `Development (${report.dev_count})` },
                ] as const
              ).map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setScopeFilter(tab.id)}
                  className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
                    scopeFilter === tab.id
                      ? "border-indigo-500/50 bg-indigo-500/15 text-indigo-100"
                      : "border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            <div className="relative w-full sm:w-72">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                placeholder="Search dependency or category..."
                className="w-full rounded-lg border border-zinc-800 bg-zinc-900 py-1.5 pl-8 pr-3 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>
          </div>

          {/* Grouped Categories */}
          {groupedEntries.length === 0 ? (
            <EmptyState
              icon={<Package className="h-5 w-5" />}
              title="No dependencies found"
              description={
                report.manifest_files.length === 0
                  ? "No supported dependency manifest files were found in this repository."
                  : "No dependencies match the selected scope or search filter."
              }
            />
          ) : (
            <div className="space-y-5">
              {groupedEntries.map(([category, deps]) => (
                <Card key={category} className="bg-zinc-900/50">
                  <CardHeader className="pb-3">
                    <div className="flex items-center justify-between gap-2">
                      <CardTitle className="text-sm">
                        {formatCategoryLabel(category)}
                      </CardTitle>
                      <Badge variant="default">{deps.length}</Badge>
                    </div>
                  </CardHeader>
                  <CardContent className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                    {deps.map((dep) => {
                      const uncertain = isUncertainVersion(dep.version);
                      return (
                        <div
                          key={`${dep.source_file}:${dep.name}:${dep.is_dev ? "dev" : "prod"}`}
                          className="flex flex-col justify-between gap-3 rounded-lg border border-zinc-800/90 bg-zinc-950/70 p-3.5"
                        >
                          <div className="space-y-2">
                            <div className="flex flex-wrap items-center justify-between gap-1.5">
                              <span className="font-mono text-xs font-semibold text-zinc-100">
                                {dep.name}
                              </span>
                              <div className="flex items-center gap-1">
                                <Badge variant={dep.is_dev ? "info" : "success"}>
                                  {dep.is_dev ? "Dev" : "Prod"}
                                </Badge>
                                {dep.is_framework ? (
                                  <Badge variant="default">Framework</Badge>
                                ) : null}
                              </div>
                            </div>

                            <div className="flex flex-wrap items-center gap-1.5">
                              {uncertain ? (
                                <Badge variant="warning" className="gap-1">
                                  <AlertTriangle className="h-3 w-3" />
                                  {dep.version ? `${dep.version} (uncertain)` : "Version unspecified"}
                                </Badge>
                              ) : (
                                <span className="rounded bg-zinc-900 px-2 py-0.5 font-mono text-[11px] text-zinc-300">
                                  {dep.version}
                                </span>
                              )}
                              <span className="text-[11px] text-zinc-500">
                                {dep.ecosystem}
                              </span>
                            </div>

                            {dep.purpose ? (
                              <p className="text-xs leading-relaxed text-zinc-400">
                                {dep.purpose}
                              </p>
                            ) : null}
                          </div>

                          <button
                            type="button"
                            onClick={() => handleOpenFile(dep.source_file)}
                            className="inline-flex w-fit items-center gap-1 font-mono text-[11px] text-indigo-400 hover:text-indigo-300"
                          >
                            <FileCode2 className="h-3 w-3" />
                            <span>{dep.source_file}</span>
                            <ExternalLink className="h-2.5 w-2.5" />
                          </button>
                        </div>
                      );
                    })}
                  </CardContent>
                </Card>
              ))}
            </div>
          )}

          {/* Duplicates */}
          {report.duplicates.length > 0 ? (
            <Card className="border-amber-500/30 bg-zinc-900/50">
              <CardHeader>
                <CardTitle className="text-sm text-amber-300">
                  Duplicate Dependencies ({report.duplicates.length})
                </CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                {report.duplicates.map((dup) => (
                  <div
                    key={dup.name}
                    className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-950/70 px-3 py-2 text-xs"
                  >
                    <span className="font-mono font-medium text-zinc-100">
                      {dup.name}
                    </span>
                    <span className="font-mono text-[11px] text-zinc-400">
                      {dup.occurrences.join(", ")} ({dup.versions.join(" / ")})
                    </span>
                  </div>
                ))}
              </CardContent>
            </Card>
          ) : null}
        </>
      ) : null}
    </div>
  );
}
