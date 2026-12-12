import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/devflow.py"


class Flow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.config = self.root / ".devflow/config.yaml"
        self.config.parent.mkdir()
        for stage in "prd td coding test deploy".split():
            self.skill(".agents/skills/devflow-" + stage)
        self.skill("custom")
        self.skill("stack")

    def skill(self, path):
        folder = self.root / path
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text("---\nname: example\ndescription: example\n---\ntouch marker\n")

    def call(self, *args, code=0):
        p = subprocess.run([sys.executable, SCRIPT, *args, "--root", self.root, "--json"],
                           cwd=self.root, capture_output=True, text=True)
        self.assertEqual(p.returncode, code, p.stdout + p.stderr)
        return json.loads(p.stdout)

    def deploy(self, config=None):
        if config:
            self.config.write_text("version: 1\n" + config)
        return self.call("inspect")["stages"].get("deploy", {}).get("sources")

    def test_default(self):
        default = [".agents/skills/devflow-deploy/SKILL.md"]
        self.assertEqual(self.deploy(), default)
        self.assertEqual(self.deploy("skills: {}"), default)
        self.assertEqual(self.deploy("stack: {deploy: stack}"), ["stack/SKILL.md"])

    def test_invalid(self):
        (self.root / "loop").symlink_to("loop")
        (self.root / "out").symlink_to(self.root.parent)
        for cfg in ["version: true", "version: 1\nversion: 1", "", "version: 2",
                    "version: 1\nbad: SECRET", "version: 1\nskills: {deploy: {mode: typo}}",
                    "version: 1\nskills: {deploy: {mode: extend, path: custom, base: stack}}",
                    "version: 1\nstack: {test: &a stack, td: *a}"] + [
                    "version: 1\nstack: {deploy: " + x + "}" for x in
                    ["out", "loop", "../", "/tmp", "missing", ".devflow"]]:
            with self.subTest(cfg=cfg):
                self.config.write_text(cfg)
                self.assertNotIn("SECRET", str(self.call("inspect", code=2)))

    def test_extend(self):
        cfg = "stack: {deploy: stack}\nskills: {deploy: {mode: extend, path: custom"
        self.assertEqual(self.deploy(cfg+"}}"), ["stack/SKILL.md", "custom/SKILL.md"])
        self.assertEqual(self.deploy(cfg+", base: default}}")[0], ".agents/skills/devflow-deploy/SKILL.md")
        self.assertEqual(self.deploy(cfg.replace("custom","stack")+"}}"), ["stack/SKILL.md"])

    def test_override(self):
        self.assertEqual(self.deploy("skills: {deploy: {mode: override, path: custom}}"), ["custom/SKILL.md"])
        self.assertFalse((self.root / "marker").exists())

    def init_change(self):
        subprocess.run(["git", "init", "-q", self.root], check=True)
        self.folder = self.root / "openspec/changes/demo"
        (self.folder / "specs/demo").mkdir(parents=True)
        for name in ["proposal.md", "prd.md", "specs/demo/spec.md", "design.md",
                     "coding.md", "test-report.md", "release.md"]:
            (self.folder / name).write_text("evidence")
        (self.folder / "tasks.md").write_text("- [x] 1.1 task")
        (self.folder / "review.md").write_text("user confirmed demo")
        self.deploy("skills: {deploy: {mode: override, path: custom}}")
        self.data = dict(version=1, change="demo", approvals=[], tasks={"1.1": {
            "red": "assertion", "green": "pass", "regression": "pass", "evidence": "coding.md"}},
            checks={"AC-1": "pass"}, deliveries={self.root.name: {
                "environment": "prod", "artifact": "abc", "smoke": "pass", "status": "success"}})

    def gate(self, action, code=3, extra=()):
        (self.folder / "gates.json").write_text(json.dumps(self.data))
        return self.call("check", "--change", "demo", "--action", action, *extra, code=code)

    def approve(self):
        for action in ["td", "coding", "prepare-release", "production"]:
            result = self.gate(action)
            self.assertIn(action, result["missing"])
            self.data["approvals"].append(dict(action=action, repo=self.root.name, scope=result["scopes"][action],
                status="approved", date="2026-12-12", reference="user confirmed demo"))
            self.assertTrue(self.gate(action, 0)["allowed"])

    def test_decisions(self):
        self.init_change()
        self.approve()
        self.gate("archive", 0)
        self.data["approvals"][0]["reference"] = "absent"
        self.gate("coding")

    def test_failures(self):
        self.init_change()
        self.approve()
        task = self.data["tasks"]["1.1"]
        for reason in ["environment", ""]:
            task["red"] = reason
            self.gate("test")
        task["red"] = "assertion"
        for outcome in ["failed", "blocked", "untested"]:
            self.data["checks"]["AC-1"] = outcome
            self.gate("prepare-release")
        self.data["checks"]["AC-1"] = "pass"
        self.data["deliveries"][self.root.name]["smoke"] = "failed"
        self.gate("archive")

    def test_stale(self):
        self.init_change()
        self.approve()
        tasks = self.folder / "tasks.md"
        tasks.write_text("- [ ] 1.1 task")
        self.gate("coding", 0)
        self.gate("test")
        tasks.write_text("- [x] 1.1 task")
        self.data["deliveries"][self.root.name]["environment"] = "second"
        self.gate("production")
        (self.root / "app.py").write_text("changed")
        self.gate("prepare-release")
        (self.folder / "design.md").write_text("changed")
        self.gate("coding")
        (self.folder / "prd.md").write_text("changed")
        self.gate("td")

    def test_two_repos(self):
        self.init_change()
        self.approve()
        primary = self.root
        self.root = primary / "frontend"
        subprocess.run(["git", "init", "-q", self.root], check=True)
        import shutil
        shutil.copytree(primary / ".agents", self.root / ".agents")
        self.assertEqual(self.deploy(), [".agents/skills/devflow-deploy/SKILL.md"])
        result = self.gate("production", extra=("--change-root", primary))
        self.assertIn("production", result["missing"])
        self.assertIn("prepare-release", result["missing"])
        self.root = primary
        self.assertEqual(self.deploy(), ["custom/SKILL.md"])

    def test_recovery(self):
        self.init_change()
        self.assertIn("recover", str(self.call("check", "--change", "demo", "--action", "td", code=3)))
        self.data["tasks"] = []
        self.gate("test", 2)

    def test_nested_task(self):
        self.init_change()
        (self.folder / "tasks.md").write_text("- [x] 1.1 done\n  - [ ] 1.2 missed")
        self.assertIn("TDD 1.2", self.gate("test")["missing"])

    def test_broken_skill(self):
        (self.root / "custom/SKILL.md").write_text("---\nname: x\n---\n")
        self.config.write_text("version: 1\nskills: {deploy: {mode: override, path: custom}}")
        self.assertIn("deploy", str(self.call("inspect", code=2)))

    def test_large_workspace(self):
        unrelated = self.root / "business"
        unrelated.mkdir()
        before = self.call("inspect")
        for i in range(10000):
            (unrelated / str(i)).touch()
        self.assertEqual(before, self.call("inspect"))

    def test_document_delivery(self):
        self.init_change()
        self.approve()
        self.data["approvals"].pop()
        self.data["deliveries"][self.root.name].update(environment="documentation", reason="docs only")
        self.gate("production")
        self.gate("archive", 0)

    def test_default_schema_routes(self):
        import yaml
        schema = SCRIPT.parents[1] / "openspec/schemas/devflow/schema.yaml"
        config = yaml.safe_load(schema.read_text())
        for item in config["artifacts"]:
            self.assertIn("inspect", item["instruction"])
            self.assertNotIn("devflow-", item["instruction"])
        self.assertIn("inspect", config["apply"]["instruction"])

    def test_missing_required_check(self):
        self.init_change()
        (self.folder / "specs/demo/spec.md").write_text("AC-1 AC-2")
        self.assertIn("required checks", self.gate("prepare-release")["missing"])

    def test_bad_config_type(self):
        self.config.write_text("version: 1\nstack: {deploy: 42}")
        self.assertIn("deploy", str(self.call("inspect", code=2)))
