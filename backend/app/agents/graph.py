from collections.abc import AsyncIterator, Awaitable, Callable
from typing import Any

from fastapi import Depends
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agents.architecture import ArchitectureAnalyzer, get_architecture_analyzer
from app.agents.bug_analysis import BugAnalyzer, get_bug_analyzer
from app.agents.classifier import QueryClassifier, get_query_classifier, make_classify_query_node
from app.agents.dependency_analysis import DependencyAnalyzer, get_dependency_analyzer
from app.agents.documentation import DocumentationGenerator, get_documentation_generator
from app.agents.nodes import (
    architecture_node,
    bug_analysis_node,
    code_qa_node,
    dependency_analysis_node,
    documentation_node,
    general_node,
    generate_response_node,
    make_architecture_node,
    make_bug_analysis_node,
    make_code_qa_node,
    make_dependency_analysis_node,
    make_documentation_node,
    make_general_node,
)
from app.agents.reference_checker import make_check_references_node
from app.agents.state import RepoMindState, create_initial_state
from app.core.config import Settings, get_settings
from app.core.logging import get_logger
from app.rag.qa_chain import CodebaseQAChain, get_codebase_qa_chain

logger = get_logger(__name__)

NodeFunc = Callable[[RepoMindState], dict[str, Any] | Awaitable[dict[str, Any]]]

CATEGORY_ROUTE_MAP: dict[str, str] = {
    "CODE_QA": "code_qa_node",
    "ARCHITECTURE": "architecture_node",
    "BUG_ANALYSIS": "bug_analysis_node",
    "DEPENDENCY_ANALYSIS": "dependency_analysis_node",
    "DOCUMENTATION": "documentation_node",
    "GENERAL": "general_node",
}


def route_after_classification(state: RepoMindState) -> str:
    """Conditionally route to the appropriate specialized node or END on error."""
    if state.get("error") is not None:
        logger.warning(
            "Routing workflow to END due to state error",
            extra={"owner": state["owner"], "repository": state["repository"]},
        )
        return "error"

    category = state.get("query_category")
    target = CATEGORY_ROUTE_MAP.get(category or "")
    if target is None:
        logger.warning(
            "Unknown query category; routing to general_node",
            extra={"query_category": category},
        )
        return "general_node"

    logger.info(
        "Routing query to specialized node",
        extra={"query_category": category, "target_node": target},
    )
    return target


def route_after_verification(state: RepoMindState) -> str:
    """Route back to the originating specialized node for revision or to generate_response."""
    if state.get("error") is not None:
        return "error"
    verification = state.get("reference_verification") or {}
    if verification.get("status") == "needs_revision":
        target = route_after_classification(state)
        return "generate_response" if target == "error" else target
    return "generate_response"


def build_repomind_graph(
    *,
    classify_node: NodeFunc | None = None,
    classifier: QueryClassifier | None = None,
    qa_chain: CodebaseQAChain | None = None,
    architecture_analyzer: ArchitectureAnalyzer | None = None,
    bug_analyzer: BugAnalyzer | None = None,
    dependency_analyzer: DependencyAnalyzer | None = None,
    documentation_generator: DocumentationGenerator | None = None,
    max_revisions: int | None = None,
    node_overrides: dict[str, NodeFunc] | None = None,
) -> CompiledStateGraph:
    """Build and compile the conditional-routing RepoMind LangGraph workflow."""
    overrides = node_overrides or {}
    resolved_max_revisions = (
        get_settings().MAX_REFERENCE_REVISIONS if max_revisions is None else max_revisions
    )
    workflow = StateGraph(RepoMindState)

    resolved_classify = classify_node or make_classify_query_node(classifier)
    workflow.add_node("classify_query", resolved_classify)

    default_code_qa = make_code_qa_node(qa_chain) if qa_chain is not None else code_qa_node
    default_arch = (
        make_architecture_node(architecture_analyzer)
        if architecture_analyzer is not None
        else architecture_node
    )
    default_bug = (
        make_bug_analysis_node(bug_analyzer)
        if bug_analyzer is not None
        else bug_analysis_node
    )
    default_dep = (
        make_dependency_analysis_node(dependency_analyzer)
        if dependency_analyzer is not None
        else dependency_analysis_node
    )
    default_doc = (
        make_documentation_node(documentation_generator)
        if documentation_generator is not None
        else documentation_node
    )
    default_general = (
        make_general_node(qa_chain) if qa_chain is not None else general_node
    )
    specialized_nodes: dict[str, NodeFunc] = {
        "code_qa_node": overrides.get("code_qa_node", default_code_qa),
        "architecture_node": overrides.get("architecture_node", default_arch),
        "bug_analysis_node": overrides.get("bug_analysis_node", default_bug),
        "dependency_analysis_node": overrides.get(
            "dependency_analysis_node", default_dep
        ),
        "documentation_node": overrides.get("documentation_node", default_doc),
        "general_node": overrides.get("general_node", default_general),
    }

    for node_name, node_fn in specialized_nodes.items():
        workflow.add_node(node_name, node_fn)

    check_refs_node = overrides.get(
        "check_references", make_check_references_node(max_revisions=resolved_max_revisions)
    )
    workflow.add_node("check_references", check_refs_node)
    workflow.add_node(
        "generate_response",
        overrides.get("generate_response", generate_response_node),
    )

    workflow.add_edge(START, "classify_query")

    route_targets: dict[str, str] = {
        "code_qa_node": "code_qa_node",
        "architecture_node": "architecture_node",
        "bug_analysis_node": "bug_analysis_node",
        "dependency_analysis_node": "dependency_analysis_node",
        "documentation_node": "documentation_node",
        "general_node": "general_node",
        "error": END,
    }
    workflow.add_conditional_edges(
        "classify_query",
        route_after_classification,
        route_targets,
    )

    for node_name in specialized_nodes:
        workflow.add_edge(node_name, "check_references")

    verification_targets: dict[str, str] = {
        "code_qa_node": "code_qa_node",
        "architecture_node": "architecture_node",
        "bug_analysis_node": "bug_analysis_node",
        "dependency_analysis_node": "dependency_analysis_node",
        "documentation_node": "documentation_node",
        "general_node": "general_node",
        "generate_response": "generate_response",
        "error": END,
    }
    workflow.add_conditional_edges(
        "check_references",
        route_after_verification,
        verification_targets,
    )
    workflow.add_edge("generate_response", END)

    compiled = workflow.compile()
    logger.info("Compiled RepoMind LangGraph workflow with conditional routing")
    return compiled


