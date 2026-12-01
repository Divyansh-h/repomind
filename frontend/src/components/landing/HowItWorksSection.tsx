import {
  Bot,
  Database,
  FileCode2,
  GitPullRequestDraft,
  ShieldCheck,
} from "lucide-react";
import { Badge } from "../ui/Badge";

const PIPELINE_STEPS = [
  {
    step: "01",
    icon: GitPullRequestDraft,
    title: "Validate & Extract Repository",
    description:
      "RepoMind validates the GitHub URL, fetches repository metadata, and maps the file tree while filtering out binary and vendor noise.",
  },
  {
    step: "02",
    icon: FileCode2,
    title: "Code-Aware AST Chunking",
    description:
      "Source files are parsed into logical function, class, and module chunks preserving file paths, symbol names, and exact line ranges.",
  },
  {
    step: "03",
    icon: Database,
    title: "Hybrid Vector Indexing",
    description:
      "Chunks are embedded and stored in ChromaDB alongside lexical metadata so retrieval finds both semantic concepts and exact symbols.",
  },
  {
    step: "04",
    icon: Bot,
    title: "LangGraph Multi-Agent Analysis",
    description:
      "Incoming questions are classified and routed to specialized agents—Q&A, Architecture, Bug Analysis, Dependencies, or Docs—then verified against retrieved citations.",
  },
];

export function HowItWorksSection() {
  return (
    <section id="how-it-works" className="scroll-mt-20 space-y-6">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <Badge variant="info" className="mb-2">
            Pipeline Architecture
          </Badge>
          <h2 className="text-xl font-semibold tracking-tight text-zinc-100 sm:text-2xl">
            How It Works
          </h2>
          <p className="mt-1 max-w-2xl text-sm text-zinc-400">
            From a raw GitHub URL to grounded, citation-verified engineering answers in four
            automated stages.
          </p>
        </div>
        <div className="inline-flex items-center gap-1.5 text-xs text-emerald-400">
          <ShieldCheck className="h-4 w-4" />
          <span>Every answer checked against retrieved source chunks</span>
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-4">
        {PIPELINE_STEPS.map((item) => {
          const Icon = item.icon;
          return (
            <div
              key={item.step}
              className="group relative rounded-xl border border-zinc-800/90 bg-zinc-900/40 p-5 transition-all duration-200 hover:border-zinc-700 hover:bg-zinc-900/75"
            >
              <div className="flex items-center justify-between">
                <span className="font-mono text-xs font-semibold text-indigo-400">
                  STEP {item.step}
                </span>
                <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-zinc-800/90 text-zinc-300 ring-1 ring-zinc-700/70 transition-colors group-hover:text-indigo-300">
                  <Icon className="h-4 w-4" />
                </div>
              </div>
              <h3 className="mt-4 text-sm font-semibold text-zinc-100">
                {item.title}
              </h3>
              <p className="mt-1.5 text-xs leading-relaxed text-zinc-400">
                {item.description}
              </p>
            </div>
          );
        })}
      </div>
    </section>
  );
}
