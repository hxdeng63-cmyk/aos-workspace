# 从 AOS v1 迁移到 v2

本分支现为 2.2。下文保留 v1 对照，安装时使用本分支的仓库地址。

## 从 2.1 升级

1. 保留业务仓库、项目卡、本机映射与启动许可，先核对未提交改动。等在途项目卡写入结束后，一起更新框架脚本、技能和规则。旧任务沿用原流程，无需批量改卡。
2. 在主 AOS 根运行 `python -B -X utf8 scripts/aos_audit.py` 和 `python -I -S -B -X utf8 scripts/aos_doctor.py --all`，按[检查说明](AOS-2.1.md)复核警告和跳过项。新克隆需另行恢复本机配置。
3. 获准使用 Orca 协作时，按 [2.2 任务接力](AOS-2.2.md) 在新 L3 任务上验证接单、退回、复验和签收。项目卡一旦含有 Orca 记录，回退前须核实旧版读卡兼容性。

从 2.0 升级时，先阅读 [2.1 升级和验证](AOS-2.1.md)。

v1（2026 年中发布，TRAE 平台）已冻结在 tag `v1.1.0`。v2 是一次重写：底层从 TRAE 迁移到 DeepSeek Harness（DSH），目录结构精简，运行方式有较大变化。本文帮你完成迁移。

## v2 与 v1 的核心区别

v1 的思路是"用文件模拟一个操作系统"：启动自检目录（00_BOOT）、沙箱目录（02_SANDBOX）、工具模块库（03_TOOLS），因为当时的平台不提供调度、状态管理和技能发现。v2 所依托的 DSH 原生提供了这些能力，因此模拟层被整体拆除，AOS 回归为一个纯粹的**文件治理层**：约定东西放哪、知识存哪、状态记哪，并提供可程序化检查的脚本。

v1 的思路在当时的条件下是合理的：无原生运行时的平台上，那套补偿设计有其必要。换了平台，设计随之变化。

## 目录结构对照

| v1 | v2 | 说明 |
|---|---|---|
| 00_BOOT/ | 已移除 | 系统状态→分布式状态+日志；技能注册表→平台原生发现；循环引擎→goal 自动续跑 |
| 01_PROJECTS/ | 01_PROJECTS/ | 保留，项目模板从四件套简化为两件套（AGENTS.md + README.md） |
| 02_SANDBOX/ | 已移除 | 按 `experiment` 选择临时目录或宿主提供的隔离环境 |
| 03_TOOLS/ | 已移除 | 第三方组件→用户级 skills；自研脚本→仓库 scripts/ |
| 04_MEMORY/ | 04_MEMORY/ | 保留，INDEX.md 改为指针表并新增分组 |
| 05_CACHE/ 06_LOGS/ 07_EXPORTS/ 08_INBOX/ 09_REFERENCE/ 99_ARCHIVE/ | 同名保留 | 职责约定基本延续，细节见 AGENTS.md 目录宪章 |

## 部署 v2

### 路径一：让 AI 帮你完成（任何工具通用）

把下面这段话直接发给你在用的 AI 工具（DSH、Claude Code、Codex 等均可）：

> 请帮我部署 AOS 2.2 个人文件治理框架。
> 1. 使用我指定的 AOS 2.2 仓库，在目标工作目录检出该版本
> 2. 阅读仓库根目录的 AGENTS.md，理解目录宪章与落位约定
> 3. 运行 `python scripts/check_placement.py` 验证结构，如有报错按提示修复
> 4. 告诉我后续使用时需要注意的约定要点（不超过 5 条）
> 如果我在旧版 AOS（v1，TRAE 平台）上有数据，请先阅读仓库的 docs/MIGRATION.md 再操作。

从 v1 迁移且有旧数据的，保留最后一句，AI 会按本指南处理。

### 路径二：DSH 手动部署（完整体验）

