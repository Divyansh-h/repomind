# RepoMind RAG Retrieval Optimization & Evaluation Report

## 1. Optimizations Applied

1. **Chunk Size & Overlap (`app/core/config.py`)**:
   - Tuned `CHUNK_SIZE` from `1200` to `900` and `CHUNK_OVERLAP` from `200` to `150` so individual functions and methods remain self-contained with less cross-symbol noise.
2. **Code-Aware Splitting & Metadata Enrichment (`app/rag/chunker.py`)**:
   - Preserves `file_path`, `language`, `start_line`, `end_line`, `symbol_name`, and `symbol_type` from `structure_parser` per chunk.
3. **Hybrid Ranking & Field Boosting (`app/rag/hybrid_search.py`)**:
   - Added explicit `file_path` + `symbol_name` token overlap boosting (`+0.35` per matching query token, capped at 4 tokens) alongside BM25/TF-IDF content scoring and exact identifier matching, fused via Reciprocal Rank Fusion (RRF).
4. **Duplicate Removal & Per-File Diversity (`app/rag/hybrid_search.py`)**:
   - Deduplicates identical `(file_path, start_line, end_line, content)` snippets and caps chunks per file (`max_per_file=2` when `top_k >= 3`, with overflow fallback) so a single file does not crowd out other relevant modules.
5. **Context Construction (`app/rag/qa_chain.py`)**:
   - `format_retrieved_context(...)` orders retrieved chunks by `(file_path, start_line)` so contiguous code blocks from the same file are grouped cleanly in the prompt.

## 2. Golden Evaluation Dataset (`backend/tests/eval_dataset.json`)

- **32 repository-specific questions** across multi-language sample repositories (`acme/fastapi-auth` in Python/Dockerfile and `acme/cloud-sdk` in TypeScript/Java), including:
  - 28 answerable questions (exact symbol lookups, module/file queries, configuration, and multi-language queries)
  - 4 out-of-scope negative questions (`expect_insufficient_context: true`) testing hallucination resistance.

## 3. Experimental Results (`K = 4`)

Evaluated via `pytest -s backend/tests/test_rag_evaluation.py` using deterministic 32-dim token feature-hashing embeddings and a grounded evaluation LLM (`_grounded_eval_llm`):

| Metric | Baseline (`semantic`, 1200/200) | Improved (`hybrid`, 900/150) | Delta |
| --- | --- | --- | --- |
| **Recall@4** | `0.9286` (92.86%) | `1.0000` (100.00%) | `+0.0714` (+7.14 pp) |
| **Precision@4** | `0.3304` (33.04%) | `0.3661` (36.61%) | `+0.0357` (+3.57 pp) |
| **MRR** | `0.7619` (76.19%) | `1.0000` (100.00%) | `+0.2381` (+23.81 pp) |
| **Citation Accuracy** | `0.9286` (92.86%) | `1.0000` (100.00%) | `+0.0714` (+7.14 pp) |
| **Answer Faithfulness** | `0.8125` (81.25%) | `0.8438` (84.38%) | `+0.0313` (+3.13 pp) |

### Observations
- Hybrid retrieval with `file_path`/`symbol_name` field boosting and tighter chunking (`900/150`) raised **MRR** from `0.7619` to `1.0000` (ranking the expected file #1 for every answerable query in the golden set) and **Recall@4** / **Citation Accuracy** from `0.9286` to `1.0000`.
- **Precision@4** (`0.3661`) reflects `K = 4` when most golden questions expect 1–2 primary files (maximum achievable Precision@4 for a single-file query is `0.25`).
- **Answer Faithfulness** improved from `0.8125` to `0.8438`; remaining misses are from multi-language symbol extraction differences in the offline evaluator rather than unverified citations.
