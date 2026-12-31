# lxl-code-slim

![lxl-code-slim 示例图：代码从臃肿到精简](assets/banner.webp)

面向 **Claude Code**、**Codex** 与 **Antigravity** 的中文代码瘦身技能：专门清理 AI 持续迭代留下的“只增不减”——死代码、逻辑冗余和架构空壳。只做减法，先出清单、你确认后才动手。主要面向 **.NET / Python** 项目，其他技术栈可复用通用规则，静态检查部分需自行裁剪。

[技能规则](SKILL.md) · [.NET 参考](references/stacks/dotnet.md) · [Python 参考](references/stacks/python.md) · [MIT 许可](LICENSE)

## 适合谁 / 不适合谁

- **适合**：用 AI 长期迭代同一个项目，发现代码越写越胖、补丁越打越多，想定期做一次可控清理的人；.NET / Python 项目开箱即用。
- **不适合**：想让 AI 顺手重构、换架构或引入新模式的人——本技能只删无收益的复杂度，不做加法；也不适合希望无人值守自动清理的人，每批删除都要你确认。

## 做什么

按风险分三级排查，逐级收紧：

1. **L1 死代码清理**（低风险）：未用导入、变量、参数、私有成员、大段注释残留、废弃配置。
2. **L2 逻辑去冗余**（中风险）：绕过根因的特判补丁、重复代码、无意义内部 `try-catch`、单次调用包装函数。
3. **L3 架构拍平**（高风险，按单模块推进）：纯透传层、单实现空壳接口、新旧双轨残留，并同步做级联收尾（孤立 DI 注册 / DTO / 废弃配置 / 失效测试）。

## 核心亮点

- **显式触发，零误打扰**：仅在输入 `$lxl-code-slim`（Codex）或 `/lxl-code-slim`（Claude Code / Antigravity）时启用；仅说“帮我精简代码”不会启动。
- **先取证、再确认、分批验证**：先输出《减法审查清单》并暂停，你回复“全改”“仅改 L1/L2”或“改 1,2,4”后才动手；每批改完立刻局部验证，失败精确回滚本批改动。
- **删前全仓取证**：非私有符号标“删除/拍平”前必须全仓引用检索；类库/SDK 对外导出的 `public` 符号，本仓 0 引用也不作为删除依据。
- **性能与稳定性豁免**：缓存、批处理、fast-path、索引查找、限流锁、外部 IO 兜底明确不删；没有高置信度冗余时，允许输出“无建议删减项”，不凑行数。
- **技术栈误报白名单**：.NET / Python 各附唯一静态检查命令和 6 条框架误报白名单，避免把框架约定代码误判为死代码。

## 快速开始

> 依赖：**Claude Code**、**Codex** 或 **Antigravity** 之一；全仓审计（`repo` 模式）另需 **Python 3** 运行零依赖审计脚本，没有 Python 时跳过脚本并标注未验证。

### 1. 安装

```bash
git clone https://github.com/mynameislong/lxl-code-slim.git
```

把克隆目录复制或链接到对应客户端的全局技能目录（链接的好处是 `git pull` 后自动生效）：

| 客户端 | 全局技能目录 |
|---|---|
| Claude Code | `~/.claude/skills/lxl-code-slim` |
| Codex | `~/.agents/skills/lxl-code-slim`（或 `~/.codex/skills/lxl-code-slim`） |
| Antigravity | `~/.gemini/config/skills/lxl-code-slim` |

Windows（PowerShell，以 Claude Code 为例，用 Junction 链接）：

```powershell
New-Item -ItemType Junction -Path "$HOME\.claude\skills\lxl-code-slim" -Target "$PWD\lxl-code-slim"
```

macOS / Linux（Bash，以 Claude Code 为例，用软链）：

```bash
ln -s "$PWD/lxl-code-slim" ~/.claude/skills/lxl-code-slim
```

### 2. 使用

在**目标项目目录**打开新会话，显式调用。每个新任务都要重新调用；同一任务输出清单后，直接回复确认范围即可，无需再次调用。

| 平台 | 审当前改动（默认 `diff`） | 审指定模块（`module`） | 全仓审计（`repo`） |
|---|---|---|---|
| Codex | `$lxl-code-slim` | `$lxl-code-slim 审查 src/Orders` | `$lxl-code-slim 审查整个仓库` |
| Claude Code / Antigravity | `/lxl-code-slim` | `/lxl-code-slim 审查 src/Orders` | `/lxl-code-slim 审查整个仓库` |

技能先输出《减法审查清单》并暂停。你确认后，它按 L1 → L2 → L3 分批实施、逐批验证，最后给出修改文件数、代码净变化和验证结果。

## 安全边界

- **只做减法，不做加法**：不引入新模式、新抽象或外部依赖；功能、性能与可读性零退化，对外契约严格等价。
- **动手前先记基线**：已有编译/测试失败先记录为既有基线，避免误归因；新增失败两轮内定位不了，精确撤销本批编辑——严禁 `git checkout` / `restore` / `reset` / `clean` / `stash` 覆盖未提交工作。
- **严禁自动提交**：绝不执行 `git commit` / `git push`，所有改动留在工作区供你人工审查。

## 目录结构

```text
lxl-code-slim/
├── README.md                   # 本说明
├── SKILL.md                    # 核心红线、L1/L2/L3 分级流程与确认表模板
├── LICENSE                     # MIT 许可
├── agents/openai.yaml          # 关闭 Codex 隐式调用
├── assets/banner.webp          # README 横幅图
├── references/stacks/
│   ├── dotnet.md               # .NET 唯一静态命令 + 6 条框架误报白名单
│   └── python.md               # Python 唯一静态命令 + 6 条框架误报白名单
└── scripts/
    └── run_audit.py            # 零依赖只读审计脚本（仅 repo 模式按需调用）
```

## 更新

在克隆目录拉取更新即可；用链接安装时新会话自动生效，用复制安装时需重新复制：

```bash
git pull --ff-only
```

## 许可

[MIT License](LICENSE)
