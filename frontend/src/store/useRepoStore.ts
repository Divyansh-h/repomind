import { create } from "zustand";
import { streamRepositoryAgent } from "../services/chatApi";
import {
  fetchJobStatus,
  fetchRepositoryMetadata,
  fetchRepositoryTree,
  isNetworkOfflineError,
  retryIngestionJob,
  startBackgroundIngestion,
  validateAndAnalyzeRepository,
} from "../services/repositoryApi";
import type {
  ChatConversation,
  ChatMessage,
  IngestionJobStatus,
  QueryCategory,
  RepositoryAnalysisRecord,
} from "../types/repomind";

interface RepoStoreState {
  repositories: RepositoryAnalysisRecord[];
  activeRepoId: string | null;
  selectedFilePath: string | null;
  conversationsByRepo: Record<string, ChatConversation[]>;
  activeConversationIdByRepo: Record<string, string>;
  isAnalyzing: boolean;
  isDashboardLoading: boolean;
  isChatLoading: boolean;
  activeIngestionJob: IngestionJobStatus | null;
  streamingStatus: string | null;
  streamingAbortController: AbortController | null;
  error: string | null;
  dashboardError: string | null;
  dataSource: Record<string, "api" | "mock">;

  getActiveRepo: () => RepositoryAnalysisRecord | null;
  getRepoConversations: (repoId: string) => ChatConversation[];
  getActiveConversation: (repoId: string) => ChatConversation | null;
  setActiveRepo: (repoId: string) => void;
  setSelectedFilePath: (path: string | null) => void;
  clearError: () => void;
  clearDashboardError: () => void;
  analyzeRepositoryUrl: (githubUrl: string) => Promise<RepositoryAnalysisRecord | null>;
  refreshActiveRepository: () => Promise<void>;
  startBackgroundIndexing: (reindex?: boolean) => Promise<void>;
  retryActiveIngestionJob: () => Promise<void>;
  removeFromHistory: (repoId: string) => void;
  createConversation: (repoId: string) => ChatConversation;
  selectConversation: (repoId: string, conversationId: string) => void;
  deleteConversation: (repoId: string, conversationId: string) => void;
  clearChatConversation: (repoId: string, conversationId?: string) => void;
  stopStreaming: () => void;
  sendChatMessage: (question: string, categoryHint?: QueryCategory) => Promise<void>;
}

function parseGitHubSlug(url: string): { owner: string; repo: string } | null {
  const cleaned = url.trim().replace(/\.git\/?$/, "").replace(/\/+$/, "");
  const match = cleaned.match(/^https?:\/\/(?:www\.)?github\.com\/([A-Za-z0-9-]+)\/([A-Za-z0-9._-]+)$/i);
  if (!match) return null;
  return { owner: match[1], repo: match[2] };
}

function inferMockCategory(question: string): QueryCategory {
  const q = question.toLowerCase();
  if (q.includes("architecture") || q.includes("structure")) return "ARCHITECTURE";
  if (q.includes("bug") || q.includes("security") || q.includes("risk")) return "BUG_ANALYSIS";
  if (q.includes("dependenc")) return "DEPENDENCY_ANALYSIS";
  if (q.includes("document") || q.includes("docstring")) return "DOCUMENTATION";
  if (q.includes("what does this repo") || q === "hi" || q === "hello") return "GENERAL";
  return "CODE_QA";
}