def get_graph_mermaid(graph: CompiledStateGraph | None = None) -> str:
    """Return a Mermaid diagram representation of the compiled RepoMind LangGraph."""
    compiled = graph or build_repomind_graph()
    return compiled.get_graph().draw_mermaid()


async def run_repomind_workflow(
    *,
    question: str,
    owner: str,
    repository: str,
    branch: str = "main",
    graph: CompiledStateGraph | None = None,
) -> RepoMindState:
    """Execute the compiled RepoMind LangGraph workflow for a user question."""
    compiled_graph = graph or build_repomind_graph()
    initial_state = create_initial_state(
        question=question,
        owner=owner,
        repository=repository,
        branch=branch,
    )

    logger.info(
        "Starting RepoMind LangGraph execution",
        extra={"owner": owner, "repository": repository, "branch": branch},
    )

    try:
        final_state: RepoMindState = await compiled_graph.ainvoke(initial_state)
    except Exception as exc:
        logger.error(
            "RepoMind LangGraph execution failed",
            extra={
                "owner": owner,
                "repository": repository,
                "error_type": type(exc).__name__,
            },
        )
        initial_state["error"] = {
            "code": "WORKFLOW_EXECUTION_ERROR",
            "message": str(exc),
            "error_type": type(exc).__name__,
        }
        return initial_state

    logger.info(
        "Completed RepoMind LangGraph execution",
        extra={
            "owner": owner,
            "repository": repository,
            "query_category": final_state.get("query_category"),
            "has_error": final_state.get("error") is not None,
        },
    )
    return final_state


async def stream_repomind_workflow(
    *,
    question: str,
    owner: str,
    repository: str,
    branch: str = "main",
    graph: CompiledStateGraph | None = None,
) -> AsyncIterator[tuple[str, dict[str, Any]]]:
    """Stream node-level updates from the compiled RepoMind LangGraph workflow."""
    compiled_graph = graph or build_repomind_graph()
    initial_state = create_initial_state(
        question=question,
        owner=owner,
        repository=repository,
        branch=branch,
    )

    logger.info(
        "Starting streaming RepoMind LangGraph execution",
        extra={"owner": owner, "repository": repository, "branch": branch},
    )

    async for update in compiled_graph.astream(initial_state, stream_mode="updates"):
        if isinstance(update, dict):
            for node_name, node_output in update.items():
                if isinstance(node_output, dict):
                    yield str(node_name), node_output


def get_repomind_graph(
    classifier: QueryClassifier = Depends(get_query_classifier),
    qa_chain: CodebaseQAChain = Depends(get_codebase_qa_chain),
    architecture_analyzer: ArchitectureAnalyzer = Depends(get_architecture_analyzer),
    bug_analyzer: BugAnalyzer = Depends(get_bug_analyzer),
    dependency_analyzer: DependencyAnalyzer = Depends(get_dependency_analyzer),
    documentation_generator: DocumentationGenerator = Depends(get_documentation_generator),
    settings: Settings = Depends(get_settings),
) -> CompiledStateGraph:
    """FastAPI dependency returning the fully-wired RepoMind LangGraph workflow."""
    return build_repomind_graph(
        classifier=classifier,
        qa_chain=qa_chain,
        architecture_analyzer=architecture_analyzer,
        bug_analyzer=bug_analyzer,
        dependency_analyzer=dependency_analyzer,
        documentation_generator=documentation_generator,
        max_revisions=settings.MAX_REFERENCE_REVISIONS,
    )
