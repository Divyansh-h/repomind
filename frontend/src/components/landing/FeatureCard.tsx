import type { LucideIcon } from "lucide-react";
import { Badge } from "../ui/Badge";
import { Card, CardContent } from "../ui/Card";

export interface FeatureCardProps {
  icon: LucideIcon;
  title: string;
  description: string;
  badge: string;
  accentClassName?: string;
}

export function FeatureCard({
  icon: Icon,
  title,
  description,
  badge,
  accentClassName = "text-indigo-400 bg-indigo-500/10 ring-indigo-500/20",
}: FeatureCardProps) {
  return (
    <Card className="group relative overflow-hidden border-zinc-800/90 bg-zinc-900/50 transition-all duration-200 hover:-translate-y-0.5 hover:border-indigo-500/40 hover:bg-zinc-900/80 hover:shadow-lg hover:shadow-indigo-950/30">
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-indigo-500/0 to-transparent transition-opacity duration-200 group-hover:via-indigo-500/50"
      />
      <CardContent className="flex h-full flex-col justify-between gap-4 p-5">
        <div className="space-y-3">
          <div className="flex items-center justify-between gap-2">
            <div
              className={`flex h-10 w-10 items-center justify-center rounded-lg ring-1 transition-transform duration-200 group-hover:scale-105 ${accentClassName}`}
            >
              <Icon className="h-5 w-5" />
            </div>
            <Badge variant="default">{badge}</Badge>
          </div>
          <div>
            <h3 className="text-sm font-semibold tracking-tight text-zinc-100">
              {title}
            </h3>
            <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">
              {description}
            </p>
          </div>
        </div>
      </CardContent>
    </Card>
  );
}
