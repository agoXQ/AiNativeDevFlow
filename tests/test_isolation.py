import hashlib
import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
from worktree_fixture import persistent_directory
import unittest

HOME = Path(__file__).resolve().parents[1]
SCRIPT = HOME / "scripts/devflow.py"


def git(root, *args):
    return subprocess.check_output(["git", "-C", root, "-c", "user.name=Test",
        "-c", "user.email=test@example.org", "-c", "commit.gpgsign=false", *args], text=True).strip()


def commit(root, message):
    git(root, "add", ".")
    git(root, "commit", "-qm", message)
    return git(root, "rev-parse", "HEAD")


class Parallel(unittest.TestCase):
    def setUp(self):
        tmp = persistent_directory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.repo = self.tmp / "service"
        self.a, self.b = self.tmp / "a", self.tmp / "b"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        shutil.copytree(HOME / ".agents", self.repo / ".agents")
        (self.repo / "app").write_text("base")
        (self.repo / ".gitignore").write_text("out\n")
        self.base = commit(self.repo, "base")
        self.changes = self.repo / "openspec/changes"
        for key in ("a", "b"):
            folder = self.changes / key
            folder.mkdir(parents=True)
            (folder / "review.md").write_text("fixture decision")
        self.folder = self.changes / "a"
        self.state = self.folder / "isolation.json"

    def cli(self, cmd, action, *extra, key="a", root=None, code=0):
        p = subprocess.run([sys.executable, "-B", SCRIPT, cmd, "--action", action,
            "--change", key, "--root", root or self.repo, "--change-root", self.changes.parents[1],
            "--json", *extra], text=True, capture_output=True)
        self.assertIn(p.returncode, (code,) if isinstance(code, int) else code, p.stdout+p.stderr)
        return json.loads(p.stdout)

    def start(self, key="a", path=None, code=0):
        return self.cli("workspace", "start", "--path", path or self.tmp/key,
                        "--base", self.base, key=key, code=code)

    def test_start(self):
        (self.repo/"app").write_text("untouched")
        git(self.repo, "add", "app")
        before = git(self.repo, "write-tree")
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.start(code=(0, 3)), range(2)))
        self.assertTrue(any(x.get("path") == str(self.a) for x in results))
        self.assertEqual(self.start()["generation"], 1)
        self.start("b", self.a, 3)
        self.start("b", self.a/"nested", 3)
        self.start("b")
        for path in (self.a, self.b):
            self.assertEqual((path/"app").read_text(), "base")
            (path/"app").write_text(path.name)
        self.assertEqual((self.a/"app").read_text(), "a")
        self.assertEqual((self.repo/"app").read_text(), "untouched")
        self.assertEqual(before, git(self.repo, "write-tree"))

    def test_resume(self):
        binding = self.start()
        self.assertEqual(self.cli("workspace", "status"), binding)
        self.start("b")
        self.cli("workspace", "status", root=self.b, code=3)
        (self.a/"app").write_text("progress")
        git(self.a, "switch", "-qc", "wrong")
        self.cli("workspace", "status", code=3)
        git(self.a, "switch", "-q", binding["branch"])
        pending = self.repo/".git/devflow-isolation/a.pending"
        pending.touch()
        self.cli("workspace", "status", code=3)
        pending.unlink()
        opts = ("--path", self.tmp/"next", "--generation", "1", "--reason", "fixture decision",
                "--base", self.base)
        self.cli("workspace", "replace", *opts, "--reason", "unknown", code=3)
        for _ in range(2):
            self.assertEqual(self.cli("workspace", "replace", *opts)["generation"], 2)
        self.assertEqual((self.a/"app").read_text(), "progress")
        (self.tmp/"next").rename(self.tmp/"lost")
        self.cli("workspace", "status", code=3)


    def develop(self):
        self.start()
        self.start("b")
        (self.a/"app").write_text("only-A")
        (self.b/"b-file").write_text("only-B")
        self.head = commit(self.a, "A")
        self.other = commit(self.b, "B")

    def inspect(self, code=0):
        return self.cli("candidate", "inspect", root=self.a, code=code)

    def export(self, name, code=0):
        return self.cli("candidate", "export", "--commit", self.head, "--path", self.tmp/name,
                        root=self.a, code=code)

    def test_candidate(self):
        self.develop()
        c = self.inspect()
        self.assertEqual(c["commits"], [self.head])
        self.assertIn("+only-A", c["diff"])
        self.export("unreviewed", 3)
        (self.a/"dirty").touch()
        self.inspect(3)
        commit(self.a, "new")
        self.export("stale", 3)
        git(self.a, "merge", "--no-edit", self.other)
        self.assertIn("shared", str(self.inspect(3)))


    def review(self):
        c = self.inspect()
        with (self.folder/"review.md").open("a") as f:
            f.write(f"\nreviewed service 1 {self.head} {c['digest']} verified A\n")

    def test_snapshots(self):
        self.develop()
        self.review()
        (self.a/"out").write_text("old")
        (self.b/"out").write_text("B")
        for name in ("test", "build"):
            result = self.export(name)
            self.assertEqual(result["commit"], self.head)
            path = self.tmp/name
            self.assertEqual((path/"app").read_text(), "only-A")
            self.assertFalse((path/"out").exists())
            self.assertFalse((path/"b-file").exists())
            (path/"out").write_text(name)
        self.export("build", 3)
        self.assertEqual((self.tmp/"test/out").read_text(), "test")
        self.assertEqual(len(json.loads(self.state.read_text())["repos"]["service"]["exports"]), 2)


    def prepare(self):
        self.develop()
        self.review()
        self.export("test")
        self.export("build")
        artifact = self.tmp/"build/out"
        artifact.write_bytes((self.tmp/"build/app").read_bytes())
        self.delivery = dict(environment="prod", artifact=hashlib.sha256(artifact.read_bytes()).hexdigest(),
                             file="out", commit=self.head, base=self.base, testRun=1, buildRun=2,
                             testCommand="test app", buildCommand="cp app out", dependencyLock="none",
                             result="pass", attempt="first", guard="cas")
        (self.folder/"specs/a").mkdir(parents=True)
        for name in ["proposal.md", "prd.md", "specs/a/spec.md", "design.md", "coding.md",
                     "test-report.md", "release.md"]:
            (self.folder/name).write_text("AC-1")
        (self.folder/"tasks.md").write_text("- [x] 1.1 task")
        self.gates = dict(version=1, change="a", approvals=[], checks={"AC-1":"pass"},
                          tasks={"1.1":dict(red="assertion", green="pass", regression="pass",
                                            evidence="coding.md")}, deliveries={"service":self.delivery})

    def check(self, action, code=3, observed=None, root=None):
        (self.folder/"gates.json").write_text(json.dumps(self.gates))
        extra = [] if observed == "" else ["--observed-base", observed or self.base]
        return self.cli("check", action, *extra, root=root or self.a, code=code)

    def approve(self):
        for action in ("td", "coding", "prepare-release", "production"):
            result = self.check(action)
            self.assertEqual(result["missing"], [action])
            self.gates["approvals"].append(dict(action=action, scope=result["scopes"][action],
                repo="service", status="approved", date="2026-12-14", reference="fixture decision"))
        self.check("production", 0)

    def test_scopes(self):
        self.prepare()
        self.approve()
        self.check("coding", root=self.repo)
        (self.b/"app").write_text("other")
        (self.changes/"b/review.md").write_text("other decision")
        self.check("production", 0)
        self.delivery["environment"] = "staging"
        self.assertEqual(self.check("production")["missing"], ["production"])
        self.delivery["environment"] = "prod"
        (self.tmp/"build/out").write_text("tampered")
        self.assertIn("artifact", str(self.check("production")))
        (self.a/"app").write_text("edited")
        commit(self.a, "changed")
        self.check("prepare-release")

    def test_cross_repo(self):
        self.changes = self.tmp/"specs/openspec/changes"
        self.changes.parent.mkdir(parents=True)
        (self.repo/"openspec/changes").rename(self.changes)
        self.folder = self.changes/"a"
        self.state = self.folder/"isolation.json"
        self.prepare()
        self.approve()
        self.check("test", root=self.b)


    def test_baseline(self):
        self.prepare()
        self.approve()
        for action in ("prepare-release", "production"):
            self.assertIn("baseline", str(self.check(action, observed="")))
            self.assertIn("baseline", str(self.check(action, observed=self.other)))
        self.delivery.pop("guard")
        self.assertIn("guard", str(self.check("production")))
        self.delivery["guard"] = "cas"
        self.check("production", 0)
        # Fake deployment API performs the comparison inside its update.
        target = {"version": self.other}
        if target["version"] == self.delivery["base"]:
            target["version"] = self.head
        self.assertEqual(target["version"], self.other)
        self.delivery["base"] = self.other
        self.check("production", observed=self.other)


    def test_archive(self):
        self.prepare()
        self.approve()
        before = git(self.b, "rev-parse", "HEAD")
        (self.b/"app").write_text("working")
        self.delivery.update(status="success", smoke="pass")
        self.check("archive")
        state = json.loads(self.state.read_text())
        attempts = state["repos"]["service"]["attempts"]
        failed = dict(self.delivery, smoke="failed", receipt="failure", recovery="authorized rollback")
        attempts.append(failed)
        self.state.write_text(json.dumps(state))
        self.check("archive")
        self.check("production")
        self.delivery["attempt"] = "second"
        scope = self.check("production")["scopes"]["production"]
        self.gates["approvals"].append(dict(self.gates["approvals"][-1], scope=scope))
        self.check("production", 0)
        self.delivery["receipt"] = "simulated deployment 2"
        attempts.extend([dict(self.delivery), dict(self.delivery)])
        self.state.write_text(json.dumps(state))
        self.check("archive", 0)
        attempts.append(failed)
        self.state.write_text(json.dumps(state))
        self.check("archive")
        attempts.pop()
        self.state.write_text(json.dumps(state))
        self.cli("check", "archive", "--seal", root=self.a)
        archived = self.changes/"archive/2026-12-14-a"
        archived.parent.mkdir()
        args = ("workspace", "release", "--path", archived)
        self.cli(*args, code=3)
        self.folder.rename(archived)
        self.cli(*args)
        self.cli(*args)
        self.assertTrue(self.a.is_dir())
        self.assertEqual(git(self.b, "rev-parse", "HEAD"), before)
        self.assertEqual((self.b/"app").read_text(), "working")
        self.cli("workspace", "status", key="b")


    def test_guidance(self):
        for name in ["AGENTS.md", "FLOW.md", "review-template.md"] + [
                f".agents/skills/devflow-{stage}/SKILL.md" for stage in ("coding","test","deploy")]:
            with self.subTest(name=name):
                self.assertIn("isolation.json", (HOME/name).read_text())


    def test_edges(self):
        self.develop()
        self.review()
        self.export("test")
        with self.subTest("nested export in another change"):
            (self.b/"app").write_text("only-B")
            head = commit(self.b, "more")
            c = self.cli("candidate", "inspect", root=self.b, key="b")
            with (self.changes/"b/review.md").open("a") as f:
                f.write(f"\nreviewed service 1 {head} {c['digest']} verified B\n")
            self.cli("candidate", "export", "--commit", head, "--path", self.tmp/"test/sub",
                     root=self.b, key="b", code=3)
        with self.subTest("malformed"):
            self.state.write_text('{"version":1,"change":"a","repos":{"service":{}}}')
            self.cli("workspace", "status", code=2)

    def test_documentation(self):
        self.prepare()
        self.delivery.clear()
        self.delivery.update(commit=self.head, environment="documentation", artifact="guide",
                             status="success", smoke="pass")
        for action in ("td", "coding", "prepare-release"):
            result = self.check(action, observed="")
            self.gates["approvals"].append(dict(action=action, scope=result["scopes"][action],
                repo="service", status="approved", date="2026-12-14", reference="fixture decision"))
        self.check("archive", observed="")
        self.delivery["reason"] = "docs only"
        self.check("production")
        self.check("archive", 0, observed="")


    def test_rebase_after_delivery(self):
        self.prepare()
        self.approve()
        self.check("production", observed=self.other)
        next_path = self.tmp/"on-new-base"
        self.cli("workspace", "replace", "--generation", "1", "--path", next_path,
                 "--base", self.other, "--reason", "fixture decision")
        git(next_path, "cherry-pick", self.head)
        self.assertEqual((next_path/"b-file").read_text(), "only-B")
        self.assertEqual((next_path/"app").read_text(), "only-A")
        current = self.cli("candidate", "inspect", root=next_path)
        self.assertNotIn("only-B", current["diff"])
        with (self.folder/"review.md").open("a") as f:
            f.write(f"\nreviewed service 2 {current['commit']} {current['digest']} verified\n")
        self.delivery.update(base=self.other, commit=current["commit"])
        self.assertIn("separate verified", str(self.check("prepare-release", root=next_path,
                                                        observed=self.other)))
        self.check("coding", root=self.a)
