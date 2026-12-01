export type QueryCategory =
  | "CODE_QA"
  | "ARCHITECTURE"
  | "BUG_ANALYSIS"
  | "DEPENDENCY_ANALYSIS"
  | "DOCUMENTATION"
  | "GENERAL";

export interface RepositoryOwner {
  login: string;
  avatar_url?: string;
  html_url?: string;
  type?: string;
}

export interface RepositoryMetadata {
  owner: RepositoryOwner;
  name: string;
  full_name: string;
  description: string | null;
  html_url: string;
  default_branch: string;
  language: string | null;
  languages: Record<string, number>;
  stars: number;
  forks: number;
  open_issues: number;
  created_at: string;
  updated_at: string;
}

export interface TreeFileItem {
  path: string;
  name: string;
  extension: string | null;
  size: number;
  language: string | null;
  is_important: boolean;
  preview_content?: string;
}

export interface IngestionStage {
  stage: string;
  status: "completed" | "partial" | "skipped";
  duration_ms: number;
}

export interface RepositoryAnalysisRecord {
  id: string;
  normalized_url: string;
  status: "completed" | "partial";
  analyzed_at: string;
  metadata: RepositoryMetadata;
  total_files: number;
  processed_files: number;
  skipped_files: number;
  total_chunks: number;
  indexed_vectors: number;
  important_files: string[];
  directories: string[];
  files: TreeFileItem[];
  stages: IngestionStage[];
  architecture_summary: string;
  major_components: Array<{
    name: string;
    layer: string;
    responsibility: string;
    file_paths: string[];
  }>;
}

export interface CitationReference {
  chunk_id: string;
  file_path: string;
  language?: string | null;
  start_line?: number | null;
  end_line?: number | null;
  symbol_name?: string | null;
  cited_in_answer: boolean;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  timestamp: string;
  category?: QueryCategory;
  verification_status?: "verified" | "needs_revision" | "fallback_applied";
  citations?: CitationReference[];
  isStreaming?: boolean;
}

export type ChatStreamEvent =
  | { type: "status"; stage: string; message: string }
  | { type: "delta"; content: string }
  | {
    type: "done";
    repository_id: string;
    conversation_id: string;
    category: QueryCategory;
    verification_status: "verified" | "needs_revision" | "fallback_applied";
    citations: CitationReference[];
    answer: string;
  }
  | { type: "error"; code: string; message: string };

export interface ChatConversation {
  id: string;
  repositoryId: string;
  title: string;
  createdAt: string;
  updatedAt: string;
  messages: ChatMessage[];
}

export interface ChatRequestPayload {
  repository_id: string;
  conversation_id: string;
  question: string;
  branch?: string;
}

export interface ChatResponseData {
  repository_id: string;
  conversation_id: string;
  question: string;
  answer: string;
  category: QueryCategory;
  verification_status: "verified" | "needs_revision" | "fallback_applied";
  citations: CitationReference[];
  metadata?: Record<string, unknown>;
}

export interface ArchitectureComponentItem {
  name: string;
  layer: string;
  responsibility: string;
  file_paths: string[];
}

export interface ArchitectureAnalysisData {
  owner: string;
  repository: string;
  architecture_overview: string;
  major_components: ArchitectureComponentItem[];
  important_file_references: string[];
  execution_flow: string;
  architectural_observations: string[];
  entry_points: string[];
  detected_layers: string[];
  dependencies_summary: string[];
  citations: CitationReference[];
  duration_ms?: number;
}

export type BugSeverity = "critical" | "high" | "medium" | "low" | "info";

export interface BugFindingItem {
  title: string;
  description: string;
  severity: BugSeverity;
  category: string;
  confidence: "confirmed" | "possible_risk";
  affected_file: string;
  start_line?: number | null;
  end_line?: number | null;
  evidence: string;
  suggested_fix: string;
}

export interface BugAnalysisData {
  owner: string;
  repository: string;
  summary: string;
  disclaimer: string;
  findings: BugFindingItem[];
  confirmed_count: number;
  possible_risk_count: number;
  insufficient_context: boolean;
  citations: CitationReference[];
  duration_ms?: number;
}

export interface DependencyItem {
  name: string;
  version?: string | null;
  ecosystem: string;
  source_file: string;
  is_dev: boolean;
  is_framework: boolean;
  category: string;
  purpose?: string | null;
}

export interface DuplicateDependencyItem {
  name: string;
  occurrences: string[];
  versions: string[];
}

export interface DependencyAnalysisData {
  owner: string;
  repository: string;
  manifest_files: string[];
  total_dependencies: number;
  direct_count: number;
  dev_count: number;
  dependencies: DependencyItem[];
  major_frameworks: DependencyItem[];
  grouped_by_category: Record<string, string[]>;
  duplicates: DuplicateDependencyItem[];
  outdated_check_available: boolean;
  outdated_note: string;
  citations: CitationReference[];
  duration_ms?: number;
}

export interface DocParameterItem {
  name: string;
  type_hint?: string | null;
  description: string;
}

export interface DocumentationReportData {
  owner: string;
  repository: string;
  target_name: string;
  overview: string;
  parameters: DocParameterItem[];
  return_value: string;
  internal_logic: string;
  exceptions_and_side_effects: string[];
  usage_example: string;
  source_references: string[];
  citations: CitationReference[];
  insufficient_context: boolean;
  duration_ms?: number;
}

export interface DocumentationRequestPayload {
  file_path?: string;
  target?: string;
  question?: string;
}

export interface DocumentationResponseData {
  report: DocumentationReportData;
  markdown: string;
}

export type IngestionJobState = "queued" | "processing" | "completed" | "failed";

export interface IngestionJobStatus {
  job_id: string;
  repository_id: string;
  normalized_url: string;
  branch: string;
  status: IngestionJobState;
  progress_percent: number;
  current_stage: string;
  attempt: number;
  max_retries: number;
  total_files: number;
  processed_files: number;
  total_chunks: number;
  indexed_vectors: number;
  error_message?: string | null;
  created_at: string;
  started_at?: string | null;
  completed_at?: string | null;
}
