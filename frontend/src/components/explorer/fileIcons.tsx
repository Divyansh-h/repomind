import {
  Database,
  FileCode2,
  FileJson,
  FileText,
  Settings,
  Terminal,
  type LucideIcon,
} from "lucide-react";
import type { TreeFileItem } from "../../types/repomind";

export interface FileIconDescriptor {
  icon: LucideIcon;
  className: string;
}

export function getFileIcon(fileName: string, extension?: string | null): FileIconDescriptor {
  const lowerName = fileName.toLowerCase();
  const ext = (extension ?? (lowerName.includes(".") ? `.${lowerName.split(".").pop()}` : "")).toLowerCase();

  if (ext === ".json" || ext === ".jsonc") {
    return { icon: FileJson, className: "text-amber-400" };
  }
  if (ext === ".md" || ext === ".mdx" || ext === ".txt" || ext === ".rst") {
    return { icon: FileText, className: "text-zinc-400" };
  }
  if (ext === ".sql" || ext === ".db" || ext === ".sqlite") {
    return { icon: Database, className: "text-emerald-400" };
  }
  if (ext === ".sh" || ext === ".bash" || ext === ".zsh" || lowerName === "dockerfile") {
    return { icon: Terminal, className: "text-emerald-300" };
  }
  if (
    ext === ".toml" ||
    ext === ".yaml" ||
    ext === ".yml" ||
    ext === ".ini" ||
    ext === ".env" ||
    lowerName.endsWith("rc") ||
    lowerName.startsWith(".env")
  ) {
    return { icon: Settings, className: "text-violet-400" };
  }
  if (ext === ".py") {
    return { icon: FileCode2, className: "text-sky-400" };
  }
  if (ext === ".ts" || ext === ".tsx") {
    return { icon: FileCode2, className: "text-blue-400" };
  }
  if (ext === ".js" || ext === ".jsx" || ext === ".mjs" || ext === ".cjs") {
    return { icon: FileCode2, className: "text-yellow-400" };
  }
  if (ext === ".go") {
    return { icon: FileCode2, className: "text-cyan-400" };
  }
  if (ext === ".rs") {
    return { icon: FileCode2, className: "text-orange-400" };
  }
  if (ext === ".css" || ext === ".scss" || ext === ".html") {
    return { icon: FileCode2, className: "text-pink-400" };
  }

  return { icon: FileCode2, className: "text-zinc-400" };
}

const EXT_TO_SHIKI: Record<string, string> = {
  ".py": "python",
  ".ts": "typescript",
  ".tsx": "tsx",
  ".js": "javascript",
  ".jsx": "jsx",
  ".mjs": "javascript",
  ".cjs": "javascript",
  ".json": "json",
  ".md": "markdown",
  ".mdx": "mdx",
  ".yaml": "yaml",
  ".yml": "yaml",
  ".toml": "toml",
  ".sh": "bash",
  ".bash": "bash",
  ".zsh": "bash",
  ".css": "css",
  ".scss": "scss",
  ".html": "html",
  ".sql": "sql",
  ".go": "go",
  ".rs": "rust",
  ".java": "java",
  ".xml": "xml",
  ".ini": "ini",
};

export function getShikiLanguage(file: Pick<TreeFileItem, "name" | "extension" | "language">): string {
  const ext = (file.extension ?? "").toLowerCase();
  if (ext && EXT_TO_SHIKI[ext]) {
    return EXT_TO_SHIKI[ext];
  }
  if (file.name.toLowerCase() === "dockerfile") {
    return "dockerfile";
  }
  const lang = (file.language ?? "").toLowerCase();
  if (lang === "python") return "python";
  if (lang === "typescript") return "typescript";
  if (lang === "javascript") return "javascript";
  if (lang === "markdown") return "markdown";
  return "text";
}
