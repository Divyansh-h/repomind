import json
import re
import time
import tomllib
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import PurePosixPath
from typing import Any, Literal

from fastapi import Depends
from pydantic import BaseModel, Field

from app.core.logging import get_logger
from app.rag.citations import ValidatedCitation
from app.rag.vector_store import RetrievedChunk, VectorStoreService, get_vector_store_service

logger = get_logger(__name__)

_MANIFEST_FILENAMES = frozenset(
    {
        "package.json",
        "requirements.txt",
        "pyproject.toml",
        "pom.xml",
        "go.mod",
        "cargo.toml",
    }
)

DependencyCategory = Literal[
    "web_framework",
    "ai_ml",
    "database_storage",
    "http_networking",
    "testing",
    "build_tooling",
    "ui_styling",
    "validation_serialization",
    "other",
]

# (category, is_framework, purpose)
_KNOWN_PACKAGES: dict[str, tuple[DependencyCategory, bool, str]] = {
    "fastapi": ("web_framework", True, "High-performance Python async web/API framework"),
    "django": ("web_framework", True, "Full-featured Python web framework"),
    "flask": ("web_framework", True, "Lightweight Python WSGI web framework"),
    "uvicorn": ("web_framework", False, "ASGI web server for Python async applications"),
    "express": ("web_framework", True, "Minimalist Node.js web application framework"),
    "next": ("web_framework", True, "Full-stack React framework with SSR and routing"),
    "react": ("ui_styling", True, "Component-based UI library for web interfaces"),
    "react-dom": ("ui_styling", False, "DOM renderer for React applications"),
    "vue": ("ui_styling", True, "Progressive JavaScript UI framework"),
    "tailwindcss": ("ui_styling", False, "Utility-first CSS framework"),
    "vite": ("build_tooling", True, "Fast frontend build tool and dev server"),
    "typescript": ("build_tooling", False, "Typed superset of JavaScript"),
    "pydantic": ("validation_serialization", False, "Data validation and settings management using Python type hints"),
    "pydantic-settings": ("validation_serialization", False, "Environment and .env configuration management for Pydantic"),
    "httpx": ("http_networking", False, "Async-capable Python HTTP client"),
    "axios": ("http_networking", False, "Promise-based HTTP client for browser and Node.js"),
    "langchain": ("ai_ml", True, "Framework for building LLM-powered applications"),
    "langchain-core": ("ai_ml", False, "Core abstractions and LCEL primitives for LangChain"),
    "langchain-google-genai": ("ai_ml", False, "Google Gemini integration for LangChain"),
    "langgraph": ("ai_ml", True, "Stateful multi-actor agent orchestration library"),
    "chromadb": ("database_storage", True, "Open-source embedding and vector database"),
    "sqlalchemy": ("database_storage", True, "Python SQL toolkit and ORM"),
    "prisma": ("database_storage", True, "Type-safe database ORM for Node.js/TypeScript"),
    "pytest": ("testing", False, "Python unit and integration testing framework"),
    "vitest": ("testing", False, "Vite-native JavaScript/TypeScript test runner"),
    "jest": ("testing", False, "JavaScript testing framework"),
    "spring-boot-starter-web": ("web_framework", True, "Spring Boot starter for building web and REST APIs"),
    "junit-jupiter": ("testing", False, "JUnit 5 testing framework for Java"),
    "github.com/gin-gonic/gin": ("web_framework", True, "High-performance Go HTTP web framework"),
    "axum": ("web_framework", True, "Ergonomic Rust async web framework"),
    "serde": ("validation_serialization", False, "Rust serialization/deserialization framework"),
    "tokio": ("build_tooling", True, "Asynchronous runtime for Rust"),
}

_REQ_LINE_RE = re.compile(r"^\s*([A-Za-z0-9_.-]+)(?:\[[^\]]+\])?\s*([<>=!~].+)?$")
_GO_REQ_RE = re.compile(r"^\s*([^\s]+)\s+(v[^\s]+)(?:\s*//\s*(indirect))?")


class DependencyItem(BaseModel):
    """Structured metadata for a single extracted dependency."""

    name: str
    version: str | None = None
    ecosystem: str
    source_file: str
    is_dev: bool = False
    is_framework: bool = False
    category: DependencyCategory = "other"
    purpose: str | None = None


class DuplicateDependency(BaseModel):
    """Represents a dependency declared multiple times or across manifests."""

    name: str
    occurrences: list[str]
    versions: list[str]


