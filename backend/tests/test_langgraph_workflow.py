import asyncio
import logging

from app.agents import RepoMindState, build_repomind_graph, run_repomind_workflow


def test_default_langgraph_workflow_executes_and_logs(caplog) -> None:
    with caplog.at_level(logging.INFO):
        final_state = asyncio.run(
            run_repomind_workflow(
                question="How does authentication work?",
                owner="fastapi",
                repository="fastapi",
                branch="master",
            )
        )

    assert final_state["question"] == "How does authentication work?"
    assert final_state["owner"] == "fastapi"
    assert final_state["repository"] == "fastapi"
    assert final_state["branch"] == "master"
    assert final_state["query_category"] == "CODE_QA"
    assert final_state["query_classification"] is not None
    assert final_state["analysis_results"]["handled_by"] == "code_qa_node"
    assert final_state["analysis_results"]["status"] == "completed"
    assert final_state["error"] is None
    assert final_state["final_response"] is not None
    assert "fastapi/fastapi" in final_state["final_response"]

    messages = [record.getMessage() for record in caplog.records]
    assert any("Starting RepoMind LangGraph execution" in m for m in messages)
    assert any("Completed RepoMind LangGraph execution" in m for m in messages)


def test_custom_nodes_update_shared_state_end_to_end() -> None:
    async def classify(state: RepoMindState) -> dict:
        return {"query_category": "ARCHITECTURE"}

    async def custom_arch_node(state: RepoMindState) -> dict:
        return {
            "retrieved_code": [{"file_path": "app/main.py", "content": "app = FastAPI()"}],
            "analysis_results": {"summary": "Modular FastAPI setup"},
            "citations": [{"file_path": "app/main.py", "start_line": 1}],
            "final_response": f"Category={state['query_category']}: Modular FastAPI setup",
        }

    graph = build_repomind_graph(
        classify_node=classify,
        node_overrides={"architecture_node": custom_arch_node},
    )
    final_state = asyncio.run(
        run_repomind_workflow(
            question="Describe the architecture",
            owner="acme",
            repository="repomind",
            graph=graph,
        )
    )

    assert final_state["query_category"] == "ARCHITECTURE"
    assert len(final_state["retrieved_code"]) == 1
    assert final_state["citations"] == [{"file_path": "app/main.py", "start_line": 1}]
    assert final_state["final_response"] == "Category=ARCHITECTURE: Modular FastAPI setup"
    assert final_state["error"] is None


def test_workflow_routes_to_end_on_state_error_and_captures_exceptions() -> None:
    empty_state = asyncio.run(
        run_repomind_workflow(
            question="   ",
            owner="acme",
            repository="repomind",
        )
    )
    assert empty_state["error"] == {
        "code": "EMPTY_QUESTION",
        "message": "Question cannot be empty",
    }
    assert empty_state["final_response"] is None

    async def exploding_node(_: RepoMindState) -> dict:
        raise RuntimeError("node exploded")

    broken_graph = build_repomind_graph(
        node_overrides={"code_qa_node": exploding_node},
    )
    err_state = asyncio.run(
        run_repomind_workflow(
            question="How does auth work?",
            owner="acme",
            repository="repomind",
            graph=broken_graph,
        )
    )
    assert err_state["error"] is not None
    assert err_state["error"]["code"] == "WORKFLOW_EXECUTION_ERROR"
    assert err_state["error"]["error_type"] == "RuntimeError"
