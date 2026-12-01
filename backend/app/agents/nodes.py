from typing import Any

from app.agents.architecture import ArchitectureAnalyzer
from app.agents.bug_analysis import BugAnalyzer
from app.agents.dependency_analysis import DependencyAnalyzer
from app.agents.documentation import DocumentationGenerator
from app.agents.state import RepoMindState
from app.core.exceptions import AppException
from app.core.logging import get_logger
from app.rag.qa_chain import CodebaseQAChain

logger = get_logger(__name__)


def _build_node_output(
    state: RepoMindState,
    *,
    node_name: str,
    summary_prefix: str,
) -> dict[str, Any]:
    repo_full = f"{state['owner']}/{state['repository']}"
    logger.info(
        "Executing specialized LangGraph node",
        extra={
            "node": node_name,
            "owner": state["owner"],
            "repository": state["repository"],
            "query_category": state.get("query_category"),
        },
    )
    return {
        "analysis_results": {
            **state.get("analysis_results", {}),
            "handled_by": node_name,
            "category": state.get("query_category"),
            "status": "completed",
        },
        "final_response": f"[{node_name}] {summary_prefix} for `{repo_full}`: {state['question']}",
        "citations": state.get("citations", []),
    }


async def code_qa_node(state: RepoMindState) -> dict[str, Any]:
    """Handle CODE_QA queries (placeholder when no CodebaseQAChain is bound)."""
    return _build_node_output(
        state,
        node_name="code_qa_node",
        summary_prefix="Code Q&A analysis",
    )


def make_code_qa_node(qa_chain: CodebaseQAChain):
    """Create a LangGraph code_qa_node backed by CodebaseQAChain."""

    async def _code_qa_node(state: RepoMindState) -> dict[str, Any]:
        owner = state["owner"]
        repository = state["repository"]
        branch = state.get("branch") or "main"
        question = state["question"]

        try:
            qa_response = await qa_chain.ask(
                owner=owner,
                repository=repository,
                question=question,
                default_branch=branch,
            )
        except AppException as exc:
            logger.warning(
                "code_qa_node failed with application error",
                extra={"owner": owner, "repository": repository, "code": exc.code},
            )
            return {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            }
        except Exception as exc:
            logger.error(
                "code_qa_node failed unexpectedly",
                extra={"owner": owner, "repository": repository, "error_type": type(exc).__name__},
            )
            return {
                "error": {
                    "code": "CODE_QA_ERROR",
                    "message": "Failed to execute code Q&A analysis",
                    "error_type": type(exc).__name__,
                }
            }

        retrieved_code = [s.model_dump() for s in qa_response.sources]
        citations = [c.model_dump() for c in qa_response.citations]

        logger.info(
            "code_qa_node completed",
            extra={
                "owner": owner,
                "repository": repository,
                "citation_count": len(citations),
                "insufficient_context": qa_response.insufficient_context,
                "citation_valid": qa_response.citation_valid,
            },
        )

        return {
            "retrieved_code": retrieved_code,
            "citations": citations,
            "final_response": qa_response.answer,
            "analysis_results": {
                **state.get("analysis_results", {}),
                "handled_by": "code_qa_node",
                "category": state.get("query_category"),
                "status": "insufficient_context" if qa_response.insufficient_context else "completed",
                "insufficient_context": qa_response.insufficient_context,
                "citation_valid": qa_response.citation_valid,
                "unverified_references": qa_response.unverified_references,
                "supporting_chunk_ids": qa_response.supporting_chunk_ids,
                "referenced_files": qa_response.referenced_files,
                "referenced_symbols": qa_response.referenced_symbols,
                "model": qa_response.model,
                "retrieval_mode": qa_response.retrieval_mode,
                "duration_ms": qa_response.duration_ms,
            },
        }

    return _code_qa_node


async def architecture_node(state: RepoMindState) -> dict[str, Any]:
    """Handle ARCHITECTURE queries (placeholder when no ArchitectureAnalyzer is bound)."""
    return _build_node_output(
        state,
        node_name="architecture_node",
        summary_prefix="Architecture analysis",
    )


