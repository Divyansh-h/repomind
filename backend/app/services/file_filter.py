from collections import Counter
from collections.abc import Sequence
from pathlib import PurePosixPath
from typing import Any, Literal

from fastapi import Depends

from app.core.config import Settings, get_settings
from app.schemas.repository import (
    FileFilterConfig,
    FileFilterResult,
    FilteredFileItem,
    FilterStats,
    TreeFileItem,
)

_EXCLUDED_DIRS = frozenset(
    {
        ".git",
        ".hg",
        ".svn",
        "node_modules",
        "dist",
        "build",
        "out",
        "vendor",
        "coverage",
        "htmlcov",
        ".venv",
        "venv",
        "env",
        ".virtualenv",
        "__pycache__",
        ".pytest_cache",
        ".mypy_cache",
        ".ruff_cache",
        ".next",
        ".nuxt",
        "target",
        ".tox",
        ".eggs",
        ".cache",
    }
)

_LOCK_FILENAMES = frozenset(
    {
        "package-lock.json",
        "yarn.lock",
        "pnpm-lock.yaml",
        "bun.lockb",
        "bun.lock",
        "poetry.lock",
        "pipfile.lock",
        "uv.lock",
        "cargo.lock",
        "gemfile.lock",
        "composer.lock",
        "go.sum",
        "flake.lock",
        "pdm.lock",
    }
)

_COMPILED_EXTENSIONS = frozenset(
    {
        ".pyc",
        ".pyo",
        ".pyd",
        ".class",
        ".o",
        ".obj",
        ".so",
        ".dll",
        ".exe",
        ".dylib",
        ".a",
        ".lib",
        ".jar",
        ".war",
        ".ear",
        ".wasm",
        ".beam",
        ".elc",
        ".map",
    }
)

_COMPILED_SUFFIXES = (".min.js", ".min.css")

_BINARY_AND_MEDIA_EXTENSIONS = frozenset(
    {
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".bmp",
        ".ico",
        ".webp",
        ".svg",
        ".tiff",
        ".psd",
        ".mp3",
        ".mp4",
        ".wav",
        ".avi",
        ".mov",
        ".mkv",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
        ".bz2",
        ".xz",
        ".7z",
        ".rar",
        ".woff",
        ".woff2",
        ".ttf",
        ".eot",
        ".otf",
        ".db",
        ".sqlite",
        ".sqlite3",
        ".bin",
        ".dat",
        ".pickle",
        ".pkl",
        ".parquet",
        ".h5",
        ".onnx",
        ".pt",
        ".safetensors",
    }
)

_BINARY_FILENAMES = frozenset({".ds_store", "thumbs.db"})

_SOURCE_EXTENSIONS = frozenset(
    {
        ".py",
        ".pyi",
        ".js",
        ".mjs",
        ".cjs",
        ".jsx",
        ".ts",
        ".mts",
        ".tsx",
        ".java",
        ".kt",
        ".kts",
        ".go",
        ".rs",
        ".rb",
        ".php",
        ".c",
        ".h",
        ".cpp",
        ".cc",
        ".cxx",
        ".hpp",
        ".hh",
        ".hxx",
        ".cs",
        ".swift",
        ".scala",
        ".sh",
        ".bash",
        ".zsh",
        ".sql",
        ".html",
        ".htm",
        ".css",
        ".scss",
        ".sass",
        ".vue",
        ".svelte",
        ".r",
        ".dart",
        ".lua",
        ".ex",
        ".exs",
        ".erl",
        ".hs",
    }
)

_CONFIG_EXTENSIONS = frozenset(
    {
        ".json",
        ".yaml",
        ".yml",
        ".toml",
        ".ini",
        ".cfg",
        ".conf",
        ".xml",
        ".properties",
        ".tf",
        ".hcl",
        ".graphql",
        ".gql",
        ".prisma",
    }
)

_CONFIG_FILENAMES = frozenset(
    {
        "dockerfile",
        "makefile",
        "requirements.txt",
        "pipfile",
        "gemfile",
        "procfile",
        ".env.example",
        ".gitignore",
        ".dockerignore",
    }
)

_DOCS_EXTENSIONS = frozenset({".md", ".mdx", ".rst", ".txt"})


