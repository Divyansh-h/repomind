import ast
import re
from dataclasses import dataclass, field


@dataclass
class CodeSegment:
    """A logical unit of source code with line-number and symbol metadata."""

    content: str
    start_line: int
    end_line: int
    symbol_name: str | None = None
    symbol_type: str = "block"
    docstring: str | None = None


@dataclass
class ParsedStructure:
    """Result of structural parsing for a source file."""

    imports: list[str] = field(default_factory=list)
    segments: list[CodeSegment] = field(default_factory=list)


_JS_TS_DECL_RE = re.compile(
    r"^\s*(?:export\s+(?:default\s+)?)?"
    r"(?:"
    r"(?:async\s+)?function\s+(?P<func>[A-Za-z_$][\w$]*)"
    r"|(?:abstract\s+)?class\s+(?P<cls>[A-Za-z_$][\w$]*)"
    r"|(?:const|let|var)\s+(?P<arrow>[A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?(?:\([^)]*\)|[A-Za-z_$][\w$]*)\s*=>"
    r")"
)

_JS_TS_IMPORT_RE = re.compile(r"^\s*(?:import\s+.+|const\s+.+=\s*require\(.+\))")

_JAVA_IMPORT_RE = re.compile(r"^\s*import\s+(?:static\s+)?[\w.*]+;")
_JAVA_CLASS_RE = re.compile(
    r"^\s*(?:(?:public|protected|private|abstract|final|static|sealed|non-sealed)\s+)*"
    r"(?:class|interface|enum|record)\s+(?P<cls>[A-Za-z_]\w*)"
)
_JAVA_METHOD_RE = re.compile(
    r"^\s*(?:(?:public|protected|private|static|final|abstract|synchronized|native|default)\s+)+"
    r"(?:<[^>]+>\s+)?[\w\[\]<>.,?\s]+\s+(?P<method>[A-Za-z_]\w*)\s*\([^;]*\)\s*(?:throws\s+[\w,\s]+)?\{"
)


def parse_code_structure(content: str, language: str) -> ParsedStructure | None:
    """Parse source code into logical segments for supported languages.

    Returns None when the language is unsupported or parsing fails, allowing safe
    fallback to text-based splitting.
    """
    lang = language.lower()
    if lang == "python":
        return _parse_python_ast(content)
    if lang in {"javascript", "typescript"}:
        return _parse_brace_language(
            content,
            import_re=_JS_TS_IMPORT_RE,
            decl_patterns=[_JS_TS_DECL_RE],
        )
    if lang == "java":
        return _parse_brace_language(
            content,
            import_re=_JAVA_IMPORT_RE,
            decl_patterns=[_JAVA_CLASS_RE, _JAVA_METHOD_RE],
        )
    return None


def _parse_python_ast(content: str) -> ParsedStructure | None:
    try:
        tree = ast.parse(content)
    except (SyntaxError, ValueError):
        return None

    lines = content.splitlines()
    if not lines:
        return None

    imports: list[str] = []
    segments: list[CodeSegment] = []
    covered_ranges: list[tuple[int, int]] = []

    for node in tree.body:
        if isinstance(node, ast.Import):
            imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            names = ", ".join(alias.name for alias in node.names)
            imports.append(f"from {module} import {names}")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            start_line = node.lineno
            if node.decorator_list:
                start_line = min(start_line, *(d.lineno for d in node.decorator_list))
            start_line = _expand_leading_comments(lines, start_line, comment_prefixes=("#",))
            end_line = node.end_lineno or node.lineno

            if isinstance(node, ast.ClassDef):
                symbol_type = "class"
            elif isinstance(node, ast.AsyncFunctionDef):
                symbol_type = "async_function"
            else:
                symbol_type = "function"

            segment_text = "\n".join(lines[start_line - 1 : end_line])
            segments.append(
                CodeSegment(
                    content=segment_text,
                    start_line=start_line,
                    end_line=end_line,
                    symbol_name=node.name,
                    symbol_type=symbol_type,
                    docstring=ast.get_docstring(node),
                )
            )
            covered_ranges.append((start_line, end_line))

    all_segments = _fill_uncovered_segments(lines, segments, covered_ranges)
    return ParsedStructure(imports=imports, segments=all_segments)