class DependencyAnalysisReport(BaseModel):
    """Structured dependency analysis report stored in LangGraph state."""

    owner: str
    repository: str
    manifest_files: list[str] = Field(default_factory=list)
    total_dependencies: int = Field(..., ge=0)
    direct_count: int = Field(..., ge=0)
    dev_count: int = Field(..., ge=0)
    dependencies: list[DependencyItem] = Field(default_factory=list)
    major_frameworks: list[DependencyItem] = Field(default_factory=list)
    grouped_by_category: dict[str, list[str]] = Field(default_factory=dict)
    duplicates: list[DuplicateDependency] = Field(default_factory=list)
    outdated_check_available: bool = False
    outdated_note: str = (
        "Outdated-version checks are skipped because live registry version metadata is not queried offline."
    )
    citations: list[ValidatedCitation] = Field(default_factory=list)
    duration_ms: float = Field(..., ge=0)

    def to_markdown(self) -> str:
        """Render a readable Markdown dependency report for final_response."""
        if not self.manifest_files:
            return (
                f"No supported dependency manifest files (`package.json`, `requirements.txt`, "
                f"`pyproject.toml`, `pom.xml`, `go.mod`, `Cargo.toml`) were found in `{self.owner}/{self.repository}`."
            )

        lines = [
            f"## Dependency Analysis ({self.owner}/{self.repository})",
            "",
            f"- **Manifests Analyzed**: {', '.join(f'`{f}`' for f in self.manifest_files)}",
            f"- **Total Dependencies**: {self.total_dependencies} ({self.direct_count} direct, {self.dev_count} dev)",
            "",
        ]

        if self.major_frameworks:
            lines.append("### Major Frameworks")
            for fw in self.major_frameworks:
                ver = f" `{fw.version}`" if fw.version else ""
                purpose = f" — {fw.purpose}" if fw.purpose else ""
                lines.append(f"- **{fw.name}**{ver} (`{fw.source_file}`){purpose}")
            lines.append("")

        if self.grouped_by_category:
            lines.append("### Dependencies by Category")
            for cat, names in sorted(self.grouped_by_category.items()):
                lines.append(f"- **{cat}**: {', '.join(f'`{n}`' for n in names)}")
            lines.append("")

        if self.duplicates:
            lines.append("### Potential Duplicate Dependencies")
            for dup in self.duplicates:
                lines.append(
                    f"- `{dup.name}` found in {', '.join(f'`{o}`' for o in dup.occurrences)}"
                )
            lines.append("")

        lines.append(f"_{self.outdated_note}_")
        return "\n".join(lines).strip()


