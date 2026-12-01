import { useEffect, useState } from "react";
import { Check, Copy, FileCode2, RefreshCw } from "lucide-react";
import { codeToHtml } from "shiki";
import type { TreeFileItem } from "../../types/repomind";
import { Badge } from "../ui/Badge";
import { ErrorBanner } from "../ui/States";
import { getFileIcon, getShikiLanguage } from "./fileIcons";

interface CodeViewerPaneProps {
  file: TreeFileItem | null;
  content: string | null;
  isLoading: boolean;
  error: string | null;
  onRetry: () => void;
}

export function CodeViewerPane({
  file,
  content,
  isLoading,
  error,
  onRetry,
}: CodeViewerPaneProps) {
  const [highlightedHtml, setHighlightedHtml] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    let cancelled = false;

    if (!file || content === null) {
      setHighlightedHtml(null);
      return;
    }

    const lang = getShikiLanguage(file);

    codeToHtml(content, {
      lang,
      theme: "github-dark-default",
    })
      .then((html) => {
        if (!cancelled) {
          setHighlightedHtml(html);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setHighlightedHtml(null);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [file, content]);

  const handleCopy = async () => {
    if (!content) return;
    await navigator.clipboard.writeText(content);
    setCopied(true);
    window.setTimeout(() => setCopied(false), 1500);
  };

  if (!file) {
    return (
      <div className="flex h-full min-h-[420px] flex-col items-center justify-center p-8 text-center">
        <FileCode2 className="mb-3 h-8 w-8 text-zinc-600" />
        <p className="text-sm font-medium text-zinc-300">Select a file to inspect</p>
        <p className="mt-1 text-xs text-zinc-500">
          Choose any file from the repository tree on the left to view its source code.
        </p>
      </div>
    );
  }

  const { icon: Icon, className: iconColor } = getFileIcon(file.name, file.extension);
  const lineCount = content !== null ? content.split("\n").length : 0;

  return (
    <div className="flex h-full flex-col">
      {/* Editor Tab / Breadcrumb Header */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-zinc-800/80 bg-zinc-900/70 px-4 py-2.5">
        <div className="flex min-w-0 items-center gap-2">
          <Icon className={`h-4 w-4 shrink-0 ${iconColor}`} />
          <span className="truncate font-mono text-xs font-medium text-zinc-100">
            {file.path}
          </span>
          {file.language ? <Badge variant="default">{file.language}</Badge> : null}
        </div>

        <div className="flex items-center gap-3">
          {content !== null ? (
            <span className="hidden font-mono text-[11px] text-zinc-500 sm:inline">
              {lineCount} lines · {file.size.toLocaleString()} bytes
            </span>
          ) : null}
          {content !== null ? (
            <button
              type="button"
              onClick={handleCopy}
              className="inline-flex items-center gap-1 rounded-md border border-zinc-700/80 bg-zinc-900 px-2.5 py-1 text-[11px] font-medium text-zinc-300 transition-colors hover:bg-zinc-800 hover:text-white"
            >
              {copied ? (
                <>
                  <Check className="h-3 w-3 text-emerald-400" />
                  <span>Copied</span>
                </>
              ) : (
                <>
                  <Copy className="h-3 w-3" />
                  <span>Copy</span>
                </>
              )}
            </button>
          ) : null}
        </div>
      </div>

      {/* Body */}
      <div className="flex-1 overflow-auto bg-[#0d1117]">
        {isLoading ? (
          <div className="space-y-2.5 p-4" aria-busy="true" aria-label="Loading file content">
            {Array.from({ length: 12 }).map((_, idx) => (
              <div
                key={idx}
                className="h-4 animate-pulse rounded bg-zinc-800/70"
                style={{ width: `${55 + ((idx * 17) % 40)}%` }}
              />
            ))}
          </div>
        ) : error ? (
          <div className="space-y-3 p-4">
            <ErrorBanner message={error} />
            <button
              type="button"
              onClick={onRetry}
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-700 bg-zinc-900 px-3 py-1.5 text-xs font-medium text-zinc-200 hover:bg-zinc-800"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              <span>Retry</span>
            </button>
          </div>
        ) : highlightedHtml ? (
          <div
            className="shiki-container p-4 text-xs leading-6 [&_pre]:!bg-transparent [&_pre]:font-mono [&_code]:font-mono"
            dangerouslySetInnerHTML={{ __html: highlightedHtml }}
          />
        ) : content !== null ? (
          <pre className="p-4 font-mono text-xs leading-6 text-zinc-200">
            {content}
          </pre>
        ) : null}
      </div>
    </div>
  );
}
