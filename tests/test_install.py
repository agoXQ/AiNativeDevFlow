import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from worktree_fixture import persistent_directory
import unittest

HOME = Path(__file__).resolve().parents[1]
OFFICIAL = 'https://github.com/agoXQ/AiNativeDevFlow.git'
LOCK = '.devflow/lock.yaml'
SINGLE_RELEASE = '84e82c2120f2ff780565cee6c68ed9d0c5e96bc2'


class Install(unittest.TestCase):
    def setUp(self):
        tmp = persistent_directory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.src = self.repo("source")
        self.dest = self.repo("backend")
        for name in ["scripts", ".agents/skills", "openspec/schemas"]:
            shutil.copytree(HOME/name, self.src/name, ignore=shutil.ignore_patterns('__pycache__'))
        for name in ["AGENTS.md", "FLOW.md", "requirements.txt", "review-template.md"]:
            shutil.copy(HOME/name, self.src)
        self.a = self.commit()
        self.git(self.src, "tag", "v1")
        self.env = dict(os.environ, GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0=f"url.{self.src}.insteadOf",
                        GIT_CONFIG_VALUE_0=OFFICIAL, GIT_ALLOW_PROTOCOL="file", GIT_CONFIG_GLOBAL=os.devnull)

    def git(self, root, *args):
        return subprocess.check_output(["git", "-C", root, "-c", "user.name=test",
                    "-c", "user.email=test@example.invalid", "-c", "commit.gpgsign=false", *args], text=True).strip()

    def repo(self, name):
        path = self.base/name
        path.mkdir()
        self.git(path, "init", "-q", "-b", "trunk")
        return path

    def commit(self):
        self.git(self.src, "add", ".")
        self.git(self.src, "commit", "-qm", "fixture")
        return self.git(self.src, "rev-parse", "HEAD")

    def advance(self):
        (self.src/"FLOW.md").write_text("next")
        return self.commit()

    def cli(self, *args, code=0):
        proc = subprocess.run([sys.executable, "-B", HOME/"scripts/devflow.py", *args, "--json"],
                              cwd=self.dest, capture_output=True, env=self.env, text=True)
        self.assertEqual(proc.returncode, code, proc.stderr + proc.stdout)
        return json.loads(proc.stdout)

    def test_update_without_lock(self):
        self.assertIn("init", str(self.cli("update", code=2)))
        self.assertFalse((self.dest/LOCK).exists())

    def test_release_profile(self):
        self.cli("init")
        change = self.changes(1)[0]
        info = self.cli("inspect", "--change", change.name)
        self.assertEqual(info["effective"]["profile"], "retained-v2")
        for name in ("release.py", "release_ledger.py"):
            self.assertEqual((self.dest/"scripts"/name).read_bytes(),
                             (self.src/"scripts"/name).read_bytes())
        self.assertIn("release", self.text_cli("--help"))
        lock = (self.dest/LOCK).read_bytes()
        (self.dest/"scripts/release_ledger.py").unlink()
        self.assertIn("release_ledger.py", str(self.cli("doctor", code=2)))
        self.cli("update", "--locked")
        self.assertEqual((self.dest/LOCK).read_bytes(), lock)
        self.cli("doctor")

    def test_release_protocol_requires_matching_pair(self):
        # Neither marker may silently take precedence over the other.
        script = self.src/"scripts/devflow.py"
        script.write_text(script.read_text().replace('RETAINED_PROTOCOL = "retained-v2"',
                                                      'RETAINED_PROTOCOL = "retained-v1"'))
        self.commit()
        self.cli("init", code=3)
        self.assertFalse((self.dest/LOCK).exists())

    def test_release_protocol_missing_module(self):
        module = self.src/"scripts/release.py"
        module.unlink()
        (self.src/"FLOW.md").write_text("incomplete distribution")
        self.commit()
        self.assertIn("release.py", str(self.cli("init", code=4)))
        self.assertFalse((self.dest/LOCK).exists())

    def test_release_upgrade_legacy_profile(self):
        import yaml
        self.cli("init", "--source", HOME, "--version", SINGLE_RELEASE)
        app = self.dest/"app"
        def publish_source(content):
            app.write_text(content)
            self.git(self.dest, "add", "app")
            self.git(self.dest, "commit", "-qm", content)
            return self.git(self.dest, "rev-parse", "HEAD")
        production = publish_source("P")
        first = publish_source("P+A")
        change = self.changes(1)[0]
        original = (change/"gates.json").read_bytes()
        # A legacy launcher did not write a profile. Resolve by the known checker digest.
        path = self.dest/LOCK
        record = yaml.safe_load(path.read_text())
        self.assertEqual(record["profile"], "retained-v1")
        legacy = {k:record[k] for k in ("source","commit","entries")}
        path.write_text(yaml.safe_dump(dict(legacy, version=1)))
        args = ("--change", change.name)
        self.assertEqual(self.cli("inspect", *args)["effective"]["profile"], "retained-v1")
        self.cli("update")
        self.assertEqual(self.cli("inspect", *args)["effective"]["profile"], "retained-v1")
        second = change.parent/"new"
        (second/"releases").mkdir(parents=True)
        self.assertEqual(self.cli("inspect","--change",second.name)["effective"]["profile"],
                         "retained-v2")
        main = publish_source("P+A+B")
        target = dict(repoId="team/backend", repo=self.dest.name, ref="refs/heads/trunk",
                      environment="prod", targetId="prod/backend", trigger="manual")
        (second/"releases/targets.json").write_text(json.dumps(dict(version=1, targets=[target])))
        input_path = self.base/"request.json"
        input_path.write_text(json.dumps(dict(version=1, target=target, source=None,
            observed=dict(base=production, main=main, revision="r0", baseProof="record", mainProof="branch"),
            dependencies=[], associations=[
                dict(commit=first, change=change.name, disposition="included", proof="A"),
                dict(commit=main, change=second.name, disposition="included", proof="B")])))
        blocked = self.cli("release", "--action", "plan", "--change", second.name,
                           "--input", input_path, code=3)
        self.assertIn(change.name, str(blocked["missing"]))
        self.assertIn("migrate", str(blocked["missing"]))
        self.assertFalse((self.dest/".git/devflow-releases").exists())
        before = path.read_bytes()
        self.cli("update","--source",HOME,"--version",SINGLE_RELEASE,code=3)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual((change/"gates.json").read_bytes(), original)

    def test_release_legacy_installer_skipped_modules(self):
        import yaml
        self.cli("init")
        path = self.dest/LOCK
        record = yaml.safe_load(path.read_text())
        for name in ("scripts/release.py", "scripts/release_ledger.py"):
            (self.dest/name).unlink(missing_ok=True)
            record["entries"].pop(name, None)
        legacy = {k:record[k] for k in ("source","commit","entries")}
        path.write_text(yaml.safe_dump(dict(legacy, version=1)))
        self.assertIn("启动器", str(self.cli("doctor", code=2)))
        self.cli("update", "--version", self.a)
        self.cli("doctor")
        self.assertEqual(yaml.safe_load(path.read_text())["profile"], "retained-v2")

    def test_release_display(self):
        from scripts import installer
        data = dict(main="a"*40, base="b"*40, version=1, state="planned",
                    members=["feature-a", "feature-b"], plan="c"*64, next="stage")
        summary = installer.human("release", data, 0, False)
        for field in ("主干", "生产", "待发", "feature-a", "feature-b", "下一步", "stage"):
            self.assertIn(field, summary)
        self.assertNotIn(data["main"], summary)
        detail = installer.human("release", data, 0, True)
        self.assertIn(data["main"], detail)
        self.assertIn(data["plan"], detail)
        conflicts = installer.human("release", dict(data, state="conflicts",
            conflicts=["api/orders.py"], next="resolve"), 0, False)
        self.assertIn("api/orders.py", conflicts)
        receipt = installer.human("release", dict(state="success", next="archive",
                                  outcome={"receipt":"job-71"}), 0, False)
        self.assertIn("job-71", receipt)
        self.assertIn("已交付", receipt)
        intent = installer.human("release", dict(data, state="registered", next="query"), 0, False)
        self.assertIn("查询", intent)
        self.assertNotIn("已交付", intent)
        for subject in ("check","release"):
            blocked = installer.human(subject, dict(data, missing=["main changed"], next="plan"), 3, False)
            self.assertIn("main changed", blocked)
            self.assertIn("plan", blocked)

    def test_release_error_contract(self):
        for options in (("--bad-option",), ("--action", "plan")):
            with self.subTest(options=options):
                response = self.cli("release", *options, code=2)
                self.assertFalse(response.get("allowed", True))
                self.assertEqual(response.get("version"), 1)
                self.assertTrue(response.get("missing"))
                self.assertTrue(response.get("state"))
                self.assertTrue(response.get("next"))

    def test_release_restore_missing_lock(self):
        self.cli("init")
        change = self.changes(1)[0]
        (self.dest/LOCK).unlink()
        result = self.cli("inspect", "--change", change.name, code=3)
        self.assertIn(LOCK, str(result))

    def test_release_retained_worktree(self):
        self.cli("init", "--source", HOME, "--version", SINGLE_RELEASE)
        self.git(self.dest, "add", ".")
        self.git(self.dest, "commit", "-qm", "base")
        base = self.git(self.dest, "rev-parse", "HEAD")
        change = self.changes(1)[0]
        path = self.base/"work"
        self.cli("workspace", "--action", "start", "--change", change.name, "--base", base,
                 "--path", path)
        key = ("--root", path, "--change-root", self.dest, "--change", change.name)
        before = self.cli("inspect", *key)["effective"]
        binding = (change/"isolation.json").read_bytes()
        self.cli("update")
        self.assertEqual(self.cli("inspect", *key)["effective"], before)
        self.assertEqual(binding, (change/"isolation.json").read_bytes())
        self.assertEqual(before["profile"], "retained-v1")
        guide = next((self.dest/".devflow/versions").rglob("FLOW.md"))
        guide.write_text("broken")
        blocked = self.cli("inspect", *key, code=3)
        self.assertIn("FLOW.md", str(blocked))

    def test_release_pending_operation_blocks_downgrade(self):
        from scripts import isolation
        from scripts.release_ledger import Ledger
        self.cli("init")
        master = self.dest/".git"
        ledger = Ledger(isolation, master, "prod")
        original = (self.dest/LOCK).read_bytes()
        with ledger.locked([]):
            ledger.begin(dict(operationId="op1", targetId="prod", op="merge",
                              commit="b"*40, members=["a"], releaseId="a"*64))
        options = ("update", "--source", HOME, "--version", SINGLE_RELEASE)
        self.assertIn("op1", str(self.cli(*options, "--dry-run", code=3)))
        with ledger.locked([]):
            ledger.record("a"*64, dict(operationId="op1", status="merged",
                                      proof="head", commit="b"*40), lambda *_: {})
        self.assertIn("待发布", str(self.cli(*options, code=3)))
        self.assertEqual(original, (self.dest/LOCK).read_bytes())

    def test_release_old_only_compatible_rollback(self):
        options = ("--source", HOME, "--version", SINGLE_RELEASE)
        self.cli("init", *options)
        change = self.changes(1)[0]
        self.cli("update")
        self.cli("update", *options)
        self.cli("doctor")
        info = self.cli("inspect", "--change", change.name)
        self.assertEqual(info["effective"]["profile"], "retained-v1")
        self.assertEqual(info["effective"]["commit"], SINGLE_RELEASE)

    def test_release_mismatched_active_lock(self):
        import yaml
        self.cli("init")
        self.changes(1)
        self.advance()
        path = self.dest/LOCK
        record = yaml.safe_load(path.read_text())
        path.write_text(yaml.safe_dump(dict(record, profile="retained-v1")))
        original = path.read_bytes()
        self.cli("update", "--dry-run", code=3)
        self.assertEqual(path.read_bytes(), original)

    def test_release_migrate_pending(self):
        from scripts import isolation
        from scripts.release_ledger import Ledger
        self.cli("init")
        change = self.changes(1)[0]
        self.advance()
        self.cli("update")
        options = ("migrate", "--change", change.name)
        plan = self.cli(*options, "--dry-run")["plan"]
        ledger = Ledger(isolation, self.dest/".git", "prod")
        with ledger.locked([change]):
            ledger.begin(dict(operationId="op2", targetId="prod", op="deploy",
                              commit="c"*40, members=[change.name], releaseId="f"*64,
                              artifact="a"*64))
        self.assertIn("op2", str(self.cli(*options, "--dry-run", code=3)))
        self.cli(*options, "--apply", plan, code=3)

    def test_remote(self):
        self.assertEqual(self.cli("init")["to"], self.a)
        b = self.advance()
        self.assertEqual(self.cli("init")["to"], b)
        self.assertEqual(self.cli("update", "--version", "v1")["to"], self.a)
        self.assertEqual(self.cli("update")["to"], b)
        self.assertEqual(self.cli("update", "--version", self.a)["to"], self.a)
        self.cli("doctor")
        self.assertEqual(len(self.cli("inspect")["stages"]), 5)

    def test_recovery(self):
        self.cli("init", "--source", str(self.src))
        self.advance()
        (self.dest/"FLOW.md").unlink()
        self.cli("doctor", code=2)
        self.assertEqual(self.cli("init", "--locked")["to"], self.a)
        self.cli("doctor")
        self.cli("init", "--locked", "--version", "v1", code=2)
        (self.dest/LOCK).write_text("version: 2")
        self.cli("init", "--locked", code=2)

    def test_merge(self):
        (self.dest/"openspec").mkdir()
        cfg = self.dest/"openspec/config.yaml"
        cfg.write_bytes(b"schema: other\n# keep\n")
        (self.dest/"requirements.txt").write_text("project")
        rules = self.dest/"AGENTS.md"
        rules.write_bytes(b"project\r\n")
        self.cli("init", "--dry-run")
        self.assertFalse((self.dest/LOCK).exists())
        self.cli("init")
        before = (self.dest/LOCK).stat().st_mtime_ns
        self.assertFalse(self.cli("init")["changes"])
        self.assertEqual(before, (self.dest/LOCK).stat().st_mtime_ns)
        self.assertTrue(rules.read_bytes().startswith(b"project\r\n"))
        self.assertEqual(cfg.read_bytes(), b"schema: other\n# keep\n")
        self.assertEqual((self.dest/"requirements.txt").read_text(), "project")

    def test_conflict(self):
        (self.dest/"FLOW.md").write_text("mine")
        self.cli("init", code=3)
        self.assertFalse((self.dest/LOCK).exists())
        (self.dest/"FLOW.md").unlink()
        (self.dest/"scripts").symlink_to(self.base)
        self.cli("init", code=3)
        self.assertFalse((self.base/"devflow.py").exists())

    def test_active_and_local(self):
        self.cli("init")
        self.advance()
        active = self.dest/"openspec/changes/demo"
        active.mkdir(parents=True)
        before = (self.dest/LOCK).read_bytes()
        preview = self.cli("update", "--dry-run")
        self.assertEqual(preview["blockers"], [])
        self.assertEqual(len(preview["retained"]), 1)
        self.assertEqual(before, (self.dest/LOCK).read_bytes())
        self.cli("init")
        self.assertFalse(self.cli("update")["changes"])
        self.cli("init", "--locked")
        active.rmdir()
        (self.dest/"FLOW.md").write_text("local")
        self.cli("update", code=3)
        self.assertEqual((self.dest/"FLOW.md").read_text(), "local")

    def test_bad_remote(self):
        self.cli("init", "--source", "ssh://git@example.invalid/repo", code=4)
        self.assertNotIn("SECRET", str(self.cli("init", "--source", "https://SECRET@host/a", code=2)))
        self.assertFalse((self.dest/LOCK).exists())

    def test_transaction(self):
        sys.path.insert(0, str(HOME/"scripts"))
        import installer
        self.assertTrue(hasattr(installer, "apply"))
        target = self.dest/"a"
        target.write_bytes(b"old")
        before = {"a": installer.read(self.dest, "a"), "b": None}
        changes = {"a": (b"new", 420), "b": (b"new", 420)}
        journal = self.dest/".git/test"
        with self.assertRaises(installer.Problem) as exc:
            installer.apply(self.dest, journal, before, changes, lambda: 1/0)
        self.assertEqual(exc.exception.code, 5)
        self.assertEqual(target.read_bytes(), b"old")
        self.assertFalse((self.dest/"b").exists())
        target.write_bytes(b"edit")
        with self.assertRaises(installer.Problem) as exc:
            installer.apply(self.dest, journal, before, changes, lambda: None)
        self.assertEqual(exc.exception.code, 3)
        self.assertEqual(target.read_bytes(), b"edit")
        target.write_bytes(b"old")
        def external():
            target.write_bytes(b"user")
            raise OSError()
        with self.assertRaises(installer.Problem) as exc:
            installer.apply(self.dest, journal, before, changes, external)
        self.assertEqual(exc.exception.code, 6)
        self.assertTrue(journal.exists())
        self.assertEqual(target.read_bytes(), b"user")

    def test_two_projects(self):
        front = self.repo("frontend")
        back = self.dest
        self.cli("init")
        self.dest = front
        self.cli("init")
        b = self.advance()
        self.cli("update")
        self.env["GIT_ALLOW_PROTOCOL"] = "none"
        self.assertEqual(self.cli("version")["commit"], b)
        self.dest = back
        self.assertEqual(self.cli("version")["commit"], self.a)
        self.cli("doctor")
        before = (back/LOCK).read_bytes()
        self.cli("update", code=4)
        self.assertEqual(before, (back/LOCK).read_bytes())

    def test_project_files(self):
        root = self.dest
        for name, content in {
            ".devflow/config.yaml": "version: 1\nskills: {deploy: {mode: override, path: .devflow/custom}}",
            ".devflow/custom/SKILL.md": "---\nname: local\ndescription: test\n---\nkeep",
            "openspec/changes/archive/demo/review.md": "history",
            "openspec/specs/demo/spec.md": "spec",
            "business": "keep"}.items():
            (root/name).parent.mkdir(parents=True, exist_ok=True)
            (root/name).write_text(content)
        self.git(root, "add", "business")
        index = self.git(root, "write-tree")
        extra = ".agents/skills/devflow-prd/old.md"
        (self.src/extra).write_text("old")
        self.commit()
        self.cli("init")
        (self.src/extra).unlink()
        self.commit()
        self.cli("update")
        self.assertFalse((root/extra).exists())
        self.assertEqual(index, self.git(root, "write-tree"))
        self.assertEqual((root/"openspec/changes/archive/demo/review.md").read_text(), "history")
        self.assertEqual((root/"openspec/specs/demo/spec.md").read_text(), "spec")
        self.assertEqual(self.cli("inspect")["stages"]["deploy"]["mode"], "override")

    def test_locked_with_edit(self):
        self.cli("init")
        (self.dest/"FLOW.md").write_text("mine")
        (self.dest/"review-template.md").unlink()
        self.cli("init", "--locked", code=3)
        self.assertEqual((self.dest/"FLOW.md").read_text(), "mine")
        self.assertTrue((self.dest/"review-template.md").exists())

    def test_source_choice(self):
        alias = "https://example.invalid/flow.git"
        self.env["GIT_CONFIG_VALUE_0"] = alias
        self.cli("init", "--source", alias)
        self.assertEqual(self.cli("update")["source"], alias)
        self.assertEqual(self.cli("version")["source"], alias)
        (self.src/"FLOW.md").write_text("uncommitted")
        self.cli("update", "--source", str(self.src))
        self.assertNotEqual((self.dest/"FLOW.md").read_text(), "uncommitted")
        self.assertNotIn(str(self.src), (self.dest/LOCK).read_text())

    def test_launcher(self):
        subprocess.run([HOME/"bin/devflow", "init", "--root", self.dest], cwd=self.base,
                       env=self.env, check=True, stdout=subprocess.PIPE)
        subprocess.run(["openspec", "new", "change", "example"], cwd=self.dest,
                       check=True, capture_output=True)
        status = subprocess.check_output(["openspec","status","--change","example","--json"],
                                          cwd=self.dest, text=True, stderr=subprocess.PIPE)
        self.assertEqual(json.loads(status)["schemaName"], "devflow")

    def test_protect_config(self):
        self.cli("init")
        (self.dest/"openspec/config.yaml").write_text("schema: [bad")
        self.cli("doctor", code=2)

    def test_moving_head(self):
        from unittest.mock import patch
        sys.path.insert(0, str(HOME/"scripts"))
        import installer
        run = installer.git
        requests = []
        def moving(tmp, *args, **kwargs):
            result = run(tmp, *args, **kwargs)
            if args[0] == "fetch":
                requests.append(args)
                self.advance()
            return result
        with patch.object(installer, "git", moving):
            commit, files = installer.snapshot(str(self.src), None)
        self.assertEqual(len(requests), 1)
        self.assertEqual(commit, self.a)
        self.assertNotEqual(files["FLOW.md"], b"next")

    def test_annotated_tag_and_scale(self):
        self.git(self.src, "tag", "-a", "release", "-m", "annotated")
        self.advance()
        folder = self.dest/"unrelated"
        folder.mkdir()
        for n in range(10000):
            (folder/str(n)).touch()
        self.assertEqual(self.cli("init", "--version", "release")["to"], self.a)
        self.assertFalse(self.cli("init", "--version", "release")["changes"])

    def test_invalid_version(self):
        self.cli("init")
        lock = (self.dest/LOCK).read_bytes()
        self.cli("update", "--version", "missing", code=4)
        self.assertEqual(lock, (self.dest/LOCK).read_bytes())

    def test_timeout_and_auth(self):
        from unittest.mock import patch
        sys.path.insert(0, str(HOME/"scripts"))
        import installer
        for error in [subprocess.TimeoutExpired("git", 90),
                      subprocess.CalledProcessError(128, "git", stderr=b"authentication failed SECRET")]:
            with patch.object(subprocess, "run", side_effect=error), self.assertRaises(installer.Problem) as exc:
                installer.git(self.base, "fetch", remote=True)
            self.assertEqual(exc.exception.code, 4)
            self.assertNotIn("SECRET", str(exc.exception))

    def test_dependency_and_write(self):
        sys.path.insert(0, str(HOME/"scripts"))
        import installer
        from unittest.mock import patch
        self.cli("init")
        old = (self.dest/LOCK).read_bytes()
        p = subprocess.run([sys.executable, "-S", HOME/"scripts/devflow.py", "doctor", "--json"],
                           cwd=self.dest, capture_output=True, text=True)
        self.assertEqual(p.returncode, 2)
        self.assertIn("PyYAML", p.stdout)
        self.assertEqual(old, (self.dest/LOCK).read_bytes())
        original = installer.replace
        def fail(path, state):
            if path.name == "second":
                raise OSError()
            original(path, state)
        with patch.object(installer, "replace", fail), self.assertRaises(installer.Problem) as exc:
            installer.apply(self.dest, self.dest/".git/tx", {"first": None, "second": None},
                            {"first": (b"1", 420), "second": (b"2", 420)}, lambda: None)
        self.assertEqual(exc.exception.code, 5)
        self.assertFalse((self.dest/"first").exists())

    def test_parallel_install(self):
        self.cli("init")
        self.assertTrue((self.dest/"scripts/isolation.py").is_file())
        self.advance()
        store = self.dest/".git/devflow-isolation"
        store.mkdir()
        (store/"a.json").write_text("{}")
        self.cli("update", code=3)

    def test_legacy_snapshot(self):
        # The original installer only selected two Python files and managed subtrees.
        self.cli("init")
        missing = self.dest / "scripts/isolation.py"
        missing.unlink()
        import yaml
        lock = self.dest / LOCK
        data = yaml.safe_load(lock.read_text())
        del data["entries"]["scripts/isolation.py"]
        lock.write_text(yaml.safe_dump(data))
        script = self.dest / "scripts/devflow.py"
        def installed(*args):
            result = subprocess.run([sys.executable, "-B", script, *args, "--json"],
                                    cwd=self.dest, env=self.env, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            return json.loads(result.stdout)
        compat = self.dest / ".agents/skills/devflow-coding/scripts/isolation.py"
        self.assertEqual(compat.read_bytes(), (HOME/"scripts/isolation.py").read_bytes())
        installed("inspect")
        installed("doctor")
        installed("update", "--locked")
        self.assertFalse(missing.exists())
        installed("update")
        self.assertEqual(missing.read_bytes(), (HOME/"scripts/isolation.py").read_bytes())
        installed("doctor")

    def changes(self, count=7, parent=None):
        folders = []
        for n in range(count):
            change = (parent or self.dest)/"openspec/changes"/f"feature-{n}"
            change.mkdir(parents=True)
            (change/"tasks.md").write_text("- [x] 1.1 migrated\n- [ ] 1.2 pending")
            (change/"review.md").write_text("approved original")
            (change/"gates.json").write_text(json.dumps(dict(version=1, change=change.name,
                approvals=[dict(action="td", status="revoked", scope="original")])))
            folders.append(change)
        return folders

    def test_seven(self):
        self.cli("init")
        folders = self.changes()
        target = self.advance()
        business = self.dest/"business"
        business.write_text("staged")
        self.git(self.dest, "add", "business")
        business.write_text("edited")
        (self.dest/"extra").write_text("untracked")
        index = self.git(self.dest, "write-tree")
        def protected():
            return {p:p.read_bytes() for p in [business, self.dest/"extra"] +
                    [p for folder in folders for p in folder.iterdir()]}
        before = protected()
        out = self.cli("update")
        self.assertEqual(len(out["retained"]), 7)
        self.assertEqual(self.cli("version")["commit"], target)
        self.assertEqual(self.git(self.dest, "write-tree"), index)
        self.assertEqual(protected(), before)
        self.assertEqual(self.cli("update")["changes"], {})

    def test_material(self):
        self.cli("init")
        self.changes()
        self.advance()
        self.cli("update")
        versions = self.dest/".devflow/versions"
        self.assertTrue(versions.is_dir())
        self.assertEqual(len(list(versions.iterdir())), 1)
        guide = next(versions.rglob("FLOW.md"))
        guide.write_text("broken")
        self.cli("doctor", code=2)
        self.cli("inspect", "--change", "feature-0", code=3)
        self.cli("update", code=3)

    def test_cross_profile(self):
        self.cli("init")
        other = self.repo("specs")
        self.changes(1, other)
        key = ("--change-root", other, "--change", "feature-0")
        self.advance()
        self.cli("update", "--change-root", other)
        self.env["GIT_ALLOW_PROTOCOL"] = "none"
        out = self.cli("inspect", *key)
        self.assertIn(".devflow/versions/", out["stages"]["coding"]["sources"][0])
        self.assertTrue((self.dest/out["schema"]/"schema.yaml").exists())
        self.assertEqual(self.cli("version", *key)["effective"]["commit"], self.a)
        self.cli("version", "--change", "absent", code=2)

    def test_scope_preservation(self):
        # This test checks the pre-manifest implementation() digest.
        self.cli("init", "--source", HOME, "--version", SINGLE_RELEASE)
        folder = self.changes(1)[0]
        (folder/"specs/demo").mkdir(parents=True)
        for name in ("proposal.md","prd.md","design.md","coding.md","test-report.md",
                     "release.md","specs/demo/spec.md"):
            (folder/name).write_text("evidence")
        def scopes():
            return self.cli("check","--action","production","--change",folder.name,code=3)["scopes"]
        before = scopes()
        self.advance()
        self.cli("update")
        self.assertEqual(scopes(), before)
        rules = self.dest/"AGENTS.md"
        rules.write_text("custom\n"+rules.read_text())
        changed = scopes()
        self.assertNotEqual(before["prepare-release"],changed["prepare-release"])
        self.assertEqual(before["coding"], changed["coding"])
        (self.dest/"biz").touch()
        self.assertNotEqual(changed["production"],scopes()["production"])

    def test_generations(self):
        self.cli("init")
        a = self.changes(1)[0]
        b = self.advance()
        self.cli("update")
        (a.parent/"second").mkdir()
        (self.src/"FLOW.md").write_text("third")
        self.commit()
        self.cli("update")
        self.cli("update","--version",b)
        for key, commit in ((a.name,self.a),("second",b)):
            self.assertEqual(self.cli("version","--change",key)["effective"]["commit"], commit)
        (a.parent/"archive").mkdir()
        a.rename(a.parent/"archive"/a.name)
        self.assertEqual(len(self.cli("version")["retained"]), 1)

    def test_pending_and_expiry(self):
        self.cli("init")
        self.changes(1)
        self.advance()
        store = self.dest/".git/devflow-isolation"
        store.mkdir()
        (store/"feature-0.pending").touch()
        blocked = self.cli("update",code=3)
        self.assertIn("pending",str(blocked["diagnostics"]))
        self.assertEqual(self.cli("version")["commit"],self.a)

    def test_migration(self):
        self.cli("init")
        a, b = self.changes(2)
        target = self.advance()
        self.cli("update")
        args = ("migrate","--change",a.name)
        preview = self.cli(*args,"--dry-run")
        (a/"tasks.md").write_text("changed")
        self.cli(*args,"--apply",preview["plan"],code=3)
        plan = self.cli(*args,"--dry-run")["plan"]
        for _ in range(2):
            self.cli(*args,"--apply",plan)
        self.assertEqual(self.cli("version","--change",a.name)["effective"]["commit"],target)
        self.assertEqual(self.cli("version","--change",b.name)["effective"]["commit"],self.a)

    def test_legacy_seven_scopes(self):
        # Generate the historical managed file set using the released Git objects.
        base = "703df66d74f8d2c97de4f261d9c7d116b353e0f3"
        self.cli("init","--source",HOME,"--version",base)
        folders = self.changes()
        for i,f in enumerate(folders):
            for name in ["proposal.md","prd.md","design.md","coding.md","test-report.md","release.md"][:2+i]:
                (f/name).write_text(f"evidence {i}")
        def original():
            results = []
            for f in folders:
                args = [sys.executable, "-B", "scripts/devflow.py", "check", "--change", f.name,
                        "--action", "production", "--json"]
                p = subprocess.run(args, cwd=self.dest, text=True, capture_output=True, env=self.env)
                self.assertEqual(p.returncode, 3, p.stdout+p.stderr)
                obj = json.loads(p.stdout)
                results.append((obj["scopes"], obj["missing"]))
            return results
        before = original()
        self.cli("update")
        self.assertEqual(before, original())
        self.assertEqual(self.cli("version","--change",folders[1].name)["effective"]["commit"],base)
        self.cli("update","--version",base,"--source",HOME,code=3)

    def test_migrate_workspace(self):
        self.cli("init")
        self.git(self.dest,"add",".")
        self.git(self.dest,"commit","-qm","baseline")
        commit = self.git(self.dest,"rev-parse","HEAD")
        a,b = self.changes(2)
        self.advance()
        self.cli("update")
        opts = ("migrate","--change",a.name,"--base",commit,"--path",self.base/"isolated")
        (self.dest/"mixed").touch()
        self.cli(*opts,"--dry-run",code=3)
        (self.dest/"mixed").unlink()
        plan = self.cli(*opts,"--dry-run")["plan"]
        self.assertFalse((self.base/"isolated").exists())
        self.cli(*opts,"--apply",plan)
        self.assertTrue((self.base/"isolated/.git").exists())
        self.assertFalse((b/"isolation.json").exists())
        key = ("--root",self.base/"isolated","--change-root",self.dest,"--change",a.name)
        self.assertEqual(self.cli("version",*key)["effective"]["commit"],self.cli("version")["commit"])
        out = self.cli("inspect",*key)
        self.assertEqual(out["effective"]["commit"],self.cli("version")["commit"])
        self.assertEqual(self.git(self.base/"isolated","status","--porcelain"),"")

    def text_cli(self, *args, code=0):
        p = subprocess.run([sys.executable, "-B", HOME/"scripts/devflow.py", *args],
                           cwd=self.dest, capture_output=True, env=self.env, text=True)
        self.assertEqual(p.returncode,code,p.stdout+p.stderr)
        return p.stdout

    def test_semver(self):
        self.git(self.src,"tag","-a","v1.2.3","-m","release")
        self.cli("init")
        self.assertEqual(self.cli("version").get("release"), "v1.2.3")
        self.assertEqual(self.cli("version")["version"],2)
        self.assertIn("v1.2.3",self.text_cli("version"))
        self.advance()
        self.assertIsNone(self.cli("update")["toRelease"])
        self.assertIn("未标版本", self.text_cli("version"))
        self.assertIn(self.a,self.text_cli("update","--version","v1.2.3","--verbose"))
        self.git(self.src,"tag","v2.0.0")
        self.git(self.src,"tag","v2.0.1")
        self.assertIsNone(self.cli("update")["toRelease"])

    def test_readable(self):
        self.assertIn("安装", self.text_cli("init"))
        self.changes()
        self.advance()
        self.assertIn("预演", self.text_cli("update","--dry-run"))
        result = self.text_cli("update")
        self.assertIn("7 个",result)
        self.assertNotIn("feature-0",result)
        self.assertIn("feature-0", self.text_cli("version","--verbose"))
        self.assertIn("无需更新",self.text_cli("update"))
        self.assertIn("检查",self.text_cli("doctor"))
        self.assertIn("指引",self.text_cli("inspect"))
        (self.dest/"FLOW.md").write_text("mine")
        blocked = self.text_cli("update",code=3)
        self.assertIn("FLOW.md",blocked)
        self.assertIn("未写入",blocked)

    def test_machine_errors(self):
        for command in ("update","workspace","check","candidate","inspect","migrate"):
            with self.subTest(command=command):
                out = self.cli(command, "--bad-option",code=2)
                self.assertIn("diagnostics",out)
        self.assertEqual(self.cli("init","--verbose")["status"],"ok")
        self.assertIn("migrate",self.text_cli("--help"))

    def test_guide_upgrade(self):
        for name in ("AGENTS.md","README.md","FLOW.md"):
            self.assertIn("migrate", (HOME/name).read_text(),name)

    def test_inflight_rollback(self):
        sys.path.insert(0, str(HOME/"scripts"))
        import installer
        from unittest.mock import patch
        self.cli("init")
        a = self.changes(1)[0]
        self.advance()
        old = (self.dest/LOCK).read_bytes()
        initial = (self.dest/"FLOW.md").read_bytes()
        original = installer.validate
        def edit(root, flow):
            original(root, flow)
            (a/"tasks.md").write_text("concurrent")
        args = type("Args", (), dict(root=self.dest, command="update", locked=False, version=None,
                        dry_run=False, source=str(self.src), change_root=None))
        result = dict(conflicts=[], diagnostics=[], blockers=[])
        with patch.object(installer,"validate",edit), self.assertRaises(installer.Problem):
            installer.execute(args,result)
        self.assertEqual((a/"tasks.md").read_text(),"concurrent")
        self.assertEqual((self.dest/LOCK).read_bytes(),old)
        self.assertEqual((self.dest/"FLOW.md").read_bytes(),initial)
        self.assertFalse((self.dest/".devflow/versions").exists())

    def test_damaged_lock(self):
        import yaml
        self.cli("init")
        self.changes(1)
        self.advance()
        self.cli("update")
        path = self.dest/LOCK
        lock = yaml.safe_load(path.read_text())
        lock["migrations"] = [dict(key="suspicious")]
        path.write_text(yaml.safe_dump(lock))
        self.cli("version",code=2)

    def test_unavailable_master(self):
        self.cli("init")
        parent = self.repo("external")
        self.changes(1,parent)
        self.advance()
        self.cli("update","--change-root",parent)
        (self.src/"FLOW.md").write_text("newest")
        self.commit()
        self.cli("update",code=3)
        self.cli("update","--change-root",parent)

    def test_legacy_approved(self):
        base = "703df66d74f8d2c97de4f261d9c7d116b353e0f3"
        self.cli("init","--source",HOME,"--version",base)
        (self.dest/".devflow/config.yaml").write_text(
            "version: 1\nskills: {deploy: {mode: override, path: .devflow/custom}}")
        (self.dest/".devflow/custom").mkdir()
        custom = self.dest/".devflow/custom/SKILL.md"
        custom.write_text("---\nname: local\ndescription: custom\n---\nproject")
        a = self.changes(7)[0]
        (a/"specs/demo").mkdir(parents=True)
        for name in ["proposal.md","prd.md","design.md","coding.md","test-report.md",
                     "release.md","specs/demo/spec.md"]:
            (a/name).write_text("example")
        (a/"tasks.md").write_text("- [x] 1.1 approved")
        gates = dict(version=1,change=a.name,approvals=[],checks={"AC-1":"pass"},
                     tasks={"1.1":dict(red="assertion",green="pass",regression="pass",evidence="test")},
                     deliveries={"backend":dict(environment="fixture",artifact="v1")})
        def check(code):
            p = subprocess.run([sys.executable, "-B", "scripts/devflow.py","check","--action","production",
                                "--change",a.name,"--json"], cwd=self.dest,env=self.env,capture_output=True,text=True)
            self.assertEqual(p.returncode,code,p.stderr+p.stdout)
            return json.loads(p.stdout)
        record = a/"gates.json"
        record.write_text(json.dumps(gates))
        for action,scope in check(3)["scopes"].items():
            gates["approvals"].append(dict(action=action,scope=scope,reference="approved original",
                                            date="2026-12-14",repo="backend",status="approved"))
        record.write_text(json.dumps(gates))
        before = check(0)
        self.cli("update")
        self.assertEqual(before["scopes"], check(0)["scopes"])
        self.assertEqual(record.read_text(), json.dumps(gates))
        gates["deliveries"]["backend"]["artifact"]="v2"
        record.write_text(json.dumps(gates))
        self.assertEqual(check(3)["missing"], ["production"])
        custom.write_text(custom.read_text()+" new plan")
        self.assertIn("prepare-release",check(3)["missing"])

    def test_bound_worktree(self):
        self.cli("init")
        self.git(self.dest,"add",".")
        self.git(self.dest,"commit","-qm","base")
        base = self.git(self.dest,"rev-parse","HEAD")
        a = self.changes(1)[0]
        path = self.base/"work"
        self.cli("workspace","--action","start","--change",a.name,"--base",base,"--path",path)
        self.advance()
        initial = (path/LOCK).read_bytes()
        self.cli("update")
        self.assertEqual(initial,(path/LOCK).read_bytes())
        self.assertEqual(self.cli("workspace","--action","status","--change",a.name)["path"],str(path))
        self.cli("update","--root",path,"--change-root",self.dest,code=3)
        self.assertEqual(initial,(path/LOCK).read_bytes())

    def test_error_summary(self):
        self.cli("init")
        self.changes(1)
        self.advance()
        (self.dest/"FLOW.md").write_text("mine")
        out = self.cli("update",code=3)
        self.assertIn("FLOW.md",out["conflicts"])
        self.assertIn("本地修改",self.text_cli("update",code=3))

    def test_locked_profile_repair(self):
        self.cli("init")
        self.changes(2)
        self.advance()
        self.cli("update")
        guide = next((self.dest/".devflow/versions").rglob("FLOW.md"))
        expected = guide.read_bytes()
        lock = (self.dest/LOCK).read_bytes()
        guide.unlink()
        self.cli("update","--locked","--dry-run")
        self.assertFalse(guide.exists())
        self.cli("update","--locked")
        self.assertEqual(guide.read_bytes(),expected)
        self.assertEqual(lock,(self.dest/LOCK).read_bytes())
        guide.write_text("editing")
        self.cli("update","--locked",code=3)
        self.assertEqual(guide.read_text(),"editing")

    def test_archive_then_downgrade(self):
        self.cli("init")
        a = self.changes(1)[0]
        self.advance()
        self.cli("update")
        (a.parent/"archive").mkdir()
        a.rename(a.parent/"archive"/("2026-12-14-"+a.name))
        self.cli("update","--source",HOME,"--version","703df66d74f8d2c97de4f261d9c7d116b353e0f3")
        self.cli("doctor")

    def test_help_and_json(self):
        for cmd in ("init","version","doctor","migrate","check","candidate"):
            result = self.cli(cmd,"--help")
            self.assertIn("help",result)
        self.cli("init")
        info = self.cli("version", "--verbose")
        self.assertNotEqual(info["launcher"], "installer.py")
        self.assertIn("recovery",self.cli("update"))

    def test_compatible_revision(self):
        self.cli("init")
        self.changes(1)
        script = self.src/"scripts/devflow.py"
        script.write_text(script.read_text()+"\n# next patch release\n")
        self.commit()
        self.cli("update")
        self.assertEqual(self.cli("version","--change","feature-0")["effective"]["commit"],self.a)
        script.write_text("# unsupported checker")
        self.commit()
        self.cli("update",code=3)

    def test_compact_paths(self):
        self.cli("init")
        self.changes(1)
        self.advance()
        self.cli("update")
        key = ("--change","feature-0")
        import re
        self.assertIsNone(re.search("[a-f0-9]{40}",self.text_cli("inspect",*key)))
        self.assertIn(".devflow/versions/",self.text_cli("inspect",*key,"--verbose"))
        self.assertNotIn("None",self.text_cli("version",*key,"--verbose"))
