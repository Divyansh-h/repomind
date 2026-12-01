import { useState, type FormEvent } from "react";
import {
  ArrowRight,
  BookOpen,
  Bug,
  Code2,
  GitBranch,
  Loader2,
  Network,
  Package,
  Sparkles,
} from "lucide-react";
import { useNavigate } from "react-router-dom";
import { FeatureCard } from "../components/landing/FeatureCard";
import { HowItWorksSection } from "../components/landing/HowItWorksSection";
import { LandingFooter } from "../components/landing/LandingFooter";
import { LandingNavbar } from "../components/landing/LandingNavbar";
import { TechStackSection } from "../components/landing/TechStackSection";
import { Badge } from "../components/ui/Badge";
import { ErrorBanner } from "../components/ui/States";
import { useRepoStore } from "../store/useRepoStore";

const SAMPLE_REPOS = [
  "https://github.com/fastapi/fastapi",
  "https://github.com/vercel/ai",
  "https://github.com/langchain-ai/langgraph",
];

const FEATURE_ITEMS = [
  {
    icon: Code2,
    title: "Codebase Q&A",
    badge: "CODE_QA",
    description:
      "Ask natural-language questions about execution flows, functions, and class relationships—answered with verified file and line citations.",
    accentClassName: "text-indigo-400 bg-indigo-500/10 ring-indigo-500/20",
  },
  {
    icon: Network,
    title: "Architecture Analysis",
    badge: "ARCHITECTURE",
    description:
      "Map project entry points, backend and frontend modules, API routes, database integrations, and inter-service data flow.",
    accentClassName: "text-sky-400 bg-sky-500/10 ring-sky-500/20",
  },
  {
    icon: Bug,
    title: "Bug Detection",
    badge: "BUG_ANALYSIS",
    description:
      "Spot potential null-reference risks, missing error handling, unsafe inputs, resource leaks, and suspicious async patterns with severity levels.",
    accentClassName: "text-amber-400 bg-amber-500/10 ring-amber-500/20",
  },
  {
    icon: Package,
    title: "Dependency Analysis",
    badge: "DEPENDENCIES",
    description:
      "Inspect package.json, requirements.txt, pyproject.toml, go.mod, pom.xml, and Cargo.toml to group frameworks and surface duplicates.",
    accentClassName: "text-emerald-400 bg-emerald-500/10 ring-emerald-500/20",
  },
  {
    icon: BookOpen,
    title: "Documentation Generation",
    badge: "DOCUMENTATION",
    description:
      "Generate structured Markdown documentation for functions, classes, and modules including parameters, return values, and usage examples.",
    accentClassName: "text-violet-400 bg-violet-500/10 ring-violet-500/20",
  },
];

