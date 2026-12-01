import json
import re
from collections.abc import Awaitable, Callable
from typing import Any, Literal

from fastapi import Depends
from langchain_core.prompts import ChatPromptTemplate
from pydantic import BaseModel, Field

from app.agents.state import RepoMindState
from app.core.logging import get_logger
from app.rag.llm import LLMService, get_llm_service

logger = get_logger(__name__)

QueryCategory = Literal[
    "CODE_QA",
    "ARCHITECTURE",
    "BUG_ANALYSIS",
    "DEPENDENCY_ANALYSIS",
    "DOCUMENTATION",
    "GENERAL",
]

_HEURISTIC_RULES: list[tuple[QueryCategory, re.Pattern[str], float, str]] = [
    (
        "DOCUMENTATION",
        re.compile(
            r"\b(?:generate|write|create|draft)\s+(?:a\s+)?(?:readme|docs|documentation|docstring|docstrings|api\s+docs)\b",
            re.IGNORECASE,
        ),
        0.95,
        "Explicit request to generate documentation or docstrings",
    ),
    (
        "BUG_ANALYSIS",
        re.compile(
            r"\b(?:find|detect|check|scan|identify)\s+(?:possible\s+|potential\s+)?(?:bugs?|vulnerabilit(?:y|ies)|security\s+issues?|memory\s+leaks?|race\s+conditions?)\b",
            re.IGNORECASE,
        ),
        0.94,
        "Explicit request for bug or vulnerability analysis",
    ),
    (
        "DEPENDENCY_ANALYSIS",
        re.compile(
            r"\b(?:dependencies|dependency\s+graph|third[- ]party\s+(?:libraries|packages)|outdated\s+packages|requirements\.txt|package\.json|pom\.xml|go\.mod)\b",
            re.IGNORECASE,
        ),
        0.92,
        "Explicit request for dependency or package analysis",
    ),
    (
        "ARCHITECTURE",
        re.compile(
            r"\b(?:overall\s+architecture|system\s+architecture|high[- ]level\s+(?:design|architecture)|project\s+structure|folder\s+structure|module\s+interactions?)\b",
            re.IGNORECASE,
        ),
        0.93,
        "Explicit request for system architecture or structure overview",
    ),
    (
        "GENERAL",
        re.compile(
            r"^\s*(?:hi|hello|hey|help|who\s+are\s+you|what\s+can\s+you\s+do|thanks|thank\s+you)[\s!?.]*$",
            re.IGNORECASE,
        ),
        0.95,
        "General conversational greeting or capability question",
    ),
]

_CLASSIFIER_SYSTEM_PROMPT = """You are a query intent classifier for RepoMind, an AI GitHub repository analyst.
Classify the user's question into exactly ONE of these categories:
- CODE_QA: Questions about how specific code, functions, classes, endpoints, or features work.
- ARCHITECTURE: Questions about overall system architecture, design patterns, or module organization.
- BUG_ANALYSIS: Requests to find bugs, security vulnerabilities, edge cases, or code smells.
- DEPENDENCY_ANALYSIS: Questions about packages, libraries, imports, or dependency management.
- DOCUMENTATION: Requests to generate or improve READMEs, docstrings, or technical documentation.
- GENERAL: Greetings, meta-questions about RepoMind, or non-repository-specific queries.

If the question is ambiguous or spans multiple categories, choose the primary intent and set a lower confidence score (e.g., < 0.6)."""

_CLASSIFIER_PROMPT = ChatPromptTemplate.from_messages(
    [
        ("system", _CLASSIFIER_SYSTEM_PROMPT),
        ("human", "User question:\n{question}"),
    ]
)


class LLMQueryClassification(BaseModel):
    """Structured output schema expected from Gemini classification."""

    category: QueryCategory
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str = Field(..., min_length=1)


class QueryClassification(BaseModel):
    """Full classification result stored in LangGraph state."""

    category: QueryCategory
    confidence: float = Field(..., ge=0.0, le=1.0)
    reasoning: str
    source: Literal["heuristic", "llm", "fallback"]
    is_ambiguous: bool = False


