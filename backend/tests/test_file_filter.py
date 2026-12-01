from app.core.config import Settings
from app.schemas.repository import FileFilterConfig, TreeFileItem
from app.services.file_filter import FileFilter


def test_includes_common_source_languages_config_and_docs() -> None:
    files = [
        {"path": "app/main.py", "size": 500, "language": "Python"},
        {"path": "web/index.js", "size": 400, "language": "JavaScript"},
        {"path": "web/App.tsx", "size": 600, "language": "TypeScript"},
        {"path": "svc/Main.java", "size": 700, "language": "Java"},
        {"path": "cmd/server.go", "size": 550, "language": "Go"},
        {"path": "native/engine.cpp", "size": 800, "language": "C++"},
        {"path": "native/util.c", "size": 300, "language": "C"},
        {"path": "pyproject.toml", "size": 250, "is_important": True},
        {"path": "Dockerfile", "size": 180, "is_important": True},
        {"path": "README.md", "size": 1200, "is_important": True},
    ]

    result = FileFilter().filter_files(files)

    assert result.stats.total_input == 10
    assert result.stats.included_count == 10
    assert result.stats.excluded_count == 0
    assert result.stats.total_included_bytes == 5480
    assert result.stats.included_by_category == {"config": 2, "docs": 1, "source": 7}
    assert result.stats.limit_reached is False


def test_excludes_ignored_directories_binaries_compiled_and_lockfiles() -> None:
    files = [
        TreeFileItem(path="src/app.py", name="app.py", extension=".py", size=100, language="Python"),
        # Excluded directories
        TreeFileItem(path="node_modules/pkg/index.js", name="index.js", extension=".js", size=100),
        TreeFileItem(path=".git/HEAD", name="HEAD", extension=None, size=20),
        TreeFileItem(path="dist/app.js", name="app.js", extension=".js", size=100),
        TreeFileItem(path="build/out.py", name="out.py", extension=".py", size=100),
        TreeFileItem(path="vendor/lib.go", name="lib.go", extension=".go", size=100),
        TreeFileItem(path="coverage/lcov.info", name="lcov.info", extension=".info", size=100),
        TreeFileItem(path=".venv/lib/site.py", name="site.py", extension=".py", size=100),
        # Binaries & images
        TreeFileItem(path="assets/logo.png", name="logo.png", extension=".png", size=2048),
        TreeFileItem(path="docs/manual.pdf", name="manual.pdf", extension=".pdf", size=4096),
        TreeFileItem(path="data/archive.zip", name="archive.zip", extension=".zip", size=4096),
        # Compiled files
        TreeFileItem(path="src/app.pyc", name="app.pyc", extension=".pyc", size=200),
        TreeFileItem(path="bin/Main.class", name="Main.class", extension=".class", size=300),
        TreeFileItem(path="static/app.min.js", name="app.min.js", extension=".js", size=500),
        # Lock files
        TreeFileItem(path="package-lock.json", name="package-lock.json", extension=".json", size=5000),
        TreeFileItem(path="poetry.lock", name="poetry.lock", extension=".lock", size=4000),
        TreeFileItem(path="yarn.lock", name="yarn.lock", extension=".lock", size=3000),
        TreeFileItem(path="go.sum", name="go.sum", extension=".sum", size=1500),
    ]

    result = FileFilter().filter_files(files)

    assert result.stats.included_count == 1
    assert result.files[0].path == "src/app.py"
    assert result.stats.excluded_count == 17
    assert result.stats.excluded_by_reason["excluded_directory"] == 7
    assert result.stats.excluded_by_reason["binary_or_media"] == 3
    assert result.stats.excluded_by_reason["compiled_file"] == 3
    assert result.stats.excluded_by_reason["lock_file"] == 4


def test_detects_duplicate_paths_and_enforces_size_and_count_limits() -> None:
    files = [
        {"path": "src/a.py", "size": 400},
        {"path": "src/a.py", "size": 400},  # duplicate
        {"path": "/src/a.py", "size": 400},  # duplicate after leading slash normalization
        {"path": "src/huge.py", "size": 5000},  # exceeds max_file_size_bytes (1000)
        {"path": "src/b.py", "size": 400},  # fits (total 800)
        {"path": "src/c.py", "size": 400},  # exceeds max_total_size_bytes (900)
        {"path": "src/d.py", "size": 50},   # fits within 900? Wait: max_files=2 will reject it
    ]

    config = FileFilterConfig(
        max_file_size_bytes=1000,
        max_files=2,
        max_total_size_bytes=900,
    )
    result = FileFilter(config).filter_files(files)

    assert [f.path for f in result.files] == ["src/a.py", "src/b.py"]
    assert result.stats.duplicate_count == 2
    assert result.stats.limit_reached is True
    assert result.stats.total_included_bytes == 800
    assert result.stats.excluded_by_reason == {
        "duplicate": 2,
        "file_too_large": 1,
        "max_files_exceeded": 2,
    }


def test_enforces_total_size_limit_before_file_count_limit() -> None:
    files = [
        {"path": "src/a.py", "size": 600},
        {"path": "src/b.py", "size": 600},
    ]

    config = FileFilterConfig(
        max_file_size_bytes=1000,
        max_files=10,
        max_total_size_bytes=1000,
    )
    result = FileFilter(config).filter_files(files)

    assert [f.path for f in result.files] == ["src/a.py"]
    assert result.stats.limit_reached is True
    assert result.stats.excluded_by_reason == {"max_total_size_exceeded": 1}


def test_configurable_docs_config_and_custom_extensions() -> None:
    files = [
        {"path": "src/main.py", "size": 100},
        {"path": "src/query.graphql", "size": 100},
        {"path": "src/custom.proto", "size": 100},
        {"path": "README.md", "size": 100},
        {"path": "config.yaml", "size": 100},
    ]

    config = FileFilterConfig(
        include_docs=False,
        include_config=False,
        extra_excluded_dirs={"legacy"},
        extra_excluded_extensions={".py"},
        extra_included_extensions={"proto"},
    )
    result = FileFilter(config).filter_files(files)

    assert [f.path for f in result.files] == ["src/custom.proto"]
    assert result.stats.excluded_by_reason == {
        "config_disabled": 2,
        "custom_excluded_extension": 1,
        "docs_disabled": 1,
    }


def test_file_filter_from_settings() -> None:
    settings = Settings(
        _env_file=None,
        FILTER_MAX_FILE_SIZE_BYTES=1024,
        FILTER_MAX_FILES=1,
        FILTER_INCLUDE_DOCS=False,
    )
    file_filter = FileFilter.from_settings(settings)

    result = file_filter.filter_files(
        [
            {"path": "README.md", "size": 200},
            {"path": "app.py", "size": 200},
            {"path": "other.py", "size": 200},
        ]
    )

    assert [f.path for f in result.files] == ["app.py"]
    assert result.stats.limit_reached is True
    assert result.stats.excluded_by_reason == {
        "docs_disabled": 1,
        "max_files_exceeded": 1,
    }
