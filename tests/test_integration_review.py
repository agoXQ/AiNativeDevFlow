"""Source review and recovery in a real detached integration worktree."""
import hashlib
import subprocess
import sys
import unittest

import test_release
from test_release import git


class IntegrationReview(unittest.TestCase):
    def setUp(self):
        self.case = test_release.Release()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.case.data["resolution"] = dict(status="compatible", proof="reviewed combined behavior")

    def test_unreviewed_staged_changes(self):
        t = self.case
        t.stage()
        extra = t.integration / "额外修改"
        extra.write_bytes(b"\0semantic fix")
        git(t.integration, "add", extra.name)
        denied = t.run_action("freeze", 3)
        self.assertIn("resolution.diff", str(denied["missing"]))
        self.assertEqual(git(t.integration, "rev-parse", "HEAD"), t.base)
        t.data["resolution"]["diff"] = "f"*64
        t.run_action("freeze", 3)
        patch = subprocess.check_output(["git", "-C", t.integration, "diff", "--no-ext-diff",
                                         "--no-textconv", "--binary", "--full-index", "--cached",
                                         t.base])
        digest = hashlib.sha256(patch).hexdigest()
        t.data["resolution"]["diff"] = digest
        frozen = t.run_action("freeze")
        self.assertEqual(frozen["manifest"]["sources"][-1]["diff"], digest)
        self.assertEqual(t.run_action("freeze")["commit"], frozen["commit"])

    def test_filter_sort_and_page_in_conflict(self):
        t = self.case
        name = "page.py"
        t.add_source("b", name=name)
        header = "rows = [(1, False), (4, True), (3, True), (2, True)]\n"
        source = t.commit(t.paths["b"], name, header+"print(sorted(rows)[:2])\n")
        digest = t.cli("candidate", "inspect")["digest"]
        with (t.changes/"b/review.md").open("a") as f:
            f.write(f"reviewed service 1 {source} {digest} sort and paginate\n")
        t.data["source"].update(commit=source, diff=digest, review="sort and paginate")
        live = t.commit(t.repo, name, header+"print([n for n, allowed in rows if allowed])\n")
        t.data["observed"].update(base=live, main=live)
        self.assertEqual(t.stage()["conflicts"], [name])
        page = t.integration/name

        def output(body):
            page.write_text(header+body)
            return subprocess.check_output([sys.executable, "-I", page], text=True).strip()

        # The first resolution hides private data, but returns only one visible row.
        self.assertEqual(output("print([n for n, ok in sorted(rows)[:2] if ok])"), "[2]")
        self.assertEqual(output("visible = sorted(n for n, ok in rows if ok)\n"
                                "print(visible[:2], visible[2:4])"), "[2, 3] [4]")
        git(t.integration, "add", name)
        t.data["resolution"]["proof"] = "permission before sort and page, [2, 3] [4]"
        frozen = t.run_action("freeze")
        self.assertEqual(frozen["members"], ["b"])
        self.assertEqual(git(t.repo, "rev-parse", "HEAD"), live)
        self.assertEqual(git(t.paths["b"], "rev-parse", "HEAD"), source)

    def test_retry_after_aborted_merge(self):
        t = self.case
        t.stage()
        git(t.integration, "merge", "--abort")
        self.assertEqual(t.stage()["state"], "staged")
        self.assertTrue((t.integration/"a").is_file())
        self.assertEqual(git(t.integration, "rev-parse", "MERGE_HEAD"), t.data["source"]["commit"])
        self.assertEqual(t.freeze()["members"], ["a"])

    def test_retry_keeps_manual_edits(self):
        t = self.case
        t.stage()
        git(t.integration, "merge", "--abort")
        (t.integration/"app").write_text("local edit")
        t.run_action("stage", 3, path=t.integration)
        self.assertEqual((t.integration/"app").read_text(), "local edit")
        self.assertFalse((t.integration/"a").exists())

    def test_discarded_resolution_never_counts_as_delivery(self):
        t = self.case
        t.add_source("b")
        main = t.commit(t.repo, "b", "feature A")
        t.data["observed"]["main"] = main
        t.data["associations"] = [dict(commit=main, change="a", proof="A on main",
                                       disposition="included")]
        self.assertEqual(t.stage()["conflicts"], ["b"])
        (t.integration/"b").write_text("feature A")
        git(t.integration, "add", "b")
        t.run_action("freeze", 3)
        self.assertEqual(git(t.integration, "rev-parse", "HEAD"), main)
