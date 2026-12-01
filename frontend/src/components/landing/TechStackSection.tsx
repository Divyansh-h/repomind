import { Cpu, Database, Layers, Server, Sparkles, Terminal } from "lucide-react";
import { Badge } from "../ui/Badge";

const STACK_ITEMS = [
  {
    name: "React + TypeScript + Tailwind CSS",
    category: "Frontend",
    icon: Layers,
    detail: "Fast Vite workspace with Zustand state management and dark developer UI.",
  },
  {
    name: "FastAPI + Python",
    category: "Backend API",
    icon: Server,
    detail: "Async REST endpoints for repository validation, ingestion, and analysis.",
  },
  {
    name: "LangGraph + LangChain",
    category: "Agent Orchestration",
    icon: Cpu,
    detail: "Stateful conditional routing across 6 specialized analysis workflows.",
  },
  {
    name: "Google Gemini",
    category: "Reasoning & Embeddings",
    icon: Sparkles,
    detail: "Code-aware reasoning, architectural synthesis, and semantic embeddings.",
  },
  {
    name: "ChromaDB",
    category: "Vector Store",
    icon: Database,
    detail: "Persistent per-repository vector indexing for hybrid semantic retrieval.",
  },
  {
    name: "GitHub REST API",
    category: "Source Ingestion",
    icon: Terminal,
    detail: "Metadata extraction, tree traversal, and selective file downloading.",
  },
];

export function TechStackSection() {
  return (
    <section id="tech-stack" className="scroll-mt-20 space-y-6">
      <div>
        <Badge variant="default" className="mb-2">
          Built for Reliability
        </Badge>
        <h2 className="text-xl font-semibold tracking-tight text-zinc-100 sm:text-2xl">
          Technology Stack
        </h2>
        <p className="mt-1 max-w-2xl text-sm text-zinc-400">
          Powered by modern agentic orchestration, code-aware vector retrieval, and a
          responsive TypeScript interface.
        </p>
      </div>

      <div className="grid grid-cols-1 gap-3.5 sm:grid-cols-2 lg:grid-cols-3">
        {STACK_ITEMS.map((item) => {
          const Icon = item.icon;
          return (
            <div
              key={item.name}
              className="flex items-start gap-3.5 rounded-xl border border-zinc-800/80 bg-zinc-900/35 p-4 transition-colors hover:border-zinc-700 hover:bg-zinc-900/65"
            >
              <div className="flex h-9 w-9 shrink-0 items-center justify-center rounded-lg bg-zinc-800/90 text-indigo-400 ring-1 ring-zinc-700/80">
                <Icon className="h-4 w-4" />
              </div>
              <div className="min-w-0">
                <div className="text-[11px] font-medium uppercase tracking-wider text-zinc-500">
                  {item.category}
                </div>
                <div className="mt-0.5 text-sm font-medium text-zinc-100">
                  {item.name}
                </div>
                <p className="mt-1 text-xs leading-relaxed text-zinc-400">
                  {item.detail}
                </p>
              </div>
            </div>
          );
        })}
      </div>
    </section>
  );
}
