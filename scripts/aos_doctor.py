#!/usr/bin/env python3
"""Read-only AOS diagnostics for the primary checkout.

The doctor reports framework files, skill sources and links, the current
primary-root readiness, launch-authorisation coverage, and work that was not
run. It never reads project-card bodies and never starts an agent.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from uuid import UUID

sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import aos_context
import check_orca_integration as health
import orca_checked_launch as launcher
import resolve_project as identity


ROOT = identity.ROOT
REQUIRED_FRAMEWORK = (
    "AGENTS.md",
    ".dsh/context-anchor.md",
    ".dsh/workspace-entry.md",
    ".dsh/skill-manifest.json",
    "scripts/aos_context.py",
    "scripts/aos_tasks.py",
    "scripts/aos_memory.py",
    "scripts/aos_audit.py",
    "scripts/check_orca_integration.py",
    "scripts/orca_checked_launch.py",
)


class Doctor:
    def __init__(self, *, all_checks=False):
        self.all_checks = all_checks
        self.statuses = []
        self.unexecuted = []
        self.scope = "unknown"

    def add(self, check, status, message):
        if status not in {"PASS", "WARN", "FAIL", "SKIP"}:
            raise ValueError("invalid diagnostic status")
        self.statuses.append({"check": check, "status": status, "message": message})

    def skip(self, check, message):
        self.add(check, "SKIP", message)
        self.unexecuted.append(check)

    def result(self):
        failures = sum(item["status"] == "FAIL" for item in self.statuses)
        warnings = sum(item["status"] == "WARN" for item in self.statuses)
        return {
            "ok": failures == 0,
            "statuses": self.statuses,
            "unexecuted": self.unexecuted,
            "summary": {"pass": sum(item["status"] == "PASS" for item in self.statuses),
                        "warn": warnings, "fail": failures,
                        "skip": sum(item["status"] == "SKIP" for item in self.statuses)},
            "scope": self.scope,
        }


def _is_missing(path):
    try:
        return not os.path.lexists(path)
    except OSError:
        return True


def framework(doctor):
    missing = []
    for relative in REQUIRED_FRAMEWORK:
        try:
            probe = health.probe(relative)
        except identity.ERRORS:
            probe = {"ok": False}
        if not probe.get("ok"):
            missing.append(relative)
    if missing:
        doctor.add("framework", "FAIL", "框架必需文件缺失或不可用")
    else:
        doctor.add("framework", "PASS", "框架规则、协议和诊断脚本可用")

    try:
        status = health.check({"project": "aos"})
    except identity.ERRORS:
        doctor.add("skills", "FAIL", "技能清单或技能源不可用")
        doctor.skip("skill_bridge", "技能源状态无法核对")
        return
    if not status.get("skills_ok"):
        doctor.add("skills", "FAIL", "必需技能源缺失或不可用")
    else:
        count = status.get("skill_count", len(status.get("skills", {})))
        doctor.add("skills", "PASS", f"必需技能源可用（已核对 {count} 项）")
    optional = status.get("optional_missing", [])
    if optional:
        doctor.add("optional_skills", "WARN", f"可选技能缺失（{len(optional)} 项，未阻断主流程）")
    elif not status.get("skills_ok") and not status.get("skill_count"):
        doctor.skip("optional_skills", "技能清单解析失败，未判断可选技能")
    else:
        doctor.add("optional_skills", "PASS", "没有发现可选技能缺失")
    try:
        bridge = health.bridge_status()
    except identity.ERRORS:
        bridge = False
    if bridge:
        doctor.add("skill_bridge", "PASS", "技能链接与唯一源一致")
    else:
        doctor.add("skill_bridge", "WARN", "未确认 Codex/Antigravity 技能链接，DSH 源仍可核对")


def current_root(doctor):
    try:
        info = identity.resolve(".")
    except identity.ERRORS:
        if Path.cwd().resolve() == ROOT and _is_missing(ROOT / ".dsh" / "project-map.json"):
            doctor.add("cwd", "WARN", "未配置本机项目映射，跳过主根诊断")
        else:
            doctor.add("cwd", "FAIL", "当前目录未识别为 AOS 主根，已停止全局诊断")
        doctor.scope = "fresh_clone" if (Path.cwd().resolve() == ROOT and
                                          _is_missing(ROOT / ".dsh" / "project-map.json")) else "unmatched"
        return "fresh_clone" if doctor.scope == "fresh_clone" else False
    cwd = Path.cwd().resolve()
    if (info.get("project") != "aos" or Path(info.get("workspace", "")) != ROOT
            or cwd != ROOT):
        doctor.add("cwd", "FAIL", "当前目录不是已识别的 AOS 主根，已停止全局诊断")
        doctor.scope = "unmatched"
        return False
    try:
        data = aos_context.context()
    except identity.ERRORS:
        doctor.add("cwd", "FAIL", "当前 AOS 主根上下文核对失败")
        doctor.scope = "primary_aos_root"
        return False
    if data.get("ready") is True and data.get("matched") is True:
        doctor.add("cwd", "PASS", "当前 AOS 主根已就绪")
    elif data.get("matched") is True:
        doctor.add("cwd", "WARN", "当前 AOS 主根可识别，但本机资源或偏好尚未完整配置")
    else:
        doctor.add("cwd", "FAIL", "当前 AOS 主根上下文未匹配")
    doctor.scope = "primary_aos_root"
    return "primary_aos_root"


def authorization(doctor):
    policy = ROOT / ".dsh" / "orca-launch.local.json"
    if _is_missing(policy):
        doctor.skip("launch_authorization", "未配置本机 Orca 启动授权")
        return {"approved_ids": set(), "mapped_ids": set(), "valid": False}
    try:
        mapping = identity.repositories()
        approved = launcher.approved_mapping()
    except identity.ERRORS:
        doctor.add("launch_authorization", "FAIL", "本机启动授权策略无效或与项目映射不符")
        return {"approved_ids": set(), "mapped_ids": set(), "valid": False}
    total, allowed = len(mapping), len(approved)
    if allowed < total:
        doctor.add("launch_authorization", "WARN",
                   f"启动授权覆盖 {allowed}/{total} 个已登记仓库，未授权项保持拒绝")
    else:
        doctor.add("launch_authorization", "PASS", f"启动授权覆盖 {allowed}/{total} 个已登记仓库")
    return {"approved_ids": {row["id"] for row in approved.values()},
            "mapped_ids": {row["id"] for row in mapping.values()}, "valid": True}


def all_worktrees(doctor):
    try:
        identity.repositories()
    except identity.ERRORS:
        doctor.skip("worktrees", "未配置本机项目映射，未核对 Git 工作树资源")
        return
    try:
        data = health.check_all()
    except identity.ERRORS:
        doctor.add("worktrees", "FAIL", "已登记 Git 工作树资源核对失败")
        return
    entries = data.get("workspaces", []) if isinstance(data, dict) else []
    failures = sum(1 for item in entries if not item.get("ok", False) or "error" in item)
    if failures:
        doctor.add("worktrees", "FAIL", f"Git 工作树资源有 {failures} 项未通过核对")
    elif entries:
        doctor.add("worktrees", "PASS", f"已登记 Git 工作树资源核对通过（{len(entries)} 项）")
    else:
        doctor.add("worktrees", "WARN", "没有可核对的已登记 Git 工作树")


def orca_check(doctor, authorization_info):
    if not authorization_info.get("valid"):
        doctor.skip("orca", "未取得有效启动授权，未执行 Orca 检查")
        return
    script = ROOT / "scripts" / "orca_checked_launch.py"
    try:
        probe = identity.local_file("scripts/orca_checked_launch.py")
        if probe.stat().st_size <= 0:
            raise identity.CheckError("empty")
    except identity.ERRORS:
        doctor.add("orca", "FAIL", "Orca 启动器脚本缺失或不可用")
        return
    try:
        proc = subprocess.run(
            [sys.executable, "-I", "-S", "-B", "-X", "utf8", str(script), "--check"],
            cwd=ROOT, stdin=subprocess.DEVNULL, capture_output=True, timeout=240,
        )
    except (OSError, subprocess.SubprocessError):
        doctor.add("orca", "FAIL", "Orca 启动器核查未完成")
        return
    output = proc.stdout.decode("utf-8", errors="replace")
    if proc.returncode != 0:
        doctor.add("orca", "FAIL", "Orca 本机登记或资源核查失败")
        return
    approved, excluded, unknown = set(), set(), []
    for line in (x.strip() for x in output.splitlines() if x.strip()):
        fields = line.split()
        if line.startswith("CHECK OK "):
            if len(fields) != 4 or not identity.NAME.fullmatch(fields[2]):
                unknown.append(line)
                continue
            try:
                if str(UUID(fields[3])) != fields[3]:
                    raise ValueError
            except (ValueError, AttributeError):
                unknown.append(line)
                continue
            if fields[2] in approved:
                unknown.append(line)
            approved.add(fields[2])
        elif line.startswith("CHECK EXCLUDED "):
            if len(fields) != 4 or not identity.NAME.fullmatch(fields[2]) or fields[2] in excluded:
                unknown.append(line)
            else:
                excluded.add(fields[2])
        else:
            unknown.append(line)
    expected_approved = authorization_info["approved_ids"]
    expected_excluded = authorization_info["mapped_ids"] - expected_approved
    if (unknown or not approved or approved != expected_approved or excluded != expected_excluded):
        doctor.add("orca", "FAIL", "Orca 启动器回执为空、重复或与授权覆盖不符")
    elif excluded:
        doctor.add("orca", "WARN", f"Orca 核查通过 {len(approved)} 项，另有 {len(excluded)} 个登记仓库未获授权")
    else:
        doctor.add("orca", "PASS", f"Orca 启动器只读核查通过（{len(approved)} 项）")


def run(argv=None):
    parser = argparse.ArgumentParser(description="只读 AOS 框架诊断，不读取项目卡正文或启动 Agent")
    parser.add_argument("--all", action="store_true", help="增加已登记工作树和 Orca --check")
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args(argv)
    doctor = Doctor(all_checks=args.all)
    scope = current_root(doctor)
    if scope == "fresh_clone":
        framework(doctor)
        doctor.skip("launch_authorization", "未配置本机项目映射，未执行授权核对")
        doctor.skip("worktrees", "未配置本机项目映射，未核对全部 Git 工作树")
        doctor.skip("orca", "未配置本机项目映射，未执行 Orca 启动器核查")
        result = doctor.result()
    elif not scope:
        doctor.skip("framework", "当前目录不是主根，未执行框架审计")
        doctor.skip("skills", "当前目录不是主根，未执行技能核对")
        doctor.skip("launch_authorization", "当前目录不是主根，未执行授权核对")
        if args.all:
            doctor.skip("worktrees", "当前目录不是主根，未执行工作树核对")
            doctor.skip("orca", "当前目录不是主根，未执行 Orca 核对")
        result = doctor.result()
    else:
        framework(doctor)
        auth = authorization(doctor)
        if args.all:
            all_worktrees(doctor)
            orca_check(doctor, auth)
        else:
            doctor.skip("worktrees", "未请求 --all，未核对全部 Git 工作树")
            doctor.skip("orca", "未请求 --all，未执行 Orca 启动器核查")
        result = doctor.result()
    if args.json:
        print(json.dumps(result, ensure_ascii=False, separators=(",", ":")))
    else:
        for item in result["statuses"]:
            print(f"{item['status']} {item['check']} {item['message']}")
        print(f"SUMMARY pass={result['summary']['pass']} warn={result['summary']['warn']} "
              f"fail={result['summary']['fail']} skip={result['summary']['skip']}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(run())
