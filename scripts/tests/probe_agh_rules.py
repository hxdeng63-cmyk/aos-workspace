#!/usr/bin/env python3
"""用本机 Antigravity CLI 严格校验导出的规则格式，不安装插件或启动会话。"""

import argparse
from datetime import date
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "05_CACHE" / "aos_system"
EXPORTS = ROOT / "07_EXPORTS" / "aos_system"
RULE_NAME = "aos-workspace.md"


def isolated_env(home: Path) -> dict[str, str]:
    # 不继承真实的令牌、账户、会话或代理。CLI 只接收本地夹具路径。
    keys = ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP",
            "XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME")
    env = {key: str(home) for key in keys}
    env.update(SystemRoot=os.environ["SystemRoot"], PATH=str(Path(os.environ["SystemRoot"]) / "System32"),
               HOMEDRIVE=home.drive, HOMEPATH=str(home)[len(home.drive):], USERNAME="synthetic",
               CI="1", NO_COLOR="1", DO_NOT_TRACK="1")
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "GRPC_PROXY"):
        env[key] = "http://127.0.0.1:1"
    return env


def probe(exe: Path, work: Path, data: bytes) -> None:
    home = work / "home"
    home.mkdir()
    plugin = work / "test-plugin"
    rule = plugin / "rules" / RULE_NAME
    rule.parent.mkdir(parents=True)
    manifest = {"name": "test-plugin", "version": "1.0.0", "description": "Isolated rule test."}
    (plugin / "plugin.json").write_text(json.dumps(manifest), encoding="utf-8-sig")
    env = isolated_env(home)

    def validate(content: bytes, *, valid: bool) -> None:
        rule.write_bytes(content)
        result = subprocess.run(
            [str(exe), "plugin", "validate", str(plugin), "--strict", "--json"],
            cwd=work, env=env, stdin=subprocess.DEVNULL, capture_output=True, timeout=15,
        )
        report = json.loads(result.stdout.decode("utf-8-sig"))
        count = report["components"]["rules"]
        findings = [item for item in report["findings"] if item["severity"] != "note"]
        if valid:
            if result.returncode != 0 or count != 1 or findings:
                raise ValueError("候选规则未通过原生严格校验")
        elif (result.returncode == 0 or count != 0 or not any(
            item["severity"] == "error" and Path(item["file"]) == rule.relative_to(plugin)
            and "trigger" in item["message"].lower() for item in findings
        )):
            raise ValueError("原生校验器未识别同一文件的非法 trigger")

    validate(data, valid=True)
    # 保留同一文件的其余原始字节，防止验证器未读取目标规则却返回成功。
    validate(data.replace(b"trigger: always_on", b"trigger: invalid_probe", 1), valid=False)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entry", type=Path, required=True, help="导出的 Antigravity aos-workspace.md")
    args = parser.parse_args()
    try:
        entry = Path(os.path.abspath(args.entry))
        exported = entry.parent.name == "antigravity" and entry.parent.parent.parent == EXPORTS
        if entry.name != RULE_NAME or not (exported or entry.is_relative_to(CACHE)):
            raise ValueError("仅接受 Antigravity 导出候选或 AOS 合成缓存中的 aos-workspace.md")
        if entry.resolve(strict=True) != entry or not entry.is_file() or entry.stat().st_nlink != 1:
            raise ValueError("入口必须是独立的普通文件")
        data = entry.read_bytes()
        lines = data.decode("utf-8-sig").splitlines()
        if not lines or lines[0] != "---" or "---" not in lines[1:] or (
            "trigger: always_on" not in lines[1:lines.index("---", 1)]
        ):
            raise ValueError("候选缺少预期的 always_on 头部")
        exe = Path(os.environ["LOCALAPPDATA"]) / "agy/bin/agy.exe"
        if not exe.is_file():
            raise ValueError("未找到本机 agy.exe")
        day = CACHE / date.today().strftime("%Y%m%d")
        if day.resolve() != day:
            raise ValueError("缓存目录指向其他位置")
        day.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="probe-agh-", dir=day) as tmp:
            probe(exe, Path(tmp), data)
    except (OSError, KeyError, TypeError, UnicodeError, json.JSONDecodeError, subprocess.TimeoutExpired) as exc:
        print(f"FAIL 无法完成隔离检查（{type(exc).__name__}）")
        return 1
    except ValueError as exc:
        print(f"FAIL {exc}")
        return 1
    print("PASS Antigravity 原生插件校验，候选规则 1 条且无错误或警告，非法 trigger 被拒绝。未验证全局加载。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
