import math
import re
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, field

from app.rag.vector_store import RetrievedChunk

_STOPWORDS = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "do",
        "does",
        "for",
        "from",
        "how",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "what",
        "when",
        "where",
        "which",
        "who",
        "why",
        "with",
        "implemented",
        "work",
        "works",
    }
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9_]+")
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")
_BACKTICK_RE = re.compile(r"`([^`]+)`")


@dataclass
class RankedHybridChunk:
    """Fused search result combining semantic, keyword, and exact identifier signals."""

    chunk: RetrievedChunk
    hybrid_score: float
    matched_identifiers: list[str] = field(default_factory=list)
    match_sources: list[str] = field(default_factory=list)


def extract_code_identifiers(query: str) -> list[str]:
    """Extract likely code identifiers (snake_case, camelCase, PascalCase, backticked) from a query."""
    identifiers: list[str] = []
    seen: set[str] = set()

    for match in _BACKTICK_RE.findall(query):
        cleaned = match.strip()
        if cleaned and cleaned not in seen:
            seen.add(cleaned)
            identifiers.append(cleaned)

    for token in _TOKEN_RE.findall(query):
        if len(token) < 2 or token.lower() in _STOPWORDS:
            continue
        is_snake = "_" in token
        is_camel_or_pascal = any(ch.isupper() for ch in token) and any(ch.islower() for ch in token)
        is_upper_const = token.isupper() and len(token) >= 2
        if (is_snake or is_camel_or_pascal or is_upper_const) and token not in seen:
            seen.add(token)
            identifiers.append(token)

    return identifiers


def tokenize_code_text(text: str) -> list[str]:
    """Tokenize source code or natural-language text into lowercase sub-tokens."""
    tokens: list[str] = []
    for raw in _TOKEN_RE.findall(text):
        for part in raw.split("_"):
            if not part:
                continue
            for sub in _CAMEL_SPLIT_RE.split(part):
                lower = sub.lower()
                if len(lower) >= 2 and lower not in _STOPWORDS:
                    tokens.append(lower)
    return tokens


