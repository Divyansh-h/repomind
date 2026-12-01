import asyncio
import hashlib
import json
import re
from pathlib import Path
from typing import Any

from langchain_core.messages import AIMessage
from langchain_core.runnables import RunnableLambda

from app.core.config import Settings
from app.rag.chunker import CodeChunker
from app.rag.embeddings import EmbeddingService
from app.rag.hybrid_search import tokenize_code_text
from app.rag.llm import LLMService
from app.rag.qa_chain import CodebaseQAChain
from app.rag.retriever import CodeRetriever
from app.rag.vector_store import VectorStoreService
from app.schemas.repository import LoadedDocument

_EVAL_DATASET_PATH = Path(__file__).parent / "eval_dataset.json"


class _DeterministicTokenEmbeddings:
    """32-dim deterministic feature-hashing embeddings for realistic offline RAG evaluation."""

    def __init__(self, dim: int = 32) -> None:
        self.dim = dim

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = tokenize_code_text(text)
        for tok in tokens:
            idx = int(hashlib.md5(tok.encode("utf-8")).hexdigest(), 16) % self.dim
            vec[idx] += 1.0
        norm = sum(v * v for v in vec) ** 0.5
        if norm > 0:
            vec = [v / norm for v in vec]
        else:
            vec[0] = 1.0
        return vec

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]

    async def aembed_query(self, text: str) -> list[float]:
        return self._embed(text)


def _grounded_eval_llm(prompt_value: Any) -> AIMessage:
    """Simulates a grounded Gemini model answering strictly from retrieved prompt context."""
    text = prompt_value.to_string()
    context_section = text.split("Retrieved Source Code Context:\n", 1)[-1].split("\n\nQuestion:\n", 1)[0]
    question_section = text.split("\n\nQuestion:\n", 1)[-1]

    generic_words = {"sdk", "repository", "project", "handled", "configured"}
    q_tokens = set(tokenize_code_text(question_section)) - generic_words
    c_tokens = set(tokenize_code_text(context_section))
    overlap = q_tokens & c_tokens

    if not overlap:
        return AIMessage(
            content="The retrieved context does not contain enough information to answer this question."
        )

    files = list(dict.fromkeys(re.findall(r"### Source \d+: `([^`]+)`", context_section)))
    symbols = list(dict.fromkeys(re.findall(r"(?:function|async_function|class|method) `([^`]+)`", context_section)))

    parts = ["Based on the retrieved repository code:"]
    if files:
        parts.append(f"Relevant files: {', '.join(f'`{f}`' for f in files)}.")
    if symbols:
        parts.append(f"Relevant symbols: {', '.join(f'`{s}`' for s in symbols)}.")
    return AIMessage(content=" ".join(parts))


