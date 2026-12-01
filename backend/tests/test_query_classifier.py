import asyncio
from typing import Any

import pytest
from langchain_core.runnables import RunnableLambda

from app.agents import (
    LLMQueryClassification,
    QueryClassifier,
    build_repomind_graph,
    run_repomind_workflow,
)


class _MockStructuredChatModel:
    """Mocks ChatGoogleGenerativeAI.with_structured_output()."""

    def __init__(self, response: LLMQueryClassification | Exception) -> None:
        self._response = response
        self.calls: int = 0

    def with_structured_output(self, schema: Any):
        async def _invoke(_: Any) -> LLMQueryClassification:
            self.calls += 1
            if isinstance(self._response, Exception):
                raise self._response
            return self._response

        return RunnableLambda(_invoke)


@pytest.mark.parametrize(
    ("question", "expected_category"),
    [
        ("Explain the overall architecture.", "ARCHITECTURE"),
        ("Find possible bugs in the payment module.", "BUG_ANALYSIS"),
        ("Analyze the dependencies in requirements.txt.", "DEPENDENCY_ANALYSIS"),
        ("Generate documentation for this function.", "DOCUMENTATION"),
        ("Hello!", "GENERAL"),
    ],
)
def test_heuristics_classify_clear_queries_without_llm_call(
    question: str,
    expected_category: str,
) -> None:
    mock_llm = _MockStructuredChatModel(
        LLMQueryClassification(category="CODE_QA", confidence=0.9, reasoning="unused")
    )
    classifier = QueryClassifier(llm=mock_llm, use_llm=True)

    result = asyncio.run(classifier.classify(question))

    assert result.category == expected_category
    assert result.source == "heuristic"
    assert result.confidence >= 0.9
    assert result.is_ambiguous is False
    assert mock_llm.calls == 0


@pytest.mark.parametrize(
    ("question", "llm_output", "expected_ambiguous"),
    [
        (
            "How does JWT authentication work?",
            LLMQueryClassification(
                category="CODE_QA",
                confidence=0.92,
                reasoning="Asks how JWT authentication code works",
            ),
            False,
        ),
        (
            "How are modules wired together across services?",
            LLMQueryClassification(
                category="ARCHITECTURE",
                confidence=0.88,
                reasoning="Asks about module wiring and architecture",
            ),
            False,
        ),
        (
            "Why might this token check fail under race conditions?",
            LLMQueryClassification(
                category="BUG_ANALYSIS",
                confidence=0.84,
                reasoning="Asks about potential failure/bug mode",
            ),
            False,
        ),
        (
            "Which libraries does the auth module import?",
            LLMQueryClassification(
                category="DEPENDENCY_ANALYSIS",
                confidence=0.86,
                reasoning="Asks about imported libraries",
            ),
            False,
        ),
        (
            "Summarize what this helper does for the onboarding guide.",
            LLMQueryClassification(
                category="DOCUMENTATION",
                confidence=0.82,
                reasoning="Requests documentation summary",
            ),
            False,
        ),
        (
            "Can you tell me more about this repo?",
            LLMQueryClassification(
                category="GENERAL",
                confidence=0.45,
                reasoning="Broad, ambiguous question",
            ),
            True,
        ),
    ],
)
def test_llm_classifies_all_categories_and_flags_ambiguous_queries(
    question: str,
    llm_output: LLMQueryClassification,
    expected_ambiguous: bool,
) -> None:
    mock_llm = _MockStructuredChatModel(llm_output)
    classifier = QueryClassifier(llm=mock_llm, use_llm=True)

    result = asyncio.run(classifier.classify(question))

    assert mock_llm.calls == 1
    assert result.category == llm_output.category
    assert result.confidence == llm_output.confidence
    assert result.source == "llm"
    assert result.is_ambiguous is expected_ambiguous


def test_classifier_falls_back_gracefully_when_llm_fails() -> None:
    mock_llm = _MockStructuredChatModel(RuntimeError("Gemini API unavailable"))
    classifier = QueryClassifier(llm=mock_llm, use_llm=True)

    result = asyncio.run(classifier.classify("How does JWT authentication work?"))

    assert mock_llm.calls == 1
    assert result.category == "CODE_QA"
    assert result.source == "fallback"
    assert result.confidence == 0.3
    assert result.is_ambiguous is True


def test_langgraph_stores_classification_in_state() -> None:
    mock_llm = _MockStructuredChatModel(
        LLMQueryClassification(
            category="CODE_QA",
            confidence=0.94,
            reasoning="Explains JWT authentication implementation",
        )
    )
    classifier = QueryClassifier(llm=mock_llm, use_llm=True)
    graph = build_repomind_graph(classifier=classifier)

    final_state = asyncio.run(
        run_repomind_workflow(
            question="How does JWT authentication work?",
            owner="acme",
            repository="api",
            graph=graph,
        )
    )

    assert final_state["query_category"] == "CODE_QA"
    assert final_state["query_classification"] == {
        "category": "CODE_QA",
        "confidence": 0.94,
        "reasoning": "Explains JWT authentication implementation",
        "source": "llm",
        "is_ambiguous": False,
    }
    assert final_state["error"] is None
