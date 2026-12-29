"""Exercise the execution boundary after an approved release leaves the CLI."""
import hashlib
import unittest
from unittest.mock import patch

import test_release as helpers


class Target:
    """An executor that compares live state at start and pins the accepted payload."""

    def __init__(self, base, revision):
        self.live = (base, revision)
        self.calls = []
        self.deployed = []

    def execute(self, request, artifact, after_start=None):
        if request["next"] != "deploy":
            return None
        operation = request["operationId"]
        self.calls.append(operation)
        if self.live != (request["expectedBase"], request["expectedRevision"]):
            return dict(status="not-executed", proof="platform: CAS rejected")
        commit = request["commit"]
        digest = hashlib.sha256(artifact.read_bytes()).hexdigest()
        if after_start:
            after_start()
        self.live = (commit, "p1")
        self.deployed.append(commit)
        return dict(status="success", proof="platform: completed", targetId="prod/service",
                    attempt=operation, commit=commit, artifact=digest, receipt="platform/" + operation,
                    smoke={key: "pass" for key in request["members"]})


class ExecutionRace(unittest.TestCase):
    def setUp(self):
        case = self.case = helpers.Release()
        self.addCleanup(case.doCleanups)
        case.setUp()
        case.prepare()
        case.merge()
        self.target = Target(case.base, "p0")

    def start_deployment(self):
        case = self.case
        case.production()
        case.approve("production")
        self.request = case.run_action("begin")
        self.assertEqual(self.request["next"], "deploy")
        self.assertEqual(self.request["commit"], case.h)

    def test_cas_lost_to_another_deployment(self):
        t = self.case
        self.start_deployment()
        # Another operator delivered H after begin but before this worker started.
        self.target.live = (t.h, "external-1")
        denied = self.target.execute(self.request, t.artifact)
        self.assertEqual(denied["status"], "not-executed")
        self.assertEqual(t.record(**denied)["next"], "plan")
        self.assertFalse(helpers.read(t.changes / "a/gates.json")["deliveries"])
        base, revision = self.target.live
        t.data["observed"].update(base=base, revision=revision, baseProof="platform: external-1")
        t.data["source"] = None
        plan = t.run_action("plan")
        self.assertEqual(plan["members"], [])
        self.assertIsNone(self.target.execute(plan, t.artifact))
        self.assertEqual(self.target.calls, ["prod-1"])
        self.assertEqual(self.target.deployed, [])
        self.assertEqual(self.target.live, (t.h, "external-1"))

    def test_new_merge_after_start_is_for_next_release(self):
        t = self.case
        self.start_deployment()
        h2 = t.h

        def merge_c():
            release_id = t.rid
            t.add_source("c")
            helpers.git(t.repo, "merge", "--no-ff", "-qm", "Merge C", t.data["source"]["commit"])
            t.key, t.rid = "a", release_id

        outcome = self.target.execute(self.request, t.artifact, merge_c)
        h3 = helpers.git(t.repo, "rev-parse", "HEAD")
        self.assertNotEqual(h2, h3)
        self.assertEqual(self.target.deployed, [h2])
        confirmed = t.record(**outcome)
        self.assertEqual(confirmed["outcome"]["commit"], h2)
        self.assertEqual(confirmed["members"], ["a"])
        self.assertFalse(helpers.read(t.changes / "c/gates.json")["deliveries"])
        t.key = "c"
        t.data["observed"].update(main=h3, base=self.target.live[0], revision=self.target.live[1],
                                  mainProof="branch:3", baseProof=outcome["receipt"])
        t.data.update(source=None, associations=[
            dict(change="c", commit=h3, disposition="included", proof="Merge C")])
        plan = t.run_action("plan")
        self.assertEqual(plan["members"], ["c"])
        self.assertEqual(plan["next"], "freeze")
        self.assertEqual(self.target.calls, ["prod-1"])

    def test_lost_journal_recovers_from_member_intent(self):
        t = self.case
        t.add_source("b")
        t.prepare()
        t.merge()
        self.start_deployment()
        self.assertEqual(self.request["members"], ["a", "b"])
        outcome = self.target.execute(self.request, t.artifact)
        iso = helpers.flow.isolation_module()
        save = iso.save
        gates = t.changes / "b/gates.json"

        def interrupt_member_write(file, *args, **kwargs):
            if file == gates:
                raise OSError("interrupted before member write")
            save(file, *args, **kwargs)

        with patch.object(iso, "save", interrupt_member_write):
            t.record(code=6, **outcome)
        first = (t.changes / "a/gates.json").read_bytes()
        self.assertTrue(helpers.read(t.changes / "a/gates.json")["deliveries"])
        self.assertFalse(helpers.read(gates)["deliveries"])
        t.cli("check", "archive", "--seal", key="a", code=3)
        # A fresh clone has the member copy, not the original common Git directory.
        (t.repo / ".git/devflow-releases").rename(t.tmp / "lost-journal")
        observed = dict(t.data["observed"], base=self.target.live[0], revision=self.target.live[1],
                        baseProof=outcome["receipt"])
        status = dict(version=1, target=t.target, observed=observed)
        pending = t.run_action("status", data=status)
        self.assertEqual((pending["state"], pending["next"]), ("pending", "query"))
        self.assertEqual(pending["operationId"], self.request["operationId"])
        t.cli("check", "archive", "--seal", key="a", code=3)
        t.run_action("begin", code=3)
        recovered = t.record(action="recover", **outcome)
        self.assertEqual(recovered["outcome"]["receipt"], outcome["receipt"])
        self.assertEqual(t.record(action="recover", **outcome), recovered)
        self.assertEqual(t.run_action("begin")["next"], "query")
        self.assertEqual(t.run_action("status", data=status)["state"], "delivered")
        self.assertEqual((t.changes / "a/gates.json").read_bytes(), first)
        pointer = helpers.read(gates)["deliveries"]["service"]["targets"]["prod/service"]
        self.assertEqual(pointer["operationId"], self.request["operationId"])
        self.assertTrue(t.cli("check", "archive", "--seal", key="a")["allSealed"])
        self.assertTrue(t.cli("check", "archive", "--seal")["allSealed"])
        self.assertEqual(self.target.calls, ["prod-1"])

    def test_failed_attempt_requires_recovery_and_new_authorization(self):
        t = self.case
        self.start_deployment()
        unknown = t.record("unknown", code=3)
        self.assertEqual(unknown["next"], "query")
        self.assertEqual(t.run_action("begin")["next"], "query")
        failure = t.record("failed", code=3, proof="platform: failed before cutover")
        self.assertEqual(failure["next"], "recover")
        t.run_action("plan", code=3)
        t.cli("check", "archive", code=3)
        self.target.live = (t.base, "restored")
        recovery = dict(authorization="restore approval", base=t.base, result="pass",
                        proof="platform: verified previous service")
        restored = t.record("failed", action="recover", proof=failure["outcome"]["proof"],
                            recovery=recovery)
        self.assertEqual(restored["outcome"], dict(failure["outcome"], recovery=recovery))
        self.assertEqual(restored["next"], "plan")
        t.data["observed"].update(revision="restored", baseProof=recovery["proof"])
        t.data.update(source=None)
        self.assertEqual(t.run_action("plan")["next"], "freeze")
        t.production(attempt="prod-2")
        self.assertIn("a: production", t.run_action("begin", code=3)["missing"])
        t.approve("production")
        fresh = t.run_action("begin")
        outcome = self.target.execute(fresh, t.artifact)
        self.assertEqual(t.record(**outcome)["state"], "success")
        self.assertEqual(self.target.calls, ["prod-2"])
        self.assertEqual(self.target.deployed, [t.h])
        receipts = {row["operationId"]: row for row in (
            helpers.read(p)["outcome"] for p in (t.changes / "a/releases").rglob("*.receipt.json"))}
        self.assertEqual(receipts["prod-1"], restored["outcome"])
        self.assertEqual(receipts["prod-2"]["status"], "success")
        self.assertTrue(t.cli("check", "archive", "--seal")["allSealed"])
