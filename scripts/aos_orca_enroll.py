#!/usr/bin/env python3
"""Check one mapped local Git repository and optionally extend launch approval."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from uuid import UUID

sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import orca_checked_launch as launch
import render_aos_entries as entries
import resolve_project as identity
from resolve_project import CheckError, require


POLICY = ".dsh/orca-launch.local.json"
MAPPING = ".dsh/project-map.json"
PYTHON = Path.home() / "miniconda3/python.exe"


def snapshot():
    # Both files are small. Compare the original bytes, including the BOM.
    return tuple(identity.local_file(name).read_bytes() for name in (POLICY, MAPPING))


def check_orca(main):
    repos = launch.orca("repo", "list").get("repos")
    require(isinstance(repos, list) and all(isinstance(r, dict) for r in repos),
            "无法确认 Orca 仓库清单")
    matches = [r for r in repos if isinstance(r.get("path"), str) and Path(r["path"]) == main]
    require(len(matches) == 1 and matches[0].get("kind") == "git", "Orca 中没有唯一的本地 Git 仓库")
    repo = matches[0]
    repo_id = repo.get("id")
    require(isinstance(repo_id, str) and str(UUID(repo_id)) == repo_id
            and sum(r.get("id") == repo_id for r in repos) == 1, "Orca 仓库 ID 无效或重复")
    hooks = repo.get("hookSettings")
    require(isinstance(hooks, dict) and hooks.get("mode") == "auto", "Orca hookSettings.mode 必须为 auto")
    scripts = hooks.get("scripts")
    require(isinstance(scripts, dict) and scripts.get("setup") == entries.commands()[1],
            "Orca setup 命令与本机主 AOS 入口不符")
    require(hooks.get("setupRunPolicy") == "run-by-default", "Orca setupRunPolicy 必须为 run-by-default")
    require(hooks.get("setupAgentStartupPolicy") == "wait-for-setup",
            "Orca setupAgentStartupPolicy 必须为 wait-for-setup")
    tree = launch.orca("worktree", "show", "--worktree", f"path:{main}").get("worktree")
    require(launch.check_tree(tree, repo_id, primary=True) == main, "Orca 主仓库路径不一致")


def append_approval(before, selected):
    """Version check under an exclusive lock. Never recover or retry a stale lock."""
    path = identity.local_file(POLICY)
    policy = launch.decode(before[0].decode("utf-8-sig"))
    policy["approved"].append(selected)
    content = (json.dumps(policy, ensure_ascii=False, indent=2) + "\n").encode("utf-8-sig")
    lock = path.with_suffix(".json.aos-lock")
    try:
        handle = lock.open("xb")
    except FileExistsError as exc:
        raise CheckError("启动许可已被占用或存在遗留锁，请复核") from exc
    tmp = None
    try:
        with handle:
            require(snapshot() == before, "启动许可或项目映射已变化，请重新核对")
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".aos-enroll-", delete=False) as out:
                tmp = Path(out.name)
                out.write(content)
                out.flush()
                os.fsync(out.fileno())
            require(snapshot() == before, "写入前启动许可或项目映射已变化，已取消")
            os.replace(tmp, path)
            tmp = None
            require(snapshot() == (content, before[1]), "写入后许可或映射不符，请核查现场")
    finally:
        for item in (tmp, lock):
            if item is not None:
                try:
                    item.unlink(missing_ok=True)
                except OSError:
                    print(f"AOS WARN 请复核未清理的 {item.name}，不要重复提交", file=sys.stderr)


def enroll(selected, apply):
    root = identity.ROOT
    require(Path.cwd() == root == entries.ROOT == launch.PRIMARY and root.resolve(strict=True) == root,
            "请从本机主 AOS 根目录运行")
    require(Path(sys.executable) == PYTHON == PYTHON.resolve(strict=True), "请使用本机主 AOS 的 Python")
    before = snapshot()
    approved = launch.approved_mapping()
    require(identity.resolve(root)["project"] == "aos", "未核实主 AOS 仓库")
    projects = root / "01_PROJECTS"
    targets = [(p, row) for p, row in identity.repositories().items()
               if row["id"] == selected and p.is_relative_to(projects)]
    require(len(targets) == 1, "仅可指定 01_PROJECTS 内已登记的主仓库 id")
    main, row = targets[0]
    require(identity.resolve(main) == {"repository": selected, "project": row["project"],
                                       "workspace": str(main), "primary": True},
            "目标不是登记的 Git 主仓库")
    check_orca(main)
    missing = launch.ready(main, main, row)
    if missing:
        print("AOS OPTIONAL", selected, *missing, file=sys.stderr)
    receipt = launch.run_primary("orca_setup.py", main, main)
    prefix = f'AOS READY {selected} -> {row["project"]} skills '
    require(re.fullmatch(re.escape(prefix) + "[1-9][0-9]*", receipt), "setup 回执不符")
    require(snapshot() == before, "检查期间启动许可或项目映射已变化，请重新核对")
    if main in approved:
        return "ALREADY APPROVED"
    if not apply:
        return "WOULD APPROVE"
    append_approval(before, selected)
    return "APPROVED"


def main(argv=None):
    parser = argparse.ArgumentParser(description="核查单个 Orca 仓库，默认只读", allow_abbrev=False)
    parser.add_argument("--repo", required=True, action="append", help="一个 AOS 登记仓库 id")
    parser.add_argument("--apply", action="store_true", help="核验通过后追加本机启动许可")
    args = parser.parse_args(argv)
    if len(args.repo) != 1 or not identity.NAME.fullmatch(args.repo[0]):
        parser.error("仅允许一个有效的 AOS 仓库 id")
    try:
        print(enroll(args.repo[0], args.apply), args.repo[0])
        return 0
    except (*identity.ERRORS, subprocess.SubprocessError, KeyError, TypeError) as exc:
        error = str(exc) if isinstance(exc, CheckError) else "本机文件、命令或回执异常"
        print("STOP", error, file=sys.stderr)
        return 2


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    sys.exit(main())
