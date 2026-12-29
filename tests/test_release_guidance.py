"""Check the release handoff examples shipped with the framework."""
import json
from pathlib import Path
import re
import unittest


HOME = Path(__file__).resolve().parents[1]


def read(name):
    return (HOME / name).read_text(encoding="utf-8")


class ReleaseGuidance(unittest.TestCase):
    def test_protocol_selection(self):
        for name in ("AGENTS.md", "README.md", "FLOW.md"):
            with self.subTest(name=name):
                text = read(name)
                self.assertTrue("retained-v2" in text and "retained-v1" in text, name)
                self.assertNotIn("仅单发一个变更", text)
        self.assertIn("documentation", read("FLOW.md"))

    def test_integration_conflicts(self):
        coding = read(".agents/skills/devflow-coding/SKILL.md")
        testing = read(".agents/skills/devflow-test/SKILL.md")
        for scenario in ("权限", "排序", "分页", "条数", "单位", "PRD", "TD"):
            self.assertIn(scenario, coding + testing)
        for action in ("plan", "stage", "freeze", "export"):
            self.assertIn(action, testing)

    def test_target_and_plan_examples(self):
        examples = [json.loads(block) for block in re.findall(
            r"```json\n(.*?)\n```", read("FLOW.md"), re.S)]
        targets = [obj for obj in examples if "targets" in obj]
        self.assertEqual(len(targets), 1, "缺少 releases/targets.json 示例")
        self.assertEqual(targets[0]["version"], 1)
        target, = targets[0]["targets"]
        self.assertEqual(set(target), {"repoId", "repo", "ref", "environment", "targetId", "trigger"})
        self.assertTrue(target["ref"].startswith("refs/heads/"))
        self.assertIn(target["trigger"], ("manual", "on-merge"))
        plan, = [obj for obj in examples if "observed" in obj]
        self.assertEqual(plan["target"], target)
        self.assertEqual(plan["source"]["change"], "b")
        previous, = plan["associations"]
        self.assertEqual(previous["commit"], plan["observed"]["main"])
        self.assertEqual((previous["change"], previous["disposition"]), ("a", "included"))

    def test_shared_decisions_and_recovery(self):
        flow = read("FLOW.md")
        for field in ("memberScopes", "groups", "--release", "--observed-base", "expectedRevision"):
            self.assertIn(field, flow)
        deploy = read(".agents/skills/devflow-deploy/SKILL.md")
        for step in ("已合入待发布", "on-merge", "production", "begin", "record", "recover",
                     "archive", "allSealed", "纯文档"):
            self.assertIn(step, deploy)

    def test_evidence_templates(self):
        for name, fields in {
            "review-template.md": ("产品验收", "生产授权", "targetId", "group", "scope"),
            "coding.md": ("Red / Green / Refactor", "来源", "冲突"),
            "test.md": ("AC", "预期", "实测", "整版清单", "testRun", "buildRun"),
            "deploy.md": ("回滚", "授权记录", "冒烟", "operationId", "回执", "恢复"),
        }.items():
            with self.subTest(name=name):
                text = read(name if name.startswith("review") else "openspec/schemas/devflow/templates/" + name)
                for field in fields:
                    self.assertIn(field, text)
