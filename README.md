# AOS 2.2 · Agent Operating System

[中文说明](README.zh-CN.md) · [Quick start](#quick-start) · [Separate repositories](#separate-repositories) · [Moving to another machine](#moving-to-another-machine)

**Keep project rules, skills and acceptance criteria consistent across Codex, Antigravity and DeepSeek Harness.** AOS stores working agreements in [AGENTS.md](AGENTS.md) and durable project decisions in a local Markdown file called a project card. A new assistant can pick up the work from those files without access to another tool’s chat history.

Suppose you agree in Codex that exporting three selected rows must produce exactly three rows, while an empty selection must preserve the existing behavior. Once an authorized coordinator records that decision in the project card, Antigravity can check the same criteria in a separate Git worktree. Both assistants share the decision and work on separate checkouts. **Each client retains control of its chats, running tasks and permissions.**

[Orca handoffs in 2.2 (Chinese)](docs/AOS-2.2.md) · A coordinator binds each assignment to a worktree, records an independent review, and confirms receipt of the approved version before downstream work starts.

[What changed in 2.1 (Chinese)](docs/AOS-2.1.md) · Three new skills cover task handoffs, code quality and isolated experiments. Small changes need no task record. An authorized coordinator can save ongoing work in the existing project card. The eight data directories stay in place.

## Which tools work with AOS?

Compatibility depends on the coding assistant running inside the editor and the files it can access. The table distinguishes local AOS checks from features documented by other clients.

| Assistant | Where it finds instructions and skills | What we verified |
|---|---|---|
| [Codex](https://learn.chatgpt.com/docs/agent-configuration/agents-md) | `AGENTS.md` and [`.agents/skills/`](https://learn.chatgpt.com/docs/build-skills) | The local CLI loaded user, repository and directory rules in order. A new session read the expected project card and skill in an isolated pilot. |
| [Antigravity](https://antigravity.google/docs/rules/) | Workspace `AGENTS.md`, user rules and [`.agents/skills/`](https://antigravity.google/docs/skills/) | The local rules passed format validation. A new session read the expected project card and skill in an isolated pilot. |
| [DeepSeek Harness (DSH)](https://github.com/deepseek-ai/deepseek-harness) | `AGENTS.md` and [`.dsh/skills/`](https://github.com/deepseek-ai/deepseek-harness/blob/master/packages/skill/skill-filesystem/README.md) | The native loader kept subdirectory rules separate. Model authentication failed during the pilot, so the final response remains unverified. |
| [GitHub Copilot in VS Code](https://code.visualstudio.com/docs/agent-customization/custom-instructions) | Supports workspace `AGENTS.md` | Start with repository rules. Cross-repository loading, skills and automation are untested here. |
| [Claude Code](https://code.claude.com/docs/en/memory) | Ask it to read `AGENTS.md` if needed. In other repositories, an existing adjacent `CLAUDE.md` can import `@AGENTS.md`. | No end-to-end AOS test yet. No new file is needed at the AOS root. |
| Other editors and plugins | Ask the assistant to open the root `AGENTS.md` and the relevant `SKILL.md`. | File access is enough to read the conventions. Validators also require permission to run commands. |

**Orca manages worktrees and launches assistants.** AOS provides a local preflight check and an optional [two-step launcher](#orca-launch-checks). Remote sessions need access to the same files to use local project cards and skill links.

## Quick start

### 1. Open the repository root

Clone this fork from its **Code** menu. Start a new session in the directory containing `AGENTS.md` and `scripts/`. Try a read-only task before changing any files.

> Without writing files, tell me where temporary analysis files and the final report belong. Which rule files did you read? If you cannot access them, say what is missing.

The assistant should distinguish reproducible files in `05_CACHE/` from deliverables in `07_EXPORTS/`. To check the directory layout, run the following with Python 3.10 or later.

```sh
python -B -X utf8 scripts/aos_audit.py
python -B -X utf8 scripts/check_placement.py
```

A fresh clone can report zero projects because business repositories are managed separately. Here, `error=0` means the layout check found no errors.

### 2. Share one skill directory

DSH reads [`.dsh/skills/`](.dsh/skills/) directly. For Codex and Antigravity, create a local directory link once per checkout and verify it.

```sh
python -B scripts/align_environment.py --skill-bridge --apply
python -B scripts/align_environment.py --skill-bridge
```

Look for `[OK]` and a count of 11. Reopen the workspace or refresh the skill list and look for `task-planning`. These commands only manage the link. Windows uses a directory junction, so check it again after moving the workspace. If you see `[CONFLICT]`, inspect the existing path before proceeding. Recursive deletion can destroy the source files.

| Task | Skills |
|---|---|
| Clarify requirements, test assumptions, delegate work and review independently | [task-planning](.dsh/skills/task-planning/SKILL.md) · [subagent-dispatch](.dsh/skills/subagent-dispatch/SKILL.md) |
| Hand off work, track dependencies and verify revisions | [task-lifecycle](.dsh/skills/task-lifecycle/SKILL.md) |
| Check implementation quality and test assumptions | [code-quality](.dsh/skills/code-quality/SKILL.md) · [experiment](.dsh/skills/experiment/SKILL.md) |
| Set up a project and decide where files belong | [project-init](.dsh/skills/project-init/SKILL.md) · [file-placement](.dsh/skills/file-placement/SKILL.md) |
| Find sources, verify claims and record reusable knowledge | [exa-search](.dsh/skills/exa-search/SKILL.md) · [knowledge-ingest](.dsh/skills/knowledge-ingest/SKILL.md) |
| Inspect the workspace, manage idle sessions and coordinate machines | [inspection](.dsh/skills/inspection/SKILL.md) · [dual-machine](.dsh/skills/dual-machine/SKILL.md) |

Skills describe workflows. Search, remote access, parallel execution and scheduling require support from the corresponding tools. With local schedules configured, DSH and Codex handle eligible idle sessions separately. Antigravity gets a reminder for manual archiving.

## Separate repositories

When you open a business repository or an Orca worktree directly, the assistant may stop looking for rules and skills at that repository’s Git root. A user-level instruction can identify the project from the current directory and load the appropriate files from the primary AOS checkout. **You can leave personal preferences and project cards out of the business repository.**

1. Make sure Git is available. Follow the [local configuration examples](docs/MIGRATION.md#本机跨仓库入口与-orca) to fill in `.dsh/project-map.json` in the trusted primary AOS checkout. Each main checkout must be at its mapped path. Linked worktrees can live elsewhere. Prepare these nonempty files relative to the primary AOS root.
   - Put preferences in `04_MEMORY/user/user_profile.md`.
   - For each business project, put rules in `01_PROJECTS/<project>/AGENTS.md` and a card in `04_MEMORY/project/proj_<project>.md`. Use the map’s `project` value, replacing hyphens with underscores in the card filename. AOS itself needs no business project card.
2. On Windows, generate candidate instructions in the primary checkout. Choose a new eight-digit date and short name for each run. The generator refuses to overwrite an existing directory.

```powershell
python -B -X utf8 scripts/render_aos_entries.py 20261228_local
```

3. Review the files under `07_EXPORTS/aos_system/20261228_local/`. Back up your current instructions and merge the matching candidate into the active user rules. The generator only exports files. Installation is a separate step.

| Client | Default user entry |
|---|---|
| Codex | `~/.codex/AGENTS.md`. Check for a custom `CODEX_HOME` or an active `AGENTS.override.md` first. |
| Antigravity | `~/.gemini/config/rules/aos-workspace.md`. Keep the `always_on` frontmatter. |
| DSH | `~/.dsh/AGENTS.md`. Adjust for a custom `DSH_HOME`. |

4. From the **target checkout**, run the absolute command in the generated instructions without changing directories. From the primary AOS root, you can run these two read-only checks directly.

```sh
python -I -S -B -X utf8 scripts/aos_context.py
python -B -X utf8 scripts/check_orca_integration.py --all
```

The first command must exit successfully with both `matched` and `ready` set to `true` and a valid `rules_and_memory.protocol`. Otherwise, inspect the error or `warnings`, keep the client’s own rules and stop work that depends on private context. The second command checks registered Git worktrees and local resources without connecting to Orca. Neither command can prove a model read the files.

**Did the new assistant find the right project?** Start a new session in the target directory. Compare the repository ID, project ID, primary worktree status and skill count with the local check. That confirms identity only. To test content access, choose a harmless acceptance criterion unique to an isolated test card. Ask the new assistant to describe the criterion without revealing the answer in your prompt.

Keep raw JSON, private paths and real card contents out of shared chats. Branch rules still apply. Project cards are read-only by default. An authorized coordinator can update them using [version checks and an exclusive lock](scripts/aos_memory.py).

From the primary checkout, run `python -I -S -B -X utf8 scripts/aos_doctor.py --all` for read-only diagnostics covering the framework, skills, Git worktrees and local Orca. The report separates failures, warnings and skipped checks. Unavailable optional skills appear under `optional_missing`. Missing required resources prevent readiness.

### Orca launch checks

Run this in the configured Windows checkout to verify local Orca registrations and the separately approved `.dsh/orca-launch.local.json`. The launcher expects the per-user Windows installation of the Orca CLI.

```powershell
python -I -S -B -X utf8 scripts/orca_checked_launch.py --check
```

`--check` creates no worktrees and launches no assistants. Registered repositories without launch permission show up as `CHECK EXCLUDED`. Selecting one explicitly fails. Approved repositories remain available. For automatic preflight, configure each project’s local setup command from the generated `orca/setup-command.txt`. Set it to run by default and wait for completion. **Orca can still start an assistant after setup fails.** When failure must stop a launch, use the two-step launcher described in the [workspace protocol](.dsh/workspace-entry.md). It creates the worktree first and requests a launch only after verification succeeds.

## Moving to another machine

| What you need | Where to recover it |
|---|---|
| Shared rules, 11 skill sources, scripts and tests | Clone this repository. Recreate the skill link and regenerate user instructions for the new paths. |
| Business code, preferences and project state | Restore `01_PROJECTS/`, `04_MEMORY/user/` and `04_MEMORY/project/` from their own repositories or trusted backups. Recheck the project map and launch permissions. |
| Temporary files, incoming material and deliverables | Keep only reproducible data in `05_CACHE/`. Stage inputs in `08_INBOX/` and back up deliverables from `07_EXPORTS/` separately. |
| Decisions, references and history | Preserve append-only records in `06_LOGS/`, canonical references in `09_REFERENCE/` and immutable history in `99_ARCHIVE/` as needed. |

[Git exclusions](.gitignore) cover local settings and most workspace data. Git still tracks `04_MEMORY/INDEX.md`, so review the index and rule changes for private details before committing. Manage chats, credentials, schedules and local Orca settings separately in their respective tools.

[Architecture](docs/architecture.md) · [File conventions](docs/file-conventions.md) · [Migration guide](docs/MIGRATION.md) · [Upstream AOS](https://github.com/MagicalYuYu/agent-operating-system) · [MIT with additional terms](LICENSE)
