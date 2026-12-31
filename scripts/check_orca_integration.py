#!/usr/bin/env python3
"""Offline AOS readiness check. Does not call Orca, launch agents or install rules."""
import argparse
import json
from pathlib import Path
import sys

sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import resolve_project as identity


def probe(relative):
    """Check a regular, nonempty file without consuming or printing its contents."""
    try:
        path = identity.local_file(relative)
        with path.open("rb"):
            ok = path.stat().st_size > 0
    except identity.ERRORS:
        ok = False
    return {"path": relative, "ok": ok}


def skills():
    obj = identity.read_json(".dsh/skill-manifest.json")
    identity.require(isinstance(obj, dict) and isinstance(obj.get("components"), list),
                     "技能清单缺少组件列表")
    files = {}
    for item in obj["components"]:
        identity.require(isinstance(item, dict) and isinstance(item.get("kind"), str),
                         "技能清单条目无效")
        if item["kind"] != "project-skill":
            continue
        name = item.get("name")
        identity.require(isinstance(name, str) and identity.NAME.fullmatch(name)
                         and name.casefold() not in files, "技能名称无效或重复")
        expected = f".dsh/skills/{name}/SKILL.md"
        identity.require(item.get("detect") == expected, "技能指针不指向对应的源文件")
        required = item.get("required", True)
        identity.require(type(required) is bool, "项目技能的 required 必须是布尔值")
        files[name.casefold()] = {**probe(expected), "required": required}
    identity.require(any(item["required"] for item in files.values()), "技能清单未声明必需项目技能")
    return files


def bridge_status():
    """The root bridge is advisory. Project checkouts need no local skill links."""
    bridge = identity.ROOT / ".agents/skills"
    try:
        return bridge.resolve(strict=True) == identity.ROOT / ".dsh/skills" and bridge.is_dir()
    except identity.ERRORS:
        return False


def check(info):
    project = info["project"]
    files = {"protocol": probe(".dsh/workspace-entry.md"), "global_rules": probe("AGENTS.md"),
             "preferences": probe("04_MEMORY/user/user_profile.md")}
    if project != "aos":
        files["project_rules"] = probe(f"01_PROJECTS/{project}/AGENTS.md")
        files["project_memory"] = probe(f"04_MEMORY/project/proj_{project.replace('-', '_')}.md")
    issues = [f"文件缺失、为空、重定向或不可读  {item['path']}"
              for item in files.values() if not item["ok"]]
    skill_issues = []
    try:
        sources = skills()
    except identity.ERRORS as exc:
        sources = {}
        skill_issues.append(identity.failure(exc)["error"])
    optional_missing = sorted(name for name, item in sources.items()
                              if not item["ok"] and not item["required"])
    for item in sources.values():
        if not item["ok"] and item["required"]:
            skill_issues.append(f"必需技能源文件不可用  {item['path']}")
    issues.extend(skill_issues)
    available = {name: item for name, item in sources.items() if item["ok"]}
    return {**info, "ok": not issues, "files": files, "skills": available,
            "skills_ok": not skill_issues, "optional_missing": optional_missing,
            "skill_count": len(sources),
            "root_skill_bridge": bridge_status(), "native_discovery": "not_tested",
            "context_loading": "not_tested", "issues": issues}


def check_all():
    """Enumerate local Git registrations only. Stale worktree entries fail visibly."""
    results = []
    for main, row in identity.repositories().items():
        try:
            paths = identity.registered(main)
        except identity.ERRORS as exc:
            results.append({**identity.failure(exc), "expected_repository": row["id"]})
            continue
        for workspace in paths:
            try:
                info = identity.identify(workspace, workspace, main, row)
                results.append(check(info))
            except identity.ERRORS as exc:
                results.append({**identity.failure(exc), "expected_repository": row["id"],
                                "workspace": str(workspace)})
    return {"ok": all(r["ok"] for r in results), "workspaces": results}


def report(data):
    for item in data.get("workspaces", [data]):
        if "error" in item:
            print("FAIL", item.get("expected_repository", ""), item.get("workspace", ""), item["error"])
            continue
        print("PASS" if item["ok"] else "FAIL", identity.describe(item),
              f" 技能源文件 {len(item['skills'])}/{item['skill_count']}")
        if item["optional_missing"]:
            print("  可选技能不可用", *item["optional_missing"])
        if "workspaces" not in data:
            for link in item["files"].values():
                print("  ", "OK" if link["ok"] else "FAIL", link["path"])
            print("  AOS 根技能入口", "同源" if item["root_skill_bridge"] else "未确认同源")
        for issue in item["issues"]:
            print("  ", issue)
    print("仅核对本地 Git 身份与文件可达性。宿主原生发现、实际加载均未测试。")


def main():
    parser = argparse.ArgumentParser(description="只读检查 AOS 项目与技能文件，不连接 Orca")
    scope = parser.add_mutually_exclusive_group()
    scope.add_argument("directory", nargs="?", help="默认使用当前工作目录")
    scope.add_argument("--all", action="store_true", help="检查映射内主仓库及 Git 登记的工作树")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    try:
        data = check_all() if args.all else check(identity.resolve(args.directory or "."))
    except identity.ERRORS as exc:
        data = identity.failure(exc)
    if args.json:
        print(json.dumps(data, ensure_ascii=False))
    else:
        report(data)
    return 0 if data["ok"] else 1


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
