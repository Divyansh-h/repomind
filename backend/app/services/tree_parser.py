from collections import Counter
from pathlib import PurePosixPath
from typing import Any

from app.schemas.repository import RepositoryTreeData, TreeDirectoryItem, TreeFileItem

_EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "__pycache__",
        ".venv",
        "venv",
        ".env",
        "dist",
        "build",
        ".next",
        ".nuxt",
        "target",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".tox",
        ".eggs",
        "coverage",
        "htmlcov",
    }
)

_EXCLUDED_FILENAMES = frozenset(
    {
        ".DS_Store",
        "Thumbs.db",
        ".coverage",
    }
)

_EXCLUDED_EXTENSIONS = frozenset(
    {
        ".pyc",
        ".pyo",
        ".pyd",
        ".class",
        ".o",
        ".so",
        ".dll",
        ".exe",
        ".dylib",
        ".map",
    }
)

_EXCLUDED_SUFFIXES = (".min.js", ".min.css")

_IMPORTANT_FILENAMES = frozenset(
    {
        "readme.md",
        "readme.rst",
        "package.json",
        "requirements.txt",
        "pyproject.toml",
        "setup.py",
        "dockerfile",
        "docker-compose.yml",
        "docker-compose.yaml",
        "pom.xml",
        "go.mod",
        "cargo.toml",
        "tsconfig.json",
        "makefile",
        ".env.example",
    }
)

_EXTENSION_TO_LANGUAGE: dict[str, str] = {
    ".py": "Python",
    ".pyi": "Python",
    ".js": "JavaScript",
    ".mjs": "JavaScript",
    ".cjs": "JavaScript",
    ".jsx": "JavaScript",
    ".ts": "TypeScript",
    ".mts": "TypeScript",
    ".tsx": "TypeScript",
    ".java": "Java",
    ".kt": "Kotlin",
    ".kts": "Kotlin",
    ".go": "Go",
    ".rs": "Rust",
    ".rb": "Ruby",
    ".php": "PHP",
    ".c": "C",
    ".h": "C",
    ".cpp": "C++",
    ".cc": "C++",
    ".hpp": "C++",
    ".cs": "C#",
    ".swift": "Swift",
    ".scala": "Scala",
    ".sh": "Shell",
    ".bash": "Shell",
    ".zsh": "Shell",
    ".sql": "SQL",
    ".html": "HTML",
    ".htm": "HTML",
    ".css": "CSS",
    ".scss": "SCSS",
    ".sass": "SCSS",
    ".json": "JSON",
    ".yaml": "YAML",
    ".yml": "YAML",
    ".toml": "TOML",
    ".xml": "XML",
    ".md": "Markdown",
    ".mdx": "Markdown",
    ".tf": "Terraform",
    ".vue": "Vue",
    ".svelte": "Svelte",
    ".r": "R",
    ".dart": "Dart",
    ".lua": "Lua",
}

_FILENAME_TO_LANGUAGE: dict[str, str] = {
    "dockerfile": "Dockerfile",
    "makefile": "Makefile",
}


class RepositoryTreeParser:
    """Parses raw GitHub Git Tree entries into a filtered, structured repository tree."""

    def parse(
        self,
        *,
        owner: str,
        repo: str,
        default_branch: str,
        sha: str,
        raw_tree: list[dict[str, Any]],
        github_truncated: bool,
        max_items: int = 5000,
    ) -> RepositoryTreeData:
        files: list[TreeFileItem] = []
        directories: list[TreeDirectoryItem] = []
        important_files: list[str] = []
        language_counts: Counter[str] = Counter()
        excluded_count = 0
        cap_reached = False

        for entry in raw_tree:
            path = entry.get("path", "")
            entry_type = entry.get("type", "")

            if not path or self._should_exclude(path):
                excluded_count += 1
                continue

            if len(files) + len(directories) >= max_items:
                cap_reached = True
                break

            pure_path = PurePosixPath(path)
            name = pure_path.name

            if entry_type == "tree":
                directories.append(TreeDirectoryItem(path=path, name=name))
            elif entry_type == "blob":
                extension = pure_path.suffix.lower() or None
                language = self._detect_language(name=name, extension=extension)
                is_important = name.lower() in _IMPORTANT_FILENAMES

                if language:
                    language_counts[language] += 1
                if is_important:
                    important_files.append(path)

                files.append(
                    TreeFileItem(
                        path=path,
                        name=name,
                        extension=extension,
                        size=int(entry.get("size") or 0),
                        language=language,
                        is_important=is_important,
                    )
                )

        sorted_languages = dict(
            sorted(language_counts.items(), key=lambda item: (-item[1], item[0]))
        )

        return RepositoryTreeData(
            owner=owner,
            repository=repo,
            default_branch=default_branch,
            sha=sha,
            truncated=github_truncated or cap_reached,
            github_truncated=github_truncated,
            total_files=len(files),
            total_directories=len(directories),
            excluded_count=excluded_count,
            languages=sorted_languages,
            important_files=important_files,
            files=files,
            directories=directories,
        )

    def _should_exclude(self, path: str) -> bool:
        parts = PurePosixPath(path).parts
        if any(part in _EXCLUDED_DIRS for part in parts):
            return True

        filename = parts[-1]
        if filename in _EXCLUDED_FILENAMES:
            return True

        lower_name = filename.lower()
        if lower_name.endswith(_EXCLUDED_SUFFIXES):
            return True

        ext = PurePosixPath(lower_name).suffix
        return ext in _EXCLUDED_EXTENSIONS

    def _detect_language(self, *, name: str, extension: str | None) -> str | None:
        by_name = _FILENAME_TO_LANGUAGE.get(name.lower())
        if by_name:
            return by_name
        if extension:
            return _EXTENSION_TO_LANGUAGE.get(extension)
        return None
