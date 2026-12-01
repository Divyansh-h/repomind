# Phase 2 RAG Baseline Evaluation Report

## Overview

- **Date**: 2026-12-01
- **Dataset**: `backend/tests/eval_dataset.json` (**22 questions** across 2 sample repositories: `acme/fastapi-auth` and `acme/cloud-sdk`)
  - **18 answerable questions** (Python, TypeScript, Java, Dockerfile; single-file and multi-file queries)
  - **4 unanswerable / out-of-scope questions** (`Q19`–`Q22`: Stripe billing, Kubernetes Helm, GraphQL WebSockets, Redis Sentinel)
- **Pipeline Configuration**:
  - Chunker: `CodeChunker` (AST/structural parsing + `RecursiveCharacterTextSplitter`)
  - Embeddings: Deterministic 32-dim token feature-hashing embeddings (`_DeterministicTokenEmbeddings`)
  - Vector Store: `VectorStoreService` (ChromaDB `PersistentClient` in temporary directory)
  - Retriever: `CodeRetriever` (`mode="hybrid"`, `top_k=4`)
  - QA Chain: `CodebaseQAChain` with `validate_and_extract_citations` and grounded evaluation LLM (`_grounded_eval_llm`)

## Observed Baseline Metrics

| Metric | Result | Notes |
| --- | --- | --- |
| **Retrieval Relevance** (Expected file recall @ top-4) | **18 / 18 (100.0%)** | All expected source files retrieved across Python, TypeScript, Java, and Dockerfile |
| **Answer Correctness** (Expected symbols & grounded response) | **18 / 18 (100.0%)** | All expected function/class symbols preserved and surfaced |
| **Citation Accuracy** (`citation_valid=True` & expected files cited) | **18 / 18 (100.0%)** | Every citation verified against retrieved ChromaDB chunk metadata |
| **Insufficient-Context Detection** (Unanswerable Q19–Q22) | **4 / 4 (100.0%)** | All out-of-scope questions flagged `insufficient_context=True` |
| **Hallucination Rate** (`unverified_references` across all 22 questions) | **0 / 22 (0.0%)** | Zero unverified or fabricated file paths |

## Key Takeaways

1. Hybrid retrieval (`semantic + keyword + exact identifier`) reliably surfaces exact function/class matches alongside multi-file context (`Q14`).
2. `validate_and_extract_citations()` prevents fabricated file paths from passing silently and separates structured `ValidatedCitation` metadata (`file_path`, `start_line`, `end_line`, `symbol_name`, `cited_in_answer`) from the answer text.
3. Re-running `pytest tests/test_rag_evaluation.py` reproduces this baseline deterministically offline.
