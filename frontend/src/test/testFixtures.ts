import { useRepoStore } from "../store/useRepoStore";
import type { RepositoryAnalysisRecord } from "../types/repomind";

export function makeSampleRepo(
  overrides: Partial<RepositoryAnalysisRecord> = {}
): RepositoryAnalysisRecord {
  return {
    id: "acme/repomind",
    normalized_url: "https://github.com/acme/repomind",
    status: "completed",
    analyzed_at: "2026-12-01T10:00:00Z",
    metadata: {
      owner: {
        login: "acme",
        html_url: "https://github.com/acme",
        type: "Organization",
      },
      name: "repomind",
      full_name: "acme/repomind",
      description: "AI codebase intelligence platform.",
      html_url: "https://github.com/acme/repomind",
      default_branch: "main",
      language: "Python",
      languages: { Python: 42000, TypeScript: 18000 },
      stars: 1540,
      forks: 210,
      open_issues: 12,
      created_at: "2025-01-01T00:00:00Z",
      updated_at: "2026-12-01T09:00:00Z",
    },
    total_files: 48,
    processed_files: 36,
    skipped_files: 12,
    total_chunks: 120,
    indexed_vectors: 120,
    important_files: ["README.md", "pyproject.toml"],
    directories: ["app", "app/auth", "tests"],
    files: [
      {
        path: "app/main.py",
        name: "main.py",
        extension: ".py",
        size: 1240,
        language: "Python",
        is_important: false,
      },
      {
        path: "app/auth/jwt.py",
        name: "jwt.py",
        extension: ".py",
        size: 890,
        language: "Python",
        is_important: false,
      },
      {
        path: "README.md",
        name: "README.md",
        extension: ".md",
        size: 2048,
        language: "Markdown",
        is_important: true,
      },
    ],
    stages: [{ stage: "validation", status: "completed", duration_ms: 3 }],
    architecture_summary: "Modular FastAPI backend with RAG pipeline.",
    major_components: [
      {
        name: "API Router",
        layer: "api",
        responsibility: "HTTP request routing",
        file_paths: ["app/main.py"],
      },
    ],
    ...overrides,
  };
}

export function resetRepoStore(repo?: RepositoryAnalysisRecord) {
  useRepoStore.setState({
    repositories: repo ? [repo] : [],
    activeRepoId: repo ? repo.id : null,
    selectedFilePath: repo?.files[0]?.path ?? null,
    conversationsByRepo: {},
    activeConversationIdByRepo: {},
    isAnalyzing: false,
    isDashboardLoading: false,
    isChatLoading: false,
    activeIngestionJob: null,
    streamingStatus: null,
    streamingAbortController: null,
    error: null,
    dashboardError: null,
    dataSource: repo ? { [repo.id]: "api" } : {},
  });
}
