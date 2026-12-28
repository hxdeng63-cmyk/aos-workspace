#!/usr/bin/env python3
"""用 Codex CLI 原生渲染器离线检查规则可见性，不启动会话或评估模型服从性。

python -B -X utf8 scripts/tests/probe_codex_rules.py [--entry 生成的 AGENTS.md]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path
from uuid import uuid4


ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "05_CACHE" / "aos_system"
EXPORTS = ROOT / "07_EXPORTS" / "aos_system"
# debug prompt-input 只渲染 JSON。另将提供者及代理限定到本机，关闭更新、插件与遥测。
CONFIG = """
model_provider = "probe"
model = "gpt-5"
cli_auth_credentials_store = "file"
check_for_update_on_startup = false
chatgpt_base_url = "http://127.0.0.1:1"
[model_providers.probe]
name = "Offline"
base_url = "http://127.0.0.1:1/v1"
wire_api = "responses"
[analytics]
enabled = false
[features]
plugins = false
apps = false
shell_snapshot = false
hooks = false
skip_host_skill_discovery = true
api_key_model_discovery = false
"""


class ProbeError(Exception):
    pass


def executable(name):
    # Windows 上 npm 的命令是脚本，直接调用它随附的原生二进制，避免启动用户 shell。
    for folder in os.get_exec_path():
        folder = Path(folder.strip('"'))
        if not folder.is_absolute() or folder.resolve() == Path.cwd().resolve():
            continue
        if os.name == "nt" and name == "codex" and (folder / "codex.cmd").is_file():
            package = folder / "node_modules/@openai/codex"
            for binary in package.glob("node_modules/@openai/codex-win32-*/vendor/*/bin/codex.exe"):
                return binary.resolve(strict=True)
        binary = folder / (name + ".exe" if os.name == "nt" else name)
        if binary.is_file() and os.access(binary, os.X_OK):
            return binary.resolve(strict=True)
    raise ProbeError(f"未找到 {name} 原生程序")


def read_entry(path):
    # 只接受本项目生成的 Markdown，不从用户宿主目录或业务仓取样。
    path = Path(os.path.abspath(path))
    exported = (path.parent.name == "codex" and path.parent.parent.parent == EXPORTS)
    if (path.name != "AGENTS.md" or not (exported or path.is_relative_to(CACHE))
            or path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1):
        raise ProbeError("--entry 仅接受 05_CACHE 或 07_EXPORTS 下 aos_system 生成的 Markdown")
    data = path.read_bytes()
    if not data.decode("utf-8-sig").strip():
        raise ProbeError("--entry 为空")
    return data


def environment(base, git):
    home, temp = base / "home", base / "tmp"
    codex = home / ".codex"
    codex.mkdir(parents=True)
    temp.mkdir()
    (codex / "config.toml").write_text(CONFIG, encoding="utf-8")
    env = {k: os.environ[k] for k in ("SystemRoot", "WINDIR", "PATHEXT", "COMSPEC") if k in os.environ}
    env.update({k: str(home) for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                      "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME")})
    env.update({k: str(temp) for k in ("TMP", "TEMP", "TMPDIR")})
    env.update({k: "http://127.0.0.1:1" for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")})
    env.update(PATH=str(git.parent), CODEX_HOME=str(codex), GIT_CEILING_DIRECTORIES=str(base),
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1", GIT_TERMINAL_PROMPT="0",
               GIT_ALLOW_PROTOCOL="file", NO_PROXY="127.0.0.1")
    return env


def run(argv, cwd, env):
    result = subprocess.run(argv, cwd=cwd, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                            timeout=30, encoding="utf-8")
    if result.returncode:
        raise ProbeError(f"{argv[0].name} {argv[1]} 退出码 {result.returncode}，未完成原生检查")
    return result.stdout


def verify(rendered, expected, excluded, label):
    # 对照完整正文，防止只验开头标记却漏掉尾部截断。禁止项检查全部消息。
    messages = json.loads(rendered)
    blocks = [part["text"].replace("\r\n", "\n") for msg in messages
              if msg.get("type") == "message" and msg.get("role") == "user"
              for part in msg["content"] if part.get("type") == "input_text"]
    # 仅全局规则时，原生标题不含 "for <工作树>"。
    rules = [block for block in blocks if block.startswith("# AGENTS.md instructions")
             and "\n<INSTRUCTIONS>\n" in block]
    if len(rules) != 1:
        raise ProbeError(f"{label} 的规则块数量异常")
    cursor = 0
    for text in expected:
        pos = rules[0].find(text, cursor)
        if pos < 0 or rules[0].count(text) != 1:
            raise ProbeError(f"{label} 规则缺失、截断、重复或顺序错误")
        cursor = pos + len(text)
    all_messages = json.dumps(messages, ensure_ascii=False)
    if any(marker in all_messages for marker in excluded):
        raise ProbeError(f"{label} 混入了范围外规则")
    print(f"PASS {label}（同一规则块，按顺序匹配 {len(expected)} 份完整正文）")


def probe(base, entry):
    git, cli = executable("git"), executable("codex")
    env = environment(base, git)
    version = run([cli, "--version"], base, env).strip()
    if not re.fullmatch(r"codex-cli [\w.+-]+", version):
        raise ProbeError("无法识别 Codex CLI 版本")
    print(f"{version} / --no-daemon debug prompt-input / {'生成入口' if entry else '合成入口'}")
    first, other = base / "工作树 A", base / "工作树 B"
    for repo in (first, other):
        repo.mkdir()
        run([git, "init", "-q", "--template="], repo, env)
    left, right = first / "甲", first / "乙"
    left.mkdir()
    right.mkdir()
    nonce = uuid4().hex
    global_data = entry or f"全局入口 {nonce}\n绝对路径 {first}".encode("utf-8")
    (Path(env["CODEX_HOME"]) / "AGENTS.md").write_bytes(global_data)
    global_text = global_data.decode("utf-8-sig").replace("\r\n", "\n").strip()
    markers = {p: f"private-{i}-{nonce}" for i, p in enumerate((base, first, left, right, other))}
    docs = {p: f"{marker}\n本地规则 {p}" for p, marker in markers.items()}
    for folder, text in docs.items():
        (folder / "AGENTS.md").write_text(text, encoding="utf-8")
    for label, cwd, local in (("A/甲", left, [first, left]), ("A/乙", right, [first, right]),
                              ("B", other, [other]), ("B 无本地规则", other, [])):
        if not local:
            (other / "AGENTS.md").unlink()
        output = run([cli, "--no-daemon", "debug", "prompt-input", "probe"], cwd, env)
        verify(output, [global_text, *(docs[p] for p in local)],
               [marker for p, marker in markers.items() if p not in local], label)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entry", type=Path)
    args = parser.parse_args()
    try:
        entry = read_entry(args.entry) if args.entry else None
        cache = CACHE / date.today().strftime("%Y%m%d")
        if cache.resolve() != cache:
            raise ProbeError("缓存目录重定向")
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache, prefix="codex-rules-") as tmp:
            base = Path(tmp)
            if base.resolve().parent != cache:
                raise ProbeError("临时目录越界")
            probe(base, entry)
    except ProbeError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    except (OSError, ValueError, TypeError, KeyError, AttributeError, subprocess.SubprocessError) as exc:
        print(f"FAIL {type(exc).__name__}，未完成检查或清理，已隐藏原文", file=sys.stderr)
        return 1
    print("PASS 临时目录已清理。仅验证原生输入渲染，未调用模型或验证模型服从性。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
