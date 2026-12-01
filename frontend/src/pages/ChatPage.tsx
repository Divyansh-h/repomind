import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
} from "react";
import {
  Bot,
  Loader2,
  MessageSquarePlus,
  Send,
  Square,
  Trash2,
  X,
} from "lucide-react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { ChatMessageBubble } from "../components/chat/ChatMessageBubble";
import { SuggestedQuestions } from "../components/chat/SuggestedQuestions";
import { Badge } from "../components/ui/Badge";
import { Card } from "../components/ui/Card";
import { EmptyState, ErrorBanner } from "../components/ui/States";
import { useRepoStore } from "../store/useRepoStore";
import type { QueryCategory } from "../types/repomind";

export function ChatPage() {
  const repo = useRepoStore((s) => s.getActiveRepo());
  const conversationsByRepo = useRepoStore((s) => s.conversationsByRepo);
  const activeConversationIdByRepo = useRepoStore(
    (s) => s.activeConversationIdByRepo
  );
  const isChatLoading = useRepoStore((s) => s.isChatLoading);
  const streamingStatus = useRepoStore((s) => s.streamingStatus);
  const error = useRepoStore((s) => s.error);
  const clearError = useRepoStore((s) => s.clearError);
  const sendChatMessage = useRepoStore((s) => s.sendChatMessage);
  const stopStreaming = useRepoStore((s) => s.stopStreaming);
  const createConversation = useRepoStore((s) => s.createConversation);
  const selectConversation = useRepoStore((s) => s.selectConversation);
  const deleteConversation = useRepoStore((s) => s.deleteConversation);
  const clearChatConversation = useRepoStore((s) => s.clearChatConversation);
  const setSelectedFilePath = useRepoStore((s) => s.setSelectedFilePath);

  const [searchParams] = useSearchParams();
  const navigate = useNavigate();
  const activeCategoryParam = searchParams.get("category") as QueryCategory | null;
  const [input, setInput] = useState("");
  const messagesEndRef = useRef<HTMLDivElement | null>(null);

  const conversations = repo ? (conversationsByRepo[repo.id] ?? []) : [];
  const activeConvId = repo ? activeConversationIdByRepo[repo.id] : undefined;
  const activeConversation =
    conversations.find((c) => c.id === activeConvId) ?? conversations[0] ?? null;
  const messages = activeConversation?.messages ?? [];

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages.length, isChatLoading, activeConversation?.id]);

  if (!repo) {
    return (
      <EmptyState
        title="No active repository for AI Chat"
        description="Analyze a GitHub repository first to ask questions grounded in its source code."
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

  const submitQuestion = async () => {
    if (!input.trim() || isChatLoading) return;
    const text = input;
    setInput("");
    await sendChatMessage(text, activeCategoryParam ?? undefined);
  };

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    await submitQuestion();
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      void submitQuestion();
    }
  };

  const handleSelectCitation = (filePath: string) => {
    setSelectedFilePath(filePath);
    navigate("/explorer");
  };

  return (
    <div className="flex h-[calc(100vh-7.5rem)] flex-col gap-3">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h1 className="text-xl font-semibold text-white">AI Codebase Chat</h1>
            <Badge variant="default" className="font-mono">
              {repo.metadata.full_name}
            </Badge>
            {activeCategoryParam ? (
              <Badge variant="info">{activeCategoryParam}</Badge>
            ) : null}
          </div>
          <p className="mt-0.5 text-xs text-zinc-400">
            Ask questions about architecture, code flows, bugs, dependencies, or
            documentation—backed by clickable source citations.
          </p>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={isChatLoading}
            onClick={() => createConversation(repo.id)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 transition-colors hover:border-indigo-500/40 hover:text-indigo-200 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <MessageSquarePlus className="h-3.5 w-3.5 text-indigo-400" />
            <span>New Chat</span>
          </button>
          <button
            type="button"
            disabled={messages.length === 0 || isChatLoading}
            onClick={() =>
              clearChatConversation(repo.id, activeConversation?.id)
            }
            className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-800 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-300 transition-colors hover:border-rose-500/40 hover:text-rose-300 disabled:cursor-not-allowed disabled:opacity-40"
          >
            <Trash2 className="h-3.5 w-3.5" />
            <span>Clear</span>
          </button>
        </div>
      </div>

      {/* Multi-conversation switcher */}
      {conversations.length > 0 ? (
        <div className="flex items-center gap-1.5 overflow-x-auto pb-0.5">
          {conversations.map((conv) => {
            const isActive = conv.id === activeConversation?.id;
            return (
              <div
                key={conv.id}
                className={`group flex shrink-0 items-center gap-1.5 rounded-lg border px-2.5 py-1 text-xs transition-colors ${
                  isActive
                    ? "border-indigo-500/40 bg-indigo-500/15 text-indigo-100"
                    : "border-zinc-800 bg-zinc-900/60 text-zinc-400 hover:border-zinc-700 hover:text-zinc-200"
                }`}
              >
                <button
                  type="button"
                  onClick={() => selectConversation(repo.id, conv.id)}
                  className="max-w-[180px] truncate text-left font-medium"
                  title={`${conv.title} (${conv.repositoryId})`}
                >
                  {conv.title}
                </button>
                <span className="font-mono text-[10px] text-zinc-500">
                  {conv.messages.length}
                </span>
                {conversations.length > 1 ? (
                  <button
                    type="button"
                    disabled={isChatLoading}
                    onClick={() => deleteConversation(repo.id, conv.id)}
                    aria-label={`Delete ${conv.title}`}
                    className="rounded p-0.5 text-zinc-500 opacity-70 hover:bg-zinc-800 hover:text-rose-300 group-hover:opacity-100 disabled:opacity-40"
                  >
                    <X className="h-3 w-3" />
                  </button>
                ) : null}
              </div>
            );
          })}
        </div>
      ) : null}

      {error ? <ErrorBanner message={error} onDismiss={clearError} /> : null}

      {/* Conversation History */}
      <Card className="flex-1 overflow-y-auto border-zinc-800/90 bg-zinc-950/80 p-4 sm:p-5">
        {messages.length === 0 ? (
          <div className="flex h-full flex-col items-center justify-center gap-6">
            <EmptyState
              icon={<Bot className="h-5 w-5 text-indigo-400" />}
              title={`Ask RepoMind about ${repo.metadata.name}`}
              description="Questions route through specialized LangGraph agents with retrieved repository context and citation checks."
            />
          </div>
        ) : (
          <div className="space-y-5">
            {messages.map((msg) => (
              <ChatMessageBubble
                key={msg.id}
                message={msg}
                onSelectCitation={handleSelectCitation}
              />
            ))}

            {isChatLoading && streamingStatus ? (
              <div className="flex items-center gap-2 text-xs text-zinc-400">
                <Loader2 className="h-3.5 w-3.5 animate-spin text-indigo-400" />
                <span>{streamingStatus}</span>
              </div>
            ) : null}

            <div ref={messagesEndRef} />
          </div>
        )}
      </Card>

      {/* Suggested Questions + Input */}
      <div className="space-y-2.5">
        <SuggestedQuestions
          disabled={isChatLoading}
          onSelect={(question, category) => {
            void sendChatMessage(question, category);
          }}
        />

        <form
          onSubmit={handleSubmit}
          className="flex items-end gap-2 rounded-xl border border-zinc-800 bg-zinc-900/80 p-2 focus-within:border-indigo-500/70"
        >
          <textarea
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={`Ask about ${repo.metadata.full_name}... (Enter to send, Shift+Enter for newline)`}
            className="max-h-36 min-h-[40px] flex-1 resize-none bg-transparent px-2.5 py-2 text-sm text-zinc-100 placeholder:text-zinc-500 focus:outline-none"
          />
          {isChatLoading ? (
            <button
              type="button"
              onClick={stopStreaming}
              className="inline-flex h-10 shrink-0 items-center gap-2 rounded-lg border border-rose-500/40 bg-rose-500/15 px-4 text-sm font-medium text-rose-200 transition-colors hover:bg-rose-500/25"
            >
              <Square className="h-3.5 w-3.5 fill-current" />
              <span className="hidden sm:inline">Stop</span>
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="inline-flex h-10 shrink-0 items-center gap-2 rounded-lg bg-indigo-600 px-4 text-sm font-medium text-white transition-colors hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Send className="h-4 w-4" />
              <span className="hidden sm:inline">Send</span>
            </button>
          )}
        </form>
      </div>
    </div>
  );
}
