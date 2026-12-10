#!/usr/bin/python3
"""Fill row tw19-merge-gaps: two gaps a merge of helpers' branches left open.

n275, the write side: a prose `HEAD` could become a git folder's head by a clean three-way merge
of two line edits (`ref:` on line 1 on one branch, `refs/heads/main` on line 3 on another). A
changed `HEAD` (by name, as a folding volume reads it) is now refused where its new bytes or its
base's bytes hold `ref:` or a run of 40 hex characters anywhere.

Run as `python3 tests/test_tw19_merge_gaps.py [Class]`. Every repo a throwaway in a temp folder,
every key made up; no turn runs and no check but a stand-in. Stdlib, 3.9.
"""
import os
import subprocess
import sys
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "plugin", "lib"))
sys.path.insert(0, HERE)
import test_tw14_screen as S  # noqa: E402  (its throwaway repo and worktree)

W = S.W


class HeadMerge(S.Screen):
    """n275: the review's `probe_lines3.py`, each branch settled as a helper's."""

    def wt(self, name):
        tree = os.path.join(self.repo, ".claude", "worktrees", name)
        w = dict(self.w, worktree=tree, branch=name, from_sha=self.git("rev-parse", "main"))
        self.assertIsNone(W.make(w))
        return w

    def go(self, name, files, split=True):
        w = self.wt(name)
        for rel, text in files.items():
            S.put(os.path.join(w["worktree"], rel), text)
        return W.settle(w, state="ok", label="t", run=name, home=self.home, split=split)

    def test_n275_two_line_edits_cannot_merge_into_a_head(self):
        mark = os.path.join(self.d, "marked")
        store = self.go("store", {"fx/u/objects/info/keep": "", "fx/u/refs/heads/keep": ""})
        self.assertEqual(store["commit"], "ok", store)
        self.assertEqual(self.go("doc", {"fx/u/HEAD": "doc\n\nfoo\n"})["commit"], "ok")
        self.git("merge", "-q", "--no-edit", "doc")
        for split in (True, False):
            a = self.go("a%d" % split, {"fx/u/HEAD": "ref:\n\nfoo\n"}, split)
            self.assertEqual((a["commit"], a["refused"]), ("refused:nested", ["fx/u/HEAD"]),
                             (split, a))
        b = self.go("b", {"fx/u/HEAD": "doc\n\nrefs/heads/main\n",
                          "fx/u/config": S.FSMONITOR % mark})
        self.assertEqual(b["commit"], "ok", b)
        for br in ("store", "a1", "b"):
            subprocess.run(["git", "-C", self.repo, "merge", "-q", "--no-edit", br],
                           capture_output=True)
        inner = os.path.join(self.repo, "fx", "u")
        subprocess.run(["git", "status", "--short"], cwd=inner, capture_output=True)
        self.assertFalse(os.path.exists(mark), "the planted command ran")

    def test_n275_a_ref_or_an_object_id_anywhere_is_refused(self):
        oid = "0123456789abcdef" * 4
        for i, text in enumerate(["note\nref:\n", "a line\n  " + oid[:40] + " in prose\n",
                                  "x" * 300 + "ref:", "see " + oid.upper() + ".\n"]):
            rec = self.go("h%d" % i, {"d%d/HEAD" % i: text})
            self.assertEqual((rec["commit"], rec["refused"]),
                             ("refused:nested", ["d%d/HEAD" % i]), (i, rec))

    def test_n275_a_change_to_a_head_whose_base_holds_a_ref_is_refused(self):
        S.put(os.path.join(self.repo, "fx/HEAD"), "ref: see the note\n")
        self.git("add", "fx/HEAD")
        self.git("commit", "-qm", "a prose head")
        rec = self.go("e", {"fx/HEAD": "plain words\n"})
        self.assertEqual((rec["commit"], rec["refused"]), ("refused:nested", ["fx/HEAD"]), rec)

    def test_n275_a_prose_head_holding_neither_commits(self):
        rec = self.go("p", {"docs/HEAD": "doc\n\nrefs/heads/main is the branch; abc123 short\n"})
        self.assertEqual(rec["commit"], "ok", rec)


if __name__ == "__main__":
    unittest.main()
