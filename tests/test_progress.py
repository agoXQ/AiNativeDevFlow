"""Exercise progress protection in real, disposable Git worktrees."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import unittest
from unittest import mock
import yaml

from test_isolation import HOME, SCRIPT, commit, git
from worktree_fixture import persistent_directory


class Progress(unittest.TestCase):
    def setUp(self):
        tmp = persistent_directory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        # Never write checkpoints in the developer's own home directory.
        env = mock.patch.dict(os.environ, HOME=str(self.tmp),
                              PYTHONPATH=str(Path(yaml.__file__).resolve().parents[1]))
        env.start()
        self.addCleanup(env.stop)
        self.repo = self.tmp/"service"
        self.w = self.tmp/"work"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        shutil.copytree(HOME/".agents", self.repo/".agents")
        (self.repo/".gitignore").write_text("out\n")
        (self.repo/"app").write_text("base")
        (self.repo/"remove").write_text("base")
        self.base = commit(self.repo, "base")
        self.folder = self.repo/"openspec/changes/a"
        self.folder.mkdir(parents=True)
        self.review = self.folder/"review.md"
        self.review.write_text("fixture\n")
        self.binding = self.cli("start", "--base", self.base, "--path", self.w)
        (self.w/"app").write_text("reviewed")
        self.head = self.reviewed = commit(self.w, "reviewed")
        diff = subprocess.check_output(["git", "-C", self.w, "diff", "--no-ext-diff",
            "--no-textconv", "--binary", "--full-index", self.base, self.head])
        self.review.write_text(f"reviewed service 1 {self.head} {hashlib.sha256(diff).hexdigest()} checked\n")
        self.index = Path(git(self.w, "rev-parse", "--git-path", "index"))

    def cli(self, action, *args, code=0, root=None):
        p = subprocess.run([sys.executable, "-B", SCRIPT, "workspace", "--action", action,
            "--root", root or self.repo, "--change-root", self.repo, "--change", "a", "--json",
            *args], text=True, capture_output=True)
        self.assertIn(p.returncode, code if isinstance(code, tuple) else (code,), p.stdout+p.stderr)
        return json.loads(p.stdout)

    def edits(self):
        (self.w/"app").write_text("staged")
        git(self.w, "add", "app")
        (self.w/"app").write_bytes(b"work\x00bytes")
        (self.w/"new").write_text("new")
        (self.w/"new").chmod(0o751)

    def test_observe(self):
        (self.w/"app").write_text("later")
        self.head = commit(self.w, "later")
        self.edits()
        (self.w/"out").write_text("ignored")
        before = self.index.read_bytes()
        status = self.cli("status")
        self.assertIn("item", status)
        actual = status["item"]["progress"]
        self.assertEqual(actual["state"], "unprotected")
        self.assertEqual((actual["reviewed"], actual["head"]), (self.reviewed, self.head))
        self.assertEqual([actual[k] for k in ("staged","unstaged","untracked")], [1,1,1])
        self.assertIn("ignored", actual["uncovered"])
        self.assertEqual(before, self.index.read_bytes())
        self.assertFalse((self.tmp/".devflow/progress").exists())

    def protect(self, *paths, code=0):
        request = self.tmp/"protect.json"
        request.write_text(json.dumps(dict(version=1, paths=paths)))
        return self.cli("protect", "--generation", "1", "--commit", self.head,
                        "--input", request, root=self.w, code=code)

    def remove(self):
        # Only ever remove a disposable worktree in this test's private root.
        self.assertEqual(self.w.parent, self.tmp)
        git(self.repo, "worktree", "remove", "--force", self.w)

    def restore(self, plan=None, code=0, reason=None):
        args = (["--apply", plan] if plan else []) + (["--reason", reason] if reason else [])
        return self.cli("restore", "--generation", "1", *args, code=code)

    def test_protect(self):
        self.edits()
        git(self.w, "rm", "-q", "remove")
        before = self.index.read_bytes()
        item = self.protect("app", "new", "remove")["item"]
        self.assertEqual(item["progress"]["state"], "protected")
        self.assertEqual(self.index.read_bytes(), before)
        self.assertEqual(git(self.w, "show", ":app"), "staged")
        self.assertEqual((self.w/"app").read_bytes(), b"work\0bytes")
        self.assertEqual(git(self.w, "rev-parse", "HEAD"), self.head)
        p = self.tmp/".devflow/progress"
        self.assertTrue(p.is_dir())
        self.assertTrue(all(not (f.stat().st_mode & 0o077) for f in p.rglob("*")))
        (self.w/"new").write_text("after")
        self.assertEqual(self.cli("status")["item"]["progress"]["state"], "stale")

    def test_partial_and_private(self):
        self.edits()
        secret = "protect-no-copy-f3e72"
        for name in ("out", ".env", "other"):
            (self.w/name).write_text(secret)
        (self.w/"data").write_text("password=" + secret)
        (self.w/"link").symlink_to(self.w/"new")
        result = self.protect("app", "out", ".env", "data", "link", code=3)
        progress = result["item"]["progress"]
        self.assertEqual(progress["state"], "partial")
        self.assertTrue({"sensitive","ignored","unselected","unsupported"} <= set(progress["uncovered"]))
        self.assertNotIn(secret, json.dumps(result))
        for file in (self.tmp/".devflow/progress").rglob("*"):
            if file.is_file():
                self.assertNotIn(secret.encode(), file.read_bytes())
        self.protect("../service/app", code=2)
        self.protect(".git", code=2)
        self.assertEqual(progress["checkpoint"], self.cli("status")["item"]["progress"]["checkpoint"])

    def test_restore_layers(self):
        self.edits()
        git(self.w, "rm", "-q", "remove")
        self.protect("new", "app", "remove")
        primary_index = (self.repo/".git/index").read_bytes()
        saved = (self.folder/"isolation.json").read_bytes()
        self.remove()
        preview = self.restore()
        self.assertFalse(self.w.exists())
        restored = self.restore(preview["plan"], code=3)
        self.assertEqual(restored["item"]["progress"]["state"], "pending")
        self.assertEqual(git(self.w, "show", ":app"), "staged")
        self.assertEqual((self.w/"app").read_bytes(), b"work\0bytes")
        self.assertEqual((self.w/"new").stat().st_mode & 0o777, 0o751)
        self.assertFalse((self.w/"remove").exists())
        self.assertNotIn("remove", git(self.w, "ls-files").splitlines())
        self.assertEqual((self.repo/".git/index").read_bytes(), primary_index)
        self.assertEqual((self.folder/"isolation.json").read_bytes(), saved)
        (self.w/"app").write_text("new local edit")
        self.assertEqual(self.restore(preview["plan"], code=3)["event"], restored["event"])
        self.assertEqual((self.w/"app").read_text(), "new local edit")

    def test_gap_is_scoped_to_one_event(self):
        self.remove()
        plan = self.restore()["plan"]
        result = self.restore(plan, code=3)
        self.assertFalse(result["allowed"])
        self.cli("status", code=3)
        opts = ["--generation", "1", "--apply", result["gap"], "--reason", "accepted only this gap"]
        self.cli("acknowledge", *opts, code=3)
        self.review.write_text(self.review.read_text() + "accepted only this gap\n")
        for _ in range(2):
            self.cli("acknowledge", *opts)
        self.cli("status")
        self.remove()
        self.restore(plan, code=3)
        self.assertFalse(self.w.exists())
        other = self.restore()["plan"]
        self.assertNotEqual(other, plan)
        next_result = self.restore(other, code=3)
        self.assertNotEqual(next_result["gap"], result["gap"])
        self.cli("acknowledge", *opts, code=3)
        self.cli("status", code=3)

    def test_modified_branch_or_occupied_path(self):
        self.remove()
        plan = self.restore()["plan"]
        self.w.mkdir()
        (self.w/"other").write_text("do not replace")
        self.restore(plan,code=3)
        self.assertEqual((self.w/"other").read_text(),"do not replace")
        self.w.rename(self.tmp/"other")
        git(self.repo, "update-ref", "refs/heads/codex/a-1", self.base)
        self.restore(code=3)
        self.assertFalse(self.w.exists())

    def test_concurrent_restore(self):
        from concurrent.futures import ThreadPoolExecutor
        self.remove()
        plan = self.restore()["plan"]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda _: self.restore(plan, code=3), range(2)))
        retried = self.restore(plan,code=3)
        self.assertTrue(any(r.get("event") == retried["event"] for r in results))
        self.assertEqual(git(self.repo, "worktree", "list", "--porcelain").count("refs/heads/codex/a-1"), 1)

    def local_args(self, action, **kwargs):
        from types import SimpleNamespace
        from scripts import isolation as iso, progress
        args = SimpleNamespace(command="workspace", change="a", change_root=self.repo, generation=1,
                               action=action, apply=None, input=None, commit=None, reason=None)
        vars(args).update(kwargs)
        return iso, progress, args

    def test_checkpoint_write_failure(self):
        self.edits()
        prior = self.protect("app", "new")["item"]["progress"]
        iso, progress, args = self.local_args("protect",input=self.tmp/"protect.json", commit=self.head)
        with mock.patch.object(iso, "save", side_effect=OSError("disk full")):
            with self.assertRaisesRegex((OSError, iso.Blocked), "disk full|checkpoint"):
                iso.execute(args, self.w)
        self.assertEqual(self.cli("status")["item"]["progress"], prior)
        publish = progress._publish
        def edit(*args):
            checkpoint = publish(*args)
            (self.w/"app").write_text("concurrent")
            return checkpoint
        with mock.patch.object(progress, "_publish", edit):
            with self.assertRaises(iso.Blocked):
                iso.execute(args, self.w)
        info = self.cli("status")["item"]["progress"]
        self.assertEqual(info["checkpoint"],prior["checkpoint"])
        self.assertEqual(info["state"], "stale")
        self.assertEqual((self.w/"app").read_text(),"concurrent")

    def test_resume_interrupted_restore(self):
        self.edits()
        self.protect("app","new")
        self.remove()
        plan = self.restore()["plan"]
        iso, progress, args = self.local_args("restore",apply=plan)
        original = progress._apply_file
        def stop_after_write(*a):
            original(*a)
            raise KeyboardInterrupt
        with mock.patch.object(progress, "_apply_file", stop_after_write):
            with self.assertRaises(KeyboardInterrupt):
                iso.execute(args, self.repo)
        self.cli("status",code=3)
        self.assertEqual((self.w/"app").read_bytes(), b"work\0bytes")
        (self.w/"app").write_text("other edits")
        self.restore(plan, code=3)
        self.assertEqual((self.w/"app").read_text(),"other edits")
        (self.w/"app").write_bytes(b"work\0bytes")
        self.assertIn("gap", self.restore(plan,code=3))
        self.assertEqual((self.w/"new").read_text(), "new")
        self.assertEqual(git(self.w, "show", ":app"), "staged")

    def test_missing_journal_never_revives_an_old_plan(self):
        self.remove()
        plan = self.restore()["plan"]
        result = self.restore(plan,code=3)
        status = self.cli("status",code=3)
        self.assertEqual(status.get("gap"), result["gap"])
        self.remove()
        journal = self.repo/".git/devflow-progress/a/1.json"
        journal.rename(self.tmp/"detached.json")
        self.restore(plan, code=3)
        self.assertFalse(self.w.exists())

    def test_private_snapshot_must_match_the_current_generation(self):
        self.edits()
        checksum = self.protect("app", "new")["item"]["progress"]["checkpoint"]
        protected = next((self.tmp/".devflow/progress").rglob(checksum+".json"))
        doc = json.loads(protected.read_bytes())
        doc["generation"] = 2
        protected.write_text(json.dumps(doc))
        self.assertEqual(self.cli("status")["item"]["progress"]["state"],"unknown")
        self.remove()
        self.restore(code=3)
        self.assertFalse(self.w.exists())

    def test_risky_restoration_and_nested_binary(self):
        (self.w/"dir").mkdir()
        name = "dir/new\nfile"
        (self.w/name).write_bytes(b"data\0bytes")
        self.protect(name)
        self.remove()
        with mock.patch.dict(os.environ, DEVFLOW_RECYCLE_ROOTS=str(self.w)):
            self.restore(code=3)
            reason = "Use the same known risky location once"
            self.review.write_text(self.review.read_text()+reason+"\n")
            result = self.restore(reason=reason)
            self.assertEqual(result["item"]["risk"],"recyclable")
            self.restore(result["plan"],code=3)
            self.assertFalse(self.w.exists())
            applied = self.restore(result["plan"],reason=reason,code=3)
            self.assertEqual(applied["item"]["risk"],"recyclable")
            self.assertEqual((self.w/name).read_bytes(),b"data\0bytes")

    def test_selecting_only_sensitive_data_cannot_advance_checkpoint(self):
        self.edits()
        old = self.protect("app","new")["item"]["progress"]["checkpoint"]
        (self.w/".env").write_text("DUMMY=fake-testing-marker")
        result = self.protect(".env",code=3)
        self.assertEqual(result.get("item",{}).get("progress",{}).get("checkpoint"), old)
        self.assertIn("sensitive", str(result))
        self.assertNotIn("fake-testing-marker", str(result))

    def test_protection_outside_other_repositories(self):
        self.edits()
        home = self.tmp/".devflow"
        home.mkdir()
        git(home, "init", "-q")
        self.protect("app", "new", code=3)
        self.assertFalse((home/"progress").exists())
        self.assertFalse((self.repo/".git/devflow-progress").exists())
        self.assertEqual(git(home, "status", "--porcelain"), "")

    def test_checkpoint_root_later_becomes_a_repository(self):
        self.edits()
        self.protect("app", "new")
        self.remove()
        git(self.tmp/".devflow", "init", "--bare", "-q")
        self.restore(code=3)
        self.assertFalse(self.w.exists())

    def test_checkpoint_root_with_dangling_git_link(self):
        self.edits()
        home = self.tmp/".devflow"
        home.mkdir()
        (home/".git").symlink_to(home/"absent")
        self.protect("app","new",code=3)
        self.assertFalse((home/"progress").exists())

    def test_original_path_now_within_an_unrelated_bare_repository(self):
        self.remove()
        git(self.tmp, "init", "--bare", "-q")
        self.restore(code=3)
        self.assertFalse(self.w.exists())
