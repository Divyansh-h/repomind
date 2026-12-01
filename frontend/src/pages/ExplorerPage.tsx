import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { GitBranch, RefreshCw, Search, X } from "lucide-react";
import { Link } from "react-router-dom";
import { CodeViewerPane } from "../components/explorer/CodeViewerPane";
import { FileTreeSidebar } from "../components/explorer/FileTreeSidebar";
import { Badge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { EmptyState, ErrorBanner, LoadingSkeleton } from "../components/ui/States";
import {
  fetchRepositoryFileContent,
  isNetworkOfflineError,
} from "../services/repositoryApi";
import { useRepoStore } from "../store/useRepoStore";

export function ExplorerPage() {
  const repo = useRepoStore((s) => s.getActiveRepo());
  const selectedFilePath = useRepoStore((s) => s.selectedFilePath);
  const setSelectedFilePath = useRepoStore((s) => s.setSelectedFilePath);
  const isDashboardLoading = useRepoStore((s) => s.isDashboardLoading);
  const dashboardError = useRepoStore((s) => s.dashboardError);
  const clearDashboardError = useRepoStore((s) => s.clearDashboardError);
  const refreshActiveRepository = useRepoStore((s) => s.refreshActiveRepository);
  const dataSourceMap = useRepoStore((s) => s.dataSource);

  const [query, setQuery] = useState("");
  const [contentCache, setContentCache] = useState<Record<string, string>>({});
  const [isFileLoading, setIsFileLoading] = useState(false);
  const [fileError, setFileError] = useState<string | null>(null);

  const syncedRepoIdsRef = useRef<Set<string>>(new Set());
  const activeDataSource = repo ? dataSourceMap[repo.id] ?? "mock" : "mock";

  useEffect(() => {
    if (!repo) return;
    if (activeDataSource === "api") return;
    if (syncedRepoIdsRef.current.has(repo.id)) return;

    syncedRepoIdsRef.current.add(repo.id);
    void refreshActiveRepository();
  }, [repo, activeDataSource, refreshActiveRepository]);

  const filteredFiles = useMemo(() => {
    if (!repo) return [];
    const q = query.trim().toLowerCase();
    if (!q) return repo.files;
    return repo.files.filter(
      (f) =>
        f.path.toLowerCase().includes(q) ||
        f.name.toLowerCase().includes(q) ||
        (f.language ?? "").toLowerCase().includes(q)
    );
  }, [repo, query]);

  const activeFile = useMemo(() => {
    if (!repo) return null;
    if (selectedFilePath) {
      const exact = repo.files.find((f) => f.path === selectedFilePath);
      if (exact) return exact;
    }
    return filteredFiles[0] ?? repo.files[0] ?? null;
  }, [repo, selectedFilePath, filteredFiles]);

  const cacheKey =
    repo && activeFile
      ? `${repo.id}:${repo.metadata.default_branch}:${activeFile.path}`
      : null;

  const loadSelectedFile = useCallback(async () => {
    if (!repo || !activeFile || !cacheKey) return;
    if (cacheKey in contentCache) {
      setFileError(null);
      return;
    }

    const [owner, repoName] = repo.metadata.full_name.split("/");
    if (!owner || !repoName) return;

    setIsFileLoading(true);
    setFileError(null);

    try {
      const doc = await fetchRepositoryFileContent(
        owner,
        repoName,
        activeFile.path,
        repo.metadata.default_branch
      );
      setContentCache((prev) => ({ ...prev, [cacheKey]: doc.content }));
    } catch (err) {
      if (isNetworkOfflineError(err) && activeFile.preview_content !== undefined) {
        setContentCache((prev) => ({
          ...prev,
          [cacheKey]: activeFile.preview_content ?? "",
        }));
      } else {
        setFileError(
          isNetworkOfflineError(err)
            ? "FastAPI backend is unreachable. Start the backend server to load file contents."
            : err instanceof Error
              ? err.message
              : "Failed to load file content from backend."
        );
      }
    } finally {
      setIsFileLoading(false);
    }
  }, [repo, activeFile, cacheKey, contentCache]);

  useEffect(() => {
    void loadSelectedFile();
  }, [loadSelectedFile]);

  if (!repo) {
    return (
      <EmptyState
        title="No repository selected"
        description="Analyze a GitHub repository first to browse its hierarchical file tree and source code."
        action={
          <Link
            to="/"
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white hover:bg-indigo-500"
          >
            Go to Home
          </Link>
        }
      />
    );
  }

  const activeContent = cacheKey ? (contentCache[cacheKey] ?? null) : null;

  return (
    <div className="space-y-4">
      {/* Header preserving repository context */}
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div className="space-y-1">
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold text-white">Repository Explorer</h1>
            <Badge variant="default" className="font-mono">
              {repo.metadata.full_name}
            </Badge>
            <Badge variant="info" className="gap-1 font-mono">
              <GitBranch className="h-3 w-3" />
              {repo.metadata.default_branch}
            </Badge>
          </div>
          <p className="text-xs text-zinc-400">
            Showing {filteredFiles.length.toLocaleString()} of{" "}
            {repo.files.length.toLocaleString()} tree files
          </p>
        </div>

        <div className="flex items-center gap-2">
          <div className="relative w-full sm:w-72">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-zinc-500" />
            <input
              type="text"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search files or language..."
              className="w-full rounded-lg border border-zinc-800 bg-zinc-900 py-1.5 pl-8 pr-7 text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
            />
            {query ? (
              <button
                type="button"
                onClick={() => setQuery("")}
                aria-label="Clear search"
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded p-0.5 text-zinc-500 hover:text-zinc-200"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            ) : null}
          </div>
          <button
            type="button"
            onClick={() => void refreshActiveRepository()}
            disabled={isDashboardLoading}
            title="Refresh file tree from backend"
            className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-2.5 py-1.5 text-xs font-medium text-zinc-300 hover:bg-zinc-800 hover:text-white disabled:opacity-60"
          >
            <RefreshCw
              className={`h-3.5 w-3.5 ${isDashboardLoading ? "animate-spin" : ""}`}
            />
            <span className="hidden sm:inline">Sync</span>
          </button>
        </div>
      </div>

      {dashboardError ? (
        <ErrorBanner message={dashboardError} onDismiss={clearDashboardError} />
      ) : null}

      {isDashboardLoading && repo.files.length === 0 ? (
        <LoadingSkeleton rows={6} />
      ) : (
        <Card className="overflow-hidden border-zinc-800/90 bg-zinc-950">
          <div className="grid min-h-[560px] lg:h-[calc(100vh-13.5rem)] lg:grid-cols-12">
            {/* Hierarchical Tree Sidebar */}
            <aside className="border-b border-zinc-800/80 bg-zinc-900/40 lg:col-span-4 lg:border-b-0 lg:border-r xl:col-span-3">
              <FileTreeSidebar
                files={filteredFiles}
                selectedFilePath={activeFile?.path ?? null}
                searchQuery={query}
                onSelectFile={(file) => setSelectedFilePath(file.path)}
              />
            </aside>

            {/* Syntax-Highlighted Code Viewer */}
            <section className="min-w-0 lg:col-span-8 xl:col-span-9">
              <CodeViewerPane
                file={activeFile}
                content={activeContent}
                isLoading={isFileLoading}
                error={fileError}
                onRetry={() => void loadSelectedFile()}
              />
            </section>
          </div>
        </Card>
      )}
    </div>
  );
}
