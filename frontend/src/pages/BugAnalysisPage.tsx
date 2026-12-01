import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Bug,
  ExternalLink,
  FileCode2,
  GitBranch,
  Info,
  RefreshCw,
  ShieldAlert,
  Wrench,
} from "lucide-react";
import { Link, useNavigate } from "react-router-dom";
import { Badge } from "../components/ui/Badge";
import { Card, CardContent, CardHeader, CardTitle } from "../components/ui/Card";
import { EmptyState, ErrorBanner, LoadingSkeleton } from "../components/ui/States";
import {
  fetchBugAnalysis,
  isNetworkOfflineError,
} from "../services/repositoryApi";
import { useRepoStore } from "../store/useRepoStore";
import type { BugAnalysisData, BugSeverity } from "../types/repomind";

const SEVERITY_OPTIONS: Array<{ value: "all" | BugSeverity; label: string }> = [
  { value: "all", label: "All Severities" },
  { value: "critical", label: "Critical" },
  { value: "high", label: "High" },
  { value: "medium", label: "Medium" },
  { value: "low", label: "Low" },
  { value: "info", label: "Info" },
];

function severityBadgeVariant(
  severity: BugSeverity
): "danger" | "warning" | "info" | "default" {
  if (severity === "critical" || severity === "high") return "danger";
  if (severity === "medium") return "warning";
  if (severity === "low") return "info";
  return "default";
}

