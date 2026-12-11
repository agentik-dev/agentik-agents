#!/usr/bin/python3
"""Fill row tw53-attr-screen: the write screen's attributes file cases after tw50.

n414, `_attr_strange` skips a folder on the way that is a link, so `refused` never names a file
outside the tree. n415, on a case-folding volume a FIFO attributes file is named once, as its
folder lists it, and the early screen's `known` filter compares case-folded, so a tracked
`doc/.GitAttributes` turned FIFO stalls the listing as a tracked `.gitattributes` does. n416,
under `split` the early screen leaves a path named in `skip`, as main's `ok`. n417, n406's test
skips below git 2.43, as its sibling reads that version.

Run as `python3 tests/test_tw53_attr_screen.py [Class]`. Every repo a throwaway in a temp
folder, every key made up; no turn and no check runs. Stdlib, 3.9.
"""
import os
import sys
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
sys.path.insert(0, HERE)
import test_tw14_screen as S  # noqa: E402  (its throwaway repo and worktree)
import test_tw45_write_attrs as T45  # noqa: E402  (n406's test)

W = S.W


class Timed(S.Screen):
    base_files = {"m.py": "x = 1\n", "doc/t.md": "t\n"}

    def timed_settle(self, split, limit=4, **kw):
        with mock.patch.object(W, "TIMEOUT_SEC", limit):
            t = time.monotonic()
            rec = self.settle(split=split, **kw)
        return rec, time.monotonic() - t


# -- n414: a folder on the way that is a link ----------------------------------------------------

class LinkedFolderTest(Timed):
    def setUp(self):
        super().setUp()
        out = os.path.join(self.d, "out")
        S.put(os.path.join(out, "t.md"), "t\n")
        os.mkfifo(os.path.join(out, ".gitattributes"))
        S.shutil.rmtree(os.path.join(self.tree, "doc"))
        os.symlink(out, os.path.join(self.tree, "doc"))

    def test_attr_strange_reads_nothing_through_the_link(self):
        self.assertEqual(W._attr_strange(self.tree, ["doc/t.md", "doc/sub/u.md"]), [])

    def test_the_link_is_refused_by_its_kind_as_at_main(self):
        for split, want in ((True, ["doc", "doc/t.md"]), (False, ["doc"])):
            with self.subTest(split=split):
                rec, took = self.timed_settle(split)
                self.assertEqual((rec["commit"], rec["refused"]), ("refused:kind", want), rec)
                self.assertLess(took, 3)
        self.assertEqual(self.branch_head(), self.base)


# -- n415: a case-folding volume ---------------------------------------------------------------

class CaseFoldTest(Timed):
    base_files = {"m.py": "x = 1\n", "doc/t.md": "t\n", "doc/.GitAttributes": "*.md -diff\n"}

    def setUp(self):
        super().setUp()
        if not W._folds(self.tree):
            self.skipTest("a case-sensitive volume: nothing changes there")

    def test_a_new_fifo_is_named_once(self):
        os.makedirs(os.path.join(self.tree, "new"))
        os.mkfifo(os.path.join(self.tree, "new", ".GitAttributes"))
        self.put("new/a.md", "a\n")
        self.assertEqual(W._attr_strange(self.tree, ["new/a.md"]), ["new/.GitAttributes"])
        for split in (True, False):
            with self.subTest(split=split):
                rec, _took = self.timed_settle(split)
                self.assertEqual((rec["commit"], rec["refused"]),
                                 ("refused:kind", ["new/.GitAttributes"]), rec)

    def tracked_fifo(self, name):
        os.unlink(os.path.join(self.tree, "doc", ".GitAttributes"))
        os.mkfifo(os.path.join(self.tree, "doc", name))
        self.put("doc/t.md", "u\n")
        rec, _took = self.timed_settle(True, 2)
        self.assertEqual(rec["commit"], "refused:git", rec)
        self.assertEqual(self.branch_head(), self.base)

    def test_a_tracked_one_turned_fifo_stalls_the_listing_as_gitattributes_does(self):
        self.tracked_fifo(".GitAttributes")

    def test_a_tracked_one_made_again_in_another_case(self):
        self.tracked_fifo(".gitattributes")


# -- n416: `skip` under `split` ----------------------------------------------------------------

class SkipTest(Timed):
    def setUp(self):
        super().setUp()
        t = time.time() - 100       # no racily clean `doc/t.md` for `git status` to hash
        os.utime(os.path.join(self.tree, "doc", "t.md"), (t, t))
        self.git("update-index", "-q", "--refresh", cwd=self.tree)
        os.mkfifo(os.path.join(self.tree, "doc", ".gitattributes"))
        self.put("x.md", "x\n")

    def test_a_skipped_fifo_is_left_under_split(self):
        rec, took = self.timed_settle(True, skip=["doc/.gitattributes"])
        self.assertEqual((rec["refused"], rec["paths"]), ([], ["x.md"]), rec)
        self.assertNotEqual(self.branch_head(), self.base)
        self.assertLess(took, 3)

    def test_without_split_it_is_refused_as_ever(self):
        rec, _took = self.timed_settle(False, skip=["doc/.gitattributes"])
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:kind", ["doc/.gitattributes"]),
                         rec)


# -- n417: n406's test below git 2.43 ----------------------------------------------------------

class SparseVersionTest(unittest.TestCase):
    def test_n406s_test_skips_below_git_2_43(self):
        result = unittest.TestResult()
        case = T45.SparseIndexEntryTest("test_a_changed_file_inside_the_sparse_entry")
        with mock.patch.object(T45, "git_version", return_value=(2, 42)):
            case.run(result)
        self.assertEqual((len(result.skipped), result.failures, result.errors), (1, [], []))


if __name__ == "__main__":
    unittest.main()
