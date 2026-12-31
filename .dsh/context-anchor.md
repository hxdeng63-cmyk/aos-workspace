# AOS 压缩恢复入口

按 AOS 根解析路径。若宿主没有自动注入，直接读取根 `AGENTS.md` 的「任务入口」和「压缩保留项」。

## 先恢复哪些信息

1. 核对摘要、用户最新要求和已授权范围。恢复时默认写入仍受本次限制，不能因为压缩自动扩权。
2. 明确哪些结果已证实、哪些是假设。核实实际版本后再继续，留意用户已改口的分支。
3. 恢复协作偏好见 `04_MEMORY/user/user_profile.md`（如有）。项目动态经 `04_MEMORY/INDEX.md` 定位。

## 按需查阅

- 意图、计划、验收或纠偏 → `.dsh/skills/task-planning/SKILL.md`
- 调度、成本与独立审查 → `.dsh/skills/subagent-dispatch/SKILL.md`
- 跨会话接力 → `.dsh/skills/task-lifecycle/SKILL.md`，检查任务依赖、范围和验收证据是否仍有效。正式状态默认只读。
- 写文件前 → 根 `AGENTS.md` 的「落位速查」「文件操作铁律」和「行为不变量」。创建文件的委派明确目标路径，产出后运行 `python scripts/check_placement.py` 检查落位。
- 调研与持久化 → `.dsh/skills/knowledge-ingest/SKILL.md`。先验渠道，关键结论核对原文，单源待验证。上下文紧张且允许落盘时，按规划技能的续接规则保存最小状态。
- 多机协同是可选扩展，见 `docs/design-rationale.md`。环境清单见 `.dsh/skill-manifest.json`，对齐器 `scripts/align_environment.py`，会话分析 `scripts/session_analyzer.py`。