1. 安装 DSH Desktop（[官方下载](https://www.deepseek.com/en/harness/)）
2. 从本分支的 Code 菜单复制地址并克隆到目标路径
3. 用 DSH 打开该目录，AGENTS.md 与 `.dsh/skills/` 会被自动发现加载
4. 跑一次 `python scripts/check_placement.py` 确认结构完整

DSH 用户额外获得：治理 skills 自动发现与按需加载、上下文压缩锚点、会话索引脚本。

### 路径三：其他 AI 工具手动部署（核心体验）

v2 的核心，目录宪章、指针表记忆、文件落位约定、校验脚本，不依赖任何特定平台。使用其他支持 `AGENTS.md` 约定的工具（Claude Code、Codex 等）时：

1. clone 或下载本仓库到你的工作路径
2. 工具会读取 AGENTS.md，核心治理约定即可生效
3. Codex 和 Antigravity 可复用同一组技能，见下节。
4. 校验脚本需要 Python 3.10+

### 共享技能入口

自研技能只在 `.dsh/skills/<技能名>/SKILL.md` 维护。DSH 直接读取这里。[Codex](https://learn.chatgpt.com/docs/build-skills) 和 [Antigravity](https://antigravity.google/docs/skills/) 通过工作区 `.agents/skills` 发现技能。两条路径指向同一目录，从任一入口增删文件都会影响原件。第三方技能仍装在用户目录。

首次检出、迁移或新增工作区后，在 AOS 根目录运行以下命令。

```text
python scripts/align_environment.py --skill-bridge --apply
python scripts/align_environment.py --skill-bridge
```

第一条只补建缺失的本机入口，Windows 使用目录联接，其他系统使用相对符号链接。第二条只核对目录和技能文件是否同源。这两个命令都不安装依赖。已有实体目录、错链或断链会保留并报告冲突。Windows 联接含绝对路径，移动工作区后须核对目标。遇到旧入口应先确认属于本机联接，再只解除链接并重建，禁止递归删除。

Git 忽略本机入口。新技能仍需纳入源目录和清单。技能菜单未刷新时，重开工作区或使用宿主的技能重载功能。单独打开嵌套 Git 仓库可能在仓库根停止发现，可从 AOS 根目录启动。技能发现不改变项目规则加载范围、会话归档或调度权限。

### 本机跨仓库入口与 Orca

Git 只同步框架。换机后，先从可信的私人备份恢复用户偏好、项目规则、项目卡与下列两份本机配置。它们使用带 BOM 的 UTF-8 JSON，不随仓库提交。以下内容仅展示文件结构。

在 `.dsh/project-map.json` 里登记主仓库与独立 Git 项目。目录相对 AOS 根解析，项目规则和项目卡通过 `project` 定位。

```json
{"version":1,"repositories":[{"id":"home","project":"aos","path":"."},{"id":"demo","project":"demo","path":"01_PROJECTS/demo"}]}
```

迁移时，按已有授权核对 `.dsh/orca-launch.local.json` 的主目录绝对路径和许可名单。许可列表须为已登记标识的非空子集。未获许可的登记项显示 `CHECK EXCLUDED`，不影响其他获准仓库。单独指定未获许可的仓库会被拒绝。配置缺失、重复或含未知标识时停止，禁止从登记表批量补授权。本机新建或首次导入的正式项目按 [project-init](../.dsh/skills/project-init/SKILL.md) 逐仓自动接入。

```json
{"primary":"D:/example/aos","approved":["home","demo"]}
```

在主目录运行 `python -I -S -B -X utf8 scripts/aos_context.py` 验证上下文，运行 `python -I -S -B -X utf8 scripts/orca_checked_launch.py --check` 核对本机 Orca 登记。新电脑需重新生成并审阅宿主入口与本地钩子，命令为 `python -B -X utf8 scripts/render_aos_entries.py YYYYMMDD_local`，将日期换成八位数字。脚本只生成候选文件，不会安装规则、更改 Orca 设置或恢复定时任务。原生等待无法保证预检失败时停止启动，严格启动流程见 `.dsh/workspace-entry.md`。

## v1 旧数据处理

- **04_MEMORY（记忆）**：大部分兼容。INDEX.md 需要按 v2 的指针表格式重排（一行一指针 + 短描述，可参照仓库内模板），状态文件迁移时建议顺手做一次瘦身（单文件 ≤32KB，超出的历史剪切到 06_LOGS）
- **项目数据（01_PROJECTS）**：直接保留。项目内的 STATUS.md / PROGRESS.md 在 v2 中由项目 AGENTS.md 头部摘要替代，可让 AI 帮你把两者的关键信息合并进项目 AGENTS.md
- **00_BOOT / 02_SANDBOX / 03_TOOLS 内容**：v2 中无对应物，建议归档留存而不是删除
- **v1 官网与文档**：保留在 tag `v1.1.0`，随时可查

## 常见问题

**v1 还能用吗？** 能。v1.1.0 是完整可用的版本，TRAE 平台用户可以继续使用，只是不再更新。

**必须换 DSH 吗？** 核心治理约定可用于读取 `AGENTS.md` 的工具。技能入口见[共享技能入口](#共享技能入口)，压缩恢复和任务调度仍取决于宿主。

**我的 v1 记忆数据能直接搬吗？** 见上节"v1 旧数据处理"，大部分可以，让 AI 帮你做最省事。
