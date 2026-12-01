import { Bot, ExternalLink, FileCode2, ShieldCheck, User } from "lucide-react";
import type { ChatMessage } from "../../types/repomind";
import { Badge } from "../ui/Badge";
import { MarkdownRenderer } from "./MarkdownRenderer";

interface ChatMessageBubbleProps {
  message: ChatMessage;
  onSelectCitation: (filePath: string) => void;
}

function formatTime(iso: string): string {
  try {
    return new Date(iso).toLocaleTimeString([], {
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export function ChatMessageBubble({
  message,
  onSelectCitation,
}: ChatMessageBubbleProps) {
  const isUser = message.role === "user";

  return (
    <div className={`flex gap-3 ${isUser ? "justify-end" : "justify-start"}`}>
      {!isUser ? (
        <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-indigo-500/30 bg-indigo-500/15 text-indigo-400">
          <Bot className="h-4 w-4" />
        </div>
      ) : null}

      <div
        className={`max-w-3xl rounded-2xl border px-4 py-3 ${
          isUser
            ? "border-indigo-500/30 bg-indigo-600/20 text-zinc-100"
            : "border-zinc-800/90 bg-zinc-900/70 text-zinc-200"
        }`}
      >
        <div className="mb-1.5 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            <span className="text-[11px] font-semibold text-zinc-400">
              {isUser ? "You" : "RepoMind"}
            </span>
            {!isUser && message.category ? (
              <Badge variant="info">{message.category}</Badge>
            ) : null}
            {!isUser && message.verification_status === "verified" ? (
              <Badge variant="success">
                <ShieldCheck className="h-3 w-3" />
                Verified Citations
              </Badge>
            ) : null}
          </div>
          <span className="font-mono text-[10px] text-zinc-500">
            {formatTime(message.timestamp)}
          </span>
        </div>

        {isUser ? (
          <p className="whitespace-pre-wrap text-sm leading-relaxed text-zinc-100">
            {message.content}
          </p>
        ) : message.isStreaming ? (
          <div className="space-y-2 text-sm leading-relaxed text-zinc-200">
            {message.content ? (
              <p className="whitespace-pre-wrap">
                {message.content}
                <span
                  aria-hidden="true"
                  className="ml-0.5 inline-block h-4 w-1.5 animate-pulse bg-indigo-400 align-middle"
                />
              </p>
            ) : (
              <div className="flex items-center gap-1.5 py-1 text-xs text-zinc-400">
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-indigo-400 [animation-delay:-0.3s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-indigo-400 [animation-delay:-0.15s]" />
                <span className="h-1.5 w-1.5 animate-bounce rounded-full bg-indigo-400" />
                <span className="ml-1">Thinking...</span>
              </div>
            )}
          </div>
        ) : (
          <MarkdownRenderer content={message.content} />
        )}

        {!isUser && message.citations && message.citations.length > 0 ? (
          <div className="mt-3 border-t border-zinc-800/80 pt-2.5">
            <p className="mb-1.5 text-[10px] font-semibold uppercase tracking-wider text-zinc-500">
              Source Citations
            </p>
            <div className="flex flex-wrap gap-1.5">
              {message.citations.map((cit) => (
                <button
                  key={cit.chunk_id}
                  type="button"
                  onClick={() => onSelectCitation(cit.file_path)}
                  title={`Open ${cit.file_path} in Explorer`}
                  className="inline-flex items-center gap-1.5 rounded-md border border-zinc-800 bg-zinc-950/90 px-2.5 py-1 font-mono text-[11px] text-zinc-300 transition-colors hover:border-indigo-500/40 hover:bg-zinc-900 hover:text-indigo-300"
                >
                  <FileCode2 className="h-3 w-3 text-indigo-400" />
                  <span>
                    {cit.file_path}
                    {cit.start_line ? `:${cit.start_line}-${cit.end_line}` : ""}
                  </span>
                  <ExternalLink className="h-2.5 w-2.5 text-zinc-500" />
                </button>
              ))}
            </div>
          </div>
        ) : null}
      </div>

      {isUser ? (
        <div className="mt-0.5 flex h-8 w-8 shrink-0 items-center justify-center rounded-lg border border-zinc-700 bg-zinc-800 text-zinc-300">
          <User className="h-4 w-4" />
        </div>
      ) : null}
    </div>
  );
}
