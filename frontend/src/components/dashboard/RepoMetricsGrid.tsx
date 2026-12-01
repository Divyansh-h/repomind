import { Code2, FileCheck2, Files, FolderGit2 } from "lucide-react";
import type { RepositoryAnalysisRecord } from "../../types/repomind";
import { Card, CardContent } from "../ui/Card";

interface RepoMetricsGridProps {
  repo: RepositoryAnalysisRecord;
}

export function RepoMetricsGrid({ repo }: RepoMetricsGridProps) {
  const metrics = [
    {
      label: "Total Files",
      value: repo.total_files.toLocaleString(),
      subtext: `${repo.directories.length.toLocaleString()} directories`,
      icon: Files,
      accent: "text-indigo-400",
    },
    {
      label: "Processed Files",
      value: repo.processed_files.toLocaleString(),
      subtext: `${repo.skipped_files.toLocaleString()} skipped`,
      icon: FileCheck2,
      accent: "text-emerald-400",
    },
    {
      label: "Primary Language",
      value: repo.metadata.language || "N/A",
      subtext: `${Object.keys(repo.metadata.languages).length} detected`,
      icon: Code2,
      accent: "text-sky-400",
    },
    {
      label: "Default Branch",
      value: repo.metadata.default_branch,
      subtext: `${repo.important_files.length} key config/docs`,
      icon: FolderGit2,
      accent: "text-violet-400",
    },
  ];

  return (
    <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
      {metrics.map((item) => {
        const Icon = item.icon;
        return (
          <Card key={item.label} className="bg-zinc-900/50">
            <CardContent className="p-4">
              <div className="flex items-center justify-between gap-2">
                <p className="text-xs font-medium text-zinc-400">{item.label}</p>
                <Icon className={`h-4 w-4 ${item.accent}`} />
              </div>
              <p className="mt-2 truncate font-mono text-2xl font-bold text-white">
                {item.value}
              </p>
              <p className="mt-1 text-[11px] text-zinc-500">{item.subtext}</p>
            </CardContent>
          </Card>
        );
      })}
    </div>
  );
}
