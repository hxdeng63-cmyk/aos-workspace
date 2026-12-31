# AOS 2.2 · Agent Operating System

[English](README.md) · [快速开始](#快速开始) · [跨仓库使用](#跨仓库使用) · [换电脑](#换电脑)

**在 Codex、Antigravity 和 DSH 之间切换时，沿用同一套项目规则、技能和验收标准。** AOS 把工作约定写在 [AGENTS.md](AGENTS.md) 里，把需要长期保留的项目状态放在本机项目卡里。换一个编程助手后，它可以从文件了解进展，无需翻阅上一个工具的聊天记录。

例如，你在 Codex 里确认了「勾选 3 条就只导出 3 条，未勾选时保持原行为」。经授权把这条验收标准记入项目卡后，Antigravity 可以在另一个工作树里据此检查实现。两个助手各自修改分配给自己的代码，共用一份项目状态。**聊天记录、运行中的任务和工具权限仍由各客户端管理。**

[2.2 Orca 接力说明](docs/AOS-2.2.md) · 协调者绑定任务与工作树，独审不通过时退回原执行者，下游确认收到通过版本后再继续。

[2.1 升级说明](docs/AOS-2.1.md) · 新增任务接力、开发质量和隔离实验。小改仍直接完成，需要跨会话时才按授权更新原项目卡。原有八个数据目录保持不变。

## 哪些工具可以用

兼容性取决于 IDE 中实际运行的编程助手，以及它能访问的目录。下表区分本仓已验证的接入方式和其他工具提供的通用入口。

| 工具 | 规则与技能入口 | 验证范围 |
|---|---|---|
| [Codex](https://learn.chatgpt.com/docs/agent-configuration/agents-md) | `AGENTS.md` 和 [`.agents/skills/`](https://learn.chatgpt.com/docs/build-skills) | 本机验证过用户、仓库、子目录规则的加载顺序。隔离试点中，新会话读到了对应项目卡和技能。 |
| [Antigravity](https://antigravity.google/docs/rules/) | 工作区 `AGENTS.md`、用户规则和 [`.agents/skills/`](https://antigravity.google/docs/skills/) | 本机规则通过格式校验。隔离试点中，新会话读到了对应项目卡和技能。 |
| [DeepSeek Harness（DSH）](https://github.com/deepseek-ai/deepseek-harness) | `AGENTS.md` 和 [`.dsh/skills/`](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md) | 原生加载器能区分不同子目录的规则。试点时模型服务认证失败，未验证最终回复。 |
| [VS Code 中的 GitHub Copilot](https://code.visualstudio.com/docs/agent-customization/custom-instructions) | 支持工作区 `AGENTS.md` | 可从项目规则开始。本仓未实测其跨仓读取、技能发现或自动化。 |
| [Claude Code](https://code.claude.com/docs/en/memory) | 若未自动加载，直接要求读取 `AGENTS.md`。其他仓库可在同目录已有的 `CLAUDE.md` 中引用 `@AGENTS.md`。 | 本仓未做端到端测试。无需在 AOS 根目录新增文件。 |
| 其他 IDE 或插件 | 让助手显式读取根 `AGENTS.md` 和所需的 `SKILL.md` | 只能读文件时，可以沿用约定。运行校验脚本还需执行命令的权限。 |

**Orca 负责管理工作树和启动助手。** AOS 提供本机预检和可选的两步启动器，详见下方的 [Orca 启动检查](#orca-启动检查)。远程或云端会话若无法访问本机目录，也就无法读取这里的私有记忆和技能链接。

## 快速开始

### 1. 打开本仓库根目录

使用本仓库的 **Code** 菜单克隆这个分支。在包含 `AGENTS.md` 和 `scripts/` 的目录打开新会话。可以先发一条只读任务，观察助手是否真正找到了约定。

> 先不要写文件。请根据本工作区的规则，告诉我临时分析文件和最终报告分别该放在哪个目录，并列出你实际读取的规则文件。读不到就说明缺什么。

预期回答应区分可再生的 `05_CACHE/` 和正式交付的 `07_EXPORTS/`。还可以用 Python 3.10+ 检查目录结构。

```sh
python -B -X utf8 scripts/aos_audit.py
python -B -X utf8 scripts/check_placement.py
```

全新克隆可能显示「检查 0 个项目」，因为业务仓库单独管理。这里的 `error=0` 只表示目录检查未发现错误。

### 2. 让工具发现同一套技能

DSH 直接使用 [`.dsh/skills/`](.dsh/skills/)。在 Codex 或 Antigravity 中首次打开这个副本时，运行以下命令创建并核对本地目录链接。

```sh
python -B scripts/align_environment.py --skill-bridge --apply
python -B scripts/align_environment.py --skill-bridge
```

看到 `[OK]` 和 11 个同源技能后，重开工作区或刷新技能列表，查找 `task-planning`。这两条命令只处理链接。Windows 使用目录联接，移动目录后需要复查。遇到 `[CONFLICT]` 先核对原路径，避免递归删除链接指向的文件。

| 任务 | 对应技能 |
|---|---|
| 确认需求、规划关键验证、分工与独立复审 | [task-planning](.dsh/skills/task-planning/SKILL.md) · [subagent-dispatch](.dsh/skills/subagent-dispatch/SKILL.md) |
| 多人分工、跨会话接力、任务返工与验收 | [task-lifecycle](.dsh/skills/task-lifecycle/SKILL.md) |
| 实现与回归测试、验证关键假设 | [code-quality](.dsh/skills/code-quality/SKILL.md) · [experiment](.dsh/skills/experiment/SKILL.md) |
| 新建项目、确定文件归属 | [project-init](.dsh/skills/project-init/SKILL.md) · [file-placement](.dsh/skills/file-placement/SKILL.md) |
| 查找资料、核实来源与沉淀知识 | [exa-search](.dsh/skills/exa-search/SKILL.md) · [knowledge-ingest](.dsh/skills/knowledge-ingest/SKILL.md) |
| 巡检、会话归档与多机协作 | [inspection](.dsh/skills/inspection/SKILL.md) · [dual-machine](.dsh/skills/dual-machine/SKILL.md) |

技能提供操作说明。搜索服务、多机连接、并行执行和定时任务需要各自的工具支持。启用定时任务后，DSH 和 Codex 按各自的规则处理闲置会话，Antigravity 只提醒手动归档。

## 跨仓库使用

单独打开一个业务仓库或 Orca 工作树时，助手向上查找规则和技能可能止于该 Git 仓库根目录。此时可以使用本机用户级入口，从当前工作目录识别项目，再读取主 AOS 提供的文件。**无需把个人规则或项目卡复制到业务仓库。**

1. 确保 Git 可用，在可信的 AOS 主目录按[本机配置示例](docs/MIGRATION.md#本机跨仓库入口与-orca)填写 `.dsh/project-map.json`。主仓库须位于映射指定的位置，关联工作树可在外部。以下路径均相对主 AOS，文件应有实际内容。
   - 个人偏好放在 `04_MEMORY/user/user_profile.md`。
   - 业务项目的规则放在 `01_PROJECTS/<project>/AGENTS.md`，项目卡放在 `04_MEMORY/project/proj_<project>.md`。用映射的 `project` 值替换占位符，卡片文件名中的连字符换成下划线。AOS 根本身无需业务项目卡。
2. 在 Windows 主目录生成候选入口。示例目录名可以替换为新的八位日期和短名称，已存在的目录不会被覆盖。

```powershell
python -B -X utf8 scripts/render_aos_entries.py 20261228_local
```

3. 查看 `07_EXPORTS/aos_system/20261228_local/` 中对应客户端的文件，备份后合并到实际使用的用户规则中。默认位置见下表。生成命令只导出文件，安装需要单独完成。

| 客户端 | 默认用户级入口 |
|---|---|
| Codex | `~/.codex/AGENTS.md`。如设置了 `CODEX_HOME` 或存在生效的 `AGENTS.override.md`，先核对实际加载位置。 |
| Antigravity | `~/.gemini/config/rules/aos-workspace.md`，保留 `always_on` 头部。 |
| DSH | `~/.dsh/AGENTS.md`，自定义 `DSH_HOME` 时使用对应目录。 |

4. 在**目标仓库或工作树**里运行候选入口中的绝对路径命令，保持当前目录不变。在 AOS 主目录可直接运行下面两条只读检查。

```sh
python -I -S -B -X utf8 scripts/aos_context.py
python -B -X utf8 scripts/check_orca_integration.py --all
```

第一条必须成功退出，且 `matched`、`ready` 都为 `true`，并返回有效的 `rules_and_memory.protocol`。不满足时按错误或 `warnings` 排查，保留当前客户端规则，停止依赖私人资料的操作。第二条核对已登记的 Git 工作树与资源，不连接 Orca。两条命令都无法证明模型已经读过文件。

**怎样确认换工具后读对了项目？** 在目标目录新开会话，先让助手报告仓库标识、项目标识、是否为主工作树和技能数，与本机结果对照。这一步只确认身份。要验证内容读取，可在隔离测试项目中选一条只有测试卡里才有的非敏感验收条件，让新助手复述该条件，提问时不透露答案。

避免把原始 JSON、私人路径或真实项目卡正文贴进共享会话。当前分支的规则仍然有效。项目卡默认只读，获授权的主协调者通过[版本核对和独占锁](scripts/aos_memory.py)更新。

可在主目录运行 `python -I -S -B -X utf8 scripts/aos_doctor.py --all` 汇总框架、技能、Git 工作树与本机 Orca 的只读诊断。检查结果会区分失败、提醒和未执行项。缺少可选技能时只列入 `optional_missing`，缺少必需资源时工作区不会就绪。

### Orca 启动检查

在已配置的 Windows 主目录，核对 Orca 本机登记及单独批准的 `.dsh/orca-launch.local.json`。当前启动器按 Windows 用户级安装路径定位 Orca CLI。

```powershell
python -I -S -B -X utf8 scripts/orca_checked_launch.py --check
```

`--check` 不创建工作树或启动助手。已登记但未批准的仓库显示 `CHECK EXCLUDED`，单独指定会被拒绝，不影响其余获准仓库。要让新工作树自动预检，在各项目本机设置中使用导出的 `orca/setup-command.txt`，选择默认运行并等待完成。**Orca 的等待选项只控制顺序，预检失败后仍可能启动助手。** 需要失败即停止时，按[协作约定](.dsh/workspace-entry.md)使用两步启动器，先创建工作树，复核通过后再请求启动。

## 换电脑

| 内容 | 存放与恢复方式 |
|---|---|
| 通用规则、11 个技能源文件、脚本和测试 | 随 Git 获取。重新创建技能链接，按新路径重新生成用户入口。 |
| 业务代码、偏好和项目状态 | 从各自仓库或可信备份恢复 `01_PROJECTS/`、`04_MEMORY/user/` 和 `04_MEMORY/project/`。重新核对项目映射与启动许可。 |
| 临时文件、外部输入和交付物 | `05_CACHE/` 只放可再生内容，`08_INBOX/` 用于中转，`07_EXPORTS/` 的交付物另行保存。 |
| 决策、知识与历史记录 | `06_LOGS/` 只追加，`09_REFERENCE/` 保存唯一知识来源，`99_ARCHIVE/` 保存不可改写的历史。按需单独备份。 |

[`.gitignore`](.gitignore) 排除了本机配置和大部分工作数据。`04_MEMORY/INDEX.md` 仍由 Git 跟踪，提交前检查索引和规则中的私人内容。聊天记录、凭据、定时任务和 Orca 本机设置需要通过各自工具单独管理。

[架构](docs/architecture.zh-CN.md) · [文件落位](docs/file-conventions.md) · [迁移指南](docs/MIGRATION.md) · [上游 AOS](https://github.com/MagicalYuYu/agent-operating-system) · [MIT 及附加条款](LICENSE)
