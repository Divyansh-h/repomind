import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from langgraph.graph.state import CompiledStateGraph

from app.agents.graph import (
    get_repomind_graph,
    run_repomind_workflow,
    stream_repomind_workflow,
)
from app.core.exceptions import AppException, BadRequestError, NotFoundError
from app.core.logging import get_logger
from app.rag.vector_store import VectorStoreService, get_vector_store_service
from app.schemas.chat import ChatCitation, ChatRequest, ChatResponseData
from app.schemas.common import APIResponse, ErrorResponse
from app.services.repository_validator import RepositoryValidator, get_repository_validator

logger = get_logger(__name__)

router = APIRouter(prefix="/chat", tags=["Chat"])


def _parse_repository_id(repository_id: str, validator: RepositoryValidator) -> tuple[str, str]:
    parts = repository_id.strip().strip("/").split("/")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        raise BadRequestError(
            message="repository_id must be in 'owner/repo' format.",
            details={"repository_id": repository_id},
        )
    owner, repo = parts[0], parts[1]
    validator.validate_owner_and_repo(owner, repo)
    return owner, repo


@router.post(
    "",
    response_model=APIResponse[ChatResponseData],
    responses={
        400: {"model": ErrorResponse, "description": "Invalid repository_id or question"},
        404: {"model": ErrorResponse, "description": "Repository index not found"},
        422: {"model": ErrorResponse, "description": "Request validation failed"},
        500: {"model": ErrorResponse, "description": "LangGraph workflow execution error"},
    },
    summary="Chat with an Indexed GitHub Repository",
    description=(
        "Validate repository context, verify the ChromaDB repository index exists, "
        "execute the RepoMind LangGraph workflow, and return the answer, classified query type, "
        "and source citations."
    ),
)
async def chat_with_repository(
    payload: ChatRequest,
    validator: RepositoryValidator = Depends(get_repository_validator),
    vector_store: VectorStoreService = Depends(get_vector_store_service),
    graph: CompiledStateGraph = Depends(get_repomind_graph),
) -> APIResponse[ChatResponseData]:
    """Execute the LangGraph workflow for a repository chat turn."""
    owner, repo = _parse_repository_id(payload.repository_id, validator)

    stats = vector_store.get_collection_stats(owner, repo)
    if stats.document_count == 0:
        raise NotFoundError(
            message=f"Repository '{owner}/{repo}' has not been indexed yet. Index it before chatting.",
            details={"repository_id": f"{owner}/{repo}", "collection_name": stats.collection_name},
        )

    final_state = await run_repomind_workflow(
        question=payload.question,
        owner=owner,
        repository=repo,
        branch=payload.branch,
        graph=graph,
    )

    workflow_error = final_state.get("error")
    if workflow_error is not None:
        error_msg = (
            workflow_error.get("message")
            if isinstance(workflow_error, dict)
            else str(workflow_error)
        )
        logger.error(
            "Chat workflow execution failed",
            extra={
                "repository_id": f"{owner}/{repo}",
                "conversation_id": payload.conversation_id,
                "error": error_msg,
            },
        )
        raise AppException(
            message=error_msg or "LangGraph workflow execution failed.",
            details={
                "repository_id": f"{owner}/{repo}",
                "conversation_id": payload.conversation_id,
            },
        )

    category = final_state.get("query_category") or "GENERAL"
    answer = (final_state.get("final_response") or "").strip()
    if not answer:
        answer = "I could not generate a grounded answer for that question from the indexed repository."

    verification = final_state.get("reference_verification") or {}
    verification_status = verification.get("status") or "verified"
    if verification_status not in ("verified", "needs_revision", "fallback_applied"):
        verification_status = "verified"

    raw_citations = final_state.get("citations") or []
    citations: list[ChatCitation] = []
    for item in raw_citations:
        if isinstance(item, dict) and item.get("file_path"):
            citations.append(
                ChatCitation(
                    chunk_id=str(item.get("chunk_id") or item["file_path"]),
                    file_path=str(item["file_path"]),
                    language=item.get("language"),
                    start_line=item.get("start_line"),
                    end_line=item.get("end_line"),
                    symbol_name=item.get("symbol_name"),
                    cited_in_answer=bool(item.get("cited_in_answer", True)),
                )
            )

    return APIResponse(
        message="Chat response generated successfully",
        data=ChatResponseData(
            repository_id=f"{owner}/{repo}",
            conversation_id=payload.conversation_id,
            question=payload.question,
            answer=answer,
            category=category,
            verification_status=verification_status,
            citations=citations,
            metadata={"collection_name": stats.collection_name},
        ),
    )


_STAGE_LABELS: dict[str, str] = {
    "classify_query": "Classifying question...",
    "code_qa_node": "Analyzing repository code...",
    "architecture_node": "Mapping repository architecture...",
    "bug_analysis_node": "Scanning for potential issues...",
    "dependency_analysis_node": "Inspecting project dependencies...",
    "documentation_node": "Generating documentation...",
    "general_node": "Preparing repository overview...",
    "check_references": "Verifying source citations...",
    "generate_response": "Finalizing response...",
}


def _format_sse(payload: dict[str, Any]) -> str:
    return f"data: {json.dumps(payload, ensure_ascii=False)}\n\n"


