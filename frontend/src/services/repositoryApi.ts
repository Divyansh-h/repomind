import type {
  ArchitectureAnalysisData,
  BugAnalysisData,
  DependencyAnalysisData,
  DocumentationRequestPayload,
  DocumentationResponseData,
  IngestionJobStatus,
  IngestionStage,
  RepositoryAnalysisRecord,
  RepositoryMetadata,
  TreeFileItem,
} from "../types/repomind";

const RAW_API_BASE_URL = import.meta.env.VITE_API_BASE_URL as string | undefined;
const API_BASE_URL =
  RAW_API_BASE_URL !== undefined
    ? RAW_API_BASE_URL.replace(/\/+$/, "")
    : "http://localhost:8000";

interface APIEnvelope<T> {
  success: boolean;
  message?: string;
  data?: T;
  error?: {
    code?: string;
    message?: string;
    details?: unknown;
  };
}

interface BackendStructureSummary {
  default_branch: string;
  total_directories: number;
  directories: string[];
  important_files: string[];
  processed_file_paths: string[];
  tree_truncated?: boolean;
}

interface BackendAnalyzeData {
  status: "completed" | "partial";
  normalized_url: string;
  metadata: RepositoryMetadata;
  total_files: number;
  processed_files: number;
  skipped_files: number;
  languages: Record<string, number>;
  structure: BackendStructureSummary;
  statistics?: {
    duration_ms?: number;
    loader_stats?: { duration_ms?: number };
  };
}

export interface BackendTreeData {
  owner: string;
  repository: string;
  default_branch: string;
  sha: string;
  truncated: boolean;
  github_truncated: boolean;
  total_files: number;
  total_directories: number;
  excluded_count: number;
  languages: Record<string, number>;
  important_files: string[];
  files: TreeFileItem[];
  directories: Array<{ path: string; name: string }>;
}

function extractApiErrorMessage(payload: unknown, fallback: string): string {
  if (payload && typeof payload === "object") {
    const record = payload as Record<string, unknown>;
    if (
      record.error &&
      typeof record.error === "object" &&
      typeof (record.error as Record<string, unknown>).message === "string"
    ) {
      return (record.error as Record<string, unknown>).message as string;
    }
    if (typeof record.detail === "string") {
      return record.detail;
    }
    if (typeof record.message === "string") {
      return record.message;
    }
  }
  return fallback;
}

async function fetchJson<T>(
  path: string,
  init?: RequestInit,
  timeoutMs = 12000
): Promise<T> {
  const controller = new AbortController();
  const timeoutId = window.setTimeout(() => controller.abort(), timeoutMs);

  try {
    const response = await fetch(`${API_BASE_URL}${path}`, {
      ...init,
      signal: controller.signal,
    });

    const payload = (await response.json().catch(() => null)) as
      | APIEnvelope<T>
      | null;

    if (!response.ok || !payload?.success || payload.data === undefined) {
      throw new Error(
        extractApiErrorMessage(
          payload,
          `Request to ${path} failed with status ${response.status}.`
        )
      );
    }

    return payload.data;
  } finally {
    window.clearTimeout(timeoutId);
  }
}

export async function fetchRepositoryMetadata(
  owner: string,
  repo: string
): Promise<RepositoryMetadata> {
  return fetchJson<RepositoryMetadata>(
    `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}`
  );
}

export async function fetchRepositoryTree(
  owner: string,
  repo: string
): Promise<BackendTreeData> {
  return fetchJson<BackendTreeData>(
    `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/tree`
  );
}

export interface RepositoryFileContent {
  owner: string;
  repository: string;
  branch: string;
  path: string;
  directory: string;
  name: string;
  extension: string | null;
  language: string | null;
  size: number;
  content: string;
}

export async function fetchRepositoryFileContent(
  owner: string,
  repo: string,
  path: string,
  branch?: string
): Promise<RepositoryFileContent> {
  const params = new URLSearchParams({ path });
  if (branch) {
    params.set("branch", branch);
  }
  return fetchJson<RepositoryFileContent>(
    `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/file?${params.toString()}`
  );
}

export async function fetchArchitectureAnalysis(
  owner: string,
  repo: string
): Promise<ArchitectureAnalysisData> {
  return fetchJson<ArchitectureAnalysisData>(
    `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/architecture`,
    undefined,
    30000
  );
}

export async function fetchBugAnalysis(
  owner: string,
  repo: string
): Promise<BugAnalysisData> {
  return fetchJson<BugAnalysisData>(
    `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/bugs`,
    undefined,
    30000
  );
}

export async function fetchDependencyAnalysis(
  owner: string,
  repo: string
): Promise<DependencyAnalysisData> {
  return fetchJson<DependencyAnalysisData>(
    `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/dependencies`,
    undefined,
    30000
  );
}

