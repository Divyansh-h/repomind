import asyncio

from app.agents import (
    RepoMindState,
    build_repomind_graph,
    create_initial_state,
    run_repomind_workflow,
    verify_state_references,
)
from app.core.config import Settings


def test_valid_citations_pass_check_references() -> None:
    state = create_initial_state(
        question="How does auth work?",
        owner="acme",
        repository="api",
    )
    state["query_category"] = "CODE_QA"
    state["retrieved_code"] = [
        {
            "chunk_id": "chunk-1",
            "file_path": "app/auth.py",
            "start_line": 10,
            "end_line": 25,
        }
    ]
    state["citations"] = [
        {
            "chunk_id": "chunk-1",
            "file_path": "app/auth.py",
            "start_line": 10,
            "end_line": 25,
        }
    ]
    state["final_response"] = "Auth is handled in `app/auth.py` (lines 10-20)."

    update = verify_state_references(state, max_revisions=2)

    assert update["reference_verification"]["passed"] is True
    assert update["reference_verification"]["status"] == "verified"
    assert update["analysis_results"]["verification_status"] == "verified"
    assert len(update["citations"]) == 1


def test_invalid_line_numbers_and_chunk_ids_are_detected_and_removed() -> None:
    state = create_initial_state(
        question="How does auth work?",
        owner="acme",
        repository="api",
    )
    state["retrieved_code"] = [
        {
            "chunk_id": "chunk-1",
            "file_path": "app/auth.py",
            "start_line": 1,
            "end_line": 30,
        }
    ]
    state["citations"] = [
        {"chunk_id": "chunk-1", "file_path": "app/auth.py", "start_line": 1, "end_line": 20},
        {"chunk_id": "chunk-fake", "file_path": "app/auth.py", "start_line": 1, "end_line": 10},
        {"chunk_id": "chunk-1", "file_path": "app/invented.py", "start_line": 1, "end_line": 5},
    ]
    state["final_response"] = "See `app/auth.py` (lines 500-520) and `app/invented.py`."

    update = verify_state_references(state, max_revisions=2)
    ver = update["reference_verification"]

    assert ver["passed"] is False
    assert ver["status"] == "needs_revision"
    assert ver["invalid_file_paths"] == ["app/invented.py"]
    assert ver["invalid_line_references"] == ["app/auth.py:500-520"]
    assert ver["invalid_chunk_ids"] == ["chunk-fake"]
    assert len(update["citations"]) == 1
    assert update["citations"][0]["chunk_id"] == "chunk-1"


def test_revision_loop_succeeds_when_node_fixes_answer() -> None:
    attempts = 0

    async def revising_code_qa(state: RepoMindState) -> dict:
        nonlocal attempts
        attempts += 1
        retrieved = [{"chunk_id": "c1", "file_path": "app/auth.py", "start_line": 1, "end_line": 20}]
        if attempts == 1:
            return {
                "retrieved_code": retrieved,
                "citations": [{"chunk_id": "c1", "file_path": "app/fake.py"}],
                "final_response": "Auth is in `app/fake.py`.",
            }
        # Second attempt uses revision_feedback and cites only verified file
        assert state.get("revision_feedback") is not None
        return {
            "retrieved_code": retrieved,
            "citations": [{"chunk_id": "c1", "file_path": "app/auth.py", "start_line": 1, "end_line": 20}],
            "final_response": "Auth is implemented in `app/auth.py` (lines 1-20).",
        }

    graph = build_repomind_graph(
        max_revisions=2,
        node_overrides={"code_qa_node": revising_code_qa},
    )
    final_state = asyncio.run(
        run_repomind_workflow(
            question="How does auth work?",
            owner="acme",
            repository="api",
            graph=graph,
        )
    )

    assert attempts == 2
    assert final_state["revision_count"] == 1
    assert final_state["reference_verification"]["status"] == "verified"
    assert final_state["reference_verification"]["passed"] is True
    assert "`app/auth.py`" in (final_state["final_response"] or "")


def test_revision_loop_prevents_infinite_loop_and_applies_safe_fallback() -> None:
    attempts = 0

    async def stubborn_hallucinating_node(_: RepoMindState) -> dict:
        nonlocal attempts
        attempts += 1
        return {
            "retrieved_code": [
                {"chunk_id": "c1", "file_path": "app/real.py", "start_line": 1, "end_line": 10}
            ],
            "citations": [{"chunk_id": "c1", "file_path": "app/real.py"}],
            "final_response": "Check `app/real.py` and `app/fabricated/secret.py`.",
        }

    settings = Settings(_env_file=None, MAX_REFERENCE_REVISIONS=2)
    graph = build_repomind_graph(
        max_revisions=settings.MAX_REFERENCE_REVISIONS,
        node_overrides={"code_qa_node": stubborn_hallucinating_node},
    )
    final_state = asyncio.run(
        run_repomind_workflow(
            question="How does auth work?",
            owner="acme",
            repository="api",
            graph=graph,
        )
    )

    # 1 initial pass + 2 revisions = 3 executions total, then stops
    assert attempts == 3
    assert final_state["revision_count"] == 2
    assert final_state["reference_verification"]["status"] == "fallback_applied"
    assert final_state["reference_verification"]["passed"] is False
    assert "app/fabricated/secret.py" not in (final_state["final_response"] or "")
    assert "`app/real.py`" in (final_state["final_response"] or "")
