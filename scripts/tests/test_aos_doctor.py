#!/usr/bin/env python3
"""Offline tests for the read-only AOS doctor."""
from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[2]
import sys
sys.path.insert(0, str(ROOT / "scripts"))
import aos_doctor as doctor
import resolve_project as identity


class DoctorTests(unittest.TestCase):
    def setUp(self):
        self.cwd = Path.cwd()
        cache = ROOT / "05_CACHE" / "aos_system" / __import__("datetime").date.today().strftime("%Y%m%d")
        cache.mkdir(parents=True, exist_ok=True)
        self.tmp = tempfile.TemporaryDirectory(dir=cache, prefix="doctor-")
        self.root = Path(self.tmp.name) / "aos"
        self.root.mkdir()
        for relative in doctor.REQUIRED_FRAMEWORK:
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("fixture\n", encoding="utf-8-sig" if path.suffix == ".json" else "utf-8")
        (self.root / ".dsh/project-map.json").write_text(
            '{"version":1,"repositories":[{"id":"home","project":"aos","path":"."}]}',
            encoding="utf-8-sig",
        )
        (self.root / ".dsh/skill-manifest.json").write_text(
            '{"components":[{"name":"core","kind":"project-skill","required":true,"detect":".dsh/skills/core/SKILL.md"}]}',
            encoding="utf-8-sig",
        )
        skill = self.root / ".dsh/skills/core/SKILL.md"
        skill.parent.mkdir(parents=True, exist_ok=True)
        skill.write_text("fixture\n", encoding="utf-8")
        os.chdir(self.root)

    def tearDown(self):
        os.chdir(self.cwd)
        self.tmp.cleanup()

    def patches(self, *, context=None, mapping=None, approved=None):
        info = {"repository": "home", "project": "aos", "workspace": str(self.root), "primary": True}
        values = [patch.object(doctor, "ROOT", self.root),
                  patch.object(identity, "ROOT", self.root),
                  patch.object(identity, "resolve", return_value=info),
                  patch.object(identity, "repositories", return_value=mapping or {self.root: {"id": "home", "project": "aos", "path": "."}}),
                  patch.object(doctor.aos_context, "context", return_value=context or {"matched": True, "ready": True, "warnings": []}),
                  patch.object(doctor.launcher, "approved_mapping", return_value=approved or {})]
        for value in values:
            value.start()
            self.addCleanup(value.stop)

    def test_primary_json_has_no_paths_and_skips_all_by_default(self):
        self.patches()
        with patch.object(doctor.health, "check", return_value={"ok": True, "skills_ok": True,
                "skills": {"core": {"path": ".dsh/skills/core/SKILL.md", "ok": True}},
                "skill_count": 1, "optional_missing": [], "files": {},}), redirect_stdout(StringIO()) as out:
            code = doctor.run(["--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(data["ok"])
        self.assertTrue(any(x["status"] == "PASS" for x in data["statuses"]))
        self.assertTrue(all(str(self.root) not in out.getvalue() for _ in [0]))
        self.assertIn("worktrees", data["unexecuted"])
        self.assertIn("orca", data["unexecuted"])

    def test_unmatched_directory_does_not_run_global_checks(self):
        with patch.object(doctor, "ROOT", self.root), patch.object(identity, "ROOT", self.root), \
             patch.object(identity, "resolve", side_effect=identity.CheckError("no match")), \
             patch.object(doctor.health, "check", side_effect=AssertionError("must not inspect")), \
             patch.object(doctor.health, "check_all", side_effect=AssertionError("must not enumerate")):
            with redirect_stdout(StringIO()) as out:
                code = doctor.run(["--all", "--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        self.assertFalse(data["ok"])
        self.assertIn("framework", data["unexecuted"])
        self.assertNotIn(str(self.root), out.getvalue())

    def test_fresh_clone_without_mapping_is_warn_and_skip(self):
        self.patches()
        (self.root / ".dsh/project-map.json").unlink()
        with patch.object(identity, "resolve", side_effect=identity.CheckError("missing map")), \
             redirect_stdout(StringIO()) as out:
            code = doctor.run(["--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(any(x["check"] == "cwd" and x["status"] == "WARN"
                            for x in data["statuses"]))
        self.assertTrue(any(x["check"] == "framework" and x["status"] == "PASS"
                            for x in data["statuses"]))
        self.assertTrue(any(x["check"] == "skills" and x["status"] == "PASS"
                            for x in data["statuses"]))
        self.assertTrue(all(x["status"] == "SKIP"
                            for x in data["statuses"]
                            if x["check"] in {"launch_authorization", "worktrees", "orca"}))

    def test_missing_policy_is_skip_and_not_false_pass(self):
        self.patches(context={"matched": True, "ready": False, "warnings": ["preferences missing"]})
        with patch.object(doctor.health, "check", return_value={"ok": True, "skills_ok": True,
                "skills": {"core": {"path": ".dsh/skills/core/SKILL.md", "ok": True}},
                "skill_count": 1, "optional_missing": [], "files": {},}), redirect_stdout(StringIO()) as out:
            code = doctor.run(["--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(any(x["check"] == "launch_authorization" and x["status"] == "SKIP"
                            for x in data["statuses"]))
        self.assertTrue(any(x["check"] == "cwd" and x["status"] == "WARN"
                            for x in data["statuses"]))

    def test_optional_skill_is_warn_only(self):
        self.patches()
        status = {"ok": True, "skills_ok": True,
                  "skills": {"core": {"path": ".dsh/skills/core/SKILL.md", "ok": True}},
                  "skill_count": 2, "optional_missing": ["exa-search"], "files": {}}
        with patch.object(doctor.health, "check", return_value=status), redirect_stdout(StringIO()) as out:
            code = doctor.run(["--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 0)
        self.assertTrue(any(x["check"] == "optional_skills" and x["status"] == "WARN"
                            for x in data["statuses"]))

    def test_empty_framework_file_fails(self):
        self.patches()
        (self.root / "AGENTS.md").write_text("", encoding="utf-8")
        with patch.object(doctor.health, "check", return_value={"ok": True, "skills_ok": True,
                "skills": {"core": {"path": ".dsh/skills/core/SKILL.md", "ok": True}},
                "skill_count": 1, "optional_missing": [], "files": {}}), redirect_stdout(StringIO()) as out:
            code = doctor.run(["--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        self.assertTrue(any(x["check"] == "framework" and x["status"] == "FAIL"
                            for x in data["statuses"]))

    def test_only_stdout_can_confirm_a_launch_check(self):
        self.patches()
        receipt = f"CHECK OK home {uuid4()}\n".encode()
        for out, err, expected in ((b"", receipt, "FAIL"), (receipt, b"AOS OPTIONAL home extra\n", "PASS")):
            report = doctor.Doctor()
            with patch.object(doctor.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, out, err)):
                doctor.orca_check(report, {"valid": True, "approved_ids": {"home"}, "mapped_ids": {"home"}})
            self.assertEqual(report.statuses[-1]["status"], expected)

    def test_orca_empty_or_duplicate_receipt_fails(self):
        mapping = {self.root: {"id": "home", "project": "aos", "path": "."}}
        self.patches(mapping=mapping, approved=mapping)
        (self.root / ".dsh/orca-launch.local.json").write_text(
            json.dumps({"primary": str(self.root), "approved": ["home"]}), encoding="utf-8-sig")
        healthy = {"ok": True, "skills_ok": True,
                   "skills": {"core": {"path": ".dsh/skills/core/SKILL.md", "ok": True}},
                   "skill_count": 1, "optional_missing": [], "files": {}}
        with patch.object(doctor.health, "check", return_value=healthy), \
             patch.object(doctor.health, "check_all", return_value={"workspaces": [{"ok": True}]}), \
             patch.object(doctor.subprocess, "run", return_value=subprocess.CompletedProcess(
                 [], 0, b"", b"")), redirect_stdout(StringIO()) as out:
            code = doctor.run(["--all", "--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        self.assertTrue(any(x["check"] == "orca" and x["status"] == "FAIL"
                            for x in data["statuses"]))
        receipt = f"CHECK OK home {uuid4()}\nCHECK OK home {uuid4()}\n".encode()
        with patch.object(doctor.health, "check", return_value=healthy), \
             patch.object(doctor.health, "check_all", return_value={"workspaces": [{"ok": True}]}), \
             patch.object(doctor.subprocess, "run", return_value=subprocess.CompletedProcess(
                 [], 0, receipt, b"")), redirect_stdout(StringIO()) as out:
            code = doctor.run(["--all", "--json"])
        data = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        self.assertTrue(any(x["check"] == "orca" and x["status"] == "FAIL"
                            for x in data["statuses"]))


if __name__ == "__main__":
    unittest.main()
