# lxl-code-slim

![lxl-code-slim 示例图：代码从臃肿到精简](assets/banner.webp)

面向 `.NET` / `Python`（预留多技术栈扩展槽）的**代码与架构反膨胀（减法审查与清理）** Agent Skill，兼容 **Claude Code**、**Codex** 与 **Antigravity**。

## 核心作用
专门解决 AI 持续迭代导致的“只增不减”代码膨胀问题：
- **L1 死代码清理**：未用导入、变量、参数、私有成员、大段注释残留、废弃配置。
- **L2 逻辑去冗余**：绕过根因的特判补丁、重复代码、无意义内部 `try-catch`、单次调用包装函数。
- **L3 架构拍平（按单模块推进）**：纯透传层、单实现空壳接口、新旧双轨残留，并同步做级联收尾（孤立 DI 注册 / DTO / 废弃配置 / 失效测试）。

## 安全底线
- **只做减法，不做加法**：不引入新模式、新抽象或外部依赖。
- **功能、性能与可读性零退化**：对外契约等价；缓存、批处理、fast-path、索引查找、限流锁、外部 IO 兜底明确豁免；若无高置信度冗余，允许输出“无建议删减项”。
- **先取证、再确认、分批验证**：非私有符号删除前必须全仓引用取证；每批改完立刻局部验证，失败可回滚；严禁自动 `git commit` / `git push`。

## 目录结构
```text
lxl-code-slim/
├── SKILL.md                    # 核心红线、L1/L2/L3 分级流程与确认表模板
├── agents/openai.yaml          # 关闭 Codex 隐式调用
├── references/stacks/
│   ├── dotnet.md               # .NET 唯一静态命令 + 6 条框架误报白名单
│   └── python.md               # Python 唯一静态命令 + 6 条框架误报白名单
└── scripts/
    └── run_audit.py            # 零依赖只读审计脚本（仅 repo 模式按需调用）
```

## 安装方式
将本目录复制或软链（Windows 可用 Junction）到对应客户端的全局技能目录：
- **Claude Code**：`~/.claude/skills/lxl-code-slim`
- **Codex**：`~/.codex/skills/lxl-code-slim` 或 `~/.agents/skills/lxl-code-slim`
- **Antigravity**：`~/.gemini/config/skills/lxl-code-slim`

## 使用方式
**每个新任务都需要显式调用**。仅说“帮我精简代码”“清理死代码”，或询问、修改技能本身，都不会启动审查。

| 平台 | 审当前改动（默认 `diff`） | 审指定模块（`module`） | 全仓审计（`repo`） |
|---|---|---|---|
| Codex | `$lxl-code-slim` | `$lxl-code-slim 审查 src/Orders` | `$lxl-code-slim 审查整个仓库` |
| Claude Code / Antigravity | `/lxl-code-slim` | `/lxl-code-slim 审查 src/Orders` | `/lxl-code-slim 审查整个仓库` |

技能先输出《减法审查清单》。同一任务中可直接回复“仅改 L1/L2”或“改 1,2,4”确认修改范围，无需再次调用。
