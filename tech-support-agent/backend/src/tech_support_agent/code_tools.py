from __future__ import annotations

from dataclasses import dataclass
from fnmatch import fnmatch
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from typing import Any

from .config import CodeExplorerConfig


class CodeExplorationError(RuntimeError):
    """A controlled failure that is safe to return to the Agent."""


@dataclass(frozen=True)
class CodeExplorationService:
    code_root: Path
    config: CodeExplorerConfig

    def __post_init__(self) -> None:
        object.__setattr__(self, "code_root", self.code_root.resolve())

    def glob(
        self,
        pattern: str,
        *,
        path: str | None = None,
        limit: int | None = None,
    ) -> dict[str, Any]:
        normalized_pattern = self._require_pattern(pattern, "pattern")
        scope = self._resolve_scope(path)
        maximum = self._bounded_limit(limit, self.config.max_glob_results)
        output = self._run_rg(["--files", "--glob", normalized_pattern], cwd=scope)
        paths = []
        for value in output.splitlines():
            candidate = (scope / value).resolve()
            if not self._is_allowed_file(candidate):
                continue
            paths.append(self._relative_path(candidate))

        paths.sort()
        truncated = len(paths) > maximum
        return {
            "pattern": normalized_pattern,
            "path": self._relative_path(scope),
            "total_count": len(paths),
            "files": paths[:maximum],
            "truncated": truncated,
            "git_revision": self._git_revision(),
        }

    def grep(
        self,
        query: str,
        *,
        path: str | None = None,
        glob: str | None = None,
        regex: bool = False,
        limit: int | None = None,
    ) -> dict[str, Any]:
        normalized_query = self._require_pattern(query, "query")
        scope = self._resolve_scope(path)
        maximum = self._bounded_limit(limit, self.config.max_grep_results)
        args = ["--json", "--line-number", "--no-messages"]
        if not regex:
            args.append("--fixed-strings")
        if glob:
            args.extend(["--glob", self._require_pattern(glob, "glob")])
        args.append(normalized_query)
        output = self._run_rg(args, cwd=scope)

        matches: list[dict[str, Any]] = []
        truncated = False
        for value in output.splitlines():
            try:
                event = json.loads(value)
            except json.JSONDecodeError:
                continue
            if event.get("type") != "match":
                continue
            data = event.get("data") or {}
            raw_path = str((data.get("path") or {}).get("text") or "")
            line_number = data.get("line_number")
            if not raw_path or not isinstance(line_number, int):
                continue
            candidate = (scope / raw_path).resolve()
            if not self._is_allowed_file(candidate):
                continue
            if len(matches) >= maximum:
                truncated = True
                break
            text = str((data.get("lines") or {}).get("text") or "").rstrip("\r\n")
            matches.append(
                {
                    "path": self._relative_path(candidate),
                    "line": line_number,
                    "source_ref": self._source_ref(candidate, line_number),
                    "text": self._compact_line(text),
                }
            )

        return {
            "query": normalized_query,
            "path": self._relative_path(scope),
            "glob": glob,
            "regex": regex,
            "matches": matches,
            "truncated": truncated,
            "git_revision": self._git_revision(),
        }

    def read(
        self,
        path: str,
        *,
        start_line: int,
        end_line: int,
    ) -> dict[str, Any]:
        if start_line < 1 or end_line < start_line:
            raise CodeExplorationError("读取行范围无效。")
        candidate = self._resolve_file(path)
        try:
            content = candidate.read_bytes()
        except OSError as exc:
            raise CodeExplorationError(f"无法读取代码文件：{type(exc).__name__}") from exc
        if b"\x00" in content:
            raise CodeExplorationError("拒绝读取二进制文件。")
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise CodeExplorationError("拒绝读取非 UTF-8 文本文件。") from exc

        lines = text.splitlines()
        maximum_end = min(end_line, start_line + self.config.max_read_lines - 1)
        selected = lines[start_line - 1 : maximum_end]
        rendered: list[str] = []
        rendered_bytes = 0
        truncated = maximum_end < end_line or end_line > len(lines)
        for index, line in enumerate(selected, start=start_line):
            rendered_line = f"{index}: {line}"
            line_size = len(rendered_line.encode("utf-8")) + 1
            if rendered and rendered_bytes + line_size > self.config.max_read_bytes:
                truncated = True
                break
            rendered.append(rendered_line)
            rendered_bytes += line_size

        actual_end = start_line + len(rendered) - 1 if rendered else start_line - 1
        relative = self._relative_path(candidate)
        return {
            "path": relative,
            "start_line": start_line,
            "end_line": actual_end,
            "line_count": len(lines),
            "content": "\n".join(rendered),
            "source_ref": self._source_ref(candidate, start_line),
            "truncated": truncated,
            "git_revision": self._git_revision(),
            "content_sha256": sha256(content).hexdigest(),
        }

    def _run_rg(self, args: list[str], *, cwd: Path) -> str:
        try:
            completed = subprocess.run(
                ["rg", *args],
                cwd=cwd,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.config.command_timeout_seconds,
                check=False,
            )
        except FileNotFoundError as exc:
            raise CodeExplorationError("代码检索依赖 rg 不可用。") from exc
        except subprocess.TimeoutExpired as exc:
            raise CodeExplorationError("代码检索超时。") from exc
        if completed.returncode not in {0, 1}:
            raise CodeExplorationError("代码检索执行失败。")
        return completed.stdout

    def _resolve_scope(self, value: str | None) -> Path:
        if value is None or not value.strip() or value.strip() == ".":
            return self.code_root
        candidate = self._resolve_relative(value)
        if not candidate.is_dir():
            raise CodeExplorationError("代码搜索范围不是目录。")
        return candidate

    def _resolve_file(self, value: str) -> Path:
        candidate = self._resolve_relative(value)
        if candidate.is_symlink():
            raise CodeExplorationError("拒绝读取符号链接文件。")
        if not candidate.is_file():
            raise CodeExplorationError("代码文件不存在。")
        if not self._is_allowed_file(candidate):
            raise CodeExplorationError("该代码文件不在允许读取范围内。")
        return candidate

    def _resolve_relative(self, value: str) -> Path:
        raw = Path(value.strip())
        if not value.strip() or raw.is_absolute() or ".." in raw.parts:
            raise CodeExplorationError("代码路径必须是 code_root 内的相对路径。")
        candidate = (self.code_root / raw).resolve()
        try:
            candidate.relative_to(self.code_root)
        except ValueError as exc:
            raise CodeExplorationError("代码路径越过了 code_root 边界。") from exc
        return candidate

    def _is_allowed_file(self, candidate: Path) -> bool:
        try:
            relative = candidate.relative_to(self.code_root)
        except ValueError:
            return False
        if not candidate.is_file() or candidate.is_symlink():
            return False
        if candidate.suffix.lower() not in self.config.allowed_extensions:
            return False
        if self._is_binary_file(candidate):
            return False
        if any(part in self.config.excluded_directories for part in relative.parts):
            return False
        relative_text = relative.as_posix()
        return not any(
            fnmatch(relative.name, pattern) or fnmatch(relative_text, pattern)
            for pattern in self.config.excluded_file_patterns
        )

    @staticmethod
    def _is_binary_file(candidate: Path) -> bool:
        try:
            with candidate.open("rb") as handle:
                return b"\x00" in handle.read(8192)
        except OSError:
            return True

    def _relative_path(self, candidate: Path) -> str:
        return candidate.relative_to(self.code_root).as_posix() or "."

    def _source_ref(self, candidate: Path, line: int) -> str:
        return f"{self._relative_path(candidate)}:{line}"

    @staticmethod
    def _require_pattern(value: str, name: str) -> str:
        normalized = value.strip()
        if not normalized or "\x00" in normalized:
            raise CodeExplorationError(f"{name} 不能为空。")
        return normalized

    @staticmethod
    def _compact_line(value: str) -> str:
        maximum = 600
        if len(value) <= maximum:
            return value
        return value[:maximum].rstrip() + "..."

    def _bounded_limit(self, value: int | None, maximum: int) -> int:
        if value is None:
            return maximum
        return min(max(int(value), 1), maximum)

    def _git_revision(self) -> str | None:
        try:
            completed = subprocess.run(
                ["git", "rev-parse", "HEAD"],
                cwd=self.code_root,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=self.config.command_timeout_seconds,
                check=False,
            )
        except (FileNotFoundError, subprocess.TimeoutExpired):
            return None
        if completed.returncode != 0:
            return None
        revision = completed.stdout.strip()
        return revision or None
