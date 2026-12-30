"""Release line tests. All Git refs and execution receipts are local fixtures."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import shutil
import subprocess
import sys
from worktree_fixture import persistent_directory
import unittest
from unittest.mock import patch

HOME = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HOME))
from scripts import devflow as flow


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, *args], text=True).strip()


def write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False))


def read(path):
    return json.loads(path.read_text())


class Release(unittest.TestCase):
    def setUp(self, *, bound=True):
        tmp = persistent_directory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "service"
        self.repo.mkdir()
        self.spec = self.tmp / "spec"
        self.changes = self.spec / "openspec/changes"
        self.target = dict(repoId="team/service", repo="service", ref="refs/heads/main",
                           environment="prod", targetId="prod/service", trigger="manual")
        git(self.repo, "init", "-q", "-b", "main")
        git(self.repo, "config", "user.name", "Test")
        git(self.repo, "config", "user.email", "test@example.org")
        git(self.repo, "config", "commit.gpgsign", "false")
        shutil.copytree(HOME / ".agents", self.repo / ".agents")
        self.base = self.commit(self.repo, "app", "base")
        self.paths = {}
        self.data = dict(version=1, target=self.target, observed=dict(
            main=self.base, base=self.base, revision="p0", mainProof="branch:0",
            baseProof="environment:0"), associations=[], dependencies=[])
        self.rid = None
        self.key = "a"
        self.add_source("a", bound=bound)

    def commit(self, path, name, body):
        (path / name).write_text(body)
        git(path, "add", ".")
        git(path, "commit", "-qm", name)
        return git(path, "rev-parse", "HEAD")

    def cli(self, command, action, *params, key=None, root=None, code=0):
        key = key or self.key
        args = ["devflow", command, "--action", action, "--change", key,
                "--root", str(root or self.paths[key]), "--change-root", str(self.spec),
                "--json", *map(str, params)]
        out = io.StringIO()
        with patch.object(sys, "argv", args), contextlib.redirect_stdout(out):
            try:
                result = flow.main()
            except SystemExit as exc:
                result = exc.code
        self.assertEqual(result, code, f"{command} {action}: {out.getvalue()}")
        return json.loads(out.getvalue())

    def run_action(self, action, code=0, path=None, cmd="release", data=None):
        payload = self.data if data is None else data
        filename = self.tmp / "input.json"
        write(filename, payload)
        options = ["--input", filename]
        if self.rid and action not in ("status", "plan", "stage", "freeze"):
            options += ["--release", self.rid]
        if path:
            options += ["--path", path]
        if cmd == "check":
            options += ["--observed-base", payload["observed"]["base"]]
        return self.cli(cmd, action, *options, code=code)

    def add_source(self, key, name=None, bound=True):
        self.key = key
        path = self.paths[key] = self.tmp / key
        folder = self.changes / key
        (folder / "specs/item").mkdir(parents=True)
        for file in ("proposal.md", "prd.md", "specs/item/spec.md", "design.md",
                     "coding.md", "test-report.md", "release.md", "review.md"):
            (folder/file).write_text("AC-1 fixture decision\n")
        (folder/"tasks.md").write_text("- [x] 1.1 feature")
        write(folder/"releases/targets.json", dict(version=1, targets=[self.target]))
        if bound:
            self.cli("workspace", "start", "--base", self.base, "--path", path, root=self.repo)
        else:
            path = self.paths[key] = self.repo
            git(path, "switch", "-q", "-c", "dev")
        head = self.commit(path, name or key, key)
        if bound:
            c = self.cli("candidate", "inspect")
        else:
            diff = subprocess.check_output(["git", "-C", path, "diff", "--binary",
                                            "--full-index", self.base, head])
            c = {"digest": hashlib.sha256(diff).hexdigest()}
        with (folder/"review.md").open("a") as f:
            f.write(f"reviewed service 1 {head} {c['digest']} source proof\n")
        self.data["source"] = dict(change=key, base=self.base, commit=head, diff=c["digest"],
                                   generation=1, review="source proof")
        if not bound:
            self.data["source"].pop("generation")
        g = dict(version=1, change=key, approvals=[], tasks={"1.1":dict(
            red="assertion", green="pass", regression="pass", evidence="coding.md")},
            checks={"AC-1":"pass"}, deliveries={})
        for action in ("td", "coding"):
            write(folder/"gates.json", g)
            scope = self.cli("check", action, code=3)["scopes"][action]
            g["approvals"].append(dict(action=action, scope=scope, status="approved",
                                       reference="fixture decision", date="2026-12-29"))
        write(folder/"gates.json", g)
        self.rid = None

    def test_required_protocol(self):
        self.assertEqual(flow.RETAINED_PROTOCOL, "retained-v2")
        refused = self.cli("check", "prepare-release", code=3)
        self.assertIn("release", str(refused["missing"]))
        selected = dict(home=self.paths["a"], primary=self.repo, view=None, binding=None,
                        lock=dict(commit="1"*40, profile="retained-v1", entries={}))
        with patch.object(flow.installer, "select_profile", return_value=selected):
            result = self.run_action("plan", 3)
            self.assertIn("migrate", str(result["missing"]))

    def test_plan(self):
        moved = self.commit(self.repo, "b", "already live")
        self.data["observed"].update(main=moved, base=moved)
        before = flow.isolation_module().evidence(self.changes / "a")
        result = self.run_action("plan")
        self.assertEqual(result["members"], ["a"])
        self.assertEqual(result["state"], "planned")
        self.assertEqual(result["next"], "stage")
        self.assertFalse((self.repo/".git/devflow-releases").exists())
        self.assertEqual(flow.isolation_module().evidence(self.changes / "a"), before)
        self.assertEqual(read(self.changes/"a/isolation.json")["repos"]["service"]["history"][0]["base"], self.base)
        (self.paths["a"]/"dirty").touch()
        self.run_action("plan", 3)

    def stage(self, path=None):
        self.data["plan"] = self.run_action("plan")["plan"]
        self.integration = path or self.tmp/("integrate-"+self.key)
        return self.run_action("stage", path=self.integration)

    def freeze(self):
        self.data["resolution"] = dict(status="compatible", proof="review AC-1, previous behavior")
        result = self.run_action("freeze")
        self.rid = result["releaseId"]
        self.h = result["commit"]
        return result

    def test_conflict(self):
        main = self.commit(self.repo, "a", "filter")
        self.data["observed"].update(main=main, base=main)
        self.assertEqual(self.stage()["conflicts"], ["a"])
        self.data["resolution"] = dict(status="compatible", proof="not enough")
        self.run_action("freeze", 3)
        (self.integration/"a").write_text("filter and sort")
        git(self.integration, "add", "a")
        for status in ("uncertain", "incompatible"):
            self.data["resolution"]["status"] = status
            self.run_action("freeze", 3)
        frozen = self.freeze()
        self.assertEqual(frozen["members"], ["a"])
        self.assertEqual(self.run_action("freeze")["commit"], self.h)
        self.assertEqual(git(self.repo, "show", self.h+":a"), "filter and sort")
        self.assertEqual(git(self.repo, "rev-parse", "HEAD"), main)
        self.assertEqual((self.paths["a"]/"a").read_text(), "a")

    def test_attribution(self):
        m = self.commit(self.repo, "extra", "unknown")
        self.data["observed"]["main"] = m
        self.assertIn(m, str(self.run_action("plan", 3)))
        self.data["associations"] = [dict(commit=m, change="b", proof="partial",
                                          disposition="uncertain")]
        self.run_action("plan", 3)
        git(self.repo, "revert", "--no-edit", m)
        m2 = git(self.repo, "rev-parse", "HEAD")
        self.data["observed"]["main"] = m2
        self.data["associations"][0]["disposition"] = "revoked"
        self.data["associations"].append(dict(commit=m2, change="b", proof="reverted",
                                              disposition="revoked"))
        self.data["dependencies"] = [dict(change="a", requires="b",
                                         mode="same-release", proof="api")]
        self.run_action("plan", 3)
        self.data["dependencies"][0]["mode"] = "present"
        self.assertEqual(self.run_action("plan")["members"], ["a"])
        self.data["associations"][0]["proof"] = "reverted"
        self.data["observed"]["main"] = m
        self.data["associations"].pop()
        self.run_action("plan", 3)

    def prepare(self):
        self.stage()
        frozen = self.freeze()
        self.members = frozen["members"]
        self.testdir = self.tmp/("test-"+self.key)
        self.build = self.tmp/("build-"+self.key)
        runs = {}
        for purpose, dest in (("test", self.testdir), ("build", self.build)):
            output = self.run_action("export", path=dest, data=dict(
                version=1, target=self.target, purpose=purpose))
            self.assertEqual(output["commit"], self.h)
            self.assertEqual(output["tree"], frozen["manifest"]["tree"])
            runs[purpose] = output["run"]
        self.assertNotEqual(runs["test"], runs["build"])
        self.artifact = self.build/"output"
        self.artifact.write_bytes(b"".join((self.build/k).read_bytes() for k in self.members))
        self.data["verification"] = dict(testRun=runs["test"], buildRun=runs["build"],
            testCommand="unit", buildCommand="build", dependencyLock="none", result="pass",
            log="run:test", report="test-report.md",
            checks={k:{"AC-1":"pass"} for k in self.members})
        self.data["execution"] = dict(op="merge", operationId="merge-"+self.key,
                                      permission="branch review")

    def gate(self, action="prepare-release", code=3):
        return self.run_action(action, code, cmd="check")

    def approve(self, action="prepare-release", only=None):
        result = self.gate(action)
        self.assertIn("memberScopes", result)
        for key in only or self.members:
            index = self.changes/key/"gates.json"
            gates = read(index)
            gates["approvals"].append(dict(action=action, status="approved", repo="service",
                date="2026-12-29", reference="fixture decision", targetId=self.target["targetId"],
                scope=result["memberScopes"][key][action], group=result["groups"][action]))
            write(index, gates)
        if not only:
            self.gate(action, 0)

    def test_export_validation(self):
        self.prepare()
        verification = self.data["verification"]
        test, build = verification["testRun"], verification["buildRun"]
        verification.update(testRun=build, buildRun=test)
        self.assertIn("run", str(self.gate()["missing"]))
        verification.update(testRun=test, buildRun=build)
        for result in ("untested", "blocked", "failed"):
            verification["checks"]["a"]["AC-1"] = result
            self.assertIn("checks", str(self.gate()["missing"]))
        verification["checks"]["a"]["AC-1"] = "pass"
        self.assertEqual((self.testdir/"a").read_text(), "a")
        self.assertFalse((self.testdir/"output").exists())
        self.run_action("export", 3, self.testdir/"nested",
                        data=dict(version=1, target=self.target, purpose="test"))

    def test_decision(self):
        self.prepare()
        self.approve()
        (self.changes/"a/test-report.md").write_text("changed")
        self.assertIn("prepare-release", str(self.gate()["missing"]))
        (self.changes/"a/test-report.md").write_text("AC-1 fixture decision\n")
        self.gate(code=0)
        index = self.changes/"a/gates.json"
        g = read(index)
        g["approvals"].append(dict(g["approvals"][-1], status="revoked"))
        write(index, g)
        self.gate()
        self.assertNotIn("production", self.gate()["scopes"])

    def record(self, status, action="record", code=0, **extra):
        opid = self.data["execution"]["operationId"]
        outcome = dict(operationId=opid, status=status, proof="platform-query")
        outcome.update(extra)
        return self.run_action(action, code, data=dict(version=1, target=self.target,
                                                      outcome=outcome))

    def merge(self):
        self.approve()
        begun = self.run_action("begin")
        self.assertEqual(begun["state"], "ready")
        git(self.repo, "merge", "--ff-only", "-q", self.h)
        self.data["observed"]["main"] = self.h
        self.assertEqual(self.record("merged", commit=self.h)["state"], "merged")

    def production(self, operation="deploy", attempt="prod-1"):
        obs = self.data["observed"]
        self.data["execution"] = dict(op=operation, operationId=attempt, permission="allowed",
            attempt=attempt, expectedBase=obs["base"], expectedRevision=obs["revision"],
            guard="cas", file="output", artifact=hashlib.sha256(self.artifact.read_bytes()).hexdigest(),
            backup="snapshot-5", rollback="restore snapshot-5")

    def test_merge(self):
        self.prepare()
        self.approve()
        self.data["execution"]["permission"] = ""
        self.run_action("begin", 3)
        self.data["execution"]["permission"] = "branch review"
        first = self.run_action("begin")
        self.assertEqual(first["state"], "ready")
        self.assertEqual(self.run_action("begin")["next"], "query")
        git(self.repo, "merge", "--ff-only", "-q", self.h)
        self.record("merged", commit=self.h)
        self.data.update(source=None)
        self.data["observed"]["main"] = self.h
        self.assertEqual(self.run_action("plan")["next"], "freeze")
        self.data["plan"] = self.run_action("plan")["plan"]
        old = self.rid
        self.freeze()
        self.assertEqual(self.rid, old)
        self.production()
        self.approve("production")
        self.artifact.write_text("replacement")
        self.assertIn("artifact", str(self.gate("production")["missing"]))

    def test_guard(self):
        self.target["trigger"] = "on-merge"
        write(self.changes/"a/releases/targets.json", dict(version=1, targets=[self.target]))
        self.prepare()
        self.approve()
        self.run_action("begin", 3)
        self.production("merge-deploy")
        self.run_action("begin", 3)
        self.approve("production")
        self.data["observed"]["revision"] = "returned-to-P"
        self.run_action("begin", 3)
        self.data["observed"]["revision"] = "p0"
        self.data["observed"]["main"] = self.commit(self.repo, "race", "ahead")
        self.run_action("begin", 3)
        self.data["observed"]["main"] = self.base
        self.data["execution"]["guard"] = "none"
        self.gate("production")
        self.data["execution"]["guard"] = "cas"
        self.assertEqual(self.run_action("begin")["state"], "ready")
        self.assertEqual(self.run_action("begin")["next"], "query")

    def success(self, action="record", code=0):
        e = self.data["execution"]
        return self.record("success", action=action, code=code, targetId=self.target["targetId"],
                           attempt=e["attempt"], artifact=e["artifact"], commit=self.h,
                           receipt="deploy/1", smoke={k:"pass" for k in self.members})

    def test_archive(self):
        self.prepare()
        self.merge()
        self.production()
        self.approve("production")
        self.run_action("begin")
        self.success()
        self.assertTrue(self.cli("check", "archive", "--seal")["allSealed"])
        archive_dir = self.changes/"a/releases"
        write(archive_dir/"targets.json", dict(version=1, targets=[
            self.target,dict(self.target, targetId="prod/extra", repo="extra")]))
        self.cli("check", "archive", code=3)
        write(archive_dir/"targets.json", dict(version=1, targets=[self.target]))
        receipt = next(p for p in archive_dir.rglob("*.receipt.json")
                       if read(p)["outcome"]["status"] == "success")
        packet = read(receipt)
        packet["outcome"]["receipt"] = "bogus"
        write(receipt, packet)
        self.cli("check", "archive", code=3)

    def test_later_delivery(self):
        self.prepare()
        self.merge()
        first = self.h
        self.add_source("c")
        c_gates = (self.changes/"c/gates.json").read_bytes()
        (self.paths["c"]/"draft").write_text("unmerged C")
        self.add_source("b")
        self.prepare()
        self.assertEqual(self.members, ["a", "b"])
        self.assertEqual(self.artifact.read_bytes(), b"ab")
        self.approve(only=["b"])
        self.assertEqual(self.gate()["missing"], ["a: prepare-release"])
        self.approve(only=["a"])
        self.gate(code=0)
        self.run_action("begin")
        self.record("merged", commit=self.h)
        self.data["observed"]["main"] = self.h
        self.production()
        self.approve("production")
        self.run_action("begin")
        self.assertEqual(self.record("unknown", code=3)["next"], "query")
        self.run_action("plan", 3)
        self.success("recover")
        self.success("recover")
        self.assertEqual(self.cli("check", "archive", "--seal", key="a")["allSealed"], True)
        archived = self.changes/"archive/2026-12-29-a"
        archived.parent.mkdir()
        (self.changes/"a").rename(archived)
        self.cli("workspace", "release", "--path", archived, key="a", root=self.repo)
        self.assertTrue(self.cli("check", "archive", "--seal")["allSealed"])
        self.data.update(source=None)
        self.data["observed"]["base"] = self.h
        delivered = self.run_action("plan")
        self.assertEqual(delivered["state"], "delivered")
        self.assertEqual(delivered["receipt"], "deploy/1")
        self.assertNotEqual(first, self.h)
        self.assertEqual((self.changes/"c/gates.json").read_bytes(), c_gates)
        self.assertEqual((self.paths["c"]/"draft").read_text(), "unmerged C")

    def test_status_and_unknown(self):
        self.prepare()
        self.merge()
        data = {k:self.data[k] for k in ("version","target","observed")}
        status = self.run_action("status", data=data)
        self.assertEqual(status["state"], "merged")
        self.assertEqual(status["members"], ["a"])
        self.production()
        self.approve("production")
        self.run_action("begin")
        outcome = self.record("unknown", code=3)
        self.assertFalse(outcome["allowed"])
        self.assertEqual(self.run_action("status", data=data)["next"], "query")
        self.run_action("plan", 3)
        self.success("recover")
        data["observed"]["base"] = self.h
        self.assertEqual(self.run_action("status", data=data)["state"], "delivered")

    def test_partial_reversal(self):
        first = self.commit(self.repo, "ab", "retained by mistake")
        second = self.commit(self.repo, "ab", "retained by mistake\nmore")
        self.data["observed"]["main"] = second
        self.data["associations"] = [
            dict(change="x", commit=first, proof="maybe", disposition="revoked"),
            dict(change="a", commit=second, proof="next", disposition="included")]
        self.run_action("plan", 3)

    def test_reverted_pending_member_requires_reconciliation(self):
        self.prepare()
        self.merge()
        first = self.h
        git(self.repo, "revert", "-m", "1", "--no-edit", first)
        undo = git(self.repo, "rev-parse", "HEAD")
        self.data["observed"]["main"] = undo
        self.add_source("b")
        revoked = dict(change="a", commit=undo, disposition="revoked", proof="A removed")
        self.data["associations"] = [revoked]
        for action in ("plan", "status"):
            self.assertIn(first, str(self.run_action(action, 3)["missing"]))
        self.data["associations"].append(dict(revoked, commit=first))
        self.prepare()
        self.assertEqual(self.members, ["b"])
        self.assertFalse((self.build/"a").exists())
        self.assertFalse(read(self.changes/"a/gates.json")["deliveries"])

    def test_integration_dropping_pending_member(self):
        self.prepare()
        self.merge()
        self.add_source("b")
        self.stage()
        git(self.integration, "rm", "-q", "a")
        raw = subprocess.check_output(["git", "-C", self.integration, "diff",
            "--no-ext-diff", "--no-textconv", "--binary", "--full-index", "--cached", self.h])
        self.data["resolution"] = dict(status="compatible", proof="B changes reviewed",
                                       diff=hashlib.sha256(raw).hexdigest())
        self.run_action("freeze", 3)
        self.assertEqual(git(self.integration, "rev-parse", "HEAD"), self.h)

    def test_changed_main_cannot_approve_old_candidate(self):
        self.prepare()
        self.approve()
        self.data["observed"]["main"] = self.commit(self.repo, "new", "C")
        self.assertEqual(self.gate()["next"], "plan")

    def test_removed_required_target(self):
        declaration = self.changes/"a/releases/targets.json"
        write(declaration, dict(version=1, targets=[
            self.target, dict(self.target, targetId="prod/secondary")]))
        self.prepare()
        self.merge()
        self.production()
        self.approve("production")
        self.run_action("begin")
        self.success()
        self.cli("check", "archive", code=3)
        write(declaration, dict(version=1, targets=[self.target]))
        self.cli("check", "archive", "--seal", code=3)

    def test_invalid_release_input(self):
        self.run_action("plan", 2, data=dict(self.data, members=["b"]))
        self.run_action("plan", 2, data=dict(self.data, target=None))
        self.run_action("plan", 2, data=dict(self.data, associations={}))
        self.run_action("plan", 2, path=self.tmp/"unused")

    def test_unattributed_paths(self):
        self.data["observed"]["main"] = self.commit(self.repo, "mystery", "unknown")
        self.assertIn("mystery", str(self.run_action("plan", 3)["missing"]))

    def test_unverified_rollback(self):
        self.prepare()
        self.merge()
        self.production()
        self.approve("production")
        self.run_action("begin")
        self.success()
        self.data.update(source=None)
        self.data["observed"].update(revision="back-to-p", base=self.base)
        self.run_action("plan", 3)
        self.production(attempt="prod-2")
        self.gate("production", code=3)
        self.assertNotIn("memberScopes", self.gate("production"))

    def test_dependencies_and_duplicate_origins(self):
        self.prepare()
        self.merge()
        self.add_source("b")
        self.data["dependencies"] = [
            dict(change="b", requires="a", mode="same-release", proof="migrate A first")]
        self.assertEqual(self.run_action("plan")["members"], ["a", "b"])
        self.data["dependencies"].append(
            dict(change="a", requires="b", mode="same-release", proof="cycle"))
        self.run_action("plan", 3)
        self.data["dependencies"].clear()
        entry = dict(change="a", commit=self.h, proof="first", disposition="included")
        self.data["associations"] = [entry, entry]
        self.run_action("plan", 3)

    def test_two_targets_same_repository(self):
        second = dict(self.target, environment="secondary", targetId="prod/secondary")
        write(self.changes/"a/releases/targets.json", dict(version=1, targets=[self.target, second]))
        self.prepare()
        self.merge()
        self.production()
        self.approve("production")
        self.run_action("begin")
        self.success()
        self.target = self.data["target"] = second
        self.data.update(source=None, associations=[
            dict(commit=self.h, change="a", proof="actual merge", disposition="included")])
        self.data["plan"] = self.run_action("plan")["plan"]
        self.freeze()
        for purpose in ("test", "build"):
            path = self.tmp/("secondary-"+purpose)
            row = self.run_action("export", path=path, data=dict(
                version=1, target=second, purpose=purpose))
            self.data["verification"][purpose+"Run"] = row["run"]
        self.artifact = path/"output"
        self.artifact.write_bytes(b"a")
        self.approve()
        self.production()
        self.approve("production")
        self.run_action("begin")
        self.success()
        self.assertTrue(self.cli("check", "archive", "--seal")["allSealed"])

    def test_squash_merge_uses_observed_commit(self):
        self.prepare()
        self.approve()
        self.run_action("begin")
        git(self.repo, "merge", "--squash", self.h)
        git(self.repo, "commit", "-qm", "squash A")
        actual = git(self.repo, "rev-parse", "HEAD")
        self.assertNotEqual(actual, self.h)
        self.assertEqual(self.record("merged", code=3, commit=actual)["next"], "plan")
        self.data["observed"]["main"] = actual
        self.production()
        self.assertEqual(self.gate("production")["next"], "plan")
        self.data["source"] = None
        self.run_action("plan", 3)
        self.data["associations"] = [dict(commit=actual, change="a", disposition="included",
                                          proof="matching squash diff and platform review")]
        original = self.rid
        self.data["plan"] = self.run_action("plan")["plan"]
        self.assertEqual(self.freeze()["commit"], actual)
        self.assertNotEqual(original, self.rid)
        self.gate()

    def test_previous_attempt_cannot_reauthorize(self):
        self.prepare()
        self.merge()
        self.production()
        self.approve("production")
        self.run_action("begin")
        self.record("unknown", code=3)
        self.production(attempt="prod-2")
        self.assertNotIn("memberScopes", self.gate("production"))
        self.run_action("begin", 3)

    def test_unavailable_candidate_cannot_be_frozen(self):
        self.data["plan"] = self.run_action("plan")["plan"]
        self.data["resolution"] = dict(status="compatible", proof="review")
        self.run_action("freeze", 3)
