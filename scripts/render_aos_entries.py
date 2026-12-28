#!/usr/bin/env python3
"""Render a review bundle, never install it in an IDE, Orca or project."""
import argparse
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]


def commands():
    python = str(Path(sys.executable).resolve(strict=True))
    files = []
    for name in ("aos_context.py", "orca_setup.py"):
        path = ROOT / "scripts" / name
        if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
            raise ValueError("脚本路径异常，未生成入口")
        files.append(str(path))
    if any(any(c in value for c in "%!^&|\"<>\r\n`'") for value in [python, *files]):
        raise ValueError("本机路径含不安全的命令字符，未生成入口")
    flags = "-I -S -B -X utf8"
    return f"& '{python}' {flags} '{files[0]}'", f'"{python}" {flags} "{files[1]}"'


def bundle():
    call, setup = commands()
    rule = f"""# 本机 AOS 条件入口

在本机 Windows 开始任务、恢复会话或切换工作目录时，用 PowerShell 在实际目标工作目录运行下列只读检查一次。禁止改用工作树内的同名脚本或传入其他仓库路径。

~~~powershell
{call}
~~~

仅当退出码为 0、JSON 的 matched 和 ready 均为 true 且 rules_and_memory.protocol 存在时，先读 protocol 指向的协作约定，按其返回的绝对路径读取全局规则、个人偏好、当前项目规则和项目卡，按需使用 skills。保留当前分支及更近目录有效的 AGENTS.override.md / AGENTS.md 等宿主规则。正式项目状态默认只读。执行者只报告建议，项目卡仅由获授权的主协调者通过版本核对和独占锁工具更新。

未匹配、未就绪、命令失败或路径缺失时，停止依赖 AOS 私人资料的动作，保留宿主规则并报告缺口。禁止用环境变量选择项目、猜测路径、跨项目查找私人资料、复制规则或将返回内容写入工作树。本入口不扩大授权。
"""
    front = "---\ntrigger: always_on\ndescription: 本机 AOS 工作区条件入口\n---\n\n"
    # The YAML is a review specimen only. The intended deployment is an Orca-local hook.
    return {"codex/AGENTS.md": rule, "dsh/AGENTS.md": rule,
            "antigravity/aos-workspace.md": front + rule,
            "orca/setup-command.txt": setup + "\n",
            "orca/orca.example.yaml": f"scripts:\n  setup: |\n    {setup}\nsetupAgentStartupPolicy: wait-for-setup\n"}


def main():
    parser = argparse.ArgumentParser(description="仅导出待审候选，不修改 IDE 或 Orca 设置")
    parser.add_argument("name", help="新的导出目录名，如 20261228_orca_cd")
    args = parser.parse_args()
    if not re.fullmatch(r"[0-9]{8}_[a-z0-9_-]+", args.name):
        parser.error("只允许日期加短名称")
    destination = ROOT / "07_EXPORTS" / "aos_system" / args.name
    if destination.resolve() != destination:
        parser.error("拒绝重定向的导出路径")
    items = bundle()
    destination.mkdir(parents=True, exist_ok=False)
    for relative, body in items.items():
        target = destination / relative
        target.parent.mkdir(exist_ok=True)
        encoding = "utf-8-sig" if target.suffix == ".yaml" else "utf-8"
        with target.open("x", encoding=encoding, newline="\n") as stream:
            stream.write(body)
    print(destination)


if __name__ == "__main__":
    main()