def make_architecture_node(analyzer: ArchitectureAnalyzer):
    """Create a LangGraph architecture_node backed by ArchitectureAnalyzer."""

    async def _architecture_node(state: RepoMindState) -> dict[str, Any]:
        owner = state["owner"]
        repository = state["repository"]
        question = state["question"]

        try:
            report, retrieved_matches = await analyzer.analyze(
                owner=owner,
                repository=repository,
                question=question,
            )
        except AppException as exc:
            logger.warning(
                "architecture_node failed with application error",
                extra={"owner": owner, "repository": repository, "code": exc.code},
            )
            return {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            }
        except Exception as exc:
            logger.error(
                "architecture_node failed unexpectedly",
                extra={"owner": owner, "repository": repository, "error_type": type(exc).__name__},
            )
            return {
                "error": {
                    "code": "ARCHITECTURE_ANALYSIS_ERROR",
                    "message": "Failed to execute architecture analysis",
                    "error_type": type(exc).__name__,
                }
            }

        logger.info(
            "architecture_node completed",
            extra={
                "owner": owner,
                "repository": repository,
                "components_count": len(report.major_components),
                "citation_valid": report.citation_valid,
            },
        )

        return {
            "retrieved_code": [m.model_dump() for m in retrieved_matches],
            "citations": [c.model_dump() for c in report.citations],
            "final_response": report.to_markdown(),
            "analysis_results": {
                **state.get("analysis_results", {}),
                "handled_by": "architecture_node",
                "category": state.get("query_category"),
                "status": "completed",
                **report.model_dump(exclude={"citations"}),
            },
        }

    return _architecture_node


async def bug_analysis_node(state: RepoMindState) -> dict[str, Any]:
    """Handle BUG_ANALYSIS queries (placeholder when no BugAnalyzer is bound)."""
    return _build_node_output(
        state,
        node_name="bug_analysis_node",
        summary_prefix="Bug and risk analysis",
    )


def make_bug_analysis_node(analyzer: BugAnalyzer):
    """Create a LangGraph bug_analysis_node backed by BugAnalyzer."""

    async def _bug_analysis_node(state: RepoMindState) -> dict[str, Any]:
        owner = state["owner"]
        repository = state["repository"]
        question = state["question"]

        try:
            report, retrieved_matches = await analyzer.analyze(
                owner=owner,
                repository=repository,
                question=question,
            )
        except AppException as exc:
            logger.warning(
                "bug_analysis_node failed with application error",
                extra={"owner": owner, "repository": repository, "code": exc.code},
            )
            return {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            }
        except Exception as exc:
            logger.error(
                "bug_analysis_node failed unexpectedly",
                extra={"owner": owner, "repository": repository, "error_type": type(exc).__name__},
            )
            return {
                "error": {
                    "code": "BUG_ANALYSIS_ERROR",
                    "message": "Failed to execute bug analysis",
                    "error_type": type(exc).__name__,
                }
            }

        logger.info(
            "bug_analysis_node completed",
            extra={
                "owner": owner,
                "repository": repository,
                "finding_count": len(report.findings),
                "confirmed_count": report.confirmed_count,
                "possible_risk_count": report.possible_risk_count,
                "citation_valid": report.citation_valid,
            },
        )

        return {
            "retrieved_code": [m.model_dump() for m in retrieved_matches],
            "citations": [c.model_dump() for c in report.citations],
            "final_response": report.to_markdown(),
            "analysis_results": {
                **state.get("analysis_results", {}),
                "handled_by": "bug_analysis_node",
                "category": state.get("query_category"),
                "status": "insufficient_context" if report.insufficient_context else "completed",
                **report.model_dump(exclude={"citations"}),
            },
        }

    return _bug_analysis_node


async def dependency_analysis_node(state: RepoMindState) -> dict[str, Any]:
    """Handle DEPENDENCY_ANALYSIS queries (placeholder when no DependencyAnalyzer is bound)."""
    return _build_node_output(
        state,
        node_name="dependency_analysis_node",
        summary_prefix="Dependency analysis",
    )


def make_dependency_analysis_node(analyzer: DependencyAnalyzer):
    """Create a LangGraph dependency_analysis_node backed by DependencyAnalyzer."""

    async def _dependency_analysis_node(state: RepoMindState) -> dict[str, Any]:
        owner = state["owner"]
        repository = state["repository"]
        question = state["question"]

        try:
            report, used_chunks = await analyzer.analyze(
                owner=owner,
                repository=repository,
                question=question,
            )
        except AppException as exc:
            logger.warning(
                "dependency_analysis_node failed with application error",
                extra={"owner": owner, "repository": repository, "code": exc.code},
            )
            return {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            }
        except Exception as exc:
            logger.error(
                "dependency_analysis_node failed unexpectedly",
                extra={"owner": owner, "repository": repository, "error_type": type(exc).__name__},
            )
            return {
                "error": {
                    "code": "DEPENDENCY_ANALYSIS_ERROR",
                    "message": "Failed to execute dependency analysis",
                    "error_type": type(exc).__name__,
                }
            }

        return {
            "retrieved_code": [
                {"chunk_id": c.chunk_id, "content": c.content, "metadata": c.metadata}
                for c in used_chunks
            ],
            "citations": [c.model_dump() for c in report.citations],
            "final_response": report.to_markdown(),
            "analysis_results": {
                **state.get("analysis_results", {}),
                "handled_by": "dependency_analysis_node",
                "category": state.get("query_category"),
                "status": "completed" if report.manifest_files else "no_manifests_found",
                **report.model_dump(exclude={"citations"}),
            },
        }

    return _dependency_analysis_node