export function LandingPage() {
  const [urlInput, setUrlInput] = useState("https://github.com/fastapi/fastapi");
  const navigate = useNavigate();
  const { analyzeRepositoryUrl, isAnalyzing, error, clearError } = useRepoStore();

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    const result = await analyzeRepositoryUrl(urlInput);
    if (result) {
      navigate("/dashboard");
    }
  };

  return (
    <div className="min-h-screen bg-zinc-950 text-zinc-100 selection:bg-indigo-500/30 selection:text-indigo-100">
      <LandingNavbar />

      <main className="mx-auto max-w-6xl space-y-20 px-4 py-12 sm:px-6 sm:py-16 lg:px-8">
        {/* Hero Section */}
        <section className="relative overflow-hidden rounded-2xl border border-zinc-800/90 bg-gradient-to-b from-zinc-900/90 via-zinc-950 to-zinc-950 p-6 shadow-2xl shadow-black/40 sm:p-10 lg:p-12">
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -top-28 right-0 h-80 w-80 rounded-full bg-indigo-500/15 blur-3xl"
          />
          <div
            aria-hidden="true"
            className="pointer-events-none absolute -bottom-24 left-10 h-64 w-64 rounded-full bg-violet-500/10 blur-3xl"
          />

          <div className="relative z-10 max-w-3xl space-y-6">
            <Badge variant="info" className="gap-1.5 px-2.5 py-1">
              <Sparkles className="h-3 w-3" />
              LangGraph Multi-Agent Repository Intelligence
            </Badge>

            <h1 className="text-3xl font-semibold tracking-tight text-zinc-50 sm:text-5xl sm:leading-[1.12]">
              Understand Any GitHub Repository with AI.
            </h1>

            <p className="max-w-2xl text-sm leading-relaxed text-zinc-400 sm:text-base">
              Paste any public GitHub repository URL to index its source tree, map its
              architecture, inspect dependencies, surface potential bugs, and chat with
              grounded, citation-verified answers.
            </p>

            <form
              onSubmit={handleSubmit}
              className="flex flex-col gap-3 pt-1 sm:flex-row sm:items-center"
            >
              <label htmlFor="github-repo-url" className="sr-only">
                GitHub Repository URL
              </label>
              <div className="relative flex-1">
                <GitBranch className="pointer-events-none absolute left-3.5 top-1/2 h-4 w-4 -translate-y-1/2 text-zinc-500" />
                <input
                  id="github-repo-url"
                  type="url"
                  value={urlInput}
                  onChange={(e) => {
                    if (error) clearError();
                    setUrlInput(e.target.value);
                  }}
                  placeholder="https://github.com/owner/repository"
                  className="w-full rounded-xl border border-zinc-800 bg-zinc-950/90 py-3 pl-10 pr-4 font-mono text-sm text-zinc-100 placeholder-zinc-500 outline-none transition-colors focus:border-indigo-500 focus:ring-1 focus:ring-indigo-500/40"
                  required
                />
              </div>

              <button
                type="submit"
                disabled={isAnalyzing}
                className="inline-flex shrink-0 items-center justify-center gap-2 rounded-xl bg-indigo-600 px-5 py-3 text-sm font-medium text-white shadow-lg shadow-indigo-600/20 transition-all hover:bg-indigo-500 disabled:cursor-not-allowed disabled:opacity-60"
              >
                {isAnalyzing ? (
                  <>
                    <Loader2 className="h-4 w-4 animate-spin" />
                    Analyzing...
                  </>
                ) : (
                  <>
                    Analyze Repository
                    <ArrowRight className="h-4 w-4" />
                  </>
                )}
              </button>
            </form>

            {error && <ErrorBanner message={error} onDismiss={clearError} />}

            <div className="flex flex-wrap items-center gap-2 pt-1">
              <span className="text-xs text-zinc-500">Try a repository:</span>
              {SAMPLE_REPOS.map((sample) => {
                const label = sample.replace("https://github.com/", "");
                return (
                  <button
                    key={sample}
                    type="button"
                    onClick={() => {
                      if (error) clearError();
                      setUrlInput(sample);
                    }}
                    className="rounded-md border border-zinc-800 bg-zinc-900/70 px-2.5 py-1 font-mono text-[11px] text-zinc-300 transition-colors hover:border-indigo-500/40 hover:bg-zinc-900 hover:text-indigo-300"
                  >
                    {label}
                  </button>
                );
              })}
            </div>
          </div>
        </section>

        {/* Features Section */}
        <section id="features" className="scroll-mt-20 space-y-6">
          <div>
            <Badge variant="default" className="mb-2">
              Specialized Agents
            </Badge>
            <h2 className="text-xl font-semibold tracking-tight text-zinc-100 sm:text-2xl">
              Built for Deep Codebase Understanding
            </h2>
            <p className="mt-1 max-w-2xl text-sm text-zinc-400">
              Every query routes through a dedicated LangGraph analysis workflow backed by
              retrieved repository chunks.
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURE_ITEMS.map((feature) => (
              <FeatureCard
                key={feature.title}
                icon={feature.icon}
                title={feature.title}
                badge={feature.badge}
                description={feature.description}
                accentClassName={feature.accentClassName}
              />
            ))}
          </div>
        </section>

        <HowItWorksSection />

        <TechStackSection />
      </main>

      <LandingFooter />
    </div>
  );
}