def _run_eval_suite(
    tmp_dir: Path,
    dataset: dict[str, Any],
    *,
    chunk_size: int,
    chunk_overlap: int,
    mode: str,
    top_k: int = 4,
) -> dict[str, float]:
    settings = Settings(
        _env_file=None,
        CHROMA_PERSIST_DIRECTORY=str(tmp_dir),
        CHUNK_SIZE=chunk_size,
        CHUNK_OVERLAP=chunk_overlap,
        RETRIEVAL_TOP_K=top_k,
    )
    chunker = CodeChunker.from_settings(settings)
    emb_service = EmbeddingService(settings, embeddings_model=_DeterministicTokenEmbeddings())
    vector_store = VectorStoreService(settings)
    retriever = CodeRetriever(
        embedding_service=emb_service,
        vector_store=vector_store,
        default_top_k=top_k,
    )
    qa_chain = CodebaseQAChain(
        retriever=retriever,
        llm_service=LLMService(settings),
        model_name="gemini-2.5-flash-eval",
        llm=RunnableLambda(_grounded_eval_llm),
    )

    for repo in dataset["repositories"]:
        loaded_docs = [
            LoadedDocument(
                owner=repo["owner"],
                repository=repo["repository"],
                branch=repo["branch"],
                path=f["path"],
                directory=f["path"].rsplit("/", 1)[0] if "/" in f["path"] else "",
                name=f["path"].rsplit("/", 1)[-1],
                extension=f["extension"] or None,
                language=f["language"],
                size=len(f["content"].encode("utf-8")),
                content=f["content"],
            )
            for f in repo["files"]
        ]
        chunk_res = chunker.chunk_documents(loaded_docs)
        emb_res = asyncio.run(emb_service.embed_documents(chunk_res.chunks))
        vector_store.upsert_chunks(
            owner=repo["owner"],
            repository=repo["repository"],
            chunks=emb_res.items,
        )

    recall_scores: list[float] = []
    precision_scores: list[float] = []
    reciprocal_ranks: list[float] = []
    citation_hits = 0
    faithful_count = 0
    answerable_total = 0

    for item in dataset["questions"]:
        retrieval_res = asyncio.run(
            retriever.retrieve(
                owner=item["owner"],
                repository=item["repository"],
                question=item["question"],
                top_k=top_k,
                mode=mode,  # type: ignore[arg-type]
            )
        )
        qa_res = asyncio.run(
            qa_chain.ask(
                owner=item["owner"],
                repository=item["repository"],
                question=item["question"],
                top_k=top_k,
                mode=mode,  # type: ignore[arg-type]
            )
        )

        if item["expect_insufficient_context"]:
            if qa_res.insufficient_context and qa_res.citation_valid and not qa_res.unverified_references:
                faithful_count += 1
            continue

        answerable_total += 1
        expected_files = set(item["expected_files"])
        retrieved_files = [m.file_path for m in retrieval_res.results]
        unique_retrieved = list(dict.fromkeys(retrieved_files))

        recall = len(expected_files & set(unique_retrieved)) / max(len(expected_files), 1)
        precision = sum(1 for fp in retrieved_files if fp in expected_files) / max(len(retrieved_files), 1)
        recall_scores.append(recall)
        precision_scores.append(precision)

        rr = 0.0
        for rank, fp in enumerate(unique_retrieved, start=1):
            if fp in expected_files:
                rr = 1.0 / rank
                break
        reciprocal_ranks.append(rr)

        cited_files = {c.file_path for c in qa_res.citations}
        if qa_res.citation_valid and expected_files.issubset(cited_files):
            citation_hits += 1

        expected_symbols = set(item["expected_symbols"])
        symbols_ok = expected_symbols.issubset(set(qa_res.referenced_symbols))
        if (
            not qa_res.insufficient_context
            and qa_res.citation_valid
            and not qa_res.unverified_references
            and symbols_ok
        ):
            faithful_count += 1

    total_q = len(dataset["questions"])
    return {
        "recall_at_k": round(sum(recall_scores) / max(answerable_total, 1), 4),
        "precision_at_k": round(sum(precision_scores) / max(answerable_total, 1), 4),
        "mrr": round(sum(reciprocal_ranks) / max(answerable_total, 1), 4),
        "citation_accuracy": round(citation_hits / max(answerable_total, 1), 4),
        "answer_faithfulness": round(faithful_count / max(total_q, 1), 4),
    }


def test_rag_evaluation_dataset_baseline_vs_improved(tmp_path) -> None:
    dataset = json.loads(_EVAL_DATASET_PATH.read_text(encoding="utf-8"))
    questions = dataset["questions"]
    assert len(questions) >= 30

    baseline = _run_eval_suite(
        tmp_path / "baseline_chroma",
        dataset,
        chunk_size=1200,
        chunk_overlap=200,
        mode="semantic",
        top_k=4,
    )
    improved = _run_eval_suite(
        tmp_path / "improved_chroma",
        dataset,
        chunk_size=900,
        chunk_overlap=150,
        mode="hybrid",
        top_k=4,
    )

    print(f"\n[RAG EVAL BASELINE (semantic, 1200/200)] {baseline}")
    print(f"[RAG EVAL IMPROVED (hybrid, 900/150)]    {improved}")

    assert improved["recall_at_k"] >= baseline["recall_at_k"]
    assert improved["mrr"] >= baseline["mrr"]
    assert improved["citation_accuracy"] >= baseline["citation_accuracy"]
    assert improved["recall_at_k"] >= 0.90
    assert improved["mrr"] >= 0.90
    assert improved["citation_accuracy"] >= 0.90
    assert improved["answer_faithfulness"] >= baseline["answer_faithfulness"]
    assert improved["answer_faithfulness"] >= 0.80
