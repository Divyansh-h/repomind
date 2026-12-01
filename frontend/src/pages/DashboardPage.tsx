import { useEffect, useRef } from "react";
import { CheckCircle2, Database, Loader2, RefreshCw } from "lucide-react";
import { Link } from "react-router-dom";
import { DashboardSkeleton } from "../components/dashboard/DashboardSkeleton";
import { LanguageDistributionCard } from "../components/dashboard/LanguageDistributionCard";
import { RepoHeaderCard } from "../components/dashboard/RepoHeaderCard";
import { RepoMetricsGrid } from "../components/dashboard/RepoMetricsGrid";
import { RepositoryStructureCard } from "../components/dashboard/RepositoryStructureCard";
import { Badge } from "../components/ui/Badge";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/Card";
import { EmptyState, ErrorBanner } from "../components/ui/States";
import { useRepoStore } from "../store/useRepoStore";

export function DashboardPage() {
  const repo = useRepoStore((s) => s.getActiveRepo());
  const isAnalyzing = useRepoStore((s) => s.isAnalyzing);
  const isDashboardLoading = useRepoStore((s) => s.isDashboardLoading);
  const dashboardError = useRepoStore((s) => s.dashboardError);
  const clearDashboardError = useRepoStore((s) => s.clearDashboardError);
  const refreshActiveRepository = useRepoStore((s) => s.refreshActiveRepository);
  const startBackgroundIndexing = useRepoStore((s) => s.startBackgroundIndexing);
  const retryActiveIngestionJob = useRepoStore((s) => s.retryActiveIngestionJob);
  const activeIngestionJob = useRepoStore((s) => s.activeIngestionJob);
  const setSelectedFilePath = useRepoStore((s) => s.setSelectedFilePath);
  const dataSourceMap = useRepoStore((s) => s.dataSource);

  const syncedRepoIdsRef = useRef<Set<string>>(new Set());

  const activeDataSource = repo ? dataSourceMap[repo.id] ?? "mock" : "mock";

  useEffect(() => {
    if (!repo) return;
    if (activeDataSource === "api") return;
    if (syncedRepoIdsRef.current.has(repo.id)) return;

    syncedRepoIdsRef.current.add(repo.id);
    void refreshActiveRepository();
  }, [repo, activeDataSource, refreshActiveRepository]);

  if (isAnalyzing || (isDashboardLoading && activeDataSource !== "api")) {
    return <DashboardSkeleton />;
  }

  if (!repo) {
    return (
      <EmptyState
        title="No repository analyzed yet"
        description="Submit a GitHub repository URL on the home page to inspect its metadata, file tree, and language distribution."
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

  return (
    <div className="space-y-6">
      {dashboardError ? (
        <ErrorBanner message={dashboardError} onDismiss={clearDashboardError} />
      ) : null}

      <RepoHeaderCard
        repo={repo}
        dataSource={activeDataSource}
        isRefreshing={isDashboardLoading}
        onRefresh={() => void refreshActiveRepository()}
      />

      {/* Background Ingestion & Indexing Progress */}
      <Card className="bg-zinc-900/50">
        <CardContent className="flex flex-col justify-between gap-4 p-4 sm:flex-row sm:items-center">
          <div className="min-w-0 flex-1 space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <Database className="h-4 w-4 text-indigo-400" />
              <span className="text-xs font-semibold text-zinc-100">
                Vector Index Status
              </span>
              {activeIngestionJob &&
              activeIngestionJob.repository_id === repo.id ? (
                <Badge
                  variant={
                    activeIngestionJob.status === "completed"
                      ? "success"
                      : activeIngestionJob.status === "failed"
                        ? "danger"
                        : "info"
                  }
                >
                  {activeIngestionJob.status}
                </Badge>
              ) : (
                <Badge variant={repo.indexed_vectors > 0 ? "success" : "default"}>
                  {repo.indexed_vectors > 0
                    ? `${repo.indexed_vectors} vectors indexed`
                    : "Not yet indexed"}
                </Badge>
              )}
            </div>

            {activeIngestionJob &&
            activeIngestionJob.repository_id === repo.id ? (
              <div className="space-y-1.5">
                <div className="flex items-center justify-between text-[11px] text-zinc-400">
                  <span className="inline-flex items-center gap-1.5 font-mono">
                    {(activeIngestionJob.status === "queued" ||
                      activeIngestionJob.status === "processing") && (
                      <Loader2 className="h-3 w-3 animate-spin text-indigo-400" />
                    )}
                    {activeIngestionJob.current_stage} (attempt{" "}
                    {activeIngestionJob.attempt})
                  </span>
                  <span className="font-mono">
                    {activeIngestionJob.progress_percent}%
                  </span>
                </div>
                <div className="h-1.5 w-full overflow-hidden rounded-full bg-zinc-800">
                  <div
                    className={`h-full transition-all duration-300 ${
                      activeIngestionJob.status === "failed"
                        ? "bg-rose-500"
                        : activeIngestionJob.status === "completed"
                          ? "bg-emerald-500"
                          : "bg-indigo-500"
                    }`}
                    style={{ width: `${activeIngestionJob.progress_percent}%` }}
                  />
                </div>
                {activeIngestionJob.error_message ? (
                  <p className="text-xs text-rose-300">
                    {activeIngestionJob.error_message}
                  </p>
                ) : null}
              </div>
            ) : (
              <p className="text-xs text-zinc-400">
                Run background ingestion to chunk source files and build the ChromaDB
                vector index without blocking the UI.
              </p>
            )}
          </div>

          <div className="flex shrink-0 items-center gap-2">
            {activeIngestionJob?.status === "failed" &&
            activeIngestionJob.repository_id === repo.id ? (
              <button
                type="button"
                onClick={() => void retryActiveIngestionJob()}
                className="inline-flex items-center gap-1.5 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/25"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                <span>Retry Job</span>
              </button>
            ) : (
              <button
                type="button"
                disabled={
                  activeIngestionJob?.repository_id === repo.id &&
                  (activeIngestionJob.status === "queued" ||
                    activeIngestionJob.status === "processing")
                }
                onClick={() =>
                  void startBackgroundIndexing(repo.indexed_vectors > 0)
                }
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white transition-colors hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Database className="h-3.5 w-3.5" />
                <span>
                  {repo.indexed_vectors > 0
                    ? "Re-index in Background"
                    : "Index in Background"}
                </span>
              </button>
            )}
          </div>
        </CardContent>
      </Card>

      <RepoMetricsGrid repo={repo} />

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="lg:col-span-2">
          <RepositoryStructureCard
            directories={repo.directories}
            importantFiles={repo.important_files}
            files={repo.files}
            onSelectFile={setSelectedFilePath}
          />
        </div>

        <div className="space-y-6">
          <LanguageDistributionCard languages={repo.metadata.languages} />

          {repo.stages.length > 0 ? (
            <Card className="bg-zinc-900/50">
              <CardHeader>
                <CardTitle>Ingestion Pipeline</CardTitle>
              </CardHeader>
              <CardContent className="space-y-2">
                {repo.stages.map((st) => (
                  <div
                    key={st.stage}
                    className="flex items-center justify-between text-xs"
                  >
                    <span className="inline-flex items-center gap-1.5 capitalize text-zinc-300">
                      <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400" />
                      {st.stage}
                    </span>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-zinc-500">
                        {st.duration_ms} ms
                      </span>
                      <Badge
                        variant={st.status === "completed" ? "success" : "warning"}
                      >
                        {st.status}
                      </Badge>
                    </div>
                  </div>
                ))}
              </CardContent>
            </Card>
          ) : null}
        </div>
      </div>
    </div>
  );
}