export function BugAnalysisPage() {
  const repo = useRepoStore((s) => s.getActiveRepo());
  const setSelectedFilePath = useRepoStore((s) => s.setSelectedFilePath);
  const navigate = useNavigate();

  const [report, setReport] = useState<BugAnalysisData | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [severityFilter, setSeverityFilter] = useState<"all" | BugSeverity>("all");

  const loadBugs = useCallback(async () => {
    if (!repo) return;
    const [owner, repoName] = repo.metadata.full_name.split("/");
    if (!owner || !repoName) return;

    setIsLoading(true);
    setError(null);

    try {
      const data = await fetchBugAnalysis(owner, repoName);
      setReport(data);
    } catch (err) {
      setReport(null);
      setError(
        isNetworkOfflineError(err)
          ? "FastAPI backend is unreachable. Start the backend server to run static AI-assisted bug analysis."
          : err instanceof Error
            ? err.message
            : "Failed to run bug analysis."
      );
    } finally {
      setIsLoading(false);
    }
  }, [repo]);

  useEffect(() => {
    void loadBugs();
  }, [loadBugs]);

  const handleOpenFile = (filePath: string) => {
    setSelectedFilePath(filePath);
    navigate("/explorer");
  };

  const filteredFindings = useMemo(() => {
    if (!report) return [];
    if (severityFilter === "all") return report.findings;
    return report.findings.filter((f) => f.severity === severityFilter);
  }, [report, severityFilter]);

  const severityCounts = useMemo(() => {
    const counts: Record<string, number> = {
      all: report?.findings.length ?? 0,
      critical: 0,
      high: 0,
      medium: 0,
      low: 0,
      info: 0,
    };
    for (const f of report?.findings ?? []) {
      counts[f.severity] = (counts[f.severity] ?? 0) + 1;
    }
    return counts;
  }, [report]);

  if (!repo) {
    return (
      <EmptyState
        title="No active repository"
        description="Analyze and index a GitHub repository first to run static AI-assisted bug and risk analysis."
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
          <h1 className="text-xl font-semibold text-white">Bug & Risk Analysis</h1>
          <Badge variant="info">Scanning retrieved code patterns...</Badge>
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
            <h1 className="text-xl font-semibold text-white">Bug & Risk Analysis</h1>
            <Badge variant="default" className="font-mono">
              {repo.metadata.full_name}
            </Badge>
            <Badge variant="info" className="gap-1 font-mono">
              <GitBranch className="h-3 w-3" />
              {repo.metadata.default_branch}
            </Badge>
          </div>
          <p className="mt-0.5 text-xs text-zinc-400">
            Static AI-assisted inspection for potential null references, missing error
            handling, unsafe inputs, resource leaks, and async/security risks.
          </p>
        </div>

        <button
          type="button"
          onClick={() => void loadBugs()}
          className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 transition-colors hover:bg-zinc-800"
        >
          <RefreshCw className="h-3.5 w-3.5" />
          <span>Re-scan</span>
        </button>
      </div>

      {error ? (
        <div className="space-y-3">
          <ErrorBanner message={error} onDismiss={() => setError(null)} />
          <button
            type="button"
            onClick={() => void loadBugs()}
            className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-medium text-white hover:bg-indigo-500"
          >
            <RefreshCw className="h-3.5 w-3.5" />
            <span>Retry Analysis</span>
          </button>
        </div>
      ) : null}

      {report ? (
        <>
          {/* Disclaimer Banner */}
          <div className="flex items-start gap-2.5 rounded-xl border border-amber-500/25 bg-amber-500/10 px-4 py-3 text-xs text-amber-200">
            <Info className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
            <span>{report.disclaimer}</span>
          </div>

          {/* Summary Metrics */}
          <div className="grid gap-4 sm:grid-cols-3">
            <Card className="bg-zinc-900/50">
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-400">Total Findings</p>
                <p className="mt-1.5 font-mono text-2xl font-bold text-white">
                  {report.findings.length}
                </p>
              </CardContent>
            </Card>
            <Card className="bg-zinc-900/50">
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-400">Confirmed Issues</p>
                <p className="mt-1.5 font-mono text-2xl font-bold text-rose-400">
                  {report.confirmed_count}
                </p>
              </CardContent>
            </Card>
            <Card className="bg-zinc-900/50">
              <CardContent className="p-4">
                <p className="text-xs font-medium text-zinc-400">Possible Risks</p>
                <p className="mt-1.5 font-mono text-2xl font-bold text-amber-300">
                  {report.possible_risk_count}
                </p>
              </CardContent>
            </Card>
          </div>

          {/* Severity Filters */}
          <div className="flex flex-wrap items-center gap-2">
            {SEVERITY_OPTIONS.map((opt) => {
              const active = severityFilter === opt.value;
              const count = severityCounts[opt.value] ?? 0;
              return (
                <button
                  key={opt.value}
                  type="button"
                  onClick={() => setSeverityFilter(opt.value)}
                  className={`inline-flex items-center gap-1.5 rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors ${
                    active
                      ? "border-indigo-500/50 bg-indigo-500/15 text-indigo-100"
                      : "border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                  }`}
                >
                  <span>{opt.label}</span>
                  <span className="font-mono text-[11px] text-zinc-500">{count}</span>
                </button>
              );
            })}
          </div>

          {/* Findings List */}
          {filteredFindings.length === 0 ? (
            <EmptyState
              icon={<Bug className="h-5 w-5" />}
              title={
                report.findings.length === 0
                  ? "No suspicious patterns detected"
                  : `No ${severityFilter} findings`
              }
              description={
                report.findings.length === 0
                  ? report.summary ||
                    "No potential issues were identified in the retrieved source code."
                  : "Try selecting another severity filter to view all detected findings."
              }
            />
          ) : (
            <div className="space-y-4">
              {filteredFindings.map((finding, idx) => {
                const lineLabel =
                  finding.start_line != null
                    ? finding.end_line != null &&
                      finding.end_line !== finding.start_line
                      ? `Lines ${finding.start_line}–${finding.end_line}`
                      : `Line ${finding.start_line}`
                    : null;

                return (
                  <Card key={`${finding.title}-${idx}`} className="bg-zinc-900/50">
                    <CardHeader className="pb-3">
                      <div className="flex flex-wrap items-start justify-between gap-2">
                        <div className="flex items-start gap-2.5">
                          <ShieldAlert className="mt-0.5 h-4 w-4 shrink-0 text-amber-400" />
                          <div>
                            <CardTitle className="text-sm">{finding.title}</CardTitle>
                            <p className="mt-1 text-xs text-zinc-400">
                              {finding.description}
                            </p>
                          </div>
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge variant={severityBadgeVariant(finding.severity)}>
                            {finding.severity.toUpperCase()}
                          </Badge>
                          <Badge
                            variant={
                              finding.confidence === "confirmed"
                                ? "danger"
                                : "warning"
                            }
                          >
                            {finding.confidence === "confirmed" ? (
                              <>
                                <AlertTriangle className="h-3 w-3" />
                                Confirmed
                              </>
                            ) : (
                              "Possible Risk"
                            )}
                          </Badge>
                        </div>
                      </div>
                    </CardHeader>

                    <CardContent className="space-y-3 pt-0">
                      {/* Affected File & Line Numbers */}
                      <div className="flex flex-wrap items-center gap-2">
                        <button
                          type="button"
                          onClick={() => handleOpenFile(finding.affected_file)}
                          className="inline-flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-950 px-2.5 py-1 font-mono text-xs text-indigo-300 transition-colors hover:border-indigo-500/40 hover:text-indigo-200"
                        >
                          <FileCode2 className="h-3.5 w-3.5" />
                          <span>{finding.affected_file}</span>
                          {lineLabel ? (
                            <span className="text-zinc-500">({lineLabel})</span>
                          ) : null}
                          <ExternalLink className="h-3 w-3 text-zinc-500" />
                        </button>
                        <Badge variant="default">{finding.category}</Badge>
                      </div>

                      {/* Evidence */}
                      <div>
                        <p className="mb-1 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
                          Evidence
                        </p>
                        <pre className="overflow-x-auto rounded-lg border border-zinc-800 bg-zinc-950 p-3 font-mono text-xs text-zinc-300">
                          {finding.evidence}
                        </pre>
                      </div>

                      {/* Suggested Fix */}
                      <div className="rounded-lg border border-emerald-500/20 bg-emerald-500/5 p-3">
                        <p className="flex items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-emerald-400">
                          <Wrench className="h-3 w-3" />
                          Suggested Fix
                        </p>
                        <p className="mt-1 text-xs leading-relaxed text-zinc-300">
                          {finding.suggested_fix}
                        </p>
                      </div>
                    </CardContent>
                  </Card>
                );
              })}
            </div>
          )}
        </>
      ) : null}
    </div>
  );
}
