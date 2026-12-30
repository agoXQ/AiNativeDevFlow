"""Installed projects, actual Git objects and split specification repositories."""
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

import test_install as fixture
from scripts import installer

HOME, LOCK, OLD = fixture.HOME, fixture.LOCK, fixture.SINGLE_RELEASE


class Upgrade(unittest.TestCase):
    git = fixture.Install.git
    cli = fixture.Install.cli
    repo = fixture.Install.repo
    advance = fixture.Install.advance
    commit = fixture.Install.commit
    changes = fixture.Install.changes

    def setUp(self):
        fixture.Install.setUp(self)
        self.spec = self.repo("spec")
        self.link = ("--change-root", self.spec)
        self.key = "feature-0"
        self.query = (*self.link, "--change", self.key)

    def save(self, root, name):
        self.git(root, "add", ".")
        self.git(root, "commit", "-qm", name)
        return self.git(root, "rev-parse", "HEAD")

    def installed(self):
        # The primary advanced locally while the business base stayed on OLD.
        self.cli("init", "--source", HOME, "--version", OLD)
        self.base_commit = self.save(self.dest, "older business installation")
        self.cli("update", "--source", self.src)
        self.store = self.dest/".git/devflow-isolation"

    def legacy(self, key=None, missing=False, selected=None):
        """Recreate a historical dual registration without running old Python."""
        key = key or self.key
        folder = self.spec/"openspec/changes"/key
        folder.mkdir(parents=True, exist_ok=True)
        path = self.base/("legacy-" + key)
        branch = "codex/"+key+"-1"
        self.git(self.dest, "worktree", "add", "-qb", branch, path, self.base_commit)
        (path/key).write_text("business\n")
        oid = self.save(path, key)
        diff = subprocess.check_output(["git", "-C", path, "diff", "--no-ext-diff",
                                        "--no-textconv", "--binary", "--full-index", self.base_commit, oid])
        review = "reviewed backend 1 "+oid+" "+installer.fingerprint(diff)+" proof\n"
        (folder/"review.md").write_text(review)
        binding = dict(change=key, repo="backend", branch=branch, path=str(path),
                       base=self.base_commit, generation=1, changeRoot=str(folder), common=str(self.dest/".git"))
        if selected:
            binding["selection"] = selected
        self.store.mkdir(exist_ok=True)
        (self.store/(key+".json")).write_text(json.dumps(binding))
        record = dict(version=1, change=key, repos={"backend":dict(history=[binding], exports=[], attempts=[])})
        (folder/"isolation.json").write_text(json.dumps(record))
        if missing:
            self.git(self.dest, "worktree", "remove", path)
        return path, folder

    def test_31_orphaned_spec(self):
        self.installed()
        self.legacy()
        (self.store/(self.key+".json")).unlink()
        out = self.cli("update", *self.link, "--dry-run", code=3)
        self.assertIn(self.key, str(out["blockers"]))

    def test_31_modules(self):
        self.cli("init")
        for name in ("profiles", "progress"):
            self.assertTrue((self.dest/"scripts"/(name+".py")).is_file(), name)

    def test_32_real_worktree_source(self):
        self.installed()
        tree, folder = self.legacy()
        self.assertEqual(self.cli("version", *self.query)["effective"]["commit"], OLD)
        self.advance()
        before = (folder/"isolation.json").read_bytes()
        changed = self.cli("update", *self.link)
        self.assertEqual(changed["retained"]["spec/"+self.key], OLD)
        for root in (self.dest, tree):
            info = self.cli("inspect", "--root", root, *self.query)
            self.assertEqual(info["effective"]["commit"], OLD)
            self.assertEqual(info["effective"]["profile"], "retained-v1")
        self.assertEqual((folder/"isolation.json").read_bytes(), before)

    def test_33_draft_version(self):
        self.installed()
        self.changes(1,self.spec)
        self.advance()
        self.cli("update", *self.link)
        from worktree_fixture import persistent_directory
        with persistent_directory() as temp:
            path = Path(temp)/"draft"
            out = self.cli("workspace", *self.query, "--action", "start",
                           "--base", self.base_commit, "--path", path)
            self.assertEqual(out.get("selection",{}).get("commit"), self.a)
            self.assertEqual(self.cli("version", *self.query, "--root", path)["effective"]["commit"], self.a)

    def test_34_bare_business_base(self):
        (self.dest/"business").write_text("without framework")
        self.base_commit = self.save(self.dest, "no installation")
        self.store = self.dest/".git/devflow-isolation"
        self.cli("init")
        selection = dict(commit=self.a, profile="retained-v2", release=None, source="default")
        tree, _ = self.legacy(selected=selection)
        for cmd in ("version", "inspect"):
            out = self.cli(cmd, "--root", tree, *self.query)
            self.assertEqual(out["effective"]["commit"], self.a)
        self.assertFalse((tree/LOCK).exists())

    def test_35_preview_is_not_a_switch(self):
        self.installed()
        self.advance()
        self.cli("update", "--dry-run", *self.link)
        selection = dict(commit=self.a, profile="retained-v2", release=None, source="default")
        tree, _ = self.legacy(selected=selection)
        self.assertEqual(self.cli("version", "--root", tree, *self.query)["effective"]["commit"], self.a)
        (tree/LOCK).unlink()
        self.cli("version", "--root", tree, *self.query, code=3)

    def test_41_missing_reviewed_tree(self):
        self.installed()
        path, folder = self.legacy(missing=True)
        self.advance()
        output = self.cli("update", *self.link)
        self.assertEqual(output["retained"]["spec/"+self.key], OLD)
        self.assertEqual(output["items"][0]["disposition"], "restore")
        self.assertEqual(self.cli("version", *self.query)["item"]["workspace"], "missing")
        self.assertFalse(path.exists())
        (folder/"review.md").write_text("reviewed backend 2 stale\n")
        self.cli("update", *self.link, "--dry-run", code=3)

    def test_42_all_reasons(self):
        self.installed()
        self.legacy(missing=True)
        self.legacy("normal")
        for key in ("blocked-a", "blocked-b"):
            _, folder = self.legacy(key, missing=True)
            (folder/"review.md").write_text("unreviewed")
        out = self.cli("update", *self.link, "--dry-run", code=3)
        self.assertEqual(len(out["blockers"]), 2)
        self.assertEqual({i["change"]:i["disposition"] for i in out["items"]},
                         {self.key:"restore", "normal":"retain", "blocked-a":"blocked", "blocked-b":"blocked"})

    def test_43_stale_plan(self):
        self.installed()
        tree, _ = self.legacy()
        self.advance()
        out = self.cli("update", *self.link, "--dry-run")
        self.assertRegex(out.get("plan",""), "^[0-9a-f]{64}$")
        self.assertEqual(out["plan"], self.cli("update", *self.link, "--dry-run")["plan"])
        (tree/"added").write_text("later")
        self.save(tree, "later")
        self.cli("update", *self.link, "--expect-plan", out["plan"], code=3)
        self.assertEqual(self.cli("version")["commit"], self.a)

    def test_44_lock_readback(self):
        self.cli("init")
        old = installer.read(self.dest, LOCK)
        journal = self.dest/".git/tx"
        new = (b"new", old[1])
        replace = installer.replace
        def swapped(path, state):
            replace(path, state)
            if state == new:
                path.write_text("concurrent")
        with patch.object(installer, "replace", swapped), self.assertRaises(installer.Problem) as err:
            installer.apply(self.dest, journal, {LOCK:old}, {LOCK:new}, lambda:None)
        self.assertEqual(err.exception.code, 6)
        self.assertTrue(journal.exists())
        self.assertEqual((self.dest/LOCK).read_text(), "concurrent")

    def test_45_alien_approval_inputs(self):
        self.installed()
        tree, folder = self.legacy()
        gates = folder/"gates.json"
        gates.write_text('{"version":1,"approvals":[]}')
        (tree/"draft").write_text("temporary work")
        (self.dest/"AGENTS.md").open("a").close()
        with (self.dest/"AGENTS.md").open("a") as stream:
            stream.write("Private project rule\n")
        (self.dest/"biz").write_text("staged")
        self.git(self.dest, "add", "biz")
        (self.dest/"biz").write_text("further edits")
        index = self.git(self.dest,"write-tree")
        self.advance()
        out = self.cli("update", *self.link)
        self.assertEqual(out["retained"]["spec/"+self.key], OLD)
        self.assertEqual(self.git(self.dest,"write-tree"), index)
        self.assertEqual((self.dest/"biz").read_text(), "further edits")
        self.assertIn("Private project rule", (self.dest/"AGENTS.md").read_text())
        self.assertEqual(gates.read_text(), '{"version":1,"approvals":[]}')
        self.assertEqual((tree/"draft").read_text(), "temporary work")

    def test_42_detail_and_conflicts(self):
        self.installed()
        _, folder = self.legacy(missing=True)
        output = self.cli("update", *self.link, "--dry-run")
        summary = installer.human("update", output, 0, False)
        self.assertIn("待恢复", summary)
        self.assertNotIn(self.key, summary)
        details = installer.human("update", output, 0, True)
        for field in (self.key, OLD, "缺失", "restore", "reviewed", output["plan"]):
            self.assertIn(field, details)
        index = self.store/(self.key+".json")
        index.unlink()
        failure = self.cli("inspect", *self.query, code=3)
        self.assertEqual(failure.get("item",{}).get("workspace"), "conflict")

    def test_42_pin_damage_does_not_hide_independent_error(self):
        self.installed()
        self.changes(1, self.spec)
        self.advance()
        self.cli("update", *self.link)
        self.legacy("lost", missing=True)
        (self.spec/"openspec/changes/lost/review.md").write_text("not reviewed")
        next((self.dest/".devflow/versions").rglob("FLOW.md")).write_text("broken")
        out = self.cli("update", *self.link, "--dry-run", code=3)
        self.assertEqual({item["change"] for item in out.get("items", [])
                          if item["disposition"] == "blocked"}, {"lost", self.key})
        self.assertIn("FLOW.md", str(out["blockers"]))

    def test_35_damaged_primary_and_no_install(self):
        self.test_34_bare_business_base()
        (self.dest/"FLOW.md").write_text("tampered")
        self.cli("version", *self.query, code=3)

    def test_43_recheck_stale_working_progress(self):
        self.installed()
        tree, _ = self.legacy()
        (tree/"untracked").write_text("before")
        self.advance()
        plan = self.cli("update", *self.link, "--dry-run")["plan"]
        (tree/"untracked").write_text("second")
        self.cli("update", *self.link, "--expect-plan", plan, code=3)
        self.assertEqual((tree/"untracked").read_text(), "second")

    def test_42_missing_branch_does_not_hide_verified_peer(self):
        self.installed()
        self.legacy(missing=True)
        self.legacy("lost", missing=True)
        self.git(self.dest, "branch", "-D", "codex/lost-1")
        out = self.cli("update", *self.link, "--dry-run", code=3)
        self.assertEqual({i["change"]:i["disposition"] for i in out["items"]},
                         {self.key:"restore", "lost":"blocked"})

    def test_41_one_walk_per_foreign_ref(self):
        from scripts import devflow as flow
        self.installed()
        for i in range(5):
            self.legacy(f"change-{i}", missing=True)
        primary = installer.load_lock(installer.read(self.dest, LOCK), flow)
        iso = flow.isolation_module()
        with patch.object(iso, "git", wraps=iso.git) as calls:
            _, choices = installer.survey(self.dest, self.spec, flow, primary)
        self.assertEqual(len(choices), 5)
        foreign_walks = [c for c in calls.call_args_list if "rev-list" in c.args and "--not" in c.args]
        self.assertLessEqual(len(foreign_walks), 5)

    def test_41_missing_selected_uninstalled_base(self):
        (self.dest/"business").write_text("no installation")
        self.base_commit = self.save(self.dest, "base")
        self.store = self.dest/".git/devflow-isolation"
        self.cli("init")
        selected = dict(commit=self.a, profile="retained-v2", release=None, source="default")
        path, _ = self.legacy(missing=True, selected=selected)
        self.advance()
        before = self.cli("update", *self.link, "--dry-run")
        self.cli("update", *self.link, "--expect-plan", before["plan"])
        self.assertEqual(self.cli("version", *self.query)["effective"]["commit"], self.a)
        self.assertEqual(self.cli("update", *self.link)["changes"], {})
        self.assertFalse(path.exists())

    def test_33_replace_needs_old_material_before_switch(self):
        self.installed()
        old, folder = self.legacy()
        previous = (folder/"isolation.json").read_bytes()
        new = self.base/"new"
        argv = ("workspace", *self.query, "--action", "replace", "--base", self.base_commit,
                "--path", new, "--generation", "1", "--reason", "proof")
        self.cli(*argv, code=3)
        self.assertFalse(new.exists())
        self.assertEqual(previous, (folder/"isolation.json").read_bytes())
        self.advance()
        self.cli("update", *self.link)
        self.cli(*argv)
        self.assertTrue(old.is_dir())
        self.assertEqual(self.cli("version", *self.query, "--root", new)["effective"]["commit"], OLD)

    def test_44_migration_journal_survives_binding_without_lock(self):
        from types import SimpleNamespace
        from scripts import devflow as flow
        self.cli("init")
        base = self.save(self.dest, "base")
        folder = self.changes(1)[0]
        self.advance()
        self.cli("update")
        new = self.base/"proposed"
        plan = self.cli("migrate", "--change", self.key, "--base", base,
                        "--path", new, "--dry-run")["plan"]
        args = SimpleNamespace(command="migrate", root=self.dest, change_root=self.dest,
                               change=self.key, base=base, path=new, apply=plan, dry_run=False)
        data = installer.read(self.dest, LOCK)
        lock = installer.load_lock(data, flow)
        journal = self.dest/".git/devflow-active"
        with patch.object(installer, "replace", side_effect=OSError("write failure")), \
                self.assertRaises(installer.Problem) as err:
            installer.migration(args, self.dest, self.dest, data, lock, flow, journal,
                                dict(changes={}))
        self.assertTrue(new.is_dir())
        self.assertTrue((folder/"isolation.json").exists())
        self.assertEqual(err.exception.code, 6)
        self.assertTrue((journal/"migration.json").exists())
        self.assertEqual(installer.read(self.dest, LOCK), data)

    def test_43_locked_with_bound_snapshot_and_lost_checkout(self):
        self.installed()
        root, folder = self.legacy(missing=True)
        self.advance()
        self.cli("update", *self.link)
        lock = (self.dest/LOCK).read_bytes()
        guide = next((self.dest/".devflow/versions").rglob("FLOW.md"))
        original = guide.read_bytes()
        guide.unlink()
        self.git(self.src,"fetch","--no-tags",HOME,OLD+":refs/tags/legacy-source")
        self.cli("update", "--source", self.src, "--locked", *self.link, "--dry-run")
        self.assertFalse(guide.exists())
        self.cli("update", "--source", self.src, "--locked", *self.link)
        self.assertEqual((self.dest/LOCK).read_bytes(), lock)
        self.assertEqual(guide.read_bytes(), original)
        self.assertFalse(root.exists())

    def test_42_workspace_preview_reports_plan_and_coverage(self):
        result = dict(plan="f"*64, dryRun=True, covered=2, uncovered=["ignored"])
        preview = installer.human("workspace", result, 0, False)
        self.assertIn("预演", preview)
        self.assertIn("ignored", preview)
        self.assertIn(result["plan"], preview)
