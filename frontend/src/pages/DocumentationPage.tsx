import { useMemo, useState, type FormEvent } from "react";
import {
  BookOpen,
  Check,
  Copy,
  ExternalLink,
  FileCode2,
  GitBranch,
  Loader2,
  Sparkles,
} from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { MarkdownRenderer } from "../components/chat/MarkdownRenderer";
import { Badge } from "../components/ui/Badge";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/Card";
import { EmptyState, ErrorBanner, LoadingSkeleton } from "../components/ui/States";
import {
  generateRepositoryDocumentation,
  isNetworkOfflineError,
} from "../services/repositoryApi";
import { useRepoStore } from "../store/useRepoStore";
import type { DocumentationResponseData } from "../types/repomind";

export function DocumentationPage() {
  const repo = useRepoStore((s) => s.getActiveRepo());
  const setSelectedFilePath = useRepoStore((s) => s.setSelectedFilePath);
  const navigate = useNavigate();

  const [selectedFile, setSelectedFile] = useState<string>("");
  const [targetSymbol, setTargetSymbol] = useState<string>("");
  const [result, setResult] = useState<DocumentationResponseData | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedMarkdown, setCopiedMarkdown] = useState(false);

  const fileOptions = useMemo(() => {
    if (!repo) return [];
    return repo.files.slice(0, 200);
  }, [repo]);

  const effectiveFile = selectedFile || fileOptions[0]?.path || "";

  if (!repo) {
    return (
      <EmptyState
        title="No active repository"
        description="Analyze and index a GitHub repository first to generate Markdown documentation for its files, functions, and classes."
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

  const handleGenerate = async (e: FormEvent) => {
    e.preventDefault();
    if (isLoading) return;

    const [owner, repoName] = repo.metadata.full_name.split("/");
    if (!owner || !repoName) return;

    if (!effectiveFile && !targetSymbol.trim()) {
      setError("Select a file or enter a function/class name to document.");
      return;
    }

    setIsLoading(true);
    setError(null);

    try {
      const data = await generateRepositoryDocumentation(owner, repoName, {
        file_path: effectiveFile || undefined,
        target: targetSymbol.trim() || undefined,
      });
      setResult(data);
    } catch (err) {
      setError(
        isNetworkOfflineError(err)
          ? "FastAPI backend is unreachable. Start the backend server to generate documentation."
          : err instanceof Error
            ? err.message
            : "Failed to generate documentation."
      );
    } finally {
      setIsLoading(false);
    }
  };

  const handleCopyMarkdown = async () => {
    if (!result?.markdown) return;
    await navigator.clipboard.writeText(result.markdown);
    setCopiedMarkdown(true);
    window.setTimeout(() => setCopiedMarkdown(false), 1500);
  };

  const handleOpenFile = (filePath: string) => {
    setSelectedFilePath(filePath);
    navigate("/explorer");
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold text-white">
              Documentation Generator
            </h1>
            <Badge variant="default" className="font-mono">
              {repo.metadata.full_name}
            </Badge>
            <Badge variant="info" className="gap-1 font-mono">
              <GitBranch className="h-3 w-3" />
              {repo.metadata.default_branch}
            </Badge>
          </div>
          <p className="mt-0.5 text-xs text-zinc-400">
            Select a file and optional function or class to generate structured
            Markdown documentation with grounded usage examples and citations.
          </p>
        </div>
      </div>

      {/* Generator Form */}
      <Card className="bg-zinc-900/50">
        <CardHeader className="pb-3">
          <div className="flex items-center gap-2">
            <BookOpen className="h-4 w-4 text-indigo-400" />
            <CardTitle className="text-sm">Documentation Target</CardTitle>
          </div>
        </CardHeader>
        <CardContent>
          <form
            onSubmit={handleGenerate}
            className="grid gap-4 md:grid-cols-12 md:items-end"
          >
            <div className="space-y-1.5 md:col-span-5">
              <label
                htmlFor="doc-file-select"
                className="block text-xs font-medium text-zinc-400"
              >
                Repository File
              </label>
              <select
                id="doc-file-select"
                value={effectiveFile}
                onChange={(e) => setSelectedFile(e.target.value)}
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 focus:border-indigo-500 focus:outline-none"
              >
                {fileOptions.length === 0 ? (
                  <option value="">No files loaded</option>
                ) : (
                  fileOptions.map((file) => (
                    <option key={file.path} value={file.path}>
                      {file.path}
                    </option>
                  ))
                )}
              </select>
            </div>

            <div className="space-y-1.5 md:col-span-4">
              <label
                htmlFor="doc-target-symbol"
                className="block text-xs font-medium text-zinc-400"
              >
                Function or Class (optional)
              </label>
              <input
                id="doc-target-symbol"
                type="text"
                value={targetSymbol}
                onChange={(e) => setTargetSymbol(e.target.value)}
                placeholder="e.g., create_app, AuthService"
                className="w-full rounded-lg border border-zinc-800 bg-zinc-950 px-3 py-2 font-mono text-xs text-zinc-100 placeholder:text-zinc-500 focus:border-indigo-500 focus:outline-none"
              />
            </div>

            <div className="md:col-span-3">
              <button
                type="submit"
                disabled={isLoading || (!effectiveFile && !targetSymbol.trim())}
                className="inline-flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
              >
                {isLoading ? (
                  <>
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    <span>Generating...</span>
                  </>
                ) : (
                  <>
                    <Sparkles className="h-3.5 w-3.5" />
                    <span>Generate Docs</span>
                  </>
                )}
              </button>
            </div>
          </form>
        </CardContent>
      </Card>

      {error ? (
        <ErrorBanner message={error} onDismiss={() => setError(null)} />
      ) : null}

      {isLoading ? (
        <LoadingSkeleton rows={6} />
      ) : result ? (
        <div className="space-y-4">
          <Card className="bg-zinc-900/50">
            <CardHeader className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 pb-3">
              <div className="flex flex-wrap items-center gap-2">
                <CardTitle className="font-mono text-sm">
                  {result.report.target_name}
                </CardTitle>
                {result.report.insufficient_context ? (
                  <Badge variant="warning">Insufficient Context</Badge>
                ) : (
                  <Badge variant="success">Generated</Badge>
                )}
              </div>

              <button
                type="button"
                onClick={handleCopyMarkdown}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 transition-colors hover:bg-zinc-800"
              >
                {copiedMarkdown ? (
                  <>
                    <Check className="h-3.5 w-3.5 text-emerald-400" />
                    <span>Copied Markdown</span>
                  </>
                ) : (
                  <>
                    <Copy className="h-3.5 w-3.5" />
                    <span>Copy Markdown</span>
                  </>
                )}
              </button>
            </CardHeader>

            <CardContent className="pt-4">
              <MarkdownRenderer content={result.markdown} />
            </CardContent>
          </Card>

          {/* Source References */}
          {result.report.source_references.length > 0 ||
          result.report.citations.length > 0 ? (
            <Card className="bg-zinc-900/50">
              <CardHeader className="pb-2">
                <CardTitle className="text-sm">Source References</CardTitle>
              </CardHeader>
              <CardContent className="flex flex-wrap gap-2">
                {Array.from(
                  new Set([
                    ...result.report.source_references,
                    ...result.report.citations.map((c) => c.file_path),
                  ])
                ).map((fp) => (
                  <button
                    key={fp}
                    type="button"
                    onClick={() => handleOpenFile(fp)}
                    className="inline-flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-950 px-2.5 py-1 font-mono text-xs text-indigo-300 transition-colors hover:border-indigo-500/40 hover:text-indigo-200"
                  >
                    <FileCode2 className="h-3.5 w-3.5" />
                    <span>{fp}</span>
                    <ExternalLink className="h-3 w-3 text-zinc-500" />
                  </button>
                ))}
              </CardContent>
            </Card>
          ) : null}
        </div>
      ) : (
        <EmptyState
          icon={<BookOpen className="h-5 w-5" />}
          title="Ready to generate documentation"
          description="Choose a file and optional function or class above, then click Generate Docs."
        />
      )}
    </div>
  );
}
