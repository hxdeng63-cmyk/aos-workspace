#!/usr/bin/env python3
"""Cooperative, version-checked updates for one mapped project card.

This is an explicit coordinator operation, never called by the context or setup
entry. A role assertion documents delegated authority, not OS authentication.
"""
import argparse
import hashlib
import os
from pathlib import Path
import re
import sys
import tempfile

sys.dont_write_bytecode = True
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
import aos_context
import resolve_project as identity

LIMIT = 32 * 1024


def card():
    info, _ = aos_context.bound_workspace()
    identity.require(info["project"] != "aos", "此目录没有业务项目卡")
    relative = "04_MEMORY/project/proj_" + info["project"].replace("-", "_") + ".md"
    path = identity.local_file(relative)
    identity.require(path.stat().st_nlink == 1 and 0 < path.stat().st_size <= LIMIT,
                     "项目卡为空、超限或存在硬链接")
    return path


def version(path, content=None):
    # Identical initial templates for different projects must not share an update token.
    data = path.read_bytes() if content is None else content
    return hashlib.sha256(os.fsencode(path) + b"\0" + data).hexdigest()


def publish(path, expected, proposed, reason, *, task_update=False):
    """One atomic replacement for cooperating writers, with no stale-lock removal."""
    identity.require(re.fullmatch("[0-9a-f]{64}", expected), "需要有效的原版本")
    identity.require(reason.strip() and len(reason) <= 200 and not any(c in reason for c in "\r\n<>"),
                     "需要单行变更说明")
    body = proposed.decode("utf-8-sig")
    identity.require(body.strip() and "\0" not in body and "\ufffd" not in body, "项目卡内容无效")
    content = (body.rstrip() + "\n\n<!-- 变更依据 " + reason.strip() + " -->\n").encode("utf-8")
    identity.require(len(content) <= LIMIT, "超出项目卡上限，请先按 AOS 归档历史")
    lock = path.with_suffix(".md.aos-lock")
    try:
        handle = lock.open("xb")
    except FileExistsError as exc:
        raise identity.CheckError("已有协调者占用或存在遗留锁，请复核，未写入") from exc
    tmp = None
    try:
        with handle:
            identity.require(card() == path and version(path) == expected, "项目卡版本已变化，须重新核对")
            if not task_update:
                # A general card edit must not replace active handoffs with an old summary.
                current = path.read_bytes()
                if b"aos-tasks" in current.lower() or b"aos-tasks" in content.lower():
                    from aos_tasks import check_card_edit
                    check_card_edit(current, content)
            with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".aos-card-", delete=False) as out:
                tmp = Path(out.name)
                out.write(content)
                out.flush()
                os.fsync(out.fileno())
            identity.require(card() == path and version(path) == expected, "写入前版本变化，已取消")
        os.replace(tmp, path)
        tmp = None
        return version(path, content)
    finally:
        for item in (tmp, lock):
            if item is not None:
                try:
                    item.unlink(missing_ok=True)
                except OSError:
                    # Do not turn a successful replace into a retry, or mask an earlier error.
                    print(f"AOS WARN 请复核未清理的 {item.name}，不要重复提交", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser(description="仅限获授权的主协调者，执行者只读并回报建议")
    actions = parser.add_subparsers(dest="action", required=True)
    actions.add_parser("version", help="获取当前项目卡版本，不输出正文")
    update = actions.add_parser("publish", allow_abbrev=False, help="从标准输入接收已核实的完整 UTF-8 项目卡")
    update.add_argument("--coordinator", action="store_true", help="声明已获主协调者写入授权")
    update.add_argument("--expected", required=True)
    update.add_argument("--reason", required=True)
    args = parser.parse_args()
    try:
        if args.action == "version":
            print(version(card()))
        else:
            identity.require(args.coordinator, "缺少协调者写入授权声明")
            path = card()
            proposed = sys.stdin.buffer.read(LIMIT + 1)
            identity.require(len(proposed) <= LIMIT, "输入超过项目卡上限")
            print(publish(path, args.expected, proposed, args.reason))
        return 0
    except (*identity.ERRORS, KeyError, TypeError, ImportError) as exc:
        print(identity.failure(exc)["error"], file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
