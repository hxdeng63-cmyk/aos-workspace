#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AOS 环境对齐器 — 读 .dsh/skill-manifest.json，检测缺失组件，支持一键补装

用法:
  python scripts/align_environment.py            # 检测模式：报告缺失，不动手
  python scripts/align_environment.py --apply    # 执行模式：对缺失项运行 install 命令
  python scripts/align_environment.py --skill-bridge  # 仅核对技能入口，附加 --apply 可创建
AOS 根按脚本自身位置推导（scripts/ 的上级目录），不依赖任何绝对路径。
检测方式（无 API 依赖，纯文件系统）:
  project-skill → <AOS>/.dsh/skills/{name}/SKILL.md
  dsh-plugin    → ~/.dsh/profiles/*/node_modules/{name}
  user-skill    → ~/.agents/skills/{name}/SKILL.md
退出码: 0=全部就绪 2=有缺失（--apply 后仍缺）
"""
import json, os, stat, subprocess, sys
from pathlib import Path

AOS = Path(__file__).resolve().parent.parent
MANIFEST = AOS / ".dsh" / "skill-manifest.json"

def detect(kind: str, name: str, detect_expr: str) -> bool:
    expr = detect_expr.replace("%USERPROFILE%", os.path.expanduser("~")).replace("/", os.sep)
    # 相对路径锚定到 AOS 根（不依赖 cwd）
    p = Path(expr)
    if not p.is_absolute():
        expr = str(AOS / expr)
    import glob
    return any(glob.glob(expr))

def is_link(path: Path) -> bool:
    """Include existing Windows junctions and dangling reparse points."""
    info = path.lstat()
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def skill_bridge(root: Path, apply: bool = False) -> int:
    """Verify or create a directory alias. Never remove or replace an entry."""
    source = root / ".dsh" / "skills"
    parent = root / ".agents"
    link = parent / "skills"
    try:
        if is_link(source.parent) or is_link(source) or not source.is_dir():
            raise ValueError(f"技能源必须是本地实体目录 {source}")
        files = []
        for item in sorted(source.iterdir()):
            if is_link(item):
                raise ValueError(f"技能源内有其他链接 {item}")
            if not item.is_dir():
                continue
            path = item / "SKILL.md"
            if os.path.lexists(path):
                if is_link(path) or not path.is_file():
                    raise ValueError(f"技能说明必须为实体文件 {path}")
                files.append(path)
        if not files:
            raise ValueError(f"未找到技能 {source}")
        if not os.path.lexists(parent) and apply:
            parent.mkdir()
        if os.path.lexists(parent) and (is_link(parent) or not parent.is_dir()):
            raise ValueError(f"父目录冲突，已保留 {parent}")
        if not os.path.lexists(link):
            if not apply:
                raise ValueError(f"缺少 {link}，使用 --skill-bridge --apply 创建")
            if os.name == "nt":
                from _winapi import CreateJunction
                CreateJunction(str(source), str(link))
            else:
                link.symlink_to(os.path.relpath(source, parent), target_is_directory=True)
        if not is_link(link) or not link.samefile(source):
            raise ValueError(f"发现其他入口，已保留 {link}")
        for path in files:
            if not (link / path.relative_to(source)).samefile(path):
                raise ValueError(f"文件不同源 {path}")
    except (OSError, ValueError, ImportError) as error:
        print(f"[CONFLICT] {error}")
        return 2
    print(f"[OK] {link} -> {source} ({len(files)} 个同源技能)")
    return 0


def main():
    if "--skill-bridge" in sys.argv:
        if set(sys.argv[1:]) - {"--skill-bridge", "--apply"}:
            sys.exit("用法: --skill-bridge [--apply]")
        sys.exit(skill_bridge(AOS, "--apply" in sys.argv))
    apply = "--apply" in sys.argv
    data = json.loads(MANIFEST.read_text(encoding="utf-8-sig"))
    missing, broken = [], []
    for c in data["components"] + data.get("user_skills", []):
        if detect(c["kind"], c["name"], c["detect"]):
            print(f"[OK]        {c['name']} ({c['kind']})")
        elif not c.get("required", True) or c.get("status") == "retired":
            # optional（required:false）与已退役（status:retired）组件未安装不计缺失
            print(f"[SKIP]      {c['name']} ({c['kind']}) — optional/retired，未装不计缺失")
        else:
            tag = "MISSING" if c.get("install") else "BROKEN"
            (missing if c.get("install") else broken).append(c)
            print(f"[{tag:<7}] {c['name']} ({c['kind']})  install: {c.get('install')}")
    # 能力抽检（在场≠可用）
    print("--- capability checks ---")
    cred = AOS / "04_MEMORY" / "credentials.json"
    try:
        json.loads(cred.read_text(encoding="utf-8-sig"))
        print("[CAP-OK]   credentials.json parses (utf-8-sig)")
    except Exception as e:
        print(f"[CAP-FAIL] credentials.json: {e}")
        broken.append({"name": "capability:credentials-parse"})
    if os.environ.get("EXA_API_KEY"):
        print("[CAP-OK]   EXA_API_KEY present in env")
    else:
        print("[CAP-WARN] EXA_API_KEY not in current env (user级环境变量需新进程读取)")
    if broken:
        print(f"\n!! {len(broken)} 个 project-skill 缺失且无 install 命令（应随 AOS 仓库存在，检查同步完整性）")
    if not missing and not broken:
        print("\n环境对齐：全部就绪"); sys.exit(0)
    print(f"\n缺失 {len(missing)} 项 / 异常 {len(broken)} 项")
    if apply and missing:
        for c in missing:
            print(f">>> 执行: {c['install']}")
            try:
                r = subprocess.run(c["install"], shell=True, capture_output=True, text=True, timeout=600)
                print(f"    exit={r.returncode} {r.stdout[-200:] if r.stdout else r.stderr[-200:]}")
            except subprocess.TimeoutExpired:
                print(f"    [TIMEOUT] 安装超过 600s，请手动执行: {c['install']}")
        print("安装后请重跑本脚本（不带 --apply）复核，并更新 manifest 的 pin 字段")
    elif not apply:
        print("（检测模式。补装: 加 --apply；project-skill 异常请同步 AOS 仓库）")
    sys.exit(2)

if __name__ == "__main__":
    main()
