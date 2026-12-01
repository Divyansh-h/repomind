# RepoMind LangGraph Agent Architecture

## Overview

RepoMind orchestrates repository analysis and question answering as a stateful **LangGraph** workflow defined in `backend/app/agents/graph.py` with a shared `TypedDict` state (`RepoMindState` in `backend/app/agents/state.py`).

## Workflow Graph

```mermaid
flowchart TD
    START([START]) --> classify_query[classify_query]
    classify_query -->|CODE_QA| code_qa_node[code_qa_node]
    classify_query -->|ARCHITECTURE| architecture_node[architecture_node]
    classify_query -->|BUG_ANALYSIS| bug_analysis_node[bug_analysis_node]
    classify_query -->|DEPENDENCY_ANALYSIS| dependency_analysis_node[dependency_analysis_node]
    classify_query -->|DOCUMENTATION| documentation_node[documentation_node]
    classify_query -->|GENERAL / unknown| general_node[general_node]
    classify_query -->|error| END([END])

    code_qa_node --> check_references[check_references]
    architecture_node --> check_references
    bug_analysis_node --> check_references
    dependency_analysis_node --> check_references
    documentation_node --> check_references
    general_node --> check_references

    check_references -->|needs_revision &lt; max_revisions| classify_route{{route_after_verification}}
    classify_route --> code_qa_node
    classify_route --> architecture_node
    classify_route --> bug_analysis_node
    classify_route --> dependency_analysis_node
    classify_route --> documentation_node
    classify_route --> general_node

    check_references -->|verified / fallback_applied| generate_response[generate_response]
    check_references -->|error| END
    generate_response --> END
```

## Shared State (`RepoMindState`)

- **Input & Identity**: `question`, `owner`, `repository`, `branch`
- **Classification**: `query_category`, `query_classification`
- **Retrieval & Analysis**: `retrieved_code`, `analysis_results`, `citations`
- **Verification & Revision Control**: `revision_count`, `revision_feedback`, `reference_verification`
- **Output & Errors**: `final_response`, `error`

## Nodes

1. **`classify_query`** (`app/agents/classifier.py`): Uses fast deterministic heuristics first and falls back to Gemini structured output (`LLMQueryClassification`) across `CODE_QA`, `ARCHITECTURE`, `BUG_ANALYSIS`, `DEPENDENCY_ANALYSIS`, `DOCUMENTATION`, and `GENERAL`.
2. **Specialized Analysis Nodes** (`app/agents/nodes.py`):
   - `code_qa_node`: Uses `CodebaseQAChain` (hybrid `CodeRetriever` + Gemini + citation validation) for code execution flow and Q&A.
   - `architecture_node`: Uses `ArchitectureAnalyzer` (indexed file-tree metadata + multi-facet retrieval + Gemini structured report).
   - `bug_analysis_node`: Uses `BugAnalyzer` to surface `confirmed` issues vs. `possible_risk`s with file paths, line numbers, evidence, and suggested fixes.
   - `dependency_analysis_node`: Uses `DependencyAnalyzer` to deterministically parse `package.json`, `requirements.txt`, `pyproject.toml`, `pom.xml`, `go.mod`, and `Cargo.toml`.
   - `documentation_node`: Uses `DocumentationGenerator` to produce structured Markdown (`Overview`, `Parameters`, `Return value`, `Internal logic`, `Exceptions`, `Usage example`, `Source reference`).
   - `general_node`: Handles greetings and repository-overview queries (`"What does this repository do?"`).
3. **`check_references`** (`app/agents/reference_checker.py`): Validates file paths, line ranges, and `chunk_id`s against `retrieved_code`, strips invalid citations, triggers bounded revisions up to `MAX_REFERENCE_REVISIONS` (default `2`), and applies a safe fallback if revisions are exhausted.
4. **`generate_response`** (`app/agents/nodes.py`): Finalizes `analysis_results` metadata (`finalized=True`, `verification_status`, `revision_count`, `citation_count`) and prepares `final_response`.
