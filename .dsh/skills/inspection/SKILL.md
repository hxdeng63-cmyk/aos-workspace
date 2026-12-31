---
name: inspection
description: "[治理] 定期巡检、缓存清理、会话归档或系统健康度检查时使用。触发条件：用户要求巡检、清理缓存、归档 DSH 或 Codex 会话、提醒手动归档 Antigravity 对话、检查健康度；或距上次轻审超过 4 周；或距上次深审超过 12 周。社区调研后从季度制改为双频制。"
---

# 巡检（v2.1 实测版）

## 一键巡检（标准入口）

```bash
# 从主 AOS 根运行，先查框架、清单和入口，再查文件落位
python -B -X utf8 scripts/aos_audit.py
python -I -S -B -X utf8 scripts/aos_doctor.py --json
python -B -X utf8 scripts/check_placement.py

# 需要检查所有登记工作树与 Orca 时，加 --all。仅检查，不启动
python -I -S -B -X utf8 scripts/aos_doctor.py --all --json

# 多机协同（可选扩展）：状态速览见 docs/design-rationale.md 扩展点说明
```
分别报告 FAIL、WARN 和 SKIP。批准范围外的登记项保留原权限。未配置本机映射或未执行的检查要单列。跨端加载需在目标宿主另验，不能靠目录可达性推断。

## 深度巡检（手动触发，12 周级）

1. **缓存生命周期**：上述脚本输出 + 05_CACHE 创建时间超 90 天条目 → 清理清单 → 用户确认 → 归档/删除
2. **宪章合规**：check_placement 已覆盖四禁令+根层+07 孤立；补充检查 08_INBOX 未归位存量
3. **AGENTS.md 防蠕变**：行数 ≤200；**逐条打标四分类**（ACTIVE/REDUNDANT/CONFLICTED/UNKNOWN，社区调研吸收）→ REDUNDANT/CONFLICTED 条目删除或合并 → 新增规则前先问"能否删一条旧的？"
4. **引用健康**：grep 活文档对已归档路径（历史归档目录）的残留引用
5. **gotchas 审计**：各 skill gotchas 是否有重复/过时条目（合并入对应 skill 或删除）
6. **skill 触发率回顾**：在 06_LOGS/aos/ 各日志中 grep 每个 skill 名（如 `grep "file-placement" 06_LOGS/aos/*.log`），统计最近 30 天提及次数。零提及 = 巡检候选（检查 description 触发词是否模糊或该 skill 是否已无场景）。**注意"很少用≠没用"**——应急类 skill 低频是正常的
7. **TIE 监控**（工具调用膨胀检测，上下文退化先导指标）：对比最近 3 个同类任务的工具调用次数，如果环比增长 >50% → 上下文可能退化（指令不清晰导致反复尝试），触发冲刷或压缩
8. 输出一页报告至 07_EXPORTS/aos_system/，事件记 06_LOGS/aos/

## DSH 会话归档（每 15 天自动；用户 2026-12-26 定规）
- 规则：DSH 会话 **≥15 天未活动即归档**。走 DSH 原生归档（Remote RPC `workspace/archiveSession`）：仅从 GUI 工作区列表隐藏，磁盘保留，GUI 可「取消归档」恢复；不删文件、不进 99_ARCHIVE。只处理顶层会话（subagent 子会话随父会话，不单独归档）；运行中的会话跳过；已归档的不重复处理。
- 脚本：`scripts/dsh_archive_sessions.ps1`——默认**干跑**只列候选（按 cwd 分组计数）；`-Apply` 执行；`-Days N` 改阈值；`-Limit N` 限量。每次 `-Apply` 向 `06_LOGS/aos/dsh_session_archive.md` 追加一行 ASCII 摘要（candidates/archived/failed/skipped）。
- 认证：脚本从 `%TEMP%\dsh_web_<port>.out.log` 读取 dsh web 启动时打印的带 token URL，换取 cookie 后调用 `http://127.0.0.1:3080/api/<endpoint>`；token 不落盘、不打印。dsh web 不在线 = 任务失败，不重试。
- DSH 定时任务每 15 天新开会话运行 `-Apply` 并汇报。执行时间以本机已配置的计划为准，换机时先核对有无重复任务。
- 范围：只覆盖 DSH 会话（`~/.dsh/sessions`）。Antigravity（agy）等其他 harness 的会话历史不在此范围，各自管理；agy 的全局规则只保留指针。

## Codex 自动归档与 Antigravity 提醒（2026-12-26 用户选定）

- Codex 计划任务每 15 天在 AOS 根目录运行，执行时间以本机计划为准。电脑、桌面应用和工作区需可用。与 DSH 独立，迁移设备时先查重再配置。单独读取本技能不会创建任务或触发归档。
- **Antigravity 只提醒**。每轮报告都提醒手动检查闲置满 15 天、已完成且未置顶的对话，按需点「归档对话」。即使 Codex 无候选或扫描出错也提醒。禁止脚本或代理访问 Antigravity 窗口、会话及文件来代办。
- **Codex 先筛选**。只看本机原生会话元数据。完整分页取未归档历史并按 ID 去重，再按最后更新满 15×24 小时筛选。只处理可确认已读、非置顶的顶层会话，排除本轮、Orca 等其他客户端、远程、自动化关联、运行中、待处理及状态不明的会话。最近列表没出现不证明未置顶。
- **逐条只读预检**。用 `python -B scripts/codex_archive_check.py <UUID> <updatedAt整数秒>` 核对本机 Codex App Server 的持久状态。保留有未归档关联子会话、附件、排队消息、未完成目标、末轮未成功完成或工作树风险的会话。预检依赖 Python 3.11+ 与本机 Codex CLI，接口缺失或信息不全即跳过。退出码 0 且只返回 `PASS preflight_only` 才能继续。
- **执行与核验**。预检不掌握桌面实时状态。紧接着刷新未归档历史、置顶列表与单条元数据，确认时间未变、仍已读且未置顶、无活动，状态为 `idle` 或预检已证实完成的 `notLoaded`。仅用本机 Codex 原生 `set_thread_archived` 按明确 ID 归档，查已归档列表复核。结果不明不重复写入。需要恢复时用原生取消归档。禁止删历史、搬会话文件、直接操作数据库或工作树。
- **报告**。按原因汇总跳过数，区分零候选、扫描失败、已核验归档与未核实结果。仅向 `06_LOGS/aos/codex_session_archive.md` 追加日期和汇总，不记录会话标题、正文或 ID。

## 巡检范围铁律

仅框架层面，不深入 01_PROJECTS 各项目 src/ 内部

## gotchas

- 08_INBOX 中未归位内容：先问"归宿在哪"（项目 docs/、09_REFERENCE、归档），迁移后在原处留去向指针
- 清理清单交低成本批量模型执行，主会话复核 manifest
- 巡检自身低频（双频制），不要做成常驻仪式——v1 的每日巡检制度死于执行成本
- 会话归档 ≠ 删文件：registry（`~/.dsh/storages/workspace.json`）在 dsh web 进程内存里，直接改文件会被覆盖；手工搬走 `~/.dsh/sessions` 下目录 GUI 也不刷新（头部索引启动时建）。只走原生归档 RPC
- RPC 载荷必须是 `{"type":"client-request","rpcId":...,"method":"<ns>/<method>","payload":{"args":{"<参数名>":...}}}`，参数名看 typert.host.js 描述符（如 archiveSession 的参数名是 `request`、session/list 是 `_request`）；多传/少传字段会被 gateway/arguments-invalid 拒绝
