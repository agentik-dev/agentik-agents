#!/usr/bin/python3
"""Fill row tw29-screen-trial: the commit screen's and the trial's S4 rows.

n306, `lost()` with neither `head` nor `from_sha` reads the attributes at the worktree's
`HEAD`, and where no base can be read it runs no plain `git status` while a filter is
configured (a git before 2.40, whose fallback the tests stand in for).

Run as `python3 tests/test_tw29_screen_trial.py [Class]`. Every repo a throwaway in a temp
folder, every key made up; no turn runs and no check but a stand-in. Stdlib, 3.9.
"""
import os
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
sys.path.insert(0, HERE)
import test_tw14_screen as S  # noqa: E402  (its throwaway repo and worktree)
import test_tw15_trial_union as U  # noqa: E402  (its throwaway repo and helpers' branches)
import test_tw20_write_screen as V  # noqa: E402  (its configured filter)

W, T = S.W, U.T


# -- n306: `lost()` with no base in its record ----------------------------------------------------

class LostNoBaseTest(V.Filter):
    def dirty(self):
        later = S.time.time() + 100      # stat-dirty: a status hashes n.txt again
        os.utime(os.path.join(self.tree, "n.txt"), (later, later))
        self.put(".gitattributes", "*.txt filter=mark\n")

    def rec(self, **kw):
        rec = dict(self.w, state="running", **kw)
        rec.pop("from_sha", None)
        return rec

    def test_n306_lost_with_no_head_and_no_from_sha_reads_the_trees_head(self):
        self.configure()
        self.dirty()
        found = W.lost(self.rec(), home=self.home)
        self.assertFalse(os.path.exists(self.mark), "the clean filter ran")
        self.assertEqual((found["paths"], found["refused"]), ([".gitattributes"], False))

    def old_git(self):
        """`listing` as a git before 2.40 runs it: `--attr-source` is an unknown option."""
        real = W.listing

        def listing(tree, attrs=None):
            if attrs:
                raise W.WriteError("write.list", path=tree, why="unknown option: --attr-source")
            return real(tree)
        return mock.patch.object(W, "listing", listing)

    def test_n306_on_an_old_git_with_a_filter_the_plain_status_is_not_run(self):
        self.configure()
        self.dirty()
        with self.old_git():
            found = W.lost(self.rec(), home=self.home)
        self.assertFalse(os.path.exists(self.mark), "the clean filter ran")
        self.assertEqual((found["paths"], found["refused"]), ([], True))
        self.assertEqual(len(found["lines"]), 1)
        self.assertIn("worktree remove --force", found["lines"][0])

    def test_n306_on_an_old_git_with_no_filter_the_plain_status_lists(self):
        self.put("new.txt", "x\n")
        with self.old_git():
            found = W.lost(self.rec(head=self.base), home=self.home)
        self.assertEqual((found["paths"], found["refused"]), (["new.txt"], False))


if __name__ == "__main__":
    unittest.main()
