import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts import isolation as iso
from scripts.release_ledger import Ledger


class LedgerTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        self.common = root / "git"
        self.members = [root / "a", root / "b"]
        for folder in [self.common, *self.members]:
            folder.mkdir()
        self.intent = dict(operationId="op1", op="deploy", targetId="prod",
                           releaseId="a"*64, commit="b"*40, artifact="d"*64,
                           members=["a", "b"], expectedBase="f"*40, expectedRevision="42")
        self.release = self.intent["releaseId"]
        self.success = dict(operationId="op1", status="success", proof="production inquiry",
                            commit=self.intent["commit"], artifact=self.intent["artifact"],
                            targetId="prod", attempt="op1", receipt="ticket",
                            smoke={"a": "pass", "b": "pass"})
        self.log = self.reopen()

    def reopen(self):
        return Ledger(iso, self.common, "prod")

    def publish(self, intent, outcome):
        return {path / "gates.json": dict(change=path.name, delivery=outcome)
                for path in self.members}

    def test_other_member_sees_unknown_attempt(self):
        with self.log.locked(self.members):
            self.log.begin(self.intent)
        # The remote accepted A's request, but the process died before a response.
        b = self.reopen()
        with b.locked(self.members):
            self.assertEqual(b.pending(), self.intent)
            self.assertFalse(b.begin(self.intent))
            with self.assertRaises(iso.Blocked):
                b.begin(dict(self.intent, commit="0"*40))
            unknown = dict(operationId="op1", status="unknown", proof="no response")
            b.record(self.release, unknown, self.fail)
        with self.log.locked(self.members):
            self.assertEqual(self.log.get("op1")["outcome"], unknown)
            with self.assertRaises(iso.Blocked):
                self.log.begin(dict(self.intent, operationId="op2"))
            record = self.log.record(self.release, self.success, self.publish)
            self.assertTrue(record["complete"])
            self.assertIsNone(self.log.pending())
            self.assertEqual(self.log.record(self.release, self.success, self.fail), record)
            self.assertTrue(self.log.begin(dict(self.intent, operationId="op2")))
            with self.assertRaises(iso.Blocked):
                self.log.record(self.release, unknown, self.fail)

    def test_write_interruption(self):
        first, second = [m / "gates.json" for m in self.members]
        iso.save(second, {"change": "b"})
        save = iso.save

        def crash(file, *args, **kwargs):
            if file == second:
                raise OSError("injected interruption")
            save(file, *args, **kwargs)

        with self.log.locked(self.members):
            self.log.begin(self.intent)
            with mock.patch.object(iso, "save", crash), self.assertRaises(OSError):
                self.log.record(self.release, self.success, self.publish)
        self.assertEqual(iso.load(first)["delivery"], self.success)
        self.assertEqual(iso.load(second), {"change": "b"})
        b = self.reopen()
        self.assertEqual(b.pending(), self.intent)
        self.assertEqual(b.get("op1")["outcome"], self.success)
        original = first.stat().st_ino
        second.write_text(json.dumps({"user": "local edit"}))
        with b.locked(self.members):
            with self.assertRaises(iso.Blocked):
                b.record(self.release, self.success, self.fail)
            self.assertEqual(iso.load(second), {"user": "local edit"})
            second.write_text(json.dumps({"change": "b"}))
            b.record(self.release, self.success, self.fail)
            self.assertIsNone(b.pending())
        self.assertEqual(first.stat().st_ino, original)
        self.assertEqual(iso.load(second)["delivery"], self.success)

    def test_failed_deployment_requires_verified_recovery(self):
        failed = dict(operationId="op1", status="failed", proof="switch failed")
        retry = dict(self.intent, operationId="op2", commit="a"*40, releaseId="b"*64)
        with self.log.locked(self.members):
            self.log.begin(self.intent)
            self.log.record(self.release, failed, self.publish)
            self.assertEqual(self.log.pending(), self.intent)
            with self.assertRaises(iso.Blocked):
                self.log.begin(retry)
            with self.assertRaises((iso.Blocked, ValueError)):
                self.log.record(self.release, dict(failed, recovery={"result": "pass"}), self.fail)
            restore = dict(base=self.intent["expectedBase"], authorization="ops 23",
                           proof="restored version query", result="failed")
            with self.assertRaises(iso.Blocked):
                self.log.record(self.release, dict(failed, recovery=dict(
                    restore, base="0"*40, result="pass")), self.fail)
            self.log.record(self.release, dict(failed, recovery=restore), self.publish)
            self.assertEqual(self.log.pending(), self.intent)
            with self.assertRaises(iso.Blocked):
                self.log.begin(retry)
            restored = dict(failed, recovery=dict(restore, result="pass", proof="query 2"))
            self.log.record(self.release, restored, self.publish)
            self.assertIsNone(self.log.pending())
            self.assertFalse(self.log.begin(self.intent))
            self.assertTrue(self.log.begin(retry))
            with self.assertRaises(iso.Blocked):
                self.log.record(self.release, self.success, self.fail)
            receipt = dict(self.success, operationId="op2", attempt="op2", commit=retry["commit"])
            self.log.record(retry["releaseId"], receipt, self.publish)
        first, last = self.log.history()
        self.assertEqual(first["history"], [failed, dict(failed, recovery=restore), restored])
        self.assertEqual(first["outcome"]["status"], "failed")
        self.assertEqual(last["outcome"], receipt)

    def test_one_failed_smoke_fails_whole_release(self):
        with self.log.locked(self.members):
            self.log.begin(self.intent)
            partial = dict(self.success, smoke={"a": "failed", "b": "pass"})
            self.log.record(self.release, partial, self.publish)
            self.assertEqual(self.log.pending(), self.intent)
            for path in self.members:
                self.assertEqual(iso.load(path / "gates.json")["delivery"]["status"], "failed")
            with self.assertRaises(iso.Blocked):
                self.log.record(self.release, self.success, self.fail)
            with self.assertRaises(iso.Blocked):
                self.log.begin(dict(self.intent, operationId="again"))

    def test_each_replace_boundary(self):
        # Intent, common receipt, A, B, completion. Simulate a crash immediately
        # after each atomic rename, including loss of the caller's response.
        save = iso.save
        for boundary in range(1, 6):
            with self.subTest(boundary=boundary):
                op = str(boundary)
                intent = dict(self.intent, operationId=op)
                result = dict(self.success, operationId=op, attempt=op)
                remaining = boundary

                def crash(*args, **kwargs):
                    nonlocal remaining
                    save(*args, **kwargs)
                    remaining -= 1
                    if not remaining:
                        raise OSError("lost response after rename")

                with self.log.locked(self.members), mock.patch.object(iso, "save", crash):
                    with self.assertRaises(OSError):
                        self.log.begin(intent)
                        self.log.record(self.release, result, self.publish)
                log = self.reopen()
                with log.locked(self.members):
                    self.assertFalse(log.begin(intent))
                    log.record(self.release, result, self.publish)
                    self.assertIsNone(log.pending())
                    for member in self.members:
                        self.assertEqual(iso.load(member/"gates.json")["delivery"], result)
                    self.assertEqual(len(log.history()), boundary)

    def test_target_identity_and_contention(self):
        self.assertEqual(self.log.history(), [])
        self.assertFalse(self.log.folder.exists())
        self.assertEqual(self.log.folder, self.common/"devflow-releases"/hashlib.sha256(b"prod").hexdigest())
        storage = self.common/"devflow-isolation"
        storage.mkdir()
        for locked in (self.common, storage, *self.members):
            with iso.lock(locked), self.assertRaises(iso.Blocked), self.log.locked(self.members):
                self.fail("release locked during another write")
        with self.log.locked(self.members[::-1]):
            self.log.begin(self.intent)
            with self.assertRaises(iso.Blocked), self.reopen().locked(self.members):
                self.fail("concurrent intent permitted")
        other = Ledger(iso, self.common, "another")
        with other.locked(self.members):
            other.begin(dict(self.intent, targetId="another"))
            outcome = dict(operationId="op1", status="not-executed", proof="CAS refused")
            other.record(self.release, outcome, self.fail)
        self.assertIsNone(other.pending())
        self.assertEqual(self.log.pending(), self.intent)

    def test_invalid_results_cannot_close_attempt(self):
        with self.log.locked(self.members):
            self.log.begin(self.intent)
            for patch in (dict(attempt="op2"), dict(commit="a"*40),
                          dict(artifact="1"*64), dict(targetId="wrong"),
                          dict(smoke={"a": "pass"}), dict(smoke={"a": "pass", "b": "untested"}),
                          dict(status="merged"), dict(receipt=""), dict(proof=" ")):
                with self.subTest(patch=patch), self.assertRaises((ValueError, iso.Blocked)):
                    self.log.record(self.release, dict(self.success, **patch), self.fail)
            with self.assertRaises(iso.Blocked):
                self.log.record("e"*64, self.success, self.fail)
            self.assertEqual(self.log.pending(), self.intent)

    def test_merge_never_counts_as_production(self):
        with self.log.locked(self.members):
            self.log.begin(dict(self.intent, op="merge", artifact=None))
            with self.assertRaises(iso.Blocked):
                self.log.record(self.release, self.success, self.fail)
            merged = dict(operationId="op1", status="merged", proof="remote branch", commit="e"*40)
            self.log.record(self.release, merged, self.publish)
            self.assertIsNone(self.log.pending())
            self.assertEqual(self.log.get("op1")["outcome"], merged)

    def test_no_writes_through_links_or_unlocked_changes(self):
        with self.log.locked(self.members[:1]):
            self.log.begin(self.intent)
            for parent in (self.members[1], self.common):
                with self.subTest(parent=parent), self.assertRaises(iso.Blocked):
                    self.log.record(self.release, self.success,
                                    lambda *_: {parent/"attempt.json": {}})
                self.assertFalse((parent/"attempt.json").exists())
            folder = self.members[0] / "releases"
            folder.symlink_to(self.common)
            with self.assertRaises(iso.Blocked):
                self.log.record(self.release, self.success, lambda *_: {folder/"attempt.json": {}})
            self.assertFalse((self.common/"attempt.json").exists())

    def test_user_edit_while_planning_is_preserved(self):
        file = self.members[0]/"gates.json"
        iso.save(file, {"change": "a"})

        def concurrent(intent, outcome):
            updates = self.publish(intent, outcome)
            file.write_text('{"change": "a", "approval": "revoked"}')
            return updates

        with self.log.locked(self.members):
            self.log.begin(self.intent)
            with self.assertRaises(iso.Blocked):
                self.log.record(self.release, self.success, concurrent)
            self.assertEqual(iso.load(file)["approval"], "revoked")
            self.assertEqual(self.log.pending(), self.intent)
