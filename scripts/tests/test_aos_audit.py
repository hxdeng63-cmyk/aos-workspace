#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AOS 框架审计与项目参数回归测试，只使用合成目录。"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime
from pathlib import Path


SCRIPTS = Path(__file__).resolve().parents[1]
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import aos_audit  # noqa: E402


class AuditTests(unittest.TestCase):
    def setUp(self):
        cache_day = ROOT / "05_CACHE" / "aos_system" / datetime.now().strftime("%Y%m%d")
        cache_day.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix="aos-audit-", dir=str(cache_day))
        self.root = Path(self.temp.name)
        self._write("AGENTS.md", "# AOS\n")
        self._write("README.md", "[指南](docs/guide.md)\n")
        self._write("docs/guide.md", "[根规则](../AGENTS.md)\n")
        self._write(".dsh/skills/alpha/SKILL.md", "# alpha\n")
        self._manifest([
            {
                "name": "alpha",
                "kind": "project-skill",
                "required": True,
                "detect": ".dsh/skills/alpha/SKILL.md",
            }
        ])

    def tearDown(self):
        self.temp.cleanup()

    def _write(self, relative, text):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8-sig" if path.suffix == ".json" else "utf-8")

    def _manifest(self, components):
        self._write(".dsh/skill-manifest.json", json.dumps({"components": components}, ensure_ascii=False))

    def _run(self, script, *args):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", str(SCRIPTS / script), *args],
            cwd=str(ROOT),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=20,
        )

    def test_clean_audit_json_contract(self):
        result = aos_audit.audit(self.root)
        self.assertTrue(result["ok"])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["source_skills"], 1)
        self.assertEqual(result["manifest_project_skills"], 1)

        proc = self._run("aos_audit.py", "--root", str(self.root), "--json")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["errors"], [])
        self.assertIn("documents_scanned", payload)

    def test_manifest_and_source_are_checked_both_directions(self):
        self._write(".dsh/skills/unregistered/SKILL.md", "# unregistered\n")
        result = aos_audit.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("not registered" in item for item in result["errors"]))

        self.root.joinpath(".dsh/skills/alpha/SKILL.md").unlink()
        result = aos_audit.audit(self.root)
        self.assertTrue(any("required skill missing" in item for item in result["errors"]))

    def test_dead_links_skip_examples_external_and_private_paths(self):
        self._write(
            "docs/guide.md",
            """
[valid](../AGENTS.md)
[missing](missing.md)
[external](https://example.com/missing.md)
[private](C:/Users/Administrator/private.md)
[business](../01_PROJECTS/private/README.md)
`[inline-code](inline-missing.md)`
```text
[fenced](fenced-missing.md)
```
""",
        )
        result = aos_audit.audit(self.root)
        self.assertFalse(result["ok"])
        dead = [item for item in result["errors"] if "dead relative link" in item]
        self.assertEqual(len(dead), 1)
        self.assertIn("missing.md", dead[0])
        self.assertNotIn("fenced-missing.md", "\n".join(result["errors"]))
        self.assertNotIn("01_PROJECTS", "\n".join(result["errors"]))

    def test_manifest_path_traversal_is_error(self):
        self._manifest([
            {
                "name": "alpha",
                "kind": "project-skill",
                "required": True,
                "detect": ".dsh/skills/../private/SKILL.md",
            }
        ])
        result = aos_audit.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("unsafe project-skill path" in item for item in result["errors"]))

    def test_optional_missing_skill_is_warning_only(self):
        self._manifest([
            {
                "name": "alpha",
                "kind": "project-skill",
                "required": True,
                "detect": ".dsh/skills/alpha/SKILL.md",
            },
            {
                "name": "optional-user-skill",
                "kind": "user-skill",
                "required": False,
                "detect": "%USERPROFILE%/.agents/skills/optional-user-skill/SKILL.md",
            },
        ])
        result = aos_audit.audit(self.root)
        self.assertTrue(result["ok"])
        self.assertEqual(result["errors"], [])

    def test_optional_project_skill_and_required_default(self):
        self._manifest([
            {
                "name": "alpha",
                "kind": "project-skill",
                "detect": ".dsh/skills/alpha/SKILL.md",
            },
            {
                "name": "optional-project-skill",
                "kind": "project-skill",
                "required": False,
                "detect": ".dsh/skills/optional-project-skill/SKILL.md",
            },
        ])
        result = aos_audit.audit(self.root)
        self.assertTrue(result["ok"])
        self.assertTrue(any("optional skill missing" in item for item in result["warnings"]))

        self._manifest([
            {
                "name": "missing-required",
                "kind": "project-skill",
                "detect": ".dsh/skills/missing-required/SKILL.md",
            }
        ])
        result = aos_audit.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("required skill missing" in item for item in result["errors"]))

    def test_duplicate_key_or_all_optional_manifest_fails(self):
        self._write(".dsh/skill-manifest.json",
                    '{"components":[],"components":[{"kind":"project-skill","name":"alpha",'
                    '"detect":".dsh/skills/alpha/SKILL.md"}]}')
        self.assertFalse(aos_audit.audit(self.root)["ok"])
        self._manifest([{"kind": "project-skill", "name": "alpha", "required": False,
                         "detect": ".dsh/skills/alpha/SKILL.md"}])
        self.assertFalse(aos_audit.audit(self.root)["ok"])

    def test_optional_missing_file_with_directory_and_document_link(self):
        self._manifest([{"kind": "project-skill", "name": "alpha", "detect": ".dsh/skills/alpha/SKILL.md"},
                        {"kind": "project-skill", "name": "extra", "required": False,
                         "detect": ".dsh/skills/extra/SKILL.md"}])
        (self.root / ".dsh/skills/extra").mkdir()
        self._write("README.md", "[optional](.dsh/skills/extra/SKILL.md)")
        result = aos_audit.audit(self.root)
        self.assertTrue(result["ok"], result["errors"])
        self.assertEqual(len(result["warnings"]), 1)

    def test_fresh_clone_without_projects_is_usable(self):
        result = self._run("check_placement.py", "--root", str(self.root))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("检查 0 个项目 + 顶层", result.stdout)
        self.assertIn("error=0 warn=1", result.stdout)

    def test_required_must_be_json_boolean(self):
        self._manifest([
            {
                "name": "alpha",
                "kind": "project-skill",
                "required": "false",
                "detect": ".dsh/skills/alpha/SKILL.md",
            }
        ])
        result = aos_audit.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("required must be a boolean" in item for item in result["errors"]))

    def test_empty_components_and_skill_are_errors(self):
        self._manifest([])
        result = aos_audit.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("components must not be empty" in item for item in result["errors"]))

        self._write(".dsh/skills/alpha/SKILL.md", "   \n")
        self._manifest([
            {
                "name": "alpha",
                "kind": "project-skill",
                "required": True,
                "detect": ".dsh/skills/alpha/SKILL.md",
            }
        ])
        result = aos_audit.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("empty SKILL.md" in item for item in result["errors"]))

    def test_hard_linked_manifest_and_skill_are_rejected(self):
        manifest = self.root / ".dsh/skill-manifest.json"
        manifest_copy = self.root / "manifest-copy.json"
        manifest_copy.write_bytes(manifest.read_bytes())
        manifest.unlink()
        try:
            os.link(manifest_copy, manifest)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"无法创建合成硬链接 {exc}")
        result = aos_audit.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("hard-linked file" in item for item in result["errors"]))

        manifest.unlink()
        manifest_copy.unlink()
        self._manifest([
            {
                "name": "alpha",
                "kind": "project-skill",
                "required": True,
                "detect": ".dsh/skills/alpha/SKILL.md",
            }
        ])
        source = self.root / ".dsh/skills/alpha/SKILL.md"
        skill_copy = self.root / "skill-copy.md"
        skill_copy.write_bytes(source.read_bytes())
        source.unlink()
        try:
            os.link(skill_copy, source)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"无法创建合成技能硬链接 {exc}")
        result = aos_audit.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("hard-linked skill file" in item for item in result["errors"]))

    def test_linked_skill_directory_is_rejected(self):
        source = self.root / ".dsh/skills/alpha"
        external = self.root / "external-skill"
        source.rename(external)
        try:
            source.symlink_to(external, target_is_directory=True)
        except (OSError, NotImplementedError) as exc:
            self.skipTest(f"无法创建合成技能目录符号链接 {exc}")
        result = aos_audit.audit(self.root)
        self.assertFalse(result["ok"])
        self.assertTrue(any("linked/reparse source directory" in item for item in result["errors"]))

    def test_check_placement_project_scope_rejects_invalid_targets(self):
        project = self.root / "01_PROJECTS" / "demo"
        project.mkdir(parents=True)
        self._write("01_PROJECTS/demo/AGENTS.md", "# demo\n运行命令 `python -V`\n")

        missing = self._run("check_placement.py", "--root", str(self.root), "--project", "missing")
        self.assertEqual(missing.returncode, 1)
        self.assertIn("检查 0 个项目", missing.stdout)
        self.assertNotIn("+ 顶层", missing.stdout)

        incomplete = self._run("check_placement.py", "--root", str(self.root), "--project", "demo")
        self.assertEqual(incomplete.returncode, 1)
        self.assertIn("缺项目两件套", incomplete.stdout)

        self._write("01_PROJECTS/demo/README.md", "# demo\n")
        complete = self._run("check_placement.py", "--root", str(self.root), "--project", "demo")
        self.assertEqual(complete.returncode, 0, complete.stdout + complete.stderr)
        self.assertIn("检查 1 个项目", complete.stdout)
        self.assertNotIn("+ 顶层", complete.stdout)

        escaped = self._run("check_placement.py", "--root", str(self.root), "--project", "../outside")
        self.assertEqual(escaped.returncode, 1)
        self.assertIn("路径越界", escaped.stdout)


if __name__ == "__main__":
    unittest.main(verbosity=2)