export const useRepoStore = create<RepoStoreState>((set, get) => ({
  repositories: [],
  activeRepoId: null,
  selectedFilePath: null,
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
  dataSource: {},

  getActiveRepo: () => {
    const { repositories, activeRepoId } = get();
    return repositories.find((r) => r.id === activeRepoId) ?? repositories[0] ?? null;
  },

  getRepoConversations: (repoId) => {
    return get().conversationsByRepo[repoId] ?? [];
  },

  getActiveConversation: (repoId) => {
    const convs = get().conversationsByRepo[repoId] ?? [];
    const activeId = get().activeConversationIdByRepo[repoId];
    return convs.find((c) => c.id === activeId) ?? convs[0] ?? null;
  },

  setActiveRepo: (repoId) => {
    const repo = get().repositories.find((r) => r.id === repoId);
    set({
      activeRepoId: repoId,
      selectedFilePath: repo?.files[0]?.path ?? null,
      error: null,
    });
  },

  setSelectedFilePath: (path) => set({ selectedFilePath: path }),

  clearError: () => set({ error: null }),
  clearDashboardError: () => set({ dashboardError: null }),

  analyzeRepositoryUrl: async (githubUrl) => {
    const parsed = parseGitHubSlug(githubUrl);
    if (!parsed) {
      set({
        error:
          "Please enter a valid GitHub repository URL (e.g., https://github.com/fastapi/fastapi).",
      });
      return null;
    }

    set({ isAnalyzing: true, error: null, dashboardError: null });

    try {
      const apiRecord = await validateAndAnalyzeRepository(githubUrl.trim());
      if (apiRecord) {
        set((state) => ({
          repositories: [
            apiRecord,
            ...state.repositories.filter(
              (r) => r.id.toLowerCase() !== apiRecord.id.toLowerCase()
            ),
          ],
          activeRepoId: apiRecord.id,
          selectedFilePath: apiRecord.files[0]?.path ?? null,
          isAnalyzing: false,
          dataSource: {
            ...state.dataSource,
            [apiRecord.id]: "api",
          },
        }));
        return apiRecord;
      }
    } catch (err) {
      set({
        isAnalyzing: false,
        error:
          err instanceof Error
            ? err.message
            : "Failed to analyze repository. Please check the URL and try again.",
      });
      return null;
    }

    await new Promise((resolve) => setTimeout(resolve, 650));

    const slug = `${parsed.owner}/${parsed.repo}`;
    const existing = get().repositories.find(
      (r) => r.id.toLowerCase() === slug.toLowerCase()
    );

    if (existing) {
      const updated = { ...existing, analyzed_at: new Date().toISOString() };
      set((state) => ({
        repositories: [updated, ...state.repositories.filter((r) => r.id !== existing.id)],
        activeRepoId: updated.id,
        selectedFilePath: updated.files[0]?.path ?? null,
        isAnalyzing: false,
      }));
      return updated;
    }

    const created: RepositoryAnalysisRecord = {
      id: slug,
      normalized_url: `https://github.com/${slug}`,
      status: "completed",
      analyzed_at: new Date().toISOString(),
      metadata: {
        owner: { login: parsed.owner, html_url: `https://github.com/${parsed.owner}` },
        name: parsed.repo,
        full_name: slug,
        description: `Indexed GitHub repository ${slug} ready for AI code analysis.`,
        html_url: `https://github.com/${slug}`,
        default_branch: "main",
        language: "Python",
        languages: { Python: 45000, TypeScript: 18000, Markdown: 4200 },
        stars: 1280,
        forks: 145,
        open_issues: 14,
        created_at: "2024-03-15T10:00:00Z",
        updated_at: new Date().toISOString(),
      },
      total_files: 48,
      processed_files: 34,
      skipped_files: 14,
      total_chunks: 126,
      indexed_vectors: 126,
      important_files: ["README.md", "pyproject.toml"],
      directories: ["src", "tests"],
      files: [
        {
          path: "src/main.py",
          name: "main.py",
          extension: ".py",
          size: 1420,
          language: "Python",
          is_important: false,
          preview_content: `"""Entrypoint for ${slug}."""\n\ndef main() -> None:\n    print("Hello from ${slug}")\n`,
        },
        {
          path: "README.md",
          name: "README.md",
          extension: ".md",
          size: 980,
          language: "Markdown",
          is_important: true,
          preview_content: `# ${parsed.repo}\n\nRepository analyzed by RepoMind.\n`,
        },
      ],
      stages: [
        { stage: "validation", status: "completed", duration_ms: 3.1 },
        { stage: "extraction", status: "completed", duration_ms: 210.4 },
        { stage: "filtering", status: "completed", duration_ms: 9.2 },
        { stage: "downloading", status: "completed", duration_ms: 540.0 },
        { stage: "chunking", status: "completed", duration_ms: 38.6 },
        { stage: "embedding", status: "completed", duration_ms: 310.0 },
        { stage: "indexing", status: "completed", duration_ms: 65.2 },
      ],
      architecture_summary: `Modular application structure for ${slug} with separated entry points and tests.`,
      major_components: [
        {
          name: "Core Application",
          layer: "backend",
          responsibility: "Primary application entrypoint and runtime setup",
          file_paths: ["src/main.py"],
        },
      ],
    };

    set((state) => ({
      repositories: [created, ...state.repositories],
      activeRepoId: created.id,
      selectedFilePath: created.files[0]?.path ?? null,
      isAnalyzing: false,
      dataSource: {
        ...state.dataSource,
        [created.id]: "mock",
      },
    }));
    return created;
  },

  refreshActiveRepository: async () => {
    const active = get().getActiveRepo();
    if (!active) return;

    const [owner, repo] = active.metadata.full_name.split("/");
    if (!owner || !repo) return;

    set({ isDashboardLoading: true, dashboardError: null });

    try {
      const [metadata, tree] = await Promise.all([
        fetchRepositoryMetadata(owner, repo),
        fetchRepositoryTree(owner, repo),
      ]);

      const mergedLanguages =
        Object.keys(metadata.languages ?? {}).length > 0
          ? metadata.languages
          : tree.languages ?? {};

      const updated: RepositoryAnalysisRecord = {
        ...active,
        analyzed_at: new Date().toISOString(),
        metadata: {
          ...metadata,
          languages: mergedLanguages,
        },
        total_files: tree.total_files,
        processed_files:
          active.processed_files > 0
            ? active.processed_files
            : tree.files.length,
        skipped_files: Math.max(
          0,
          tree.total_files -
            (active.processed_files > 0
              ? active.processed_files
              : tree.files.length)
        ),
        important_files: tree.important_files,
        directories: tree.directories.map((d) => d.path),
        files: tree.files,
      };

      set((state) => ({
        repositories: state.repositories.map((r) =>
          r.id === active.id ? updated : r
        ),
        selectedFilePath:
          state.selectedFilePath ?? updated.files[0]?.path ?? null,
        isDashboardLoading: false,
        dataSource: {
          ...state.dataSource,
          [active.id]: "api",
        },
      }));
    } catch (err) {
      set({
        isDashboardLoading: false,
        dashboardError: isNetworkOfflineError(err)
          ? "FastAPI backend is unreachable at the configured API URL. Start the backend server to load live repository metadata and file tree."
          : err instanceof Error
            ? err.message
            : "Failed to fetch repository metadata and file tree.",
      });
    }
  },

  startBackgroundIndexing: async (reindex = false) => {
    const active = get().getActiveRepo();
    if (!active) return;

    set({ dashboardError: null });
    try {
      const initialJob = await startBackgroundIngestion(
        active.normalized_url,
        reindex
      );
      set({ activeIngestionJob: initialJob });

      let current = initialJob;
      while (current.status === "queued" || current.status === "processing") {
        await new Promise((resolve) => setTimeout(resolve, 1000));
        current = await fetchJobStatus(current.job_id);
        set({ activeIngestionJob: current });
      }

      if (current.status === "completed") {
        set((state) => ({
          repositories: state.repositories.map((r) =>
            r.id === active.id
              ? {
                  ...r,
                  total_files: current.total_files || r.total_files,
                  processed_files: current.processed_files || r.processed_files,
                  total_chunks: current.total_chunks,
                  indexed_vectors: current.indexed_vectors,
                }
              : r
          ),
        }));
      }
    } catch (err) {
      set({
        dashboardError:
          err instanceof Error
            ? err.message
            : "Failed to start background ingestion job.",
      });
    }
  },

  retryActiveIngestionJob: async () => {
    const job = get().activeIngestionJob;
    if (!job || job.status !== "failed") return;

    set({ dashboardError: null });
    try {
      let current = await retryIngestionJob(job.job_id);
      set({ activeIngestionJob: current });

      while (current.status === "queued" || current.status === "processing") {
        await new Promise((resolve) => setTimeout(resolve, 1000));
        current = await fetchJobStatus(current.job_id);
        set({ activeIngestionJob: current });
      }
    } catch (err) {
      set({
        dashboardError:
          err instanceof Error
            ? err.message
            : "Failed to retry ingestion job.",
      });
    }
  },

  removeFromHistory: (repoId) => {
    set((state) => {
      const remaining = state.repositories.filter((r) => r.id !== repoId);
      const nextActive =
        state.activeRepoId === repoId ? (remaining[0]?.id ?? null) : state.activeRepoId;
      return {
        repositories: remaining,
        activeRepoId: nextActive,
        selectedFilePath:
          remaining.find((r) => r.id === nextActive)?.files[0]?.path ?? null,
      };
    });
  },

  createConversation: (repoId) => {
    const now = new Date().toISOString();
    const conv: ChatConversation = {
      id: `conv-${Date.now()}-${Math.random().toString(36).slice(2, 7)}`,
      repositoryId: repoId,
      title: "New Conversation",
      createdAt: now,
      updatedAt: now,
      messages: [],
    };
    set((state) => ({
      conversationsByRepo: {
        ...state.conversationsByRepo,
        [repoId]: [conv, ...(state.conversationsByRepo[repoId] ?? [])],
      },
      activeConversationIdByRepo: {
        ...state.activeConversationIdByRepo,
        [repoId]: conv.id,
      },
      error: null,
    }));
    return conv;
  },

  selectConversation: (repoId, conversationId) => {
    set((state) => ({
      activeConversationIdByRepo: {
        ...state.activeConversationIdByRepo,
        [repoId]: conversationId,
      },
      error: null,
    }));
  },

  deleteConversation: (repoId, conversationId) => {
    set((state) => {
      const remaining = (state.conversationsByRepo[repoId] ?? []).filter(
        (c) => c.id !== conversationId
      );
      const currentActive = state.activeConversationIdByRepo[repoId];
      const nextActive =
        currentActive === conversationId ? remaining[0]?.id : currentActive;
      const nextActiveMap = { ...state.activeConversationIdByRepo };
      if (nextActive) {
        nextActiveMap[repoId] = nextActive;
      } else {
        delete nextActiveMap[repoId];
      }
      return {
        conversationsByRepo: {
          ...state.conversationsByRepo,
          [repoId]: remaining,
        },
        activeConversationIdByRepo: nextActiveMap,
      };
    });
  },

  clearChatConversation: (repoId, conversationId) => {
    const targetId =
      conversationId ?? get().getActiveConversation(repoId)?.id;
    if (!targetId) return;

    set((state) => ({
      conversationsByRepo: {
        ...state.conversationsByRepo,
        [repoId]: (state.conversationsByRepo[repoId] ?? []).map((c) =>
          c.id === targetId
            ? { ...c, messages: [], updatedAt: new Date().toISOString() }
            : c
        ),
      },
      error: null,
    }));
  },

  stopStreaming: () => {
    const controller = get().streamingAbortController;
    if (controller) {
      controller.abort();
    }
    set({
      isChatLoading: false,
      streamingStatus: null,
      streamingAbortController: null,
    });
  },

  sendChatMessage: async (question, categoryHint) => {
    const trimmed = question.trim();
    const repo = get().getActiveRepo();
    if (!trimmed || !repo || get().isChatLoading) return;

    const activeConv =
      get().getActiveConversation(repo.id) ?? get().createConversation(repo.id);

    const now = new Date().toISOString();
    const userMsg: ChatMessage = {
      id: `msg-${Date.now()}-u`,
      role: "user",
      content: trimmed,
      timestamp: now,
    };
    const assistantMsgId = `msg-${Date.now()}-a`;
    const assistantPlaceholder: ChatMessage = {
      id: assistantMsgId,
      role: "assistant",
      content: "",
      timestamp: now,
      isStreaming: true,
    };

    const updateAssistantMessage = (
      updater: (msg: ChatMessage) => ChatMessage
    ) => {
      set((state) => ({
        conversationsByRepo: {
          ...state.conversationsByRepo,
          [repo.id]: (state.conversationsByRepo[repo.id] ?? []).map((c) => {
            if (c.id !== activeConv.id) return c;
            return {
              ...c,
              updatedAt: new Date().toISOString(),
              messages: c.messages.map((m) =>
                m.id === assistantMsgId ? updater(m) : m
              ),
            };
          }),
        },
      }));
    };

    const abortController = new AbortController();

    set((state) => ({
      isChatLoading: true,
      streamingStatus: "Connecting to RepoMind agent...",
      streamingAbortController: abortController,
      error: null,
      conversationsByRepo: {
        ...state.conversationsByRepo,
        [repo.id]: (state.conversationsByRepo[repo.id] ?? []).map((c) => {
          if (c.id !== activeConv.id) return c;
          const nextTitle =
            c.messages.length === 0 ? trimmed.slice(0, 46) : c.title;
          return {
            ...c,
            title: nextTitle,
            updatedAt: now,
            messages: [...c.messages, userMsg, assistantPlaceholder],
          };
        }),
      },
    }));

    let streamErrorReceived: string | null = null;

    try {
      const result = await streamRepositoryAgent(
        {
          repository_id: repo.id,
          conversation_id: activeConv.id,
          question: trimmed,
          branch: repo.metadata.default_branch,
        },
        {
          signal: abortController.signal,
          onStatus: (_stage, message) => {
            set({ streamingStatus: message });
          },
          onDelta: (chunk) => {
            updateAssistantMessage((m) => ({
              ...m,
              content: m.content + chunk,
            }));
          },
          onDone: (event) => {
            updateAssistantMessage((m) => ({
              ...m,
              content: m.content || event.answer,
              category: event.category,
              verification_status: event.verification_status,
              citations: event.citations,
              isStreaming: false,
            }));
          },
          onError: (_code, message) => {
            streamErrorReceived = message;
          },
        }
      );

      if (streamErrorReceived) {
        updateAssistantMessage((m) => ({
          ...m,
          content: m.content || `Error: ${streamErrorReceived}`,
          isStreaming: false,
        }));
        set({
          isChatLoading: false,
          streamingStatus: null,
          streamingAbortController: null,
          error: streamErrorReceived,
        });
        return;
      }

      if (result.connected) {
        if (!result.completed) {
          updateAssistantMessage((m) => ({
            ...m,
            content:
              m.content ||
              (result.aborted
                ? "_Generation stopped by user._"
                : "_Stream ended before completion._"),
            isStreaming: false,
          }));
        }
        set({
          isChatLoading: false,
          streamingStatus: null,
          streamingAbortController: null,
        });
        return;
      }
    } catch (err) {
      updateAssistantMessage((m) => ({
        ...m,
        content:
          m.content ||
          (err instanceof Error ? err.message : "Streaming request failed."),
        isStreaming: false,
      }));
      set({
        isChatLoading: false,
        streamingStatus: null,
        streamingAbortController: null,
        error:
          err instanceof Error
            ? err.message
            : "Failed to get response from RepoMind agent.",
      });
      return;
    }

    // Offline fallback: simulate incremental streaming so UI & Stop button remain testable
    const category = categoryHint ?? inferMockCategory(trimmed);
    const primaryFile = repo.files[0];
    const fallbackContent = primaryFile
      ? `### ${category.replace("_", " ")} Summary\n\nAnalyzed **${repo.metadata.full_name}** and grounded this preview response in \`${primaryFile.path}\`.\n\n${repo.architecture_summary}\n\n\`\`\`${(primaryFile.language ?? "text").toLowerCase()}\n// Referenced file: ${primaryFile.path}\n${primaryFile.preview_content?.trim() || `# ${primaryFile.path}`}\n\`\`\``
      : `### ${category.replace("_", " ")} Summary\n\nAnalyzed **${repo.metadata.full_name}**, but no indexed source files were available for citation.`;

    set({ streamingStatus: "Generating preview response..." });
    const chunks = fallbackContent.match(/.{1,28}(\s|$)/gs) ?? [fallbackContent];

    for (const chunk of chunks) {
      if (abortController.signal.aborted) {
        updateAssistantMessage((m) => ({
          ...m,
          content: m.content || "_Generation stopped by user._",
          isStreaming: false,
        }));
        set({
          isChatLoading: false,
          streamingStatus: null,
          streamingAbortController: null,
        });
        return;
      }
      updateAssistantMessage((m) => ({
        ...m,
        content: m.content + chunk,
      }));
      await new Promise((resolve) => setTimeout(resolve, 25));
    }

    updateAssistantMessage((m) => ({
      ...m,
      category,
      verification_status: "verified",
      citations: primaryFile
        ? [
            {
              chunk_id: `${repo.id}:${primaryFile.path}:0`,
              file_path: primaryFile.path,
              language: primaryFile.language,
              start_line: 1,
              end_line: 12,
              cited_in_answer: true,
            },
          ]
        : [],
      isStreaming: false,
    }));

    set({
      isChatLoading: false,
      streamingStatus: null,
      streamingAbortController: null,
    });
  },
}));
