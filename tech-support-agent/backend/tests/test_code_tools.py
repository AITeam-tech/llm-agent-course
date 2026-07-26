from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from tech_support_agent.code_tools import CodeExplorationError, CodeExplorationService
from tech_support_agent.config import CodeExplorerConfig


@pytest.fixture()
def code_root(tmp_path: Path) -> Path:
    root = tmp_path / "repository"
    source = root / "src"
    source.mkdir(parents=True)
    (source / "Example.java").write_text(
        "package example;\n"
        "public class Example {\n"
        "  String importantValue() { return \"ImportantToken\"; }\n"
        "}\n",
        encoding="utf-8",
    )
    (source / "Other.kt").write_text("fun marker() = \"Regex-42\"\n", encoding="utf-8")
    (root / "target").mkdir()
    (root / "target" / "Generated.java").write_text("ImportantToken", encoding="utf-8")
    (root / ".env.local").write_text("PASSWORD=secret", encoding="utf-8")
    (root / "binary.java").write_bytes(b"\x00\x01")
    return root


@pytest.fixture()
def explorer(code_root: Path) -> CodeExplorationService:
    return CodeExplorationService(
        code_root,
        CodeExplorerConfig(
            allowed_extensions=frozenset({".java", ".kt"}),
            excluded_directories=frozenset({"target"}),
            excluded_file_patterns=(".env*", "*secret*", "*password*"),
            command_timeout_seconds=5,
            max_glob_results=2,
            max_grep_results=2,
            max_read_lines=2,
            max_read_bytes=1024,
        ),
    )


def test_glob_filters_extensions_and_excluded_paths(explorer: CodeExplorationService):
    result = explorer.glob("**/*")

    assert result["files"] == ["src/Example.java", "src/Other.kt"]
    assert result["total_count"] == 2
    assert result["truncated"] is False


def test_grep_supports_literal_and_regex(explorer: CodeExplorationService):
    literal = explorer.grep("ImportantToken")
    regex = explorer.grep(r"Regex-\d+", regex=True)

    assert literal["matches"][0]["source_ref"] == "src/Example.java:3"
    assert regex["matches"][0]["source_ref"] == "src/Other.kt:1"


def test_read_applies_line_and_byte_limits(explorer: CodeExplorationService):
    result = explorer.read("src/Example.java", start_line=1, end_line=4)

    assert result["start_line"] == 1
    assert result["end_line"] == 2
    assert result["truncated"] is True
    assert result["content_sha256"]
    assert result["content"].startswith("1: package example;")


def test_read_rejects_paths_sensitive_files_and_binary(
    explorer: CodeExplorationService, code_root: Path
):
    outside = code_root.parent / "outside.java"
    outside.write_text("class Outside {}", encoding="utf-8")
    (code_root / "src" / "escape.java").symlink_to(outside)

    for path in ("../outside.java", ".env.local", "binary.java", "src/escape.java"):
        with pytest.raises(CodeExplorationError):
            explorer.read(path, start_line=1, end_line=1)


def test_rg_timeout_is_reported_as_controlled_error(
    explorer: CodeExplorationService, monkeypatch: pytest.MonkeyPatch
):
    def timed_out(*args, **kwargs):
        raise subprocess.TimeoutExpired("rg", 5)

    monkeypatch.setattr("tech_support_agent.code_tools.subprocess.run", timed_out)

    with pytest.raises(CodeExplorationError, match="超时"):
        explorer.grep("ImportantToken")
