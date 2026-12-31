#!/usr/bin/env python3
"""
lxl-code-slim 轻量只读审计脚本（仅 repo 模式按需调用）。

设计约束：
- 仅使用 Python 标准库，零第三方依赖。
- 默认严格只读：不修改任何业务文件，不写入缓存/构建产物，不安装外部工具。
- 优雅降级：Python 默认仅执行无缓存 `ruff`；.NET 默认仅列出项目文件，传 `--allow-build` 时才在可信仓库执行构建。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

IGNORE_DIRS_LOWER = {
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
    ".tox",
    ".nox",
    "site-packages",
    "node_modules",
    "bin",
    "obj",
    "dist",
    "build",
    "packages",
    "migrations",
    "testresults",
    "artifacts",
}

CODE_EXTS = {".cs", ".py"}
GENERATED_SUFFIXES = (".g.cs", ".g.i.cs", ".designer.cs")

PARALLEL_NAME_RE = re.compile(
    r"(^|[_\-.])(v\d+|old|bak|backup|copy|legacy|fallback|deprecated|temp|tmp|new)([_\-.]|$)",
    re.IGNORECASE,
)

DOTNET_DIAG_RE = re.compile(
    r"\b(CS0162|CS0219|CS8019|IDE0005|IDE0051|IDE0052|IDE0059|IDE0060|CA1812)\b"
)


def positive_int(value: str) -> int:
    parsed = int(value)
    if parsed <= 0:
        raise argparse.ArgumentTypeError("必须为正整数")
    return parsed


def is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except ValueError:
        return False


def resolve_trusted_binary(binary: str, root: Path) -> str | None:
    """仅从剔除了当前目录与目标仓库目录的系统 PATH 中解析可执行文件，防 Windows CWD 劫持。"""
    raw_path = os.environ.get("PATH", "")
    if not raw_path:
        return None

    resolved_root = root.resolve()
    exts = [""]
    if sys.platform == "win32":
        pathext = os.environ.get("PATHEXT", ".COM;.EXE;.BAT;.CMD")
        exts = [ext.lower() for ext in pathext.split(";") if ext]
        if Path(binary).suffix:
            exts = [""]

    for entry in raw_path.split(os.pathsep):
        cleaned = entry.strip().strip('"')
        if not cleaned or cleaned in (".", "./", ".\\"):
            continue
        try:
            dir_path = Path(cleaned).resolve()
        except OSError:
            continue
        if not dir_path.is_dir():
            continue
        if dir_path == resolved_root or is_within(dir_path, resolved_root):
            continue

        for ext in exts:
            candidate = dir_path / f"{binary}{ext}"
            try:
                if candidate.is_file() and os.access(candidate, os.X_OK):
                    resolved_cand = candidate.resolve()
                    if not is_within(resolved_cand, resolved_root):
                        return str(resolved_cand)
            except OSError:
                continue
    return None


def md_code(text: str) -> str:
    """安全包裹 Markdown 行内代码，防止仓库路径或注释内容中的反引号/换行逃逸。"""
    sanitized = text.replace("\r", " ").replace("\n", " ")
    max_ticks = max((len(m.group(0)) for m in re.finditer(r"`+", sanitized)), default=0)
    fence = "`" * (max_ticks + 1)
    if sanitized.startswith("`") or sanitized.endswith("`"):
        return f"{fence} {sanitized} {fence}"
    return f"{fence}{sanitized}{fence}"


def scan_repo(
    root: Path,
    large_line_threshold: int,
    small_line_threshold: int,
    comment_block_threshold: int,
    max_items: int,
    max_file_bytes: int,
) -> tuple[list[str], dict[str, Any]]:
    stacks: set[str] = set()
    dotnet_slns: list[str] = []
    dotnet_csprojs: list[str] = []
    total_files = 0
    total_lines = 0
    unreadable_files = 0
    skipped_large_files = 0
    skipped_symlink_files = 0
    large_files: list[dict[str, Any]] = []
    small_shell_files: list[dict[str, Any]] = []
    parallel_files: list[str] = []
    comment_blocks: list[dict[str, Any]] = []

    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d.lower() not in IGNORE_DIRS_LOWER]
        for fname in filenames:
            path = Path(dirpath) / fname
            if path.is_symlink():
                skipped_symlink_files += 1
                continue

            lower = fname.lower()
            if lower.endswith(".sln"):
                stacks.add("dotnet")
                dotnet_slns.append(path.relative_to(root).as_posix())
            elif lower.endswith(".csproj"):
                stacks.add("dotnet")
                dotnet_csprojs.append(path.relative_to(root).as_posix())
            elif lower in ("pyproject.toml", "requirements.txt", "setup.py") or lower.endswith(".py"):
                stacks.add("python")

            ext = path.suffix.lower()
            if ext not in CODE_EXTS or lower.endswith(GENERATED_SUFFIXES):
                continue

            if not is_within(path, root):
                skipped_symlink_files += 1
                continue

            try:
                if not path.is_file():
                    continue
                if path.stat().st_size > max_file_bytes:
                    skipped_large_files += 1
                    continue
                lines = path.read_text(encoding="utf-8-sig", errors="ignore").splitlines()
            except OSError:
                unreadable_files += 1
                continue

            rel = path.relative_to(root).as_posix()
            total_files += 1

            if PARALLEL_NAME_RE.search(path.stem):
                parallel_files.append(rel)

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

            if fname != "__init__.py" and 1 <= effective_lines <= small_line_threshold:
                small_shell_files.append({"file": rel, "effective_lines": effective_lines})

            if max_run >= comment_block_threshold:
                comment_blocks.append(
                    {"file": rel, "start_line": max_run_start, "consecutive_comment_lines": max_run}
                )

    dotnet_slns.sort()
    dotnet_csprojs.sort()
    large_files.sort(key=lambda x: x["lines"], reverse=True)
    small_shell_files.sort(key=lambda x: x["effective_lines"])
    comment_blocks.sort(key=lambda x: x["consecutive_comment_lines"], reverse=True)
    parallel_files.sort()

    return sorted(stacks), {
        "scanned_code_files": total_files,
        "total_code_lines": total_lines,
        "unreadable_files": unreadable_files,
        "skipped_large_files": skipped_large_files,
        "skipped_symlink_files": skipped_symlink_files,
        "dotnet_solutions": dotnet_slns,
        "dotnet_projects": dotnet_csprojs,
        "large_files": large_files[:max_items],
        "small_shell_files": small_shell_files[:max_items],
        "parallel_named_files": parallel_files[:max_items],
        "large_comment_blocks": comment_blocks[:max_items],
    }


def run_cmd(
    cmd: list[str],
    cwd: Path,
    timeout_sec: int,
    extra_env: dict[str, str] | None = None,
) -> tuple[int | None, list[str], list[str], str | None]:
    env = {**os.environ, **extra_env} if extra_env else None
    try:
        proc = subprocess.run(
            cmd,
            cwd=str(cwd),
            env=env,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout_sec,
        )
        stdout_lines = [line.strip() for line in (proc.stdout or "").splitlines() if line.strip()]
        stderr_lines = [line.strip() for line in (proc.stderr or "").splitlines() if line.strip()]
        return proc.returncode, stdout_lines, stderr_lines, None
    except subprocess.TimeoutExpired:
        return None, [], [], f"未验证（命令超时 >{timeout_sec}s）"
    except OSError as exc:
        return None, [], [], f"未验证（执行异常: {exc}）"


def run_stack_tools(
    root: Path,
    stacks: list[str],
    scan: dict[str, Any],
    timeout_sec: int,
    max_items: int,
    allow_build: bool,
) -> list[dict[str, Any]]:
    results: list[dict[str, Any]] = []

    if "dotnet" in stacks:
        targets = scan["dotnet_solutions"] or scan["dotnet_projects"]
        if not allow_build:
            results.append(
                {
                    "stack": "dotnet",
                    "tool": "dotnet build",
                    "status": "未验证（默认只读模式已跳过 dotnet build；可信仓库可传 --allow-build 启用）",
                    "matched_warnings_count": 0,
                    "samples": targets[: min(max_items, 5)],
                }
            )
        elif len(targets) != 1:
            results.append(
                {
                    "stack": "dotnet",
                    "tool": "dotnet build",
                    "status": f"未验证（检测到 {len(targets)} 个 .sln/.csproj，需显式指定唯一构建目标）",
                    "matched_warnings_count": 0,
                    "samples": targets[: min(max_items, 5)],
                }
            )
        else:
            dotnet_bin = resolve_trusted_binary("dotnet", root)
            if not dotnet_bin:
                results.append(
                    {
                        "stack": "dotnet",
                        "tool": "dotnet",
                        "status": "未验证（缺少可信 PATH 中的 dotnet）",
                        "matched_warnings_count": 0,
                        "samples": [],
                    }
                )
            else:
                cmd = [
                    dotnet_bin,
                    "build",
                    targets[0],
                    "--no-restore",
                    "--disable-build-servers",
                    "-nr:false",
                ]
                rc, stdout_lines, stderr_lines, err = run_cmd(
                    cmd, root, timeout_sec, extra_env={"DOTNET_CLI_UI_LANGUAGE": "en"}
                )
                if err:
                    results.append(
                        {
                            "stack": "dotnet",
                            "tool": f"dotnet build {targets[0]} --no-restore",
                            "status": err,
                            "matched_warnings_count": 0,
                            "samples": [],
                        }
                    )
                else:
                    combined = stdout_lines + stderr_lines
                    matched = [line for line in combined if DOTNET_DIAG_RE.search(line)]
                    if rc != 0 and not matched:
                        results.append(
                            {
                                "stack": "dotnet",
                                "tool": f"dotnet build {targets[0]} --no-restore",
                                "status": f"未验证（构建失败: exit_{rc}）",
                                "matched_warnings_count": 0,
                                "samples": (stderr_lines or stdout_lines)[:5],
                            }
                        )
                    else:
                        results.append(
                            {
                                "stack": "dotnet",
                                "tool": f"dotnet build {targets[0]} --no-restore",
                                "status": "ok" if rc == 0 else f"exit_{rc}",
                                "matched_warnings_count": len(matched),
                                "samples": matched[:max_items],
                            }
                        )

    if "python" in stacks:
        ruff_bin = resolve_trusted_binary("ruff", root)
        tool_display = "ruff check --no-cache --output-format concise --select F,ARG,ERA,SIM,RET,PIE ."
        if not ruff_bin:
            results.append(
                {
                    "stack": "python",
                    "tool": "ruff",
                    "status": "未验证（缺少可信 PATH 中的 ruff）",
                    "matched_warnings_count": 0,
                    "samples": [],
                }
            )
        else:
            cmd = [
                ruff_bin,
                "check",
                "--no-cache",
                "--output-format",
                "concise",
                "--select",
                "F,ARG,ERA,SIM,RET,PIE",
                ".",
            ]
            rc, stdout_lines, stderr_lines, err = run_cmd(cmd, root, timeout_sec)
            if err:
                results.append(
                    {
                        "stack": "python",
                        "tool": tool_display,
                        "status": err,
                        "matched_warnings_count": 0,
                        "samples": [],
                    }
                )
            elif rc in (0, 1):
                matched = [line for line in stdout_lines if not line.startswith(("Found ", "[*]"))]
                results.append(
                    {
                        "stack": "python",
                        "tool": tool_display,
                        "status": "ok" if rc == 0 else "warnings_found",
                        "matched_warnings_count": len(matched),
                        "samples": matched[:max_items],
                    }
                )
            else:
                results.append(
                    {
                        "stack": "python",
                        "tool": tool_display,
                        "status": f"未验证（ruff 执行异常: exit_{rc}）",
                        "matched_warnings_count": 0,
                        "samples": (stderr_lines or stdout_lines)[:3],
                    }
                )

    return results


def render_markdown(report: dict[str, Any]) -> str:
    lines: list[str] = []
    lines.append("# Repo Slim Audit Summary")
    lines.append("")
    lines.append(f"- **目标路径**：{md_code(report['root'])}")
    lines.append(f"- **识别技术栈**：{', '.join(report['stacks']) if report['stacks'] else '未识别（当前脚本仅扫描 .cs/.py）'}")
    scan = report["scan"]
    lines.append(f"- **扫描源码文件**：{scan['scanned_code_files']} 个（共 {scan['total_code_lines']} 行）")
    skipped_notes: list[str] = []
    if scan["skipped_large_files"]:
        skipped_notes.append(f"超大文件 {scan['skipped_large_files']} 个")
    if scan["skipped_symlink_files"]:
        skipped_notes.append(f"符号链接/越界文件 {scan['skipped_symlink_files']} 个")
    if scan["unreadable_files"]:
        skipped_notes.append(f"不可读文件 {scan['unreadable_files']} 个")
    if skipped_notes:
        lines.append(f"- **已跳过**：{'，'.join(skipped_notes)}")
    lines.append("")

    if scan["scanned_code_files"] == 0:
        lines.append("> 提示：当前脚本仅扫描 `.cs` 与 `.py` 文件，本次未发现可扫描源码；其他技术栈请按 `SKILL.md` 通用规则检索审查。")
        lines.append("")

    lines.append("## 1. 静态工具检查（每栈最多 1 个）")
    if not report["tools"]:
        lines.append("- 已跳过外部工具检查或未匹配到 .NET/Python 栈。")
    else:
        for item in report["tools"]:
            lines.append(
                f"- **{item['stack']}** ({md_code(item['tool'])})：状态 {md_code(item['status'])}，命中告警 {md_code(str(item['matched_warnings_count']))} 条"
            )
            for sample in item["samples"]:
                lines.append(f"  - {md_code(sample)}")
    lines.append("")

    lines.append("## 2. 疑似平行版本/残留命名文件")
    if scan["parallel_named_files"]:
        for f in scan["parallel_named_files"]:
            lines.append(f"- {md_code(f)}")
    else:
        lines.append("- 无明显命中")
    lines.append("")

    lines.append("## 3. 大体积源码文件（优先排查过度聚合/可拍平模块）")
    if scan["large_files"]:
        for item in scan["large_files"]:
            lines.append(f"- {md_code(item['file'])}（{item['lines']} 行）")
    else:
        lines.append("- 无超过阈值的文件")
    lines.append("")

    lines.append("## 4. 极小空壳碎片文件（优先排查单实现接口/透传壳）")
    if scan["small_shell_files"]:
        for item in scan["small_shell_files"]:
            lines.append(f"- {md_code(item['file'])}（有效代码 {item['effective_lines']} 行）")
    else:
        lines.append("- 无明显命中")
    lines.append("")

    lines.append("## 5. 连续大段注释块（疑似注释残留代码）")
    if scan["large_comment_blocks"]:
        for item in scan["large_comment_blocks"]:
            loc = f"{item['file']}:{item['start_line']}"
            lines.append(f"- {md_code(loc)}（连续 {item['consecutive_comment_lines']} 行注释）")
    else:
        lines.append("- 无明显命中")

    return "\n".join(lines)


def main() -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    parser = argparse.ArgumentParser(description="lxl-code-slim 轻量只读审计脚本")
    parser.add_argument("--root", default=".", help="目标仓库根目录（默认当前目录）")
    parser.add_argument("--format", choices=["md", "json"], default="md", help="输出格式")
    parser.add_argument("--large-lines", type=positive_int, default=400, help="大文件行数阈值（默认 400）")
    parser.add_argument("--small-lines", type=positive_int, default=25, help="极小空壳文件有效行阈值（默认 25）")
    parser.add_argument("--comment-lines", type=positive_int, default=8, help="连续注释块行数阈值（默认 8）")
    parser.add_argument("--max-items", type=positive_int, default=20, help="每类最多展示条数（默认 20）")
    parser.add_argument("--max-file-bytes", type=positive_int, default=2 * 1024 * 1024, help="单文件最大扫描字节数（默认 2MB）")
    parser.add_argument("--timeout", type=positive_int, default=60, help="单个静态工具超时秒数（默认 60）")
    parser.add_argument("--allow-build", action="store_true", help="允许在可信 .NET 仓库执行 dotnet build（会产生 bin/obj）")
    parser.add_argument("--skip-tools", action="store_true", help="跳过外部静态工具，仅做纯文件扫描")
    args = parser.parse_args()

    root = Path(args.root).resolve()
    if not root.exists() or not root.is_dir():
        print(f"错误：目录不存在 -> {root}", file=sys.stderr)
        return 1

    stacks, scan = scan_repo(
        root,
        args.large_lines,
        args.small_lines,
        args.comment_lines,
        args.max_items,
        args.max_file_bytes,
    )
    tools = (
        []
        if args.skip_tools
        else run_stack_tools(root, stacks, scan, args.timeout, args.max_items, args.allow_build)
    )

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
