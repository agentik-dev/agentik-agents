#!/usr/bin/python3
"""Packet al19-sonnet-mend-and-wall: `mkdir -p` inside a walled write worktree (W1, n75), the
`mend` writing type on Sonnet (M1 to M4), `fanout diff` (D1), and the detached start path and the
closed-stderr guard (S1 n64, S2 n117).

Run as `python3 tests/test_al19_mend_and_wall.py [Class]`. The wall classes start the real
/usr/bin/sandbox-exec around al2's in-file fake, in temp folders, and skip with al2's reason where
no macOS wall starts. No test starts the real claude: every git repo is a throwaway in a temp
folder, every run a made-up record under a temp state root, every key made up. Stdlib, 3.9.
"""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import types as pytypes
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al2_wall as al2  # noqa: E402  (its fake, its temp home, its loader)
import test_al9a_wall as al9a  # noqa: E402  (its throwaway worktree and its git)

wall = al2.load("wall")


# -- W1: `mkdir -p` inside a walled write worktree (n75) -----------------------------------------

class MkdirWorktreeTest(al9a.WriteCase):
    """A relative `mkdir -p a/b/c` from inside the worktree, and an absolute one, under the real
    sandbox-exec; then the same with the worktree given through a path holding a symlink."""

    def mkdir_in(self, tree, write):
        run = self.sh("cd '%s' && /bin/mkdir -p a/b/c && /bin/mkdir -p '%s'"
                      % (tree, os.path.join(tree, "x", "y", "z")), write=write)
        self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
        real = os.path.realpath(tree)
        self.assertTrue(os.path.isdir(os.path.join(real, "a", "b", "c")))
        self.assertTrue(os.path.isdir(os.path.join(real, "x", "y", "z")))

    def test_mkdir_p_relative_and_absolute(self):
        self.mkdir_in(self.tree, [self.run_dir, self.tree])

    def linked_tree(self, top):
        """A worktree under `top`, a folder reached through a symlink: its unresolved path."""
        if not os.path.islink(top):
            self.skipTest("%s is no symlink here" % top)
        root = tempfile.mkdtemp(prefix="al19-", dir=top)
        self.addCleanup(shutil.rmtree, root, True)
        al9a.worktree(root)
        tree = os.path.join(root, "src", "tree")
        self.assertNotEqual(os.path.realpath(tree), tree)
        return tree

    def test_mkdir_p_through_tmp(self):
        self.need_wall()
        tree = self.linked_tree("/tmp")
        self.mkdir_in(tree, [self.run_dir, tree])

    def test_mkdir_p_through_var(self):
        self.need_wall()
        if not os.path.isdir("/var/tmp") or not os.access("/var/tmp", os.W_OK):
            self.skipTest("/var/tmp is not writable here")
        tree = self.linked_tree("/var/tmp") if os.path.islink("/var/tmp") else None
        if tree is None:
            if not os.path.islink("/var"):
                self.skipTest("/var is no symlink here")
            root = tempfile.mkdtemp(prefix="al19-", dir="/var/tmp")
            self.addCleanup(shutil.rmtree, root, True)
            al9a.worktree(root)
            tree = os.path.join(root, "src", "tree")
        self.assertNotEqual(os.path.realpath(tree), tree)
        self.mkdir_in(tree, [self.run_dir, tree])

    def test_a_linked_trees_parents_take_no_write(self):
        self.need_wall()
        tree = self.linked_tree("/tmp")
        outside = os.path.join(os.path.dirname(tree), "al19-out")
        run = self.sh("/bin/mkdir -p '%s'" % os.path.join(outside, "b"), write=[self.run_dir, tree])
        self.assertNotEqual(run.returncode, 0, run.stdout + run.stderr)
        self.assertFalse(os.path.lexists(outside))


if __name__ == "__main__":
    unittest.main(verbosity=2)