class FileFilter:
    """Configurable, reusable service for filtering repository files for AI analysis."""

    def __init__(self, config: FileFilterConfig | None = None) -> None:
        self._config = config or FileFilterConfig()
        self._excluded_dirs = _EXCLUDED_DIRS | {
            d.strip("/").lower() for d in self._config.extra_excluded_dirs
        }
        self._extra_excluded_exts = {
            self._normalize_ext(ext) for ext in self._config.extra_excluded_extensions
        }
        self._extra_included_exts = {
            self._normalize_ext(ext) for ext in self._config.extra_included_extensions
        }

    @classmethod
    def from_settings(cls, settings: Settings) -> "FileFilter":
        """Create a FileFilter configured from application Settings."""
        return cls(
            FileFilterConfig(
                max_file_size_bytes=settings.FILTER_MAX_FILE_SIZE_BYTES,
                max_files=settings.FILTER_MAX_FILES,
                max_total_size_bytes=settings.FILTER_MAX_TOTAL_SIZE_BYTES,
                include_docs=settings.FILTER_INCLUDE_DOCS,
                include_config=settings.FILTER_INCLUDE_CONFIG,
            )
        )

    def filter_files(
        self,
        entries: Sequence[TreeFileItem | dict[str, Any]],
    ) -> FileFilterResult:
        """Filter repository file entries and return kept files with detailed statistics."""
        included: list[FilteredFileItem] = []
        seen_paths: set[str] = set()
        excluded_reasons: Counter[str] = Counter()
        category_counts: Counter[str] = Counter()
        total_included_bytes = 0
        duplicate_count = 0
        limit_reached = False

        for raw_entry in entries:
            item = self._coerce_item(raw_entry)
            normalized_path = item.path.lstrip("/")

            if normalized_path in seen_paths:
                duplicate_count += 1
                excluded_reasons["duplicate"] += 1
                continue
            seen_paths.add(normalized_path)

            rejection_reason = self._check_exclusion_reason(normalized_path, item)
            if rejection_reason is not None:
                excluded_reasons[rejection_reason] += 1
                continue

            category = self._classify_file(item.name, item.extension)
            if category is None:
                excluded_reasons["unsupported_type"] += 1
                continue

            if category == "docs" and not self._config.include_docs:
                excluded_reasons["docs_disabled"] += 1
                continue

            if category == "config" and not self._config.include_config:
                excluded_reasons["config_disabled"] += 1
                continue

            if item.size > self._config.max_file_size_bytes:
                excluded_reasons["file_too_large"] += 1
                continue

            if len(included) >= self._config.max_files:
                limit_reached = True
                excluded_reasons["max_files_exceeded"] += 1
                continue

            if total_included_bytes + item.size > self._config.max_total_size_bytes:
                limit_reached = True
                excluded_reasons["max_total_size_exceeded"] += 1
                continue

            total_included_bytes += item.size
            category_counts[category] += 1
            included.append(
                FilteredFileItem(
                    path=normalized_path,
                    name=item.name,
                    extension=item.extension,
                    size=item.size,
                    language=item.language,
                    category=category,
                    is_important=item.is_important,
                )
            )

        excluded_count = sum(excluded_reasons.values())
        stats = FilterStats(
            total_input=len(entries),
            included_count=len(included),
            excluded_count=excluded_count,
            total_included_bytes=total_included_bytes,
            duplicate_count=duplicate_count,
            limit_reached=limit_reached,
            excluded_by_reason=dict(sorted(excluded_reasons.items())),
            included_by_category=dict(sorted(category_counts.items())),
        )
        return FileFilterResult(files=included, stats=stats)

    def _coerce_item(self, entry: TreeFileItem | dict[str, Any]) -> TreeFileItem:
        if isinstance(entry, TreeFileItem):
            return entry
        path = str(entry.get("path", ""))
        pure_path = PurePosixPath(path)
        return TreeFileItem(
            path=path,
            name=entry.get("name") or pure_path.name,
            extension=entry.get("extension") or (pure_path.suffix.lower() or None),
            size=int(entry.get("size") or 0),
            language=entry.get("language"),
            is_important=bool(entry.get("is_important", False)),
        )

    def _check_exclusion_reason(self, path: str, item: TreeFileItem) -> str | None:
        parts = PurePosixPath(path).parts
        if any(part.lower() in self._excluded_dirs for part in parts[:-1]):
            return "excluded_directory"

        lower_name = item.name.lower()
        if lower_name in _LOCK_FILENAMES:
            return "lock_file"

        if lower_name in _BINARY_FILENAMES:
            return "binary_or_media"

        if lower_name.endswith(_COMPILED_SUFFIXES):
            return "compiled_file"

        ext = (item.extension or "").lower()
        if ext in self._extra_excluded_exts:
            return "custom_excluded_extension"

        if ext in _COMPILED_EXTENSIONS:
            return "compiled_file"

        if ext in _BINARY_AND_MEDIA_EXTENSIONS:
            return "binary_or_media"

        return None

    def _classify_file(
        self,
        name: str,
        extension: str | None,
    ) -> Literal["source", "config", "docs"] | None:
        lower_name = name.lower()
        ext = (extension or "").lower()

        if ext in self._extra_included_exts or ext in _SOURCE_EXTENSIONS:
            return "source"

        if lower_name in _CONFIG_FILENAMES or ext in _CONFIG_EXTENSIONS:
            return "config"

        if ext in _DOCS_EXTENSIONS:
            return "docs"

        return None

    @staticmethod
    def _normalize_ext(ext: str) -> str:
        ext = ext.strip().lower()
        return ext if ext.startswith(".") else f".{ext}"


def get_file_filter(settings: Settings = Depends(get_settings)) -> FileFilter:
    """FastAPI dependency returning a FileFilter configured from Settings."""
    return FileFilter.from_settings(settings)
