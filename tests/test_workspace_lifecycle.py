"""End-to-end invariants for long-lived workspaces, using disposable Git fixtures."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import yaml

from scripts import isolation as iso
import test_isolation as fixtures
from test_isolation import git, HOME


class Lifecycle(unittest.TestCase):
    setUp = fixtures.Parallel.setUp
    cli = fixtures.Parallel.cli
    start = fixtures.Parallel.start
    develop = fixtures.Parallel.develop
    inspect = fixtures.Parallel.inspect
    review = fixtures.Parallel.review
    export = fixtures.Parallel.export

    def workspace(self):
        return iso.Workspace(SimpleNamespace(change="a", change_root=self.repo), self.repo)

    def test_distinguish_binding(self):
        self.start()
        self.start("b")
        (self.a/"app").write_text("my edits")
        status = self.cli("workspace","status")
        self.assertEqual(status.get("item", {}).get("workspace"), "ready")
        index = self.repo/".git/devflow-isolation/a.json"
        original = index.read_bytes()
        index.write_bytes(index.with_name("b.json").read_bytes())
        self.assertEqual(self.cli("workspace","status",code=3)["item"]["workspace"], "conflict")
        self.cli("workspace","status",key="b")
        index.write_bytes(original)
        self.assertEqual((self.a/"app").read_text(), "my edits")
        self.assertEqual(self.cli("workspace","status",root=self.a)["branch"], "codex/a-1")

    def test_default_and_forbidden_roots(self):
        home = self.tmp/"home"
        home.mkdir()
        custom = self.tmp/"custom"
        with patch.dict(os.environ, HOME=str(home), DEVFLOW_RECYCLE_ROOTS=str(custom),
                        PYTHONPATH=str(Path(yaml.__file__).resolve().parents[1])):
            result = self.cli("workspace", "start", "--base", self.base)
            self.assertIn(home/".devflow/worktrees", Path(result["path"]).parents)
            self.assertEqual(result, self.cli("workspace","start","--base",self.base))
            for bad in (custom, home/".codex/worktrees", Path(tempfile.gettempdir()).resolve()):
                self.start("b", bad/"unsafe-b", code=3)
                self.assertFalse((bad/"unsafe-b").exists())
            self.assertFalse(git(self.repo, "branch", "--list", "codex/b-1"))
            self.cli("workspace","replace","--path",custom/"next","--base",self.base,
                     "--generation","1","--reason","fixture decision",code=3)
            self.assertFalse(git(self.repo, "branch", "--list", "codex/a-2"))

    def test_missing_cleanup_root_aliases_leave_no_side_effects(self):
        home = self.tmp/"home"
        home.mkdir()
        custom = self.tmp/"Café"
        with patch.dict(os.environ, HOME=str(home), DEVFLOW_RECYCLE_ROOTS=str(custom),
                        PYTHONPATH=str(Path(yaml.__file__).resolve().parents[1])):
            for root in (home/".CODEX/WorkTrees", self.tmp/"CAFE\u0301"):
                with self.subTest(root=root):
                    self.start("a", root/"alias", code=3)
                    self.assertFalse(root.exists())
                    self.assertFalse(git(self.repo, "branch", "--list", "codex/a-1"))
                    self.assertFalse(self.state.exists())
                    self.assertFalse(self.workspace().intent.exists())

    def test_reserved_alias_before_directory_exists(self):
        reserved = self.tmp/"Reserved"
        for path in (self.tmp/"reserved"/"child", self.tmp/"RESERVED"):
            with self.assertRaises(iso.Blocked):
                iso.destination(path, [(reserved, None)])
        other = self.tmp/"reserved-other"
        self.assertEqual(iso.destination(other, [(reserved, None)]), other)

    def test_cleanup_pressure_and_legacy_warning(self):
        self.start()
        self.start("b")
        (self.a/"app").write_text("unsaved")
        (self.b/"new").touch()
        controlled = self.tmp/"recycled"
        controlled.mkdir()
        for i in range(16):
            (controlled/str(i)).mkdir()
        with patch.dict(os.environ, DEVFLOW_RECYCLE_ROOTS=str(controlled)):
            for i in range(2):
                pool = [p for p in (self.a, self.b, *controlled.iterdir()) if controlled in p.parents]
                self.assertEqual(len(pool), 16)
                pool[0].rmdir()
                self.assertFalse(pool[0].exists())
                (controlled/str(i+20)).mkdir()
                for key in ("a","b"):
                    s = self.cli("workspace","status", key=key)
                    self.assertEqual(s.get("item",{}).get("risk"), "persistent")
                    self.assertEqual(s["generation"], 1)
                self.assertEqual((self.a/"app").read_text(), "unsaved")
                self.assertTrue((self.b/"new").is_file())
        with patch.dict(os.environ, DEVFLOW_RECYCLE_ROOTS=str(self.tmp)):
            self.assertEqual(self.cli("workspace","status")["item"]["risk"],"recyclable")
        self.assertIn("~/.devflow/worktrees", (HOME/"FLOW.md").read_text())

    def test_known_absence(self):
        self.start()
        git(self.repo, "worktree", "remove", str(self.a))
        status = self.cli("workspace", "status", code=3)
        self.assertEqual(status.get("item", {}).get("workspace"), "missing")
        self.assertEqual(status["item"]["progress"]["state"],"unknown")
        self.assertTrue(self.state.exists())
        self.cli("candidate", "inspect", code=3)

    def test_source_disappears_mid_export(self):
        self.develop()
        self.review()
        original = iso.extract
        def replace(root, tree, output):
            original(root, tree, output)
            self.a.rename(self.tmp/"moved")
            self.a.mkdir()
        ws = iso.Workspace(SimpleNamespace(change="a",change_root=self.repo), self.a)
        ws.read()
        with patch.object(iso, "extract", replace):
            with self.assertRaises(iso.Blocked):
                iso.export(ws, iso.candidate(ws), self.tmp/"run")
        self.assertFalse(json.loads(self.state.read_text())["repos"]["service"]["exports"])
        self.assertFalse(list(self.a.iterdir()))

    def test_retry_after_one_registration(self):
        ws = self.workspace()
        args = SimpleNamespace(command="workspace", action="start", change="a",
                               change_root=self.repo, base=self.base, path=self.a,
                               generation=None, reason=None)
        real = iso.save
        def interrupt(file, data, previous=None):
            if file == ws.index:
                raise OSError("simulated crash after spec binding")
            real(file, data, previous)
        with patch.object(iso, "save", interrupt):
            with self.assertRaises(OSError):
                iso.execute(args, self.repo)
        self.assertTrue(ws.intent.exists())
        self.assertTrue(self.state.exists())
        self.start("a", self.tmp/"incorrect", code=3)
        self.assertEqual(self.start()["generation"], 1)
        self.assertEqual(len(json.loads(self.state.read_text())["repos"]["service"]["history"]),1)
        self.assertFalse(ws.intent.exists())
        self.assertEqual(git(self.repo, "branch", "--list","codex/a-*"),"+ codex/a-1")

    def test_progress_blocks_release(self):
        self.start()
        current = self.workspace()
        current.read()
        archived = self.changes/"archive/2026-12-30-a"
        archived.parent.mkdir()
        iso.save(self.folder/"archive-seals.json", {"service":iso.evidence(self.folder)})
        self.folder.rename(archived)
        record = current.common/"devflow-progress/a/1.json"
        record.parent.mkdir(parents=True)
        import hashlib
        ident = hashlib.sha256(json.dumps([current.binding], sort_keys=True).encode()).hexdigest()
        iso.save(record, dict(version=1, binding=ident, event={"phase":"restoring"}))
        args = ("workspace","release","--path", archived)
        self.cli(*args,code=3)
        self.assertTrue(current.index.exists())
        record.write_text(json.dumps(dict(version=1,binding=ident,event={"phase":"complete"})))
        self.cli(*args)
        self.cli(*args)
        self.assertFalse(current.index.exists())
        self.assertTrue(record.exists())
        self.assertTrue(self.a.is_dir())

    def test_replace_transfers_protected_layers(self):
        import yaml
        with patch.dict(os.environ, HOME=str(self.tmp),
                        PYTHONPATH=str(Path(yaml.__file__).resolve().parents[1])):
            self.start()
            (self.a/"app").write_text("staged")
            git(self.a, "add", "app")
            (self.a/"app").write_text("later")
            request = self.tmp/"selection.json"
            request.write_text('{"version":1,"paths":["app"]}')
            self.cli("workspace","protect","--generation","1","--commit",self.base,
                     "--input",request,root=self.a)
            other = self.tmp/"persist"
            args=("workspace","replace","--generation","1","--reason","fixture decision",
                  "--path",other,"--base",self.base)
            self.cli(*args)
            self.cli(*args)
            self.assertEqual((other/"app").read_text(),"later")
            self.assertEqual(git(other,"show",":app"),"staged")
            self.assertEqual((self.a/"app").read_text(),"later")

    def test_dirty_generation_needs_handoff_review(self):
        self.start()
        (self.a/"app").write_text("important")
        successor = self.tmp/"next"
        result = self.cli("workspace", "replace", "--base", self.base, "--path", successor,
                          "--generation", "1", "--reason", "fixture decision")
        self.assertEqual(result["item"]["next"], "verify-handoff")
        (successor/"app").write_text("unrelated")
        head = fixtures.commit(successor, "incomplete")
        c = self.cli("candidate","inspect",root=successor)
        line = f"reviewed service 2 {head} {c['digest']} "
        with (self.folder/"review.md").open("a") as f:
            f.write("\n"+line+"ordinary review\n")
        args = ("candidate","export","--path",self.tmp/"verify","--commit",head)
        self.cli(*args, root=successor, code=3)
        self.assertFalse((self.tmp/"verify").exists())
        (successor/"app").write_text("important")
        head = fixtures.commit(successor, "transfer old changes")
        c = self.cli("candidate","inspect",root=successor)
        with (self.folder/"review.md").open("a") as f:
            f.write(f"reviewed service 2 {head} {c['digest']} handoff {result['handoff']} verified changes\n")
        self.cli("candidate","export","--path",self.tmp/"verify","--commit",head,root=successor)
        self.assertEqual((self.tmp/"verify/app").read_text(),"important")
        self.assertEqual((self.a/"app").read_text(),"important")

    def test_linked_config_and_default_materials(self):
        (self.repo/".devflow/custom").mkdir(parents=True)
        (self.repo/".devflow/config.yaml").write_text(
            "version: 1\nskills:\n  deploy:\n    mode: override\n    path: .devflow/custom\n")
        (self.repo/".devflow/custom/SKILL.md").write_text("---\nname: local\ndescription: local\n---\ncustom")
        self.start()
        # This project has no installed framework. Explicitly exercise config fallback in isolation.
        from scripts import devflow
        self.assertEqual(devflow.project_source(self.a, self.repo, {"base": self.base}),self.repo)
        (self.a/".devflow").mkdir()
        (self.a/".devflow/config.yaml").write_text("version: 1\n")
        fixtures.commit(self.a,"config")
        (self.a/".devflow/config.yaml").unlink()
        with self.assertRaises(devflow.installer.Problem):
            devflow.project_source(self.a, self.repo, {"base": self.base})

    def test_export_interruption_cannot_publish_record(self):
        self.develop()
        self.review()
        ws = iso.Workspace(SimpleNamespace(change="a",change_root=self.repo), self.a)
        ws.read()
        target = self.tmp/"incomplete"
        with patch.object(iso,"finish_run",side_effect=OSError("interrupted")):
            with self.assertRaises(OSError):
                iso.export(ws, iso.candidate(ws), target)
        self.assertEqual(json.loads(self.state.read_text())["repos"]["service"]["exports"],[])
        self.assertEqual(self.cli("workspace","status")["runs"][0]["reasons"],["incomplete"])

    def test_start_from_other_checkout_has_no_effects(self):
        self.start("b")
        self.cli("workspace","start","--base",self.base,"--path",self.a,root=self.b,code=3)
        self.assertFalse(self.a.exists())
        self.assertFalse(git(self.repo,"branch","--list","codex/a-1"))
        self.assertFalse((self.repo/".git/devflow-isolation/a.pending").exists())
