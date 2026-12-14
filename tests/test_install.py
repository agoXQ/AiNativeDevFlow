import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

HOME = Path(__file__).resolve().parents[1]
OFFICIAL = 'https://github.com/agoXQ/AiNativeDevFlow.git'
LOCK = '.devflow/lock.yaml'


class Install(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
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
        self.cli("update", "--dry-run", code=3)
        self.cli("init", code=3)
        self.cli("update", code=3)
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
