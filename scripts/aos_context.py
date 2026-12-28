#!/usr/bin/env python3
"""Read-only, cwd-bound AOS entry. Run the primary copy with python -I -S -B."""
import json
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_orca_integration as health
import resolve_project as identity


def bound_workspace(*, setup=False):
    """Selectors and inherited environment variables must never choose the project."""
    cwd = Path.cwd().resolve(strict=True)
    info = identity.resolve(cwd)
    root = Path(info["workspace"])
    if setup:
        identity.require(cwd == root, "初始化必须从工作树根目录运行")
        main = next((p for p, row in identity.repositories().items()
                     if row["id"] == info["repository"] and row["project"] == info["project"]), None)
        identity.require(main is not None, "仓库映射发生变化，需重新核对")
        for key, expected in (("ORCA_ROOT_PATH", main), ("ORCA_WORKTREE_PATH", root)):
            if key in os.environ:
                supplied = Path(os.environ[key])
                identity.require(supplied.is_absolute() and supplied.resolve(strict=True) == expected,
                                 f"{key} 与 Git 登记不一致")
    return info, cwd


def local_rules(root, cwd, warnings):
    """A branch may carry its own policies. Never traverse a redirected file."""
    directory = root
    result = []
    for part in ("", *cwd.relative_to(root).parts):
        directory /= part
        for name in ("AGENTS.override.md", "AGENTS.md", "CLAUDE.md", "GEMINI.md",
                     "AGENTS.local.md", "CLAUDE.local.md"):
            path = directory / name
            if not os.path.lexists(path):
                continue
            try:
                identity.require(path.resolve(strict=True) == path and path.is_file() and path.stat().st_nlink == 1
                                 and path.stat().st_size > 0, "规则路径异常")
                with path.open("rb"):
                    result.append(str(path))
            except identity.ERRORS:
                warnings.append(f"工作树内 {name} 不可用，保留宿主已有约束")
    return result


def context(*, setup=False):
    info, cwd = bound_workspace(setup=setup)
    status = health.check(info)
    warnings = []
    files = {}
    entry = health.probe(".dsh/workspace-entry.md")
    if entry["ok"]:
        files["protocol"] = str(identity.ROOT / entry["path"])
    else:
        warnings.append("协作约定不可用，不自动扩展上下文")
    for key, item in status["files"].items():
        if item["ok"]:
            files[key] = str(identity.ROOT / item["path"])
        else:
            warnings.append(f"{key} 不可用，跳过该项，不猜测替代文件")
    skills = {name: str(identity.ROOT / item["path"])
              for name, item in status["skills"].items() if item["ok"]}
    if not status["skills"]:
        warnings.append("技能清单不可用，停用技能指针")
    elif len(skills) != len(status["skills"]):
        warnings.append("部分技能不可用，只使用已验证的源文件")
    branch = local_rules(Path(info["workspace"]), cwd, warnings)
    return {**info, "matched": True, "ready": not warnings, "rules_and_memory": files,
            "workspace_rule_candidates": branch, "skills": skills, "warnings": warnings,
            "shared_state": "read_only_by_default", "native_discovery": "not_tested",
            "agent_loading": "not_tested"}


def main():
    try:
        identity.require(len(sys.argv) == 1, "仅接受实际工作目录，不接受路径或角色参数")
        data = context()
    except identity.ERRORS as exc:
        data = {"matched": False, "ready": False, "error": identity.failure(exc)["error"]}
    print(json.dumps(data, ensure_ascii=False))
    return 0 if data["matched"] else 2


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
