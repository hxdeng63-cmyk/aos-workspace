#!/usr/bin/env python3
"""离线调用本机 DSH 的原生规则加载器。只验证发现和渲染，不创建会话。"""

import argparse
import json
import os
from datetime import date
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "05_CACHE" / "aos_system"
EXPORTS = ROOT / "07_EXPORTS" / "aos_system"

# 只让原生加载器访问合成树和安装包。Node 24 的 --permission 不限制网络，
# 因此在动态加载前额外禁用网络模块和 Web 客户端，不启动 CLI 或模型。
PROBE = r"""
import { registerHooks } from 'node:module';
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';
registerHooks({
  resolve(specifier, context, nextResolve) {
    if (/^(?:node:)?(?:net|tls|dgram|dns|https?|http2|quic|undici)(?:\/|$)/.test(specifier))
      throw Error('network disabled');
    return nextResolve(specifier, context);
  }
});
for (const api of ['fetch', 'WebSocket', 'EventSource']) globalThis[api] = undefined;
const { discoverBaselineInstructionFiles, loadBaselineInstructions } =
  await import(pathToFileURL(process.argv[1]).href);
const project = resolve('project');
const userFile = join(process.env.DSH_HOME, 'AGENTS.md');
const rootFile = join(project, 'AGENTS.md');
const userRule = readFileSync(userFile, 'utf8');
for (const [branch, other] of [['alpha', 'beta'], ['beta', 'alpha']]) {
  const opts = { cwd: join(project, branch), maxBytes: 65536 };
  const expected = [userFile, rootFile, join(opts.cwd, 'AGENTS.md')];
  const files = await discoverBaselineInstructionFiles(opts);
  if (files.length !== expected.length || files.some((f, i) => f.absolutePath !== expected[i]))
    process.exit(10);
  const result = await loadBaselineInstructions(opts);
  if (!result || result.truncated.length || result.omitted.length) process.exit(11);
  const rendered = result.text;
  const userAt = rendered.indexOf(userRule);
  const rootAt = rendered.indexOf('SYNTHETIC_PROJECT_ROOT');
  const branchAt = rendered.indexOf('SYNTHETIC_BRANCH_' + branch);
  if (userAt < 0 || rootAt < userAt + userRule.length || branchAt <= rootAt ||
      rendered.includes('SYNTHETIC_BRANCH_' + other)) process.exit(12);
}
console.log('DSH_PROBE_OK');
"""


def read_entry(path: Path | None) -> bytes:
    if path is None:
        return "SYNTHETIC_USER_RULE 用户级规则\n".encode("utf-8")
    # 不允许传入真实配置、目录联接或硬链接。只读明确给出的生成候选。
    path = Path(os.path.abspath(path))
    exported = path.parent.name == "dsh" and path.parent.parent.parent == EXPORTS
    if path.name != "AGENTS.md" or not (exported or path.is_relative_to(CACHE)):
        raise ValueError("仅接受 DSH 导出候选或 AOS 合成缓存中的 AGENTS.md")
    if path.resolve(strict=True) != path or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError("入口必须是独立的普通文件")
    data = path.read_bytes()
    if not data.decode("utf-8-sig").strip():
        raise ValueError("空入口无法验证")
    return data


def run_probe(entry: bytes, work: Path, node: str, package: Path) -> None:
    home = work / "home"
    dsh, agents = home / ".dsh", home / ".agents"
    project = work / "project"
    for directory in (dsh, agents, project / ".git", project / "alpha", project / "beta"):
        directory.mkdir(parents=True)
    (dsh / "AGENTS.md").write_bytes(entry)
    (project / "AGENTS.md").write_text("SYNTHETIC_PROJECT_ROOT", encoding="utf-8")
    for branch in ("alpha", "beta"):
        (project / branch / "AGENTS.md").write_text("SYNTHETIC_BRANCH_" + branch, encoding="utf-8")

    env = {key: str(home) for key in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TMP", "TEMP")}
    env.update(SystemRoot=os.environ["SystemRoot"], DSH_HOME=str(dsh), DSH_AGENTS_HOME=str(agents))
    cmd = [
        node, "--permission", f"--allow-fs-read={work}", f"--allow-fs-read={package}",
        "--input-type=module", "--eval", PROBE,
        str(package / "node_modules/@deepseek-ai/dsh-agent-instructions/lib/index.js"),
    ]
    result = subprocess.run(cmd, env=env, cwd=work, capture_output=True, timeout=30)
    if result.returncode or result.stdout.strip() != b"DSH_PROBE_OK":
        reasons = {10: "候选来源或顺序异常", 11: "无输出、截断或遗漏", 12: "正文错误或分支串入"}
        raise ValueError(reasons.get(result.returncode, f"运行原生加载器失败（退出码 {result.returncode}）"))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--entry", type=Path, help="本次导出的 DSH AGENTS.md，缺省使用合成规则")
    args = parser.parse_args()
    try:
        entry = read_entry(args.entry)
        node = shutil.which("node")
        package = Path(os.environ["APPDATA"]) / "npm/node_modules/@deepseek-ai/dsh"
        manifest = package / "node_modules/@deepseek-ai/dsh-agent-instructions/package.json"
        if not node or not manifest.is_file():
            raise ValueError("未找到 Node 或本机 npm 安装的 DSH 规则加载器")
        version = json.loads(manifest.read_text(encoding="utf-8-sig"))["version"]
        day = CACHE / date.today().strftime("%Y%m%d")
        if day.resolve() != day:
            raise ValueError("缓存目录指向其他位置")
        day.mkdir(parents=True, exist_ok=True)
        with TemporaryDirectory(prefix="probe-dsh-", dir=day) as tmp:
            run_probe(entry, Path(tmp), node, package)
    except ValueError as exc:
        if isinstance(exc, (UnicodeError, json.JSONDecodeError)):
            print("FAIL 入口编码或加载器清单无效")
        else:
            print(f"FAIL {exc}")
        return 1
    except (OSError, KeyError, subprocess.TimeoutExpired) as exc:
        print(f"FAIL 无法完成隔离检查（{type(exc).__name__}）")
        return 1
    source = "候选" if args.entry else "合成"
    print(f"PASS DSH {version} 原生加载器，{source}用户规则与项目、分支规则完整共存，两个分支互不串入")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
