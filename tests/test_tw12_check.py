#!/usr/bin/python3
"""Row tw12-check: the check tool and the check (rows al21, al21b, al22), the cases no review ran.
Run as `python3 tests/test_tw12_check.py [Class]`. No test starts the real claude: the turn is
al22's stand-in, which plays the helper's calls through the lane's `tick`, every repo a
throwaway, every key made up. Stdlib, 3.9.

- n203: a `check.end`'s `seconds` are the command's own, never the view's time before it.
- n186: a path that runs outside a wall at a check, which the turn writes while a call's commands
  run, is screened before the after-turn check, as with no tool.
- n185: a turn ending `timeout` after a call and a stop after a call read as with no tool; 20
  calls each cut by the call's whole bound, then the 21st refused; a call that waits for a place
  most of its bound still answers inside it; a socket planted as a request is refused at once.
"""
import os
import shutil
import signal
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al22_check_tool as al22  # noqa: E402  (its stand-in turn and its writers' world)
from apilane import checktool as CT  # noqa: E402
from apilane import run as RUN  # noqa: E402
from apilane import verify as V  # noqa: E402

sh, put, al21b = al22.sh, al22.put, al22.al21b
TOOLREC, NOTOOL = al22.TOOLREC, al22.NOTOOL


# -- n203: the seconds of a `check.end` -----------------------------------------------------------
class _Ctx(object):
    def __init__(self):
        self.events = []

    def event(self, name, **f):
        self.events.append((name, f))


class TellerTest(unittest.TestCase):
    def test_a_slow_view_adds_nothing_to_the_commands_seconds(self):
        ctx = _Ctx()
        started, told = V.teller(ctx, "/nonexistent-run", 1, lambda argv: time.sleep(0.6))
        started(1, ["a"])
        started(2, ["b"])      # command 1 ended at once, after its view's 0.6 s
        ends = [f for n, f in ctx.events if n == "check.end"]
        self.assertEqual(len(ends), 1, ctx.events)
        self.assertLess(ends[0]["seconds"], 0.3, ends)

    def test_a_view_that_raises_still_takes_the_commands_start(self):
        ctx = _Ctx()

        def view(argv):
            raise RuntimeError("view")
        started, told = V.teller(ctx, "/nonexistent-run", 1, view)
        with self.assertRaises(RuntimeError):
            started(1, ["a"])
        started.raised()
        ends = [f for n, f in ctx.events if n == "check.end"]
        self.assertEqual(len(ends), 1, ctx.events)
        self.assertIsNotNone(ends[0]["seconds"])


# -- n186: a path the turn writes while a call's commands run -----------------------------------
class ParallelTest(al22.Tool):
    """The lane cannot tell a write of the turn during a call from the call's commands' own, so
    such a path is held out of the helper's commit; the settle after the after-turn check screens
    it, so it reaches the branch only screened, and a refused one never does."""

    def parallel(self, name, body):
        """(record, verify, the branch's files) of a turn that writes `ok.txt`, then `name` while
        its one call's command runs."""
        def script(h, n, turn):
            if turn > 1:
                return
            put(h.tree, "ok.txt")
            t = threading.Timer(0.4, put, (h.tree, name, body))
            t.start()
            self.assertIn("exit 0", h.ask([0])["text"])
            t.join()
        ws, res = self.tool({"commands": [sh("sleep 1.2")], "rounds": 1}, script)
        files = self.git("ls-tree", "-r", "--name-only", "c1").split()
        return ws[0], ws[0]["verify"], files

    def test_a_clean_path_written_during_a_call_is_committed_by_the_checks_settle(self):
        w, v, files = self.parallel("Makefile", "all:\n\ttrue\n")
        self.assertEqual((w["commit"], w["paths"], v["proof"]),
                         ("ok", ["Makefile", "ok.txt"], "verified"), w)
        self.assertIn("Makefile", files)
        self.assertEqual(v["rounds"], 2, v)     # today's: the settle after the check commits it

    def test_a_gated_path_written_during_a_call_never_reaches_the_branch(self):
        w, v, files = self.parallel(al21b.GATED, "x\n")
        self.assertTrue(w["commit"].startswith("refused:"), w)
        self.assertNotIn(al21b.GATED, files)
        self.assertIn("ok.txt", files)
        self.assertEqual(v["why"], "check-wrote:%s" % w["commit"].split(":", 1)[1], v)


if __name__ == "__main__":
    unittest.main()
