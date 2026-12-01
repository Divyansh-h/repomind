import asyncio

import pytest

from app.agents import (
    CATEGORY_ROUTE_MAP,
    RepoMindState,
    build_repomind_graph,
    get_graph_mermaid,
    route_after_classification,
    run_repomind_workflow,
)


@pytest.mark.parametrize(
    ("category", "expected_node"),
    [
        ("CODE_QA", "code_qa_node"),
        ("ARCHITECTURE", "architecture_node"),
        ("BUG_ANALYSIS", "bug_analysis_node"),
        ("DEPENDENCY_ANALYSIS", "dependency_analysis_node"),
        ("DOCUMENTATION", "documentation_node"),
        ("GENERAL", "general_node"),
    ],
)
def test_every_category_routes_only_to_its_target_node(
    category: str,
    expected_node: str,
) -> None:
    executed_nodes: list[str] = []

    def _make_spy(node_name: str):
        async def _spy(state: RepoMindState) -> dict:
            executed_nodes.append(node_name)
            return {
                "analysis_results": {"handled_by": node_name},
                "final_response": f"Handled by {node_name}: {state['question']}",
            }

        return _spy

    overrides = {node_name: _make_spy(node_name) for node_name in CATEGORY_ROUTE_MAP.values()}

    async def fixed_classifier(_: RepoMindState) -> dict:
        return {"query_category": category}

    graph = build_repomind_graph(classify_node=fixed_classifier, node_overrides=overrides)
    final_state = asyncio.run(
        run_repomind_workflow(
            question="Original user question",
            owner="acme",
            repository="repomind",
            graph=graph,
        )
    )

    assert executed_nodes == [expected_node]
    assert final_state["question"] == "Original user question"
    assert final_state["query_category"] == category
    assert final_state["analysis_results"]["handled_by"] == expected_node
    assert final_state["error"] is None


def test_unknown_category_routes_to_general_node() -> None:
    async def unknown_classifier(_: RepoMindState) -> dict:
        return {"query_category": "UNSUPPORTED_CUSTOM_TYPE"}

    graph = build_repomind_graph(classify_node=unknown_classifier)
    final_state = asyncio.run(
        run_repomind_workflow(
            question="Something unexpected",
            owner="acme",
            repository="repomind",
            graph=graph,
        )
    )

    assert final_state["analysis_results"]["handled_by"] == "general_node"
    assert final_state["question"] == "Something unexpected"
    assert final_state["error"] is None


def test_error_after_classification_skips_all_specialized_nodes() -> None:
    executed_nodes: list[str] = []

    def _make_spy(node_name: str):
        async def _spy(state: RepoMindState) -> dict:
            executed_nodes.append(node_name)
            return {}

        return _spy

    overrides = {node_name: _make_spy(node_name) for node_name in CATEGORY_ROUTE_MAP.values()}

    async def failing_classifier(_: RepoMindState) -> dict:
        return {"error": {"code": "CLASSIFIER_FAILED", "message": "boom"}}

    graph = build_repomind_graph(classify_node=failing_classifier, node_overrides=overrides)
    final_state = asyncio.run(
        run_repomind_workflow(
            question="Should not reach specialized nodes",
            owner="acme",
            repository="repomind",
            graph=graph,
        )
    )

    assert executed_nodes == []
    assert final_state["error"] == {"code": "CLASSIFIER_FAILED", "message": "boom"}
    assert route_after_classification(final_state) == "error"


def test_graph_mermaid_visualization_contains_all_nodes() -> None:
    mermaid = get_graph_mermaid()
    assert "classify_query" in mermaid
    for node_name in CATEGORY_ROUTE_MAP.values():
        assert node_name in mermaid