class HybridSearchRanker:
    """Lightweight hybrid ranker fusing semantic similarity, keyword TF-IDF, and exact identifiers."""

    def __init__(
        self,
        *,
        semantic_weight: float = 0.55,
        keyword_weight: float = 0.45,
        identifier_boost: float = 0.35,
        rrf_k: int = 60,
    ) -> None:
        self._semantic_weight = semantic_weight
        self._keyword_weight = keyword_weight
        self._identifier_boost = identifier_boost
        self._rrf_k = rrf_k

    def fuse_and_deduplicate(
        self,
        *,
        query: str,
        semantic_chunks: Sequence[RetrievedChunk],
        corpus_chunks: Sequence[RetrievedChunk],
        top_k: int,
    ) -> list[RankedHybridChunk]:
        """Combine semantic, keyword, and exact identifier matches, deduplicate, and rank."""
        chunk_by_id: dict[str, RetrievedChunk] = {}
        for chunk in semantic_chunks:
            chunk_by_id[chunk.chunk_id] = chunk
        for chunk in corpus_chunks:
            chunk_by_id.setdefault(chunk.chunk_id, chunk)

        if not chunk_by_id:
            return []

        semantic_ranks = {
            chunk.chunk_id: rank + 1 for rank, chunk in enumerate(semantic_chunks)
        }

        lexical_scores, matched_ids_map = self._score_lexical_and_identifiers(
            query=query,
            chunks=list(chunk_by_id.values()),
        )

        # Rank chunks that had positive lexical/identifier scores
        lexical_sorted = sorted(
            ((cid, score) for cid, score in lexical_scores.items() if score > 0.0),
            key=lambda item: item[1],
            reverse=True,
        )
        lexical_ranks = {cid: rank + 1 for rank, (cid, _) in enumerate(lexical_sorted)}

        ranked: list[RankedHybridChunk] = []
        for cid, chunk in chunk_by_id.items():
            sem_rank = semantic_ranks.get(cid)
            lex_rank = lexical_ranks.get(cid)
            matched_ids = matched_ids_map.get(cid, [])

            sem_rrf = (1.0 / (self._rrf_k + sem_rank)) if sem_rank is not None else 0.0
            lex_rrf = (1.0 / (self._rrf_k + lex_rank)) if lex_rank is not None else 0.0

            # Normalize RRF into ~[0, 1] scale relative to rank 1
            max_rrf = 1.0 / (self._rrf_k + 1)
            sem_norm = sem_rrf / max_rrf if sem_rrf else 0.0
            lex_norm = lex_rrf / max_rrf if lex_rrf else 0.0

            id_bonus = self._identifier_boost * min(len(matched_ids), 3)
            hybrid_score = round(
                (self._semantic_weight * sem_norm)
                + (self._keyword_weight * lex_norm)
                + id_bonus,
                6,
            )

            sources: list[str] = []
            if sem_rank is not None:
                sources.append("semantic")
            if lex_rank is not None and not matched_ids:
                sources.append("keyword")
            elif lex_rank is not None:
                sources.append("keyword")
            if matched_ids:
                sources.append("identifier")

            if hybrid_score > 0.0:
                ranked.append(
                    RankedHybridChunk(
                        chunk=chunk,
                        hybrid_score=hybrid_score,
                        matched_identifiers=matched_ids,
                        match_sources=sources,
                    )
                )

        ranked.sort(
            key=lambda item: (
                item.hybrid_score,
                item.chunk.score if item.chunk.score is not None else 0.0,
            ),
            reverse=True,
        )

        return self._deduplicate_snippets(ranked, top_k=top_k)

    def _score_lexical_and_identifiers(
        self,
        *,
        query: str,
        chunks: Sequence[RetrievedChunk],
    ) -> tuple[dict[str, float], dict[str, list[str]]]:
        query_tokens = tokenize_code_text(query)
        identifiers = extract_code_identifiers(query)

        doc_tokens_map: dict[str, Counter[str]] = {}
        doc_freq: Counter[str] = Counter()
        for chunk in chunks:
            meta = chunk.metadata or {}
            searchable = " ".join(
                filter(
                    None,
                    [
                        chunk.content,
                        str(meta.get("symbol_name") or ""),
                        str(meta.get("file_path") or ""),
                    ],
                )
            )
            tokens = tokenize_code_text(searchable)
            counts = Counter(tokens)
            doc_tokens_map[chunk.chunk_id] = counts
            for tok in counts:
                doc_freq[tok] += 1

        total_docs = max(len(chunks), 1)
        scores: dict[str, float] = {}
        matched_ids_map: dict[str, list[str]] = {}

        for chunk in chunks:
            cid = chunk.chunk_id
            counts = doc_tokens_map[cid]
            doc_len = max(sum(counts.values()), 1)

            kw_score = 0.0
            for q_tok in query_tokens:
                tf = counts.get(q_tok, 0)
                if tf > 0:
                    idf = math.log((total_docs + 1) / (doc_freq[q_tok] + 1)) + 1.0
                    kw_score += (tf / doc_len) * idf

            meta = chunk.metadata or {}
            symbol_name = str(meta.get("symbol_name") or "")
            file_path = str(meta.get("file_path") or "")

            field_tokens = set(tokenize_code_text(f"{file_path} {symbol_name}"))
            field_overlap = sum(1 for q_tok in set(query_tokens) if q_tok in field_tokens)
            field_boost = min(field_overlap, 4) * 0.35

            matched_ids: list[str] = []
            id_score = 0.0
            for ident in identifiers:
                pattern = re.compile(rf"\b{re.escape(ident)}\b")
                if symbol_name and symbol_name == ident:
                    matched_ids.append(ident)
                    id_score += 3.0
                elif pattern.search(chunk.content) or pattern.search(file_path):
                    matched_ids.append(ident)
                    id_score += 1.5

            scores[cid] = kw_score + id_score + field_boost
            if matched_ids:
                matched_ids_map[cid] = matched_ids

        return scores, matched_ids_map

    @staticmethod
    def _deduplicate_snippets(
        ranked: Sequence[RankedHybridChunk],
        *,
        top_k: int,
        max_per_file: int = 2,
    ) -> list[RankedHybridChunk]:
        deduped: list[RankedHybridChunk] = []
        overflow: list[RankedHybridChunk] = []
        seen_ids: set[str] = set()
        seen_snippets: set[tuple[str, int | None, int | None, str]] = set()
        file_counts: Counter[str] = Counter()

        for item in ranked:
            cid = item.chunk.chunk_id
            if cid in seen_ids:
                continue

            meta = item.chunk.metadata or {}
            fp = str(meta.get("file_path") or "")
            snippet_key = (
                fp,
                meta.get("start_line"),
                meta.get("end_line"),
                item.chunk.content.strip(),
            )
            if snippet_key in seen_snippets:
                continue

            seen_ids.add(cid)
            seen_snippets.add(snippet_key)

            if top_k >= 3 and fp and file_counts[fp] >= max_per_file:
                overflow.append(item)
                continue

            file_counts[fp] += 1
            deduped.append(item)
            if len(deduped) >= top_k:
                break

        if len(deduped) < top_k and overflow:
            deduped.extend(overflow[: top_k - len(deduped)])

        return deduped