class DependencyAnalyzer:
    """Deterministic dependency analyzer extracting structured metadata from repository manifests."""

    def __init__(self, *, vector_store: VectorStoreService) -> None:
        self._vector_store = vector_store

    async def analyze(
        self,
        *,
        owner: str,
        repository: str,
        question: str = "Analyze repository dependencies.",
    ) -> tuple[DependencyAnalysisReport, list[RetrievedChunk]]:
        """Extract and analyze dependencies from indexed manifest files."""
        start_time = time.perf_counter()

        corpus_chunks = self._vector_store.get_collection_documents(
            owner=owner,
            repository=repository,
        )

        manifest_chunks: dict[str, list[RetrievedChunk]] = defaultdict(list)
        for chunk in corpus_chunks:
            path = str((chunk.metadata or {}).get("file_path") or "").lstrip("./")
            if path and PurePosixPath(path).name.lower() in _MANIFEST_FILENAMES:
                manifest_chunks[path].append(chunk)

        manifest_files = sorted(manifest_chunks.keys())
        all_deps: list[DependencyItem] = []
        used_chunks: list[RetrievedChunk] = []

        for path in manifest_files:
            chunks = sorted(
                manifest_chunks[path],
                key=lambda c: int((c.metadata or {}).get("chunk_index", 0)),
            )
            used_chunks.extend(chunks)
            full_text = "\n".join(c.content for c in chunks)
            all_deps.extend(self._parse_manifest(path=path, content=full_text))

        grouped: dict[str, list[str]] = defaultdict(list)
        by_name: dict[str, list[DependencyItem]] = defaultdict(list)
        major_frameworks: list[DependencyItem] = []

        for dep in all_deps:
            grouped[dep.category].append(dep.name)
            by_name[dep.name.lower()].append(dep)
            if dep.is_framework:
                major_frameworks.append(dep)

        grouped_sorted = {
            cat: list(dict.fromkeys(names)) for cat, names in sorted(grouped.items())
        }

        duplicates = [
            DuplicateDependency(
                name=items[0].name,
                occurrences=[f"{i.source_file} ({'dev' if i.is_dev else 'direct'})" for i in items],
                versions=[i.version or "unspecified" for i in items],
            )
            for items in by_name.values()
            if len(items) > 1
        ]

        citations = [
            ValidatedCitation(
                chunk_id=c.chunk_id,
                file_path=str((c.metadata or {}).get("file_path") or ""),
                language=(c.metadata or {}).get("language"),
                start_line=(c.metadata or {}).get("start_line"),
                end_line=(c.metadata or {}).get("end_line"),
                symbol_name=(c.metadata or {}).get("symbol_name"),
                symbol_type=(c.metadata or {}).get("symbol_type"),
                cited_in_answer=True,
            )
            for c in used_chunks
        ]

        direct_count = sum(1 for d in all_deps if not d.is_dev)
        dev_count = sum(1 for d in all_deps if d.is_dev)
        duration_ms = round((time.perf_counter() - start_time) * 1000, 2)

        logger.info(
            "Dependency analysis completed",
            extra={
                "owner": owner,
                "repository": repository,
                "manifests": len(manifest_files),
                "total_dependencies": len(all_deps),
                "duplicate_count": len(duplicates),
                "duration_ms": duration_ms,
            },
        )

        return (
            DependencyAnalysisReport(
                owner=owner,
                repository=repository,
                manifest_files=manifest_files,
                total_dependencies=len(all_deps),
                direct_count=direct_count,
                dev_count=dev_count,
                dependencies=all_deps,
                major_frameworks=major_frameworks,
                grouped_by_category=grouped_sorted,
                duplicates=duplicates,
                citations=citations,
                duration_ms=duration_ms,
            ),
            used_chunks,
        )

    def _parse_manifest(self, *, path: str, content: str) -> list[DependencyItem]:
        filename = PurePosixPath(path).name.lower()
        if filename == "package.json":
            return self._parse_package_json(path, content)
        if filename == "requirements.txt":
            return self._parse_requirements_txt(path, content)
        if filename == "pyproject.toml":
            return self._parse_pyproject_toml(path, content)
        if filename == "pom.xml":
            return self._parse_pom_xml(path, content)
        if filename == "go.mod":
            return self._parse_go_mod(path, content)
        if filename == "cargo.toml":
            return self._parse_cargo_toml(path, content)
        return []

    def _make_item(
        self,
        *,
        name: str,
        version: str | None,
        ecosystem: str,
        source_file: str,
        is_dev: bool,
    ) -> DependencyItem:
        lower = name.lower()
        if lower in _KNOWN_PACKAGES:
            category, is_framework, purpose = _KNOWN_PACKAGES[lower]
        else:
            category = "testing" if is_dev and any(t in lower for t in ("test", "lint", "mock")) else "other"
            is_framework = False
            purpose = None

        return DependencyItem(
            name=name,
            version=version.strip() if isinstance(version, str) and version.strip() else None,
            ecosystem=ecosystem,
            source_file=source_file,
            is_dev=is_dev,
            is_framework=is_framework,
            category=category,
            purpose=purpose,
        )

    def _parse_package_json(self, path: str, content: str) -> list[DependencyItem]:
        try:
            data = json.loads(content)
        except json.JSONDecodeError:
            return []
        if not isinstance(data, dict):
            return []

        items: list[DependencyItem] = []
        for section, is_dev in (("dependencies", False), ("devDependencies", True)):
            deps = data.get(section)
            if isinstance(deps, dict):
                for name, version in deps.items():
                    items.append(
                        self._make_item(
                            name=str(name),
                            version=str(version) if version is not None else None,
                            ecosystem="npm",
                            source_file=path,
                            is_dev=is_dev,
                        )
                    )
        return items

    def _parse_requirements_txt(self, path: str, content: str) -> list[DependencyItem]:
        items: list[DependencyItem] = []
        for raw_line in content.splitlines():
            line = raw_line.split("#", 1)[0].strip()
            if not line or line.startswith(("-", "--")):
                continue
            match = _REQ_LINE_RE.match(line)
            if match:
                items.append(
                    self._make_item(
                        name=match.group(1),
                        version=match.group(2),
                        ecosystem="pypi",
                        source_file=path,
                        is_dev=False,
                    )
                )
        return items

    def _parse_pyproject_toml(self, path: str, content: str) -> list[DependencyItem]:
        try:
            data = tomllib.loads(content)
        except tomllib.TOMLDecodeError:
            return []

        items: list[DependencyItem] = []
        project = data.get("project")
        if isinstance(project, dict):
            for spec in project.get("dependencies", []) or []:
                match = _REQ_LINE_RE.match(str(spec))
                if match:
                    items.append(
                        self._make_item(
                            name=match.group(1),
                            version=match.group(2),
                            ecosystem="pypi",
                            source_file=path,
                            is_dev=False,
                        )
                    )
            opt = project.get("optional-dependencies")
            if isinstance(opt, dict):
                for group_name, specs in opt.items():
                    is_dev = group_name.lower() in {"dev", "test", "tests", "lint"}
                    for spec in specs or []:
                        match = _REQ_LINE_RE.match(str(spec))
                        if match:
                            items.append(
                                self._make_item(
                                    name=match.group(1),
                                    version=match.group(2),
                                    ecosystem="pypi",
                                    source_file=path,
                                    is_dev=is_dev,
                                )
                            )

        poetry = (data.get("tool") or {}).get("poetry")
        if isinstance(poetry, dict):
            for section, is_dev in (("dependencies", False), ("dev-dependencies", True)):
                deps = poetry.get(section)
                if isinstance(deps, dict):
                    for name, ver in deps.items():
                        if str(name).lower() == "python":
                            continue
                        ver_str = ver.get("version") if isinstance(ver, dict) else str(ver)
                        items.append(
                            self._make_item(
                                name=str(name),
                                version=ver_str,
                                ecosystem="pypi",
                                source_file=path,
                                is_dev=is_dev,
                            )
                        )
        return items

    def _parse_pom_xml(self, path: str, content: str) -> list[DependencyItem]:
        try:
            root = ET.fromstring(content)
        except ET.ParseError:
            return []

        items: list[DependencyItem] = []
        for dep_el in root.iter():
            if not dep_el.tag.endswith("dependency"):
                continue
            artifact = None
            version = None
            scope = None
            for child in dep_el:
                tag = child.tag.split("}", 1)[-1]
                if tag == "artifactId":
                    artifact = (child.text or "").strip()
                elif tag == "version":
                    version = (child.text or "").strip()
                elif tag == "scope":
                    scope = (child.text or "").strip().lower()
            if artifact:
                items.append(
                    self._make_item(
                        name=artifact,
                        version=version,
                        ecosystem="maven",
                        source_file=path,
                        is_dev=scope == "test",
                    )
                )
        return items

    def _parse_go_mod(self, path: str, content: str) -> list[DependencyItem]:
        items: list[DependencyItem] = []
        in_require_block = False
        for raw_line in content.splitlines():
            line = raw_line.strip()
            if line.startswith("require ("):
                in_require_block = True
                continue
            if in_require_block and line == ")":
                in_require_block = False
                continue
            if line.startswith("require "):
                line = line[len("require ") :].strip()
            elif not in_require_block:
                continue

            match = _GO_REQ_RE.match(line)
            if match:
                items.append(
                    self._make_item(
                        name=match.group(1),
                        version=match.group(2),
                        ecosystem="go",
                        source_file=path,
                        is_dev=False,
                    )
                )
        return items

    def _parse_cargo_toml(self, path: str, content: str) -> list[DependencyItem]:
        try:
            data = tomllib.loads(content)
        except tomllib.TOMLDecodeError:
            return []

        items: list[DependencyItem] = []
        for section, is_dev in (("dependencies", False), ("dev-dependencies", True)):
            deps = data.get(section)
            if isinstance(deps, dict):
                for name, val in deps.items():
                    ver_str = val.get("version") if isinstance(val, dict) else str(val)
                    items.append(
                        self._make_item(
                            name=str(name),
                            version=ver_str,
                            ecosystem="cargo",
                            source_file=path,
                            is_dev=is_dev,
                        )
                    )
        return items


def get_dependency_analyzer(
    vector_store: VectorStoreService = Depends(get_vector_store_service),
) -> DependencyAnalyzer:
    """FastAPI dependency returning a configured DependencyAnalyzer."""
    return DependencyAnalyzer(vector_store=vector_store)
