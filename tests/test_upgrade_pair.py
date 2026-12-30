"""Rehearse the two independent upgrades against local repositories only."""
import subprocess
import unittest

import test_install as base


class Pair(unittest.TestCase):
    repo = base.Install.repo
    git = base.Install.git
    cli = base.Install.cli
    commit = base.Install.commit
    advance = base.Install.advance
    changes = base.Install.changes

    def setUp(self):
        base.Install.setUp(self)
        self.front = self.repo("client")
        self.roots = [self.dest, self.front]
        for root in self.roots:
            self.cli("init","--root", root)
            (root/"business").write_text("staged\n")
            self.git(root,"add","business")
            (root/"business").write_text("second\n")
            (root/"business").chmod(0o755)
            (root/"draft").write_text("not added")
        self.folder = self.changes(1)[0]
        self.n = self.advance()
        self.before = self.records()

    def records(self):
        return [(self.git(root, "write-tree"), (root/"business").read_bytes(),
                 (root/"business").stat().st_mode, (root/"draft").read_bytes(),
                 (self.folder/"gates.json").read_bytes()) for root in self.roots]

    def update(self, root, *options, code=0):
        return self.cli("update","--root",root,"--version",self.n,
                        "--change-root",self.dest,*options,code=code)

    def previews(self, codes=(0,0)):
        return [self.update(root,"--dry-run",code=code)
                for root,code in zip(self.roots,codes)]

    def active(self, root, key=None):
        return self.cli("version", "--root", root, "--change-root",self.dest,
                        *(("--change",key) if key else ()))

    def verify(self):
        for root in self.roots:
            self.assertEqual(self.active(root)["commit"], self.n)
            old = self.active(root,self.folder.name)["effective"]
            self.assertEqual(old["commit"], self.a)
            self.cli("doctor","--root",root)
            subprocess.run(["openspec","schema","validate","devflow"], cwd=root,
                           check=True,capture_output=True,env=self.env)
            self.assertFalse(self.update(root)["changes"])
        self.assertEqual(self.before,self.records())

    def test_two_previews_before_first_write(self):
        path = self.front/"FLOW.md"
        original = path.read_bytes()
        path.write_text("local edit")
        previews = self.previews((0,3))
        self.assertTrue(previews[1]["conflicts"])
        self.assertEqual([self.active(r)["commit"] for r in self.roots],[self.a]*2)
        path.write_bytes(original)
        previews = self.previews()
        for root,preview in zip(self.roots,previews):
            self.update(root, "--expect-plan",preview["plan"])
        self.verify()
        guide = (base.HOME/"FLOW.md").read_text()
        self.assertTrue("两仓均预演通过" in guide and "--expect-plan" in guide,
                        "the runbook must require both successful previews and per-repo plans")

    def test_resume_during_split_upgrade(self):
        back,front = self.previews()
        self.update(self.dest,"--expect-plan",back["plan"])
        (self.folder.parent/"between").mkdir()
        (self.src/"FLOW.md").write_text("unselected version")
        self.commit()
        self.update(self.front,"--expect-plan",front["plan"],code=3)
        self.assertEqual(self.active(self.dest)["commit"], self.n)
        self.assertEqual(self.active(self.front)["commit"], self.a)
        done,retry = self.previews()
        self.assertFalse(done["changes"])
        self.update(self.front, "--expect-plan",retry["plan"])
        self.verify()
        self.assertEqual(self.active(self.dest,"between")["effective"]["commit"],self.n)
        self.assertEqual(self.active(self.front,"between")["effective"]["commit"],self.a)
        self.assertTrue("仅续作未完成仓" in (base.HOME/"FLOW.md").read_text(),
                        "the runbook must distinguish completed and incomplete upgrades")
