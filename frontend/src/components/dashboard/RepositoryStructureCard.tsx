import { useState } from "react";
import {
  ChevronDown,
  ChevronRight,
  FileCode2,
  Folder,
  FolderOpen,
  Star,
} from "lucide-react";
import { Link } from "react-router-dom";
import type { TreeFileItem } from "../../types/repomind";
import { Badge } from "../ui/Badge";
import { Card, CardContent, CardHeader, CardTitle } from "../ui/Card";

interface RepositoryStructureCardProps {
  directories: string[];
  importantFiles: string[];
  files: TreeFileItem[];
  onSelectFile?: (path: string) => void;
}

export function RepositoryStructureCard({
  directories,
  importantFiles,
  files,
  onSelectFile,
}: RepositoryStructureCardProps) {
  const [expandedDirs, setExpandedDirs] = useState<Record<string, boolean>>({});

  // Group files by top-level directory (or root)
  const grouped = new Map<string, TreeFileItem[]>();
  for (const file of files) {
    const slashIdx = file.path.indexOf("/");
    const topDir = slashIdx === -1 ? "(root)" : file.path.slice(0, slashIdx);
    const list = grouped.get(topDir) ?? [];
    list.push(file);
    grouped.set(topDir, list);
  }

  const topDirectories = Array.from(grouped.entries()).sort(([a], [b]) => {
    if (a === "(root)") return 1;
    if (b === "(root)") return -1;
    return a.localeCompare(b);
  });

  const toggleDir = (dir: string) => {
    setExpandedDirs((prev) => ({
      ...prev,
      [dir]: !(prev[dir] ?? dir !== "(root)"),
    }));
  };

  return (
    <Card className="bg-zinc-900/50">
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <FolderOpen className="h-4 w-4 text-indigo-400" />
            <CardTitle>Repository Structure</CardTitle>
          </div>
          <div className="flex items-center gap-2">
            <Badge variant="default">
              {directories.length} dirs
            </Badge>
            <Badge variant="default">
              {files.length} files shown
            </Badge>
            <Link
              to="/explorer"
              className="text-xs font-medium text-indigo-400 hover:text-indigo-300"
            >
              Open Explorer →
            </Link>
          </div>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {importantFiles.length > 0 ? (
          <div className="space-y-1.5">
            <p className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
              Key Project Files
            </p>
            <div className="flex flex-wrap gap-1.5">
              {importantFiles.slice(0, 12).map((fp) => (
                <Link
                  key={fp}
                  to="/explorer"
                  onClick={() => onSelectFile?.(fp)}
                  className="inline-flex items-center gap-1 rounded-md border border-zinc-800 bg-zinc-950 px-2 py-1 font-mono text-[11px] text-amber-300 transition-colors hover:border-indigo-500/40 hover:text-indigo-300"
                >
                  <Star className="h-3 w-3 text-amber-400" />
                  <span>{fp}</span>
                </Link>
              ))}
            </div>
          </div>
        ) : null}

        {topDirectories.length === 0 ? (
          <p className="text-xs text-zinc-500">
            No file tree entries available yet. Click Sync API to fetch the tree from
            FastAPI.
          </p>
        ) : (
          <div className="max-h-96 space-y-1.5 overflow-y-auto pr-1">
            {topDirectories.map(([dir, dirFiles]) => {
              const isOpen = expandedDirs[dir] ?? dir !== "(root)";
              return (
                <div
                  key={dir}
                  className="rounded-lg border border-zinc-800/80 bg-zinc-950/60"
                >
                  <button
                    type="button"
                    onClick={() => toggleDir(dir)}
                    className="flex w-full items-center justify-between px-3 py-2 text-left text-xs font-medium text-zinc-200 hover:bg-zinc-900/70"
                  >
                    <span className="inline-flex items-center gap-2 font-mono">
                      {isOpen ? (
                        <ChevronDown className="h-3.5 w-3.5 text-zinc-500" />
                      ) : (
                        <ChevronRight className="h-3.5 w-3.5 text-zinc-500" />
                      )}
                      <Folder className="h-3.5 w-3.5 text-indigo-400" />
                      <span>{dir}</span>
                    </span>
                    <span className="font-mono text-[11px] text-zinc-500">
                      {dirFiles.length}
                    </span>
                  </button>

                  {isOpen ? (
                    <div className="border-t border-zinc-800/70 px-3 py-1.5">
                      <ul className="space-y-1">
                        {dirFiles.slice(0, 25).map((file) => (
                          <li key={file.path}>
                            <Link
                              to="/explorer"
                              onClick={() => onSelectFile?.(file.path)}
                              className="flex items-center justify-between gap-2 rounded px-1.5 py-1 font-mono text-[11px] text-zinc-400 transition-colors hover:bg-zinc-900 hover:text-zinc-100"
                            >
                              <span className="inline-flex min-w-0 items-center gap-2 truncate">
                                <FileCode2 className="h-3 w-3 shrink-0 text-zinc-500" />
                                <span className="truncate">{file.path}</span>
                              </span>
                              {file.language ? (
                                <span className="shrink-0 text-[10px] text-zinc-500">
                                  {file.language}
                                </span>
                              ) : null}
                            </Link>
                          </li>
                        ))}
                        {dirFiles.length > 25 ? (
                          <li className="px-1.5 py-1 text-[11px] text-zinc-500">
                            +{dirFiles.length - 25} more files in Explorer
                          </li>
                        ) : null}
                      </ul>
                    </div>
                  ) : null}
                </div>
              );
            })}
          </div>
        )}
      </CardContent>
    </Card>
  );
}