export async function generateRepositoryDocumentation(
  owner: string,
  repo: string,
  payload: DocumentationRequestPayload
): Promise<DocumentationResponseData> {
  return fetchJson<DocumentationResponseData>(
    `/api/repositories/${encodeURIComponent(owner)}/${encodeURIComponent(repo)}/documentation`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    },
    30000
  );
}

export async function startBackgroundIngestion(
  githubUrl: string,
  reindex = false
): Promise<IngestionJobStatus> {
  return fetchJson<IngestionJobStatus>(
    "/api/repositories/ingest",
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ github_url: githubUrl, reindex }),
    },
    10000
  );
}

export async function fetchJobStatus(jobId: string): Promise<IngestionJobStatus> {
  return fetchJson<IngestionJobStatus>(
    `/api/jobs/${encodeURIComponent(jobId)}`,
    undefined,
    10000
  );
}

export async function retryIngestionJob(jobId: string): Promise<IngestionJobStatus> {
  return fetchJson<IngestionJobStatus>(
    `/api/jobs/${encodeURIComponent(jobId)}/retry`,
    { method: "POST" },
    10000
  );
}

function mapTreePathsFallback(paths: string[], importantFiles: string[]): TreeFileItem[] {
  const importantSet = new Set(importantFiles);
  return paths.map((path) => {
    const name = path.split("/").pop() ?? path;
    const dotIdx = name.lastIndexOf(".");
    const extension = dotIdx > 0 ? name.slice(dotIdx) : null;
    return {
      path,
      name,
      extension,
      size: 0,
      language: null,
      is_important: importantSet.has(path) || importantSet.has(name),
    };
  });
}

function mapAnalyzeDataToRecord(
  data: BackendAnalyzeData,
  treeData: BackendTreeData | null
): RepositoryAnalysisRecord {
  const meta = data.metadata;
  const fullName = meta.full_name;
  const languages =
    Object.keys(data.languages ?? {}).length > 0
      ? data.languages
      : meta.languages ?? {};

  const files: TreeFileItem[] =
    treeData?.files && treeData.files.length > 0
      ? treeData.files
      : mapTreePathsFallback(
        data.structure?.processed_file_paths ?? [],
        data.structure?.important_files ?? []
      );

  const directories: string[] =
    treeData?.directories && treeData.directories.length > 0
      ? treeData.directories.map((d) => d.path)
      : data.structure?.directories ?? [];

  const totalDuration = Math.round(data.statistics?.duration_ms ?? 0);
  const loaderDuration = Math.round(data.statistics?.loader_stats?.duration_ms ?? 0);

  const stages: IngestionStage[] = [
    { stage: "validation", status: "completed", duration_ms: 4 },
    { stage: "extraction", status: "completed", duration_ms: Math.max(0, totalDuration - loaderDuration) },
    { stage: "downloading", status: "completed", duration_ms: loaderDuration },
  ];

  return {
    id: fullName,
    normalized_url: data.normalized_url,
    status: data.status,
    analyzed_at: new Date().toISOString(),
    metadata: {
      ...meta,
      languages,
    },
    total_files: data.total_files,
    processed_files: data.processed_files,
    skipped_files: data.skipped_files,
    total_chunks: 0,
    indexed_vectors: 0,
    important_files:
      treeData?.important_files?.length
        ? treeData.important_files
        : data.structure?.important_files ?? [],
    directories,
    files,
    stages,
    architecture_summary: meta.description
      ? `${meta.description} (${data.processed_files} processed of ${data.total_files} repository files across ${directories.length} directories).`
      : `Indexed ${fullName} with ${data.processed_files} processed files out of ${data.total_files} total files across ${directories.length} directories.`,
    major_components: [],
  };
}

/**
 * Validates and analyzes a GitHub repository via the RepoMind FastAPI backend,
 * then fetches the repository file tree so the dashboard displays live metadata and structure.
 * Returns `null` only when the backend server is unreachable so offline UI previews still work.
 */
export async function validateAndAnalyzeRepository(
  githubUrl: string
): Promise<RepositoryAnalysisRecord | null> {
  try {
    await fetchJson<unknown>(
      "/api/repositories/validate",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: githubUrl }),
      },
      5000
    );

    const analyzeData = await fetchJson<BackendAnalyzeData>(
      "/api/repositories/analyze",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ github_url: githubUrl }),
      },
      30000
    );

    const [owner, repo] = analyzeData.metadata.full_name.split("/");
    let treeData: BackendTreeData | null = null;
    if (owner && repo) {
      try {
        treeData = await fetchRepositoryTree(owner, repo);
      } catch {
        // Fallback to structure.processed_file_paths from /analyze if /tree fails
        treeData = null;
      }
    }

    return mapAnalyzeDataToRecord(analyzeData, treeData);
  } catch (err) {
    if (
      err instanceof TypeError ||
      (err instanceof DOMException && err.name === "AbortError")
    ) {
      return null;
    }
    throw err;
  }
}

export function isNetworkOfflineError(err: unknown): boolean {
  return (
    err instanceof TypeError ||
    (err instanceof DOMException && err.name === "AbortError")
  );
}
