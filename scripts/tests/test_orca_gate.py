"""Exercise the gated CLI using only synthetic project cards and Git worktrees."""
import concurrent.futures
import hashlib
import shutil
import unittest

import test_aos_tasks as tasks
import test_orca_integration as fixtures


class OrcaGateTests(unittest.TestCase):
    # Reuse the CLI's version and byte-for-byte atomicity checks without
    # subclassing TaskTests, which would register its entire suite twice.
    git = classmethod(tasks.TaskTests.git.__func__)
    setUp = tasks.TaskTests.setUp
    run_cli = tasks.TaskTests.run_cli
    event = staticmethod(tasks.TaskTests.event)
    apply = tasks.TaskTests.apply
    create = tasks.TaskTests.create
    start = tasks.TaskTests.start
    review = tasks.TaskTests.review

    @classmethod
    def setUpClass(cls):
        tasks.TaskTests.setUpClass.__func__(cls)
        shutil.copyfile(fixtures.SCRIPTS / "aos_orca_gate.py", cls.tool.with_name("aos_orca_gate.py"))

    def show(self):
        result = self.run_cli("show", "T1")
        self.assertEqual(result["version"], self.token)
        return result["task"]

    @staticmethod
    def claim_fields(**changes):
        return dict(owner="worker", reviewer="auditor", recipient="receiver", scope=["src"],
                    run="run-1", dispatch="job-1", budget=2) | changes

    def claim(self, budget=2):
        self.create()
        self.apply("claim", **self.claim_fields(budget=budget))
        self.checkout = self.show()["checkout"]

    def ack_fields(self, n=1):
        return dict(dispatch=f"job-{n}", owner="worker", checkout=self.checkout,
                    scope=["src"], receipt=f"receipt-{n}")

    def write_report(self, name, fields, *, dispatch=None):
        directory = self.root / "06_LOGS/sample/orca/run-1" / (dispatch or fields["dispatch"])
        path = directory / f"{name}.json"
        fixtures.write(path, dict(task="T1", run="run-1") | fields)
        self.addCleanup(path.unlink, missing_ok=True)

    def submission(self, n):
        artifact = self.web / "src/result.txt"
        fixtures.write(artifact, f"result-{n}")
        digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
        return dict(dispatch=f"job-{n}", revision=f"rev{n}", evidence=f"导出结果 {n}", sha256=digest)

    def submit(self, n=1):
        ack = self.ack_fields(n)
        self.write_report("ack", ack)
        self.apply("ack", **ack)
        event = self.submission(n)
        self.apply("submit", **event)
        task = self.show()
        self.assertEqual((task["state"], task["revision"]), ("review", f"rev{n}"))
        return dict(dispatch=event["dispatch"], revision=task["revision"], head=task["head"],
                    snapshot=task["snapshot"], sha256=event["sha256"])

    def decision(self, version, failed=None):
        checks = [dict(criterion=i, passed=i != failed, evidence=proof)
                  for i, proof in enumerate(("选中三条导出三条", "未选择时导出全部"))]
        if failed is not None:
            checks[failed]["evidence"] = ("选中三条却导出全部", "未选择时没有输出")[failed]
        event = {key: version[key] for key in ("dispatch", "revision", "head", "snapshot")}
        event.update(reviewer="auditor", review="按两个输入复核", checks=checks,
                     verdict="pass" if failed is None else "reject")
        self.write_report("review", version | event)
        return event

    @staticmethod
    def delivery(version):
        return {name: version[name] for name in ("dispatch", "revision", "snapshot")}

    def test_concurrent_claim_and_replay(self):
        self.create()
        token = self.token
        event = self.event("claim", **self.claim_fields())

        def attempt(_):
            return self.run_cli("apply", "--expected", token, "--reason", "并发认领",
                                "--coordinator", data=event, status=None)

        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(attempt, range(2))), [0, 2])
        self.token = self.run_cli("list")["version"]
        self.assertNotEqual(self.token, token)
        self.apply("claim", **self.claim_fields(), fail=True)
        self.apply("claim", **self.claim_fields(dispatch="job-2", run="run-2"), fail=True)
        self.assertFalse(self.card.with_suffix(".md.aos-lock").exists())

    def test_claim_limits_and_scope_conflicts(self):
        self.create()
        for budget in (0, 6, True, 1.5, "2"):
            with self.subTest(budget=budget):
                self.apply("claim", **self.claim_fields(budget=budget), fail=True)
        for changes in ({"reviewer": "WORKER"}, {"recipient": "worker"}, {"recipient": "AUDITOR"}):
            self.apply("claim", **self.claim_fields(**changes), fail=True)
        self.apply("claim", **self.claim_fields(scope=["../escape"]), fail=True)
        self.apply("claim", **self.claim_fields(budget=5))
        self.apply("unknown", dispatch="job-1")
        self.create("T2")
        self.start("T2", folder="SRC/file.py", owner="other", cwd=self.linked, fail=True)
        other = self.claim_fields(owner="other", run="run-2", dispatch="job-2", scope=["SRC/file.py"])
        self.apply("claim", "T2", **other, cwd=self.linked, fail=True)
        self.apply("claim", "T2", **(other | {"scope": ["src2"], "dispatch": "job-1"}),
                   cwd=self.linked, fail=True)
        self.apply("claim", "T2", **(other | {"scope": ["src2"]}), cwd=self.linked)

    def test_lost_receipt_only_matching_ack_recovers(self):
        self.claim()
        submission = self.submission(1)
        self.apply("submit", **submission, fail=True)
        self.apply("unknown", dispatch="job-2", fail=True)
        self.apply("unknown", dispatch="job-1")
        self.apply("claim", **self.claim_fields(dispatch="job-2"), fail=True)
        self.apply("revise", dispatch="job-2", fail=True)
        self.apply("submit", **submission, fail=True)
        self.start(fail=True)
        self.apply("pause", fail=True)
        original = self.ack_fields()
        self.apply("ack", **original, fail=True)
        self.write_report("ack", original)
        for key, value in (("owner", "other"), ("checkout", "wrong"), ("scope", ["src2"]),
                           ("dispatch", "job-2"), ("receipt", "")):
            with self.subTest(key=key):
                self.apply("ack", **(original | {key: value}), fail=True)
        self.apply("ack", **original, cwd=self.linked, fail=True)
        self.apply("ack", **original)
        self.apply("ack", **original, fail=True)
        self.apply("submit", **{k: v for k, v in submission.items() if k != "dispatch"}, fail=True)
        for digest in (None, "xyz", "F" * 64):
            self.apply("submit", **(submission | {"sha256": digest}), fail=True)
        self.apply("submit", **(submission | {"dispatch": "job-2"}), fail=True)
        self.apply("submit", **submission)
        self.apply("submit", **submission, fail=True)

    def test_legacy_paths_cannot_skip_gates(self):
        self.claim()
        for op in ("wait", "block", "pause", "cancel"):
            with self.subTest(op=op):
                self.apply(op, fail=True)
        version = self.submit()
        self.review("accept", fail=True)
        self.review("reject", fail=True)
        self.apply("deliver", **self.delivery(version), fail=True)
        rejection = self.decision(version, failed=0)
        self.assertEqual(self.apply("decision", **rejection), "rework")
        self.apply("decision", **rejection, fail=True)
        self.start(fail=True)
        self.apply("pause", fail=True)
        self.apply("revise", dispatch="job-1", fail=True)
        self.apply("revise", dispatch="job-2")
        self.apply("ack", **self.ack_fields(), fail=True)
        self.apply("ack", **(self.ack_fields(2) | {"receipt": "receipt-1"}), fail=True)
        self.apply("submit", **self.submission(2), fail=True)
        current = self.submit(2)
        self.apply("decision", **rejection, fail=True)
        self.assertEqual(self.apply("decision", **self.decision(current)), "done")

    def test_independent_review_must_cover_each_criterion_once(self):
        self.claim()
        version = self.submit()
        review = self.decision(version)
        first, second = review["checks"]
        for change in ({"reviewer": "WORKER"}, {"verdict": "pending"}, {"checks": [first]},
                       {"checks": [first, first]}, {"checks": [first, second | {"criterion": 2}]},
                       {"checks": [first, second | {"criterion": True}]},
                       {"checks": [first, second | {"passed": 1}]},
                       {"checks": [first, second | {"evidence": " "}]},
                       {"checks": [first, second | {"passed": False}]}):
            with self.subTest(change=change):
                self.write_report("review", version | review | change)
                self.apply("decision", **(review | change), fail=True)
        self.write_report("review", version | review)
        self.assertEqual(self.apply("decision", **review), "done")
        self.apply("decision", **review, fail=True)

    def test_decision_requires_matching_independent_report(self):
        self.claim()
        version = self.submit()
        event = self.decision(version)
        report = version | event
        path = self.root / "06_LOGS/sample/orca/run-1/job-1/review.json"
        self.apply("decision", **(event | {"review": "伪造审查意见"}), fail=True)
        path.unlink()
        self.apply("decision", **event, fail=True)
        for change in ({"reviewer": "worker"}, {"task": "T2"}, {"dispatch": "job-2"},
                       {"sha256": "0" * 64}, {"review": "未经复核"}):
            with self.subTest(review_change=change):
                self.write_report("review", report | change, dispatch="job-1")
                self.apply("decision", **event, fail=True)
        self.write_report("review", report)
        self.assertEqual(self.apply("decision", **event), "done")

    def test_decision_bound_to_submission_and_working_files(self):
        self.claim()
        version = self.submit()
        review = self.decision(version)
        for key, wrong in (("dispatch", "job-2"), ("revision", "rev2"),
                           ("head", "0" * len(version["head"])), ("snapshot", "0" * 64)):
            with self.subTest(key=key):
                self.apply("decision", **(review | {key: wrong}), fail=True)
        fixtures.write(self.web / "src/result.txt", "changed")
        self.apply("decision", **review, fail=True)
        fixtures.write(self.web / "src/result.txt", "result-1")
        self.assertEqual(self.apply("decision", **review), "done")

    def test_only_confirmed_single_delivery_unblocks_dependencies(self):
        self.claim()
        self.create("T2", deps=["T1"])
        version = self.submit()
        self.assertEqual(self.apply("decision", **self.decision(version)), "done")
        delivery = self.delivery(version)
        confirmation = dict(dispatch="job-1", receipt="downstream-1")
        self.start("T2", folder="other", fail=True)
        self.apply("confirm", **confirmation, fail=True)
        history = "06_LOGS/sample/memory_history.md"
        fixtures.write(self.root / history, "合成归档 T1")
        self.apply("archive", history=history, fail=True)
        for key, wrong in (("dispatch", "job-2"), ("revision", "rev2"), ("snapshot", "0" * 64)):
            with self.subTest(key=key):
                self.apply("deliver", **(delivery | {key: wrong}), fail=True)
        self.apply("deliver", **delivery, cwd=self.linked, fail=True)
        self.apply("deliver", **delivery)
        self.apply("deliver", **delivery, fail=True)
        self.start("T2", folder="other", fail=True)
        downstream = self.claim_fields(owner="other", scope=["other"], dispatch="job-2", run="run-2")
        self.apply("claim", "T2", **downstream, fail=True)
        self.apply("confirm", dispatch="job-2", receipt="downstream-1", fail=True)
        self.apply("confirm", dispatch="job-1", receipt="", fail=True)
        self.apply("confirm", dispatch="job-1", receipt="receipt-1", fail=True)
        self.apply("confirm", **confirmation, fail=True)
        report = version | confirmation | {"recipient": "receiver"}
        for change in ({"recipient": "other"}, {"dispatch": "job-2"}, {"sha256": "0" * 64}):
            with self.subTest(receipt_change=change):
                self.write_report("receipt", report | change, dispatch="job-1")
                self.apply("confirm", **confirmation, fail=True)
        self.write_report("receipt", report)
        self.apply("confirm", **(confirmation | {"receipt": "other-receipt"}), fail=True)
        fixtures.write(self.web / "src/result.txt", "changed-before-confirmation")
        self.apply("confirm", **confirmation, fail=True)
        fixtures.write(self.web / "src/result.txt", "result-1")
        self.apply("confirm", **confirmation)
        self.apply("confirm", **confirmation, fail=True)
        self.apply("deliver", **delivery, fail=True)
        self.write_report("receipt", report | {"recipient": "other"})
        self.start("T2", folder="other", fail=True)
        self.write_report("receipt", report)
        self.assertEqual(self.start("T2", folder="other"), "active")

    def test_delivery_rechecks_working_files_and_head(self):
        self.claim()
        version = self.submit()
        self.apply("decision", **self.decision(version))
        delivery = self.delivery(version)
        fixtures.write(self.web / "src/result.txt", "changed-after-review")
        self.apply("deliver", **delivery, fail=True)
        fixtures.write(self.web / "src/result.txt", "result-1")
        self.git(self.web, "-c", "user.name=test", "-c", "user.email=test@example.invalid",
                 "commit", "-qm", "changed-head", "--allow-empty")
        self.apply("deliver", **delivery, fail=True)

    def test_two_unsuccessful_repairs_stop_even_with_budget_left(self):
        self.claim(budget=5)
        for n in (1, 2, 3):
            if n > 1:
                self.apply("revise", dispatch=f"job-{n}")
            review = self.decision(self.submit(n), failed=0)
            self.assertEqual(self.apply("decision", **review), "rework")
        self.apply("revise", dispatch="job-4", fail=True)
        self.start(fail=True)

    def test_budget_stops_even_when_the_failed_criterion_changes(self):
        self.claim(budget=1)
        self.apply("decision", **self.decision(self.submit(), failed=0))
        self.apply("revise", dispatch="job-2")
        self.apply("decision", **self.decision(self.submit(2), failed=1))
        self.apply("revise", dispatch="job-3", fail=True)

    def test_last_permitted_repair_can_pass_and_ship(self):
        self.claim(budget=2)
        for n in (1, 2):
            self.apply("decision", **self.decision(self.submit(n), failed=0))
            if n == 2:
                self.apply("revise", dispatch="job-1", fail=True)
            self.apply("revise", dispatch=f"job-{n + 1}")
        version = self.submit(3)
        self.assertEqual(self.apply("decision", **self.decision(version)), "done")
        self.apply("deliver", **self.delivery(version))
        self.write_report("receipt", version | dict(recipient="receiver", receipt="downstream-3"))
        self.apply("confirm", dispatch="job-3", receipt="downstream-3")

    def test_reviewer_can_reject_other_risks_despite_passing_examples(self):
        self.claim()
        version = self.submit()
        rejection = self.decision(version) | dict(verdict="reject", review="输出含未授权列")
        self.write_report("review", version | rejection)
        self.assertEqual(self.apply("decision", **rejection), "rework")
        self.apply("deliver", **self.delivery(version), fail=True)

    def test_invalidate_changed_approval_and_withdraw(self):
        self.claim()
        version = self.submit()
        self.apply("decision", **self.decision(version))
        invalidate = dict(dispatch="job-1", revision="rev1", reason="通过后范围内文件已变化")
        self.apply("invalidate", **invalidate, fail=True)
        fixtures.write(self.web / "src/result.txt", "new-work")
        self.apply("invalidate", **(invalidate | {"revision": "rev2"}), fail=True)
        self.assertEqual(self.apply("invalidate", **invalidate), "blocked")
        fixtures.write(self.web / "src/result.txt", "result-1")
        self.apply("deliver", **self.delivery(version), fail=True)
        self.assertEqual(self.apply("withdraw", dispatch="job-1", stopped=True,
                                    handover="已停止执行并保留变更"), "cancelled")
        self.apply("deliver", **self.delivery(version), fail=True)

    def test_unknown_withdraw_requires_stopped_worker_and_handover(self):
        self.claim()
        self.apply("unknown", dispatch="job-1")
        withdrawal = dict(dispatch="job-1", stopped=True, handover="已核实停止并保留未提交内容")
        for change in ({"dispatch": "job-2"}, {"stopped": False}, {"stopped": 1}, {"handover": ""}):
            with self.subTest(change=change):
                self.apply("withdraw", **(withdrawal | change), fail=True)
        self.assertEqual(self.apply("withdraw", **withdrawal), "cancelled")
        self.apply("ack", **self.ack_fields(), fail=True)
        self.apply("withdraw", **withdrawal, fail=True)
        self.create("T2")
        self.assertEqual(self.start("T2", folder="src", owner="other"), "active")


    def test_failed_review_withdrawal_keeps_evidence(self):
        self.claim(budget=1)
        self.apply("decision", **self.decision(self.submit(), failed=1))
        self.apply("revise", dispatch="job-2")
        self.apply("decision", **self.decision(self.submit(2), failed=1))
        self.apply("revise", dispatch="job-3", fail=True)
        self.apply("withdraw", dispatch="job-2", stopped=True, handover="两次失败，执行已停止")
        task = self.show()
        self.assertEqual(task["state"], "cancelled")
        self.assertEqual([a["verdict"] for a in task["orca"]["attempts"]], ["reject", "reject"])
        self.create("T2")
        self.start("T2")

    def test_reserved_drift_remains_held_until_resolved(self):
        self.claim()
        version = self.submit()
        self.apply("decision", **self.decision(version))
        self.apply("deliver", **self.delivery(version))
        self.assertEqual(self.run_cli("list")["tasks"][0]["phase"], "reserved")
        fixtures.write(self.web / "src/result.txt", "new")
        self.write_report("receipt", version | dict(recipient="receiver", receipt="doc"))
        self.apply("confirm", dispatch="job-1", receipt="doc", fail=True)
        self.apply("withdraw", dispatch="job-1", stopped=True, handover="stopped", fail=True)
        task = self.show()
        fields = dict(dispatch="job-1", checkout=task["checkout"], tree=task["orca"]["tree"],
                      stopped=True, delivery="cancelled_and_contained", evidence="下游核实撤回并隔离",
                      handover="已交接未提交文件")
        for change in (dict(stopped=False), dict(delivery="unknown"), dict(evidence=""), dict(tree="stale")):
            self.apply("resolve", **(fields | change), fail=True)
        self.apply("resolve", cwd=self.linked, **fields, fail=True)
        self.apply("resolve", **fields)
        self.assertEqual(self.show()["state"], "cancelled")
        self.apply("deliver", **self.delivery(version), fail=True)
        self.create("T2", ["T1"])
        self.start("T2", fail=True)

    def test_primary_closes_lost_checkout_without_reassigning(self):
        self.create()
        self.apply("claim", cwd=self.linked, **self.claim_fields())
        task = self.show()
        fields = dict(dispatch="job-1", checkout=task["checkout"], tree=task["orca"]["tree"],
                      stopped=True, delivery="not_sent", evidence="已核实执行停止且未发下游",
                      handover="工作树不再可用，已保存未提交文件")
        self.apply("resolve", **(fields | dict(checkout="wrong")), fail=True)
        self.apply("resolve", **fields)
        self.assertEqual(self.show()["state"], "cancelled")
        self.apply("claim", **self.claim_fields(), fail=True)
        self.create("T2")
        self.start("T2")


if __name__ == "__main__":
    unittest.main()
