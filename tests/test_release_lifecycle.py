"""Isolation and recovery across real Git worktrees, with a local execution fixture."""
import shutil
import unittest
from unittest.mock import patch

import test_release as helpers
from test_release_execution import Target


class Lifecycle(unittest.TestCase):
    def setUp(self):
        self.t = helpers.Release()
        self.addCleanup(self.t.doCleanups)
        self.t.setUp()
        self.iso = helpers.flow.isolation_module()
        self.store = self.t.repo / ".git/devflow-releases"

    def export(self, path, code=0, purpose="test"):
        return self.t.run_action("export", code, path, data=dict(
            version=1, target=self.t.target, purpose=purpose))

    def test_source_replaced_during_export(self):
        t = self.t
        t.stage()
        t.freeze()
        before = self.iso.evidence(t.changes / "a")
        source = t.paths["a"]
        extract = self.iso.extract

        def replace_after_extract(*args):
            extract(*args)
            source.rename(t.tmp / "original")
            shutil.copytree(t.tmp / "original", source)
            (source / "draft").write_text("replacement")

        with patch.object(self.iso, "extract", replace_after_extract):
            self.export(t.tmp / "interrupted", code=3)
        self.assertFalse(list(self.store.glob("*/runs/*.json")))
        self.assertEqual((source / "draft").read_text(), "replacement")
        self.assertEqual(self.iso.evidence(t.changes / "a"), before)

    def test_run_status(self):
        t = self.t
        t.prepare()
        before = self.iso.evidence(t.changes / "a")
        rows = t.cli("workspace", "status", root=t.repo).get("runs", [])
        self.assertCountEqual([row["purpose"] for row in rows], ["test", "build", "integration"])
        by_purpose = {row["purpose"]: row for row in rows}
        for purpose, row in by_purpose.items():
            self.assertEqual(set(row), {"id", "purpose", "eligible", "reasons"})
            if purpose != "integration":
                self.assertEqual(row["id"], t.data["verification"][purpose+"Run"])
            self.assertEqual(row["eligible"], purpose != "build", row)
            self.assertEqual(bool(row["reasons"]), not row["eligible"])
        (t.testdir / "receipt").write_text("unique")
        (t.integration / "draft").write_text("fix")
        helpers.git(t.integration, "add", "draft")
        rows = t.cli("workspace", "status", root=t.repo)["runs"]
        self.assertTrue(all(not row["eligible"] and row["reasons"] for row in rows))
        self.assertEqual(self.iso.evidence(t.changes / "a"), before)
        self.assertEqual((t.testdir / "receipt").read_text(), "unique")
        self.assertTrue(t.artifact.exists())

    def test_conflict_and_failed_run(self):
        t = self.t
        moved = t.commit(t.repo, "a", "main")
        t.data["observed"].update(main=moved, base=moved)
        self.assertEqual(t.stage()["conflicts"], ["a"])
        rows = t.cli("workspace", "status", root=t.repo).get("runs", [])
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["purpose"], "integration")
        self.assertFalse(rows[0]["eligible"])
        self.assertTrue(rows[0]["reasons"])
        (t.integration / "a").write_text("compatible")
        helpers.git(t.integration, "add", "a")
        t.freeze()
        path = t.tmp / "failed"
        with patch.object(self.iso, "extract", side_effect=OSError("interrupted")):
            self.export(path, code=6)
        self.assertFalse(path.exists())
        self.export(path, code=3)
        fresh = self.export(t.tmp / "fresh")
        runs = t.cli("workspace", "status", root=t.repo)["runs"]
        tests = [item for item in runs if item["purpose"] == "test"]
        self.assertEqual(len(tests), 2)
        self.assertEqual([item["id"] for item in tests if item["eligible"]], [fresh["run"]])

    def test_frozen_member_required_for_export(self):
        t = self.t
        t.prepare()
        t.merge()
        t.add_source("b")
        t.prepare()
        t.approve()
        self.assertEqual(t.members, ["a", "b"])
        a = t.paths["a"]
        a.rename(t.tmp / "removed-a")
        before = self.iso.evidence(t.changes / "a")
        blocked = self.export(t.tmp / "blocked", code=3)
        self.assertIn("a:", str(blocked["missing"]))
        self.assertFalse((t.tmp / "blocked").exists())
        self.assertIn("a:", str(t.run_action("begin", 3)["missing"]))
        self.assertEqual(self.iso.evidence(t.changes / "a"), before)
        (t.tmp / "removed-a").rename(a)
        self.export(t.tmp / "fresh")
        self.assertEqual(t.run_action("begin")["members"], ["a", "b"])

    def test_member_handoff_must_be_verified(self):
        t = self.t
        t.stage()
        t.freeze()
        with patch.object(self.iso.Workspace, "require_handoff", create=True,
                          side_effect=self.iso.Blocked("review pending handoff")):
            blocked = self.export(t.tmp / "no-handoff", code=3)
            self.assertIn("review pending handoff", str(blocked["missing"]))
        self.assertFalse((t.tmp / "no-handoff").exists())

    def test_primary_project_guide_with_retained_worktree_home(self):
        t = self.t
        t.prepare()
        t.merge()
        t.production()
        guide = t.repo / ".devflow/local/SKILL.md"
        guide.parent.mkdir(parents=True)
        guide.write_text("---\nname: deployment\ndescription: custom\n---\nship\n")
        helpers.write(t.repo / ".devflow/config.yaml", dict(
            version=1, skills=dict(deploy=dict(mode="extend", path=".devflow/local"))))
        binding = helpers.read(t.changes/"a/isolation.json")["repos"]["service"]["history"][-1]
        routing = dict(home=t.paths["a"], primary=t.repo, view=None, lock=None, binding=binding)
        with patch.object(helpers.flow.installer, "select_profile", return_value=routing):
            t.approve("production")
            guide.write_text(guide.read_text()+"updated\n")
            self.assertIn("a: production", t.gate("production")["missing"])

    def start(self):
        t = self.t
        t.prepare()
        t.merge()
        t.production()
        t.approve("production")
        self.target = Target(t.base, "p0")
        self.outcome = self.target.execute(t.run_action("begin"), t.artifact)
        self.opid = t.data["execution"]["operationId"]
        self.intent = next(file for file in (t.changes / "a/releases").rglob("*.intent.json")
                           if helpers.read(file)["operationId"] == self.opid)
        self.log = next(file for file in self.store.glob("*/operations/*.json")
                        if helpers.read(file)["intent"]["operationId"] == self.opid)
        self.status = dict(version=1, target=t.target)

    def test_resume_checks_intent_before_replaying_interrupted_writes(self):
        self.start()
        t = self.t
        t.paths["a"].rename(t.tmp / "removed-a")
        t.paths["a"] = t.repo
        self.assertEqual(t.run_action("status", data=self.status)["operationId"], self.opid)
        self.assertEqual(t.record("unknown", action="recover", code=3)["next"], "query")
        gates = t.changes / "a/gates.json"
        save = self.iso.save

        def interrupt(file, *args):
            if file == gates:
                raise OSError("interrupted")
            save(file, *args)

        with patch.object(self.iso, "save", interrupt):
            t.record(action="recover", code=6, **self.outcome)
        before = gates.read_bytes()
        original = helpers.read(self.intent)
        helpers.write(self.intent, dict(original, execution=dict(original["execution"], permission="other")))
        t.record(action="recover", code=3, **self.outcome)
        self.assertEqual(gates.read_bytes(), before)
        self.assertFalse(helpers.read(self.log)["complete"])
        helpers.write(self.intent, original)
        result = t.record(action="recover", **self.outcome)
        self.assertNotIn(result["next"], ("deploy", "merge", "merge-deploy"))
        self.assertEqual(result, t.record(action="recover", **self.outcome))
        t.cli("check", "archive", "--seal", code=3)
        self.assertEqual(self.target.calls, [self.opid])

    def test_conflicting_outcome_must_not_close_pending_attempt(self):
        self.start()
        t = self.t
        before = self.log.read_bytes()
        receipt = self.intent.with_name(self.intent.name.replace(".intent.", ".receipt."))
        helpers.write(receipt, dict(intent=helpers.read(self.intent), outcome=dict(
            self.outcome, operationId=self.opid, receipt="different")))
        t.record("not-executed", action="recover", code=3)
        self.assertEqual(self.log.read_bytes(), before)
        self.assertFalse(helpers.read(t.changes / "a/gates.json")["deliveries"])

    def test_pending_release_protects_clean_runs(self):
        self.start()
        rows = self.t.cli("workspace", "status", root=self.t.repo).get("runs", [])
        self.assertEqual(len(rows), 3)
        self.assertTrue(all(not r["eligible"] and r["reasons"] for r in rows))

    def test_repair_only_missing_receipt_markers(self):
        self.start()
        t = self.t
        t.record(**self.outcome)
        marker = self.intent.with_name(self.intent.name.replace(".intent.", ".complete."))
        old = helpers.read(marker)
        previous = self.intent.stat().st_ino
        marker.unlink()
        t.record(action="recover", **self.outcome)
        self.assertTrue(marker.is_file())
        self.assertEqual(helpers.read(marker), old)
        self.assertEqual(self.intent.stat().st_ino, previous)
        stable = marker.stat().st_ino
        t.record(action="recover", **self.outcome)
        self.assertEqual(marker.stat().st_ino, stable)
        self.assertEqual(self.target.calls, [self.opid])

    def test_local_log_cannot_hide_missing_portable_evidence(self):
        self.start()
        t = self.t
        t.record(**self.outcome)
        marker = self.intent.with_name(self.intent.name.replace(".intent.", ".complete."))
        marker.unlink()
        observed = dict(t.data["observed"], base=t.h, revision="p1", baseProof="production")
        self.status["observed"] = observed
        before = self.iso.evidence(t.changes / "a")
        status = t.run_action("status", data=self.status)
        self.assertEqual((status["state"], status["next"]), ("pending", "query"))
        rows = t.cli("workspace", "status", root=t.repo)["runs"]
        self.assertTrue(all(not item["eligible"] for item in rows))
        self.assertEqual(self.iso.evidence(t.changes / "a"), before)
        t.record(action="recover", **self.outcome)
        self.assertEqual(t.run_action("status", data=self.status)["state"], "delivered")
        self.intent.rename(t.tmp / "missing-intent")
        self.assertEqual(t.run_action("status", data=self.status)["next"], "query")
        self.assertEqual(self.target.calls, [self.opid])

    def test_missing_peer_completion_prevents_cleanup(self):
        t = self.t
        t.prepare()
        t.merge()
        t.add_source("b")
        t.prepare()
        t.merge()
        t.production()
        t.approve("production")
        executor = Target(t.base, "p0")
        outcome = executor.execute(t.run_action("begin"), t.artifact)
        t.record(**outcome)
        status = dict(version=1, target=t.target, observed=dict(
            t.data["observed"], base=t.h, revision="p1", baseProof="local"))
        self.assertEqual(t.run_action("status", data=status)["state"], "delivered")
        marker = next((t.changes/"a/releases").glob("*/*/*.complete.json"))

        def released_test_run(key):
            rows = t.cli("workspace", "status", key=key, root=t.repo)["runs"]
            return next(r for r in rows if r["id"] == t.data["verification"]["testRun"])

        # Other changes and targets may have pending writes of their own.
        helpers.write(t.changes/"c"/marker.relative_to(t.changes/"a"), {"other": True})
        foreign = t.changes/"a/releases"/("f"*64)/t.rid/marker.name.replace(".complete.", ".intent.")
        helpers.write(foreign, {"other": True})
        self.assertTrue(released_test_run("b")["eligible"])
        marker.unlink()
        self.assertEqual(t.run_action("status", data=status)["next"], "query")
        for key in ("a", "b"):
            row = released_test_run(key)
            self.assertFalse(row["eligible"], key)
            self.assertTrue(row["reasons"])
        t.record(action="recover", **outcome)
        self.assertEqual(t.run_action("status", data=status)["state"], "delivered")
        self.assertEqual(executor.calls, [outcome["attempt"]])
        self.assertTrue(released_test_run("b")["eligible"])
        for kind in ("intent", "receipt"):
            peer = marker.with_name(marker.name.replace(".complete.", f".{kind}."))
            peer.rename(t.tmp/"held")
            self.assertFalse(released_test_run("b")["eligible"], kind)
            (t.tmp/"held").rename(peer)
        foreign.unlink()
        self.assertTrue(t.cli("check", "archive", "--seal", key="a")["allSealed"])
        archive = t.changes/"archive/2026-12-30-a"
        archive.parent.mkdir()
        (t.changes/"a").rename(archive)
        self.assertTrue(released_test_run("b")["eligible"])

    def test_legacy_run_stays_visible_without_reservation(self):
        t = self.t
        t.prepare()
        (t.repo / ".git/devflow-runs").rename(t.tmp / "legacy")
        rows = t.cli("workspace", "status", root=t.repo)["runs"]
        self.assertCountEqual([row["purpose"] for row in rows], ["test", "build", "integration"])
        self.assertTrue(all(not row["eligible"] and row["reasons"]
                            for row in rows if row["purpose"] != "integration"))
