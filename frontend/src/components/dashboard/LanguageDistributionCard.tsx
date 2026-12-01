import { FileCode2 } from "lucide-react";
import { Card, CardContent, CardHeader, CardTitle } from "../ui/Card";

interface LanguageDistributionCardProps {
  languages: Record<string, number>;
}

const BAR_COLORS = [
  "bg-indigo-500",
  "bg-sky-500",
  "bg-emerald-500",
  "bg-amber-500",
  "bg-violet-500",
  "bg-rose-500",
];

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function LanguageDistributionCard({
  languages,
}: LanguageDistributionCardProps) {
  const entries = Object.entries(languages).sort((a, b) => b[1] - a[1]);
  const totalBytes = entries.reduce((sum, [, val]) => sum + val, 0);

  return (
    <Card className="bg-zinc-900/50">
      <CardHeader>
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <FileCode2 className="h-4 w-4 text-emerald-400" />
            <CardTitle>Language Distribution</CardTitle>
          </div>
          <span className="font-mono text-[11px] text-zinc-500">
            {entries.length} {entries.length === 1 ? "language" : "languages"}
          </span>
        </div>
      </CardHeader>
      <CardContent className="space-y-4">
        {entries.length === 0 ? (
          <p className="text-xs text-zinc-500">
            No language breakdown reported for this repository.
          </p>
        ) : (
          <>
            <div className="flex h-2.5 w-full overflow-hidden rounded-full bg-zinc-800">
              {entries.map(([lang, bytes], idx) => {
                const pct = totalBytes > 0 ? (bytes / totalBytes) * 100 : 0;
                return (
                  <div
                    key={lang}
                    className={BAR_COLORS[idx % BAR_COLORS.length]}
                    style={{ width: `${Math.max(pct, 1.5)}%` }}
                    title={`${lang}: ${pct.toFixed(1)}%`}
                  />
                );
              })}
            </div>

            <div className="space-y-2.5">
              {entries.map(([lang, bytes], idx) => {
                const pct =
                  totalBytes > 0 ? ((bytes / totalBytes) * 100).toFixed(1) : "0.0";
                const colorClass = BAR_COLORS[idx % BAR_COLORS.length];
                return (
                  <div key={lang} className="space-y-1">
                    <div className="flex items-center justify-between text-xs">
                      <span className="inline-flex items-center gap-2 text-zinc-200">
                        <span className={`h-2 w-2 rounded-full ${colorClass}`} />
                        {lang}
                      </span>
                      <span className="font-mono text-zinc-400">
                        {pct}%{" "}
                        <span className="text-zinc-600">
                          ({formatBytes(bytes)})
                        </span>
                      </span>
                    </div>
                  </div>
                );
              })}
            </div>
          </>
        )}
      </CardContent>
    </Card>
  );
}
