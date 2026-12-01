import { ExternalLink, FileCode2, Layers } from "lucide-react";
import type { ArchitectureComponentItem } from "../../types/repomind";
import { Badge } from "../ui/Badge";
import { Card, CardContent, CardHeader, CardTitle } from "../ui/Card";

interface ComponentDetailPanelProps {
  component: ArchitectureComponentItem | null;
  onOpenFile: (filePath: string) => void;
}

export function ComponentDetailPanel({
  component,
  onOpenFile,
}: ComponentDetailPanelProps) {
  if (!component) {
    return (
      <Card className="bg-zinc-900/50">
        <CardContent className="flex min-h-[200px] flex-col items-center justify-center p-6 text-center">
          <Layers className="mb-2 h-6 w-6 text-zinc-600" />
          <p className="text-sm font-medium text-zinc-300">
            Select a component
          </p>
          <p className="mt-1 text-xs text-zinc-500">
            Click any component in the diagram or list to inspect its responsibility and
            related files.
          </p>
        </CardContent>
      </Card>
    );
  }

  return (
    <Card className="border-indigo-500/30 bg-zinc-900/60">
      <CardHeader>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <CardTitle>{component.name}</CardTitle>
          <Badge variant="info">{component.layer}</Badge>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        <div>
          <p className="text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
            Responsibility
          </p>
          <p className="mt-1 text-xs leading-relaxed text-zinc-300">
            {component.responsibility}
          </p>
        </div>

        <div>
          <p className="mb-2 text-[11px] font-semibold uppercase tracking-wider text-zinc-500">
            Related Files ({component.file_paths.length})
          </p>
          {component.file_paths.length === 0 ? (
            <p className="text-xs text-zinc-500">No file paths listed for this component.</p>
          ) : (
            <ul className="space-y-1.5">
              {component.file_paths.map((fp) => (
                <li key={fp}>
                  <button
                    type="button"
                    onClick={() => onOpenFile(fp)}
                    className="flex w-full items-center justify-between gap-2 rounded-lg border border-zinc-800 bg-zinc-950/80 px-3 py-2 text-left font-mono text-xs text-zinc-300 transition-colors hover:border-indigo-500/40 hover:text-indigo-300"
                  >
                    <span className="flex min-w-0 items-center gap-2 truncate">
                      <FileCode2 className="h-3.5 w-3.5 shrink-0 text-indigo-400" />
                      <span className="truncate">{fp}</span>
                    </span>
                    <ExternalLink className="h-3 w-3 shrink-0 text-zinc-500" />
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      </CardContent>
    </Card>
  );
}