class QueryClassifier:
    """Classifies user questions using fast heuristics first, then Gemini structured output."""

    def __init__(
        self,
        *,
        llm_service: LLMService | None = None,
        llm: Any | None = None,
        use_llm: bool = True,
        ambiguity_threshold: float = 0.6,
    ) -> None:
        self._llm_service = llm_service
        self._llm = llm
        self._use_llm = use_llm
        self._ambiguity_threshold = ambiguity_threshold

    async def classify(self, question: str) -> QueryClassification:
        """Classify a user question into one of the supported QueryCategory values."""
        cleaned = question.strip()
        if not cleaned:
            return QueryClassification(
                category="GENERAL",
                confidence=0.3,
                reasoning="Empty question defaulted to GENERAL",
                source="fallback",
                is_ambiguous=True,
            )

        heuristic = self._heuristic_classify(cleaned)
        if heuristic is not None:
            logger.info(
                "Query classified via heuristic",
                extra={"category": heuristic.category, "confidence": heuristic.confidence},
            )
            return heuristic

        if not self._use_llm or (self._llm is None and self._llm_service is None):
            return QueryClassification(
                category="CODE_QA",
                confidence=0.5,
                reasoning="Heuristic-only fallback to CODE_QA",
                source="fallback",
                is_ambiguous=True,
            )

        try:
            llm_result = await self._classify_with_llm(cleaned)
            is_ambiguous = llm_result.confidence < self._ambiguity_threshold
            result = QueryClassification(
                category=llm_result.category,
                confidence=round(llm_result.confidence, 4),
                reasoning=llm_result.reasoning,
                source="llm",
                is_ambiguous=is_ambiguous,
            )
            logger.info(
                "Query classified via Gemini",
                extra={
                    "category": result.category,
                    "confidence": result.confidence,
                    "is_ambiguous": result.is_ambiguous,
                },
            )
            return result
        except Exception as exc:
            logger.warning(
                "Gemini query classification failed; using fallback category",
                extra={"error_type": type(exc).__name__},
            )
            return QueryClassification(
                category="CODE_QA",
                confidence=0.3,
                reasoning="Fallback to CODE_QA after LLM classification failure",
                source="fallback",
                is_ambiguous=True,
            )

    def _heuristic_classify(self, question: str) -> QueryClassification | None:
        matches: list[tuple[QueryCategory, float, str]] = []
        for category, pattern, confidence, reasoning in _HEURISTIC_RULES:
            if pattern.search(question):
                matches.append((category, confidence, reasoning))

        # Only short-circuit LLM when exactly one heuristic rule matches unambiguously
        if len(matches) == 1:
            category, confidence, reasoning = matches[0]
            return QueryClassification(
                category=category,
                confidence=confidence,
                reasoning=reasoning,
                source="heuristic",
                is_ambiguous=False,
            )
        return None

    async def _classify_with_llm(self, question: str) -> LLMQueryClassification:
        model = self._llm if self._llm is not None else self._llm_service.get_chat_model(temperature=0.0)  # type: ignore[union-attr]

        if hasattr(model, "with_structured_output"):
            structured_llm = model.with_structured_output(LLMQueryClassification)
            chain = _CLASSIFIER_PROMPT | structured_llm
            raw = await chain.ainvoke({"question": question})
            if isinstance(raw, LLMQueryClassification):
                return raw
            return LLMQueryClassification.model_validate(raw)

        # Fallback for mock runnables returning JSON text or dict
        chain = _CLASSIFIER_PROMPT | model
        raw_msg = await chain.ainvoke({"question": question})
        content = getattr(raw_msg, "content", raw_msg)
        if isinstance(content, dict):
            return LLMQueryClassification.model_validate(content)
        return LLMQueryClassification.model_validate(json.loads(str(content)))


def make_classify_query_node(
    classifier: QueryClassifier | None = None,
) -> Callable[[RepoMindState], Awaitable[dict[str, Any]]]:
    """Create a LangGraph classify_query node bound to a QueryClassifier."""
    active_classifier = classifier or QueryClassifier(use_llm=False)

    async def classify_query(state: RepoMindState) -> dict[str, Any]:
        question = state["question"].strip()
        if not question:
            return {
                "error": {"code": "EMPTY_QUESTION", "message": "Question cannot be empty"},
            }

        classification = await active_classifier.classify(question)
        return {
            "query_category": classification.category,
            "query_classification": classification.model_dump(),
        }

    return classify_query


def get_query_classifier(
    llm_service: LLMService = Depends(get_llm_service),
) -> QueryClassifier:
    """FastAPI dependency returning a Gemini-backed QueryClassifier."""
    return QueryClassifier(llm_service=llm_service, use_llm=True)
