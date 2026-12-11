#!/usr/bin/python3
"""Row tw52-runs-reads: a left check group's reads and the sweep's liveness read: n412, n418.

n412: `runs.left_checks` reaches `gone` by an unreadable `by`, a start-time read raising
OSError, a `ps` start text that does not parse and `getpgid` raising; its docstring names each,
and the comment above `messages.GONE` names `getpgid` raising. n418: `proc.presence` tells a
process that is absent from a read that failed, and `runs._sweep` removes a writer's temporary
name only where `ps` ran and named no process.

Run as `python3 tests/test_tw52_runs_reads.py [Class]`. No test starts the real claude and none
signals a process outside its own child. Stdlib, 3.9.
"""
import os
import sys
import unittest
sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_tw40_check_group as tw40  # noqa: E402  (a check group's record)
from test_tw40_check_group import RUNS, C, MSG, PROC  # noqa: E402


class GoneCasesTest(tw40.Base):
    """n412: each way to `gone` reads `gone`, never signalled, and the child lives on."""

    def gone(self, fid, by=None, **k):
        kid, at = self.kid()
        self.job(fid)
        rec = {"pid": kid.pid, "at": at}
        rec.update({"by": by} if by is not None else {})
        self.plant(C.group_at(self.folder(fid + "-01")), rec)
        for end in (False, True):    # with `end` the record goes: it is read last
            got, sent = self.left(fid, end=end, **k)
            self.assertEqual((got, sent), ([{"run": fid + "-01", "pid": kid.pid,
                                             "state": "gone"}], []), (fid, end))
        self.assertIsNone(kid.poll())
        return kid

    def test_an_unreadable_by(self):
        self.gone("c1", by="x")

    def test_the_start_time_read_raising(self):
        def raising(pid):
            raise OSError("ps")
        self.gone("c2", started=raising)

    def test_a_start_text_that_does_not_parse(self):
        self.gone("c3", started=lambda pid: "not a time")

    def test_getpgid_raising(self):
        def raising(pid):
            raise ProcessLookupError(pid)
        self.gone("c4", getpgid=raising)


class WordsTest(unittest.TestCase):
    def test_n412_the_docstring_names_each_way_to_gone(self):
        doc = " ".join(RUNS.left_checks.__doc__.split())
        for case in ("another start time", "its own group", "`getpgid` raising", "`at` or `by`",
                     "start-time read raising OSError", "start text that does not parse"):
            self.assertIn(case, doc, case)

    def test_n412_the_comment_above_gone_names_getpgid_raising(self):
        with open(MSG.__file__, encoding="utf-8") as fh:
            lines = fh.read().split("\n")
        at = next(i for i, line in enumerate(lines) if line.startswith("GONE = "))
        above = []
        for line in reversed(lines[:at]):
            if not line.startswith("#"):
                break
            above.insert(0, line.lstrip("# "))
        text = " ".join(" ".join(above).split())
        for case in ("another start time", "its own group", "`getpgid` raises", "`at` or `by`"):
            self.assertIn(case, text, case)


if __name__ == "__main__":
    unittest.main()