async def documentation_node(state: RepoMindState) -> dict[str, Any]:
    """Handle DOCUMENTATION queries (placeholder when no DocumentationGenerator is bound)."""
    return _build_node_output(
        state,
        node_name="documentation_node",
        summary_prefix="Documentation generation",
    )


def make_documentation_node(generator: DocumentationGenerator):
    """Create a LangGraph documentation_node backed by DocumentationGenerator."""

    async def _documentation_node(state: RepoMindState) -> dict[str, Any]:
        owner = state["owner"]
        repository = state["repository"]
        question = state["question"]

        try:
            report, retrieved_matches = await generator.generate(
                owner=owner,
                repository=repository,
                question=question,
            )
        except AppException as exc:
            logger.warning(
                "documentation_node failed with application error",
                extra={"owner": owner, "repository": repository, "code": exc.code},
            )
            return {
                "error": {
                    "code": exc.code,
                    "message": exc.message,
                    "details": exc.details,
                }
            }
        except Exception as exc:
            logger.error(
                "documentation_node failed unexpectedly",
                extra={"owner": owner, "repository": repository, "error_type": type(exc).__name__},
            )
            return {
                "error": {
                    "code": "DOCUMENTATION_ERROR",
                    "message": "Failed to generate documentation",
                    "error_type": type(exc).__name__,
                }
            }

        return {
            "retrieved_code": [m.model_dump() for m in retrieved_matches],
            "citations": [c.model_dump() for c in report.citations],
            "final_response": report.to_markdown(),
            "analysis_results": {
                **state.get("analysis_results", {}),
                "handled_by": "documentation_node",
                "category": state.get("query_category"),
                "status": "insufficient_context" if report.insufficient_context else "completed",
                **report.model_dump(exclude={"citations"}),
            },
        }

    return _documentation_node


async def general_node(state: RepoMindState) -> dict[str, Any]:
    """Handle GENERAL and unknown-category queries."""
    return _build_node_output(
        state,
        node_name="general_node",
        summary_prefix="General repository assistance",
    )


def make_general_node(qa_chain: CodebaseQAChain | None = None):
    """Create a LangGraph general_node that answers repo-overview or general queries."""

    async def _general_node(state: RepoMindState) -> dict[str, Any]:
        question = state["question"].strip()
        lower = question.lower().rstrip("!?., ")
        if lower in {"hi", "hello", "hey", "help", "who are you", "what can you do"}:
            return {
                "final_response": (
                    "I am RepoMind, an AI GitHub repository analyst. Ask me about code behavior, "
                    "architecture, potential bugs, dependencies, or documentation."
                ),
                "analysis_results": {
                    **state.get("analysis_results", {}),
                    "handled_by": "general_node",
                    "category": state.get("query_category"),
                    "status": "completed",
                },
            }

        if qa_chain is None:
            return _build_node_output(
                state,
                node_name="general_node",
                summary_prefix="General repository assistance",
            )

        try:
            qa_response = await qa_chain.ask(
                owner=state["owner"],
                repository=state["repository"],
                question=question,
                default_branch=state.get("branch") or "main",
            )
            return {
                "retrieved_code": [s.model_dump() for s in qa_response.sources],
                "citations": [c.model_dump() for c in qa_response.citations],
                "final_response": qa_response.answer,
                "analysis_results": {
                    **state.get("analysis_results", {}),
                    "handled_by": "general_node",
                    "category": state.get("query_category"),
                    "status": "insufficient_context" if qa_response.insufficient_context else "completed",
                    "referenced_files": qa_response.referenced_files,
                    "referenced_symbols": qa_response.referenced_symbols,
                },
            }
        except AppException:
            return _build_node_output(
                state,
                node_name="general_node",
                summary_prefix="General repository assistance",
            )

    return _general_node


async def generate_response_node(state: RepoMindState) -> dict[str, Any]:
    """Finalize structured output and response metadata before END."""
    verification = state.get("reference_verification") or {}
    analysis = dict(state.get("analysis_results", {}))
    final_response = state.get("final_response") or (
        f"Completed analysis for `{state['owner']}/{state['repository']}`."
    )

    analysis["finalized"] = True
    analysis["verification_status"] = verification.get("status", "verified")
    analysis["revision_count"] = state.get("revision_count", 0)
    analysis["citation_count"] = len(state.get("citations") or [])

    logger.info(
        "generate_response_node finalized workflow output",
        extra={
            "owner": state["owner"],
            "repository": state["repository"],
            "query_category": state.get("query_category"),
            "verification_status": analysis["verification_status"],
            "citation_count": analysis["citation_count"],
        },
    )

    return {
        "final_response": final_response,
        "analysis_results": analysis,
    }