def _sanitize_citations(raw_citations: Any) -> list[dict[str, Any]]:
    sanitized: list[dict[str, Any]] = []
    if not isinstance(raw_citations, list):
        return sanitized
    for item in raw_citations:
        if isinstance(item, dict) and item.get("file_path"):
            sanitized.append(
                ChatCitation(
                    chunk_id=str(item.get("chunk_id") or item["file_path"]),
                    file_path=str(item["file_path"]),
                    language=item.get("language"),
                    start_line=item.get("start_line"),
                    end_line=item.get("end_line"),
                    symbol_name=item.get("symbol_name"),
                    cited_in_answer=bool(item.get("cited_in_answer", True)),
                ).model_dump()
            )
    return sanitized


def _chunk_text(text: str, chunk_size: int = 24) -> list[str]:
    if not text:
        return []
    return [text[i : i + chunk_size] for i in range(0, len(text), chunk_size)]


@router.post(
    "/stream",
    responses={
        400: {"model": ErrorResponse, "description": "Invalid repository_id or question"},
        404: {"model": ErrorResponse, "description": "Repository index not found"},
        422: {"model": ErrorResponse, "description": "Request validation failed"},
    },
    summary="Stream Chat Response with LangGraph",
    description=(
        "Validate repository context, verify the ChromaDB repository index exists, "
        "and stream LangGraph status updates, incremental answer deltas, citations, and completion events via SSE."
    ),
)
async def stream_chat_with_repository(
    payload: ChatRequest,
    request: Request,
    validator: RepositoryValidator = Depends(get_repository_validator),
    vector_store: VectorStoreService = Depends(get_vector_store_service),
    graph: CompiledStateGraph = Depends(get_repomind_graph),
) -> StreamingResponse:
    """Stream LangGraph workflow progress and assistant output as Server-Sent Events."""
    owner, repo = _parse_repository_id(payload.repository_id, validator)

    stats = vector_store.get_collection_stats(owner, repo)
    if stats.document_count == 0:
        raise NotFoundError(
            message=f"Repository '{owner}/{repo}' has not been indexed yet. Index it before chatting.",
            details={"repository_id": f"{owner}/{repo}", "collection_name": stats.collection_name},
        )

    async def event_stream() -> AsyncIterator[str]:
        collected_category: str = "GENERAL"
        collected_verification: str = "verified"
        collected_citations: list[dict[str, Any]] = []
        collected_answer: str = ""

        try:
            async for node_name, node_output in stream_repomind_workflow(
                question=payload.question,
                owner=owner,
                repository=repo,
                branch=payload.branch,
                graph=graph,
            ):
                if await request.is_disconnected():
                    logger.info(
                        "Client disconnected during streaming chat",
                        extra={"repository_id": f"{owner}/{repo}", "conversation_id": payload.conversation_id},
                    )
                    return

                if node_output.get("error") is not None:
                    err_obj = node_output["error"]
                    err_msg = (
                        err_obj.get("message")
                        if isinstance(err_obj, dict)
                        else "Workflow execution failed."
                    )
                    yield _format_sse(
                        {
                            "type": "error",
                            "code": "WORKFLOW_EXECUTION_ERROR",
                            "message": str(err_msg or "Workflow execution failed."),
                        }
                    )
                    return

                if node_output.get("query_category"):
                    collected_category = str(node_output["query_category"])

                verification = node_output.get("reference_verification")
                if isinstance(verification, dict) and verification.get("status"):
                    status_val = str(verification["status"])
                    if status_val in ("verified", "needs_revision", "fallback_applied"):
                        collected_verification = status_val

                if node_output.get("citations") is not None:
                    collected_citations = _sanitize_citations(node_output["citations"])

                if node_output.get("final_response"):
                    collected_answer = str(node_output["final_response"]).strip()

                stage_label = _STAGE_LABELS.get(node_name)
                if stage_label:
                    yield _format_sse(
                        {
                            "type": "status",
                            "stage": node_name,
                            "message": stage_label,
                        }
                    )

            if not collected_answer:
                collected_answer = (
                    "I could not generate a grounded answer for that question from the indexed repository."
                )

            for delta in _chunk_text(collected_answer):
                if await request.is_disconnected():
                    return
                yield _format_sse({"type": "delta", "content": delta})
                await asyncio.sleep(0)

            yield _format_sse(
                {
                    "type": "done",
                    "repository_id": f"{owner}/{repo}",
                    "conversation_id": payload.conversation_id,
                    "category": collected_category,
                    "verification_status": collected_verification,
                    "citations": collected_citations,
                    "answer": collected_answer,
                }
            )
        except asyncio.CancelledError:
            logger.info(
                "Streaming chat cancelled",
                extra={"repository_id": f"{owner}/{repo}", "conversation_id": payload.conversation_id},
            )
            return
        except Exception as exc:
            logger.error(
                "Streaming chat failed",
                extra={
                    "repository_id": f"{owner}/{repo}",
                    "conversation_id": payload.conversation_id,
                    "error_type": type(exc).__name__,
                },
            )
            yield _format_sse(
                {
                    "type": "error",
                    "code": "STREAM_ERROR",
                    "message": "An unexpected error occurred while streaming the response.",
                }
            )

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
