#!/usr/bin/env python3
"""
lxl-code-slim 轻量只读审计脚本（仅 repo 模式按需调用）。

设计约束：
- 仅使用 Python 标准库，零第三方依赖。
- 严格只读：不修改任何业务文件，不安装任何外部工具。
- 优雅降级：每个技术栈最多调用 1 个快速工具；未安装或超时直接标注“未验证”。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

IGNORE_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".idea",
    ".vs",
    ".vscode",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "node_modules",
    "bin",
    "obj",
    "dist",
    "build",
    "packages",
    "migrations",
    "Migrations",
}

CODE_EXTS = {
    ".cs": "dotnet",
    ".py": "python",
}

PARALLEL_NAME_RE = re.compile(
    r"(^|[_\-.])(v\d+|old|bak|backup|copy|legacy|fallback|deprecated|temp|tmp|new)([_\-.]|$)",
    re.IGNORECASE,
)

DOTNET_DIAG_RE = re.compile(
    r"\b(CS0162|CS0219|CS8019|IDE0005|IDE0051|IDE0052|IDE0059|IDE0060|CA1812)\b"
)


def detect_stacks(root: Path) -> list[str]:
    stacks: set[str] = set()
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in IGNORE_DIRS]
        for fname in filenames:
            lower = fname.lower()
            if lower.endswith((".sln", ".csproj")):
                stacks.add("dotnet")
            elif lower in ("pyproject.toml", "requirements.txt", "setup.py") or lower.endswith(".py"):
                stacks.add("python")
        if len(stacks) == 2:
            break
    return sorted(stacks)


def scan_files(
    root: Path,
    large_line_threshold: int,
    small_line_threshold: int,
    comment_block_threshold: int,
    max_items: int,
) -> dict[str, Any]:
    total_files = 0
    total_lines = 0
    large_files: list[dict[str, Any]] = []
    small_shell_files: list[dict[str, Any]] = []
    parallel_files: list[str] = []
    comment_blocks: list[dict[str, Any]] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in IGNORE_DIRS]
        for fname in filenames:
            path = Path(dirpath) / fname
            ext = path.suffix.lower()
            if ext not in CODE_EXTS:
                continue

            rel = path.relative_to(root).as_posix()
            total_files += 1

            if PARALLEL_NAME_RE.search(path.stem):
                parallel_files.append(rel)

            try:
                lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
            except OSError:
                continue

            line_count = len(lines)
            total_lines += line_count
            if line_count >= large_line_threshold:
                large_files.append({"file": rel, "lines": line_count})

            # 统计连续单行注释块（疑似大段注释掉的旧代码）与有效代码行
            prefix = "//" if ext == ".cs" else "#"
            run_len = 0
            run_start = 0
            max_run = 0
            max_run_start = 0
            effective_lines = 0
            for idx, raw in enumerate(lines, start=1):
                stripped = raw.strip()
                if stripped and not stripped.startswith(prefix):
                    effective_lines += 1
                if stripped.startswith(prefix) and not stripped.startswith(("///", "#!", "# -*-")):
                    if run_len == 0:
                        run_start = idx
                    run_len += 1
                    if run_len > max_run:
                        max_run = run_len
                        max_run_start = run_start
                else:
                    run_len = 0

            if (
                fname != "__init__.py"
                and 1 <= effective_lines <= small_line_threshold
            ):
                small_shell_files.append({"file": rel, "effective_lines": effective_lines})

            if max_run >= comment_block_threshold:
                comment_blocks.append(
                    {"file": rel, "start_line": max_run_start, "consecutive_comment_lines": max_run}
                )

    large_files.sort(key=lambda x: x["lines"], reverse=True)
    small_shell_files.sort(key=lambda x: x["effective_lines"])
    comment_blocks.sort(key=lambda x: x["consecutive_comment_lines"], reverse=True)
    parallel_files.sort()

    return {
        "scanned_code_files": total_files,
        "total_code_lines": total_lines,
        "large_files": large_files[:max_items],
        "small_shell_files": small_shell_files[:max_items],
        "parallel_named_files": parallel_files[:max_items],
        "large_comment_blocks": comment_blocks[:max_items],
    }


def run_cmd(cmd: list[str], cwd: Path, timeout_sec: int) -> tuple[str, list[str]]:
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
        combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
        lines = [line.strip() for line in combined.splitlines() if line.strip()]
        status = "ok" if proc.returncode == 0 else f"exit_{proc.returncode}"
        return status, lines
    except subprocess.TimeoutExpired:
        return f"未验证（命令超时 >{timeout_sec}s）", []
    except OSError as exc:
        return f"未验证（执行异常: {exc}）", []


def run_stack_tools(root: Path, stacks: list[str], timeout_sec: int, max_items: int) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []

    if "dotnet" in stacks:
        if shutil.which("dotnet"):
            status, lines = run_cmd(["dotnet", "build", "--no-restore"], root, timeout_sec)
            matched = [l for l in lines if DOTNET_DIAG_RE.search(l)]
            results.append(
                {
                    "stack": "dotnet",
                    "tool": "dotnet build --no-restore",
                    "status": status,
                    "matched_warnings_count": len(matched),
                    "samples": matched[:max_items],
                }
            )
        else:
            results.append(
                {
                    "stack": "dotnet",
                    "tool": "dotnet",
                    "status": "未验证（缺少 dotnet）",
                    "matched_warnings_count": 0,
                    "samples": [],
                }
            )

    if "python" in stacks:
        if shutil.which("ruff"):
            cmd = ["ruff", "check", "--select", "F,ARG,ERA,SIM,RET,PIE", "."]
            status, lines = run_cmd(cmd, root, timeout_sec)
            findings = [l for l in lines if not l.startswith(("Found ", "[*]"))]
            results.append(
                {
                    "stack": "python",
                    "tool": "ruff check --select F,ARG,ERA,SIM,RET,PIE .",
                    "status": status,
                    "matched_warnings_count": len(findings),
                    "samples": findings[:max_items],
                }
            )
        else:
            results.append(
                {
                    "stack": "python",
                    "tool": "ruff",
                    "status": "未验证（缺少 ruff）",
                    "matched_warnings_count": 0,
                    "samples": [],
                }
            )

    return results


def render_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Repo Slim Audit Summary")
    lines.append("")
    lines.append(f"- **目标路径**：`{report['root']}`")
    lines.append(f"- **识别技术栈**：{', '.join(report['stacks']) if report['stacks'] else '未识别（仅通用扫描）'}")
    scan = report["scan"]
    lines.append(f"- **扫描源码文件**：{scan['scanned_code_files']} 个（共 {scan['total_code_lines']} 行）")
    lines.append("")

    lines.append("## 1. 静态工具检查（每栈最多 1 个）")
    if not report["tools"]:
        lines.append("- 已跳过外部工具检查或未匹配到 .NET/Python 栈。")
    else:
        for item in report["tools"]:
            lines.append(
                f"- **{item['stack']}** (`{item['tool']}`)：状态 `{item['status']}`，命中告警 `{item['matched_warnings_count']}` 条"
            )
            for sample in item["samples"]:
                lines.append(f"  - `{sample}`")
    lines.append("")

    lines.append("## 2. 疑似平行版本/残留命名文件")
    if scan["parallel_named_files"]:
        for f in scan["parallel_named_files"]:
            lines.append(f"- `{f}`")
    else:
        lines.append("- 无明显命中")
    lines.append("")

    lines.append("## 3. 大体积源码文件（优先排查过度聚合/可拍平模块）")
    if scan["large_files"]:
        for item in scan["large_files"]:
            lines.append(f"- `{item['file']}`（{item['lines']} 行）")
    else:
        lines.append("- 无超过阈值的文件")
    lines.append("")

    lines.append("## 4. 极小空壳碎片文件（优先排查单实现接口/透传壳）")
    if scan["small_shell_files"]:
        for item in scan["small_shell_files"]:
            lines.append(f"- `{item['file']}`（有效代码 {item['effective_lines']} 行）")
    else:
        lines.append("- 无明显命中")
    lines.append("")

    lines.append("## 5. 连续大段注释块（疑似注释残留代码）")
    if scan["large_comment_blocks"]:
        for item in scan["large_comment_blocks"]:
            lines.append(
                f"- `{item['file']}:{item['start_line']}`（连续 {item['consecutive_comment_lines']} 行注释）"
            )
    else:
        lines.append("- 无明显命中")

    return "\n".join(lines)


def main() -> int:
    parser = argparse.ArgumentParser(description="lxl-code-slim 轻量只读审计脚本")
    parser.add_argument("--root", default=".", help="目标仓库根目录（默认当前目录）")
    parser.add_argument("--format", choices=["md", "json"], default="md", help="输出格式")
    parser.add_argument("--large-lines", type=int, default=400, help="大文件行数阈值（默认 400）")
    parser.add_argument("--small-lines", type=int, default=25, help="极小空壳文件有效行阈值（默认 25）")
    parser.add_argument("--comment-lines", type=int, default=8, help="连续注释块行数阈值（默认 8）")
    parser.add_argument("--max-items", type=int, default=20, help="每类最多展示条数（默认 20）")
    parser.add_argument("--timeout", type=int, default=60, help="单个静态工具超时秒数（默认 60）")
    parser.add_argument("--skip-tools", action="store_true", help="跳过外部静态工具，仅做纯文件扫描")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not root.exists() or not root.is_dir():
        print(f"错误：目录不存在 -> {root}", file=sys.stderr)
        return 1

    stacks = detect_stacks(root)
    scan = scan_files(root, args.large_lines, args.small_lines, args.comment_lines, args.max_items)
    tools = [] if args.skip_tools else run_stack_tools(root, stacks, args.timeout, args.max_items)

    report = {
        "root": str(root),
        "stacks": stacks,
        "tools": tools,
        "scan": scan,
    }

    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_markdown(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
