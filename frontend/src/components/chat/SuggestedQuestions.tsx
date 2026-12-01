import { Sparkles } from "lucide-react";
import type { QueryCategory } from "../../types/repomind";

export interface SuggestedQuestionItem {
  label: string;
  category: QueryCategory;
}

export const SUGGESTED_QUESTIONS: SuggestedQuestionItem[] = [
  { label: "Explain the project architecture.", category: "ARCHITECTURE" },
  { label: "How does authentication work?", category: "CODE_QA" },
  { label: "Find potential bugs.", category: "BUG_ANALYSIS" },
  { label: "Explain the database integration.", category: "ARCHITECTURE" },
  { label: "Generate documentation for a function.", category: "DOCUMENTATION" },
];

interface SuggestedQuestionsProps {
  disabled?: boolean;
  onSelect: (question: string, category: QueryCategory) => void;
}

export function SuggestedQuestions({
  disabled = false,
  onSelect,
}: SuggestedQuestionsProps) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      <span className="inline-flex items-center gap-1 text-[11px] font-medium text-zinc-500">
        <Sparkles className="h-3 w-3 text-indigo-400" />
        Suggested:
      </span>
      {SUGGESTED_QUESTIONS.map((item) => (
        <button
          key={item.label}
          type="button"
          disabled={disabled}
          onClick={() => onSelect(item.label, item.category)}
          className="rounded-lg border border-zinc-800 bg-zinc-900/80 px-2.5 py-1 text-xs text-zinc-300 transition-colors hover:border-indigo-500/40 hover:bg-zinc-900 hover:text-indigo-200 disabled:cursor-not-allowed disabled:opacity-50"
        >
          {item.label}
        </button>
      ))}
    </div>
  );
}