def _parse_brace_language(
    content: str,
    *,
    import_re: re.Pattern[str],
    decl_patterns: list[re.Pattern[str]],
) -> ParsedStructure | None:
    lines = content.splitlines()
    if not lines:
        return None

    imports: list[str] = []
    segments: list[CodeSegment] = []
    covered_ranges: list[tuple[int, int]] = []

    idx = 0
    total_lines = len(lines)
    while idx < total_lines:
        line = lines[idx]
        if import_re.match(line):
            imports.append(line.strip())
            idx += 1
            continue

        matched_name, matched_type = _match_declaration(line, decl_patterns)
        if matched_name is None:
            idx += 1
            continue

        start_line = _expand_leading_comments(
            lines,
            idx + 1,
            comment_prefixes=("//", "/*", "*", "*/", "@"),
        )
        end_line = _find_brace_block_end(lines, idx)
        if end_line is None:
            idx += 1
            continue

        segment_text = "\n".join(lines[start_line - 1 : end_line])
        docstring = _extract_doc_comment(lines, start_line, idx + 1)
        segments.append(
            CodeSegment(
                content=segment_text,
                start_line=start_line,
                end_line=end_line,
                symbol_name=matched_name,
                symbol_type=matched_type,
                docstring=docstring,
            )
        )
        covered_ranges.append((start_line, end_line))
        idx = end_line

    if not segments and not imports:
        return None

    all_segments = _fill_uncovered_segments(lines, segments, covered_ranges)
    return ParsedStructure(imports=imports, segments=all_segments)


def _match_declaration(
    line: str,
    patterns: list[re.Pattern[str]],
) -> tuple[str | None, str]:
    for pattern in patterns:
        match = pattern.match(line)
        if not match:
            continue
        groups = match.groupdict()
        if groups.get("cls"):
            return groups["cls"], "class"
        if groups.get("func") or groups.get("arrow"):
            return groups.get("func") or groups.get("arrow"), "function"
        if groups.get("method"):
            return groups["method"], "method"
    return None, "block"


def _expand_leading_comments(
    lines: list[str],
    start_line: int,
    *,
    comment_prefixes: tuple[str, ...],
) -> int:
    """Walk upwards from 1-indexed start_line to include adjacent leading comments."""
    cursor = start_line - 2
    while cursor >= 0:
        stripped = lines[cursor].strip()
        if not stripped:
            break
        if stripped.startswith(comment_prefixes):
            start_line = cursor + 1
            cursor -= 1
        else:
            break
    return start_line


def _extract_doc_comment(lines: list[str], start_line: int, decl_line: int) -> str | None:
    if start_line >= decl_line:
        return None
    header = "\n".join(lines[start_line - 1 : decl_line - 1]).strip()
    return header or None


def _find_brace_block_end(lines: list[str], start_idx: int) -> int | None:
    """Find the 1-indexed closing line of a '{ ... }' block starting at start_idx."""
    depth = 0
    found_open = False
    for idx in range(start_idx, len(lines)):
        for ch in lines[idx]:
            if ch == "{":
                depth += 1
                found_open = True
            elif ch == "}":
                depth -= 1
                if found_open and depth == 0:
                    return idx + 1
    return None


def _fill_uncovered_segments(
    lines: list[str],
    symbol_segments: list[CodeSegment],
    covered_ranges: list[tuple[int, int]],
) -> list[CodeSegment]:
    """Capture module-level code/comments outside symbol blocks in line order."""
    if not covered_ranges:
        text = "\n".join(lines).strip()
        if not text:
            return []
        return [
            CodeSegment(
                content="\n".join(lines),
                start_line=1,
                end_line=len(lines),
                symbol_type="module",
            )
        ]

    combined: list[CodeSegment] = list(symbol_segments)
    sorted_ranges = sorted(covered_ranges)
    cursor = 1

    for start, end in sorted_ranges:
        if cursor < start:
            gap_lines = lines[cursor - 1 : start - 1]
            if any(line.strip() for line in gap_lines):
                combined.append(
                    CodeSegment(
                        content="\n".join(gap_lines),
                        start_line=cursor,
                        end_line=start - 1,
                        symbol_type="module",
                    )
                )
        cursor = max(cursor, end + 1)

    if cursor <= len(lines):
        tail_lines = lines[cursor - 1 :]
        if any(line.strip() for line in tail_lines):
            combined.append(
                CodeSegment(
                    content="\n".join(tail_lines),
                    start_line=cursor,
                    end_line=len(lines),
                    symbol_type="module",
                )
            )

    combined.sort(key=lambda seg: seg.start_line)
    return combined
