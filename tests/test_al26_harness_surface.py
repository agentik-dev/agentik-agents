#!/usr/bin/env python3
"""Packet al26-harness-surface: `fanout plan`, `fanout example`, one object under `--json` with
no `--yes` (ruling 7), and one helper shape running or ended (ruling 8). Every test spends
nothing: the helpers are stand-ins, the homes are temp folders."""
import io
import json
import os
import sys
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al1_run as al1  # noqa: E402
import test_al21b_check_step as al21b  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import messages  # noqa: E402
from apilane import resume as RESUME  # noqa: E402

READER = {"schema": J.SCHEMA, "id": "r1", "budget_usd": 1.0,
          "shards": [{"label": "look", "type": "explore", "prompt": "look around"}]}


class Tty(io.StringIO):
    """A terminal on stdin that would answer yes, were it asked."""

    def isatty(self):
        return True

    def readline(self, *a):
        raise AssertionError("asked under --json")


class World(al21b.Checks):
    """al21b's writers' world, the verbs called with its lane, the key's store in place."""

    def setUp(self):
        super().setUp()
        os.makedirs(os.path.dirname(self.roots.store), exist_ok=True)
        with open(self.roots.store, "w") as fh:
            fh.write("stand-in\n")

    def parts(self):
        p = CLI.Parts()
        p.alive = lambda pid, started: False
        p.plan = lambda j, lane, roots, **k: F.plan(
            j, lane=lane, roots=roots, check_dirs=lambda d, home: [os.path.realpath(x) for x in d],
            **k)
        return p

    def file(self, obj, name="job.json"):
        path = os.path.join(self.home, name)
        with open(path, "w") as fh:
            json.dump(obj, fh)
        return path

    def fan(self, *argv, lane=None, stdin=None):
        out, errs = io.StringIO(), []
        rc = CLI.fanout(list(argv), self.roots, lane or self.lane(), self.parts(),
                        stdin if stdin is not None else io.StringIO(), out, errs.append)
        return rc, out.getvalue(), "".join(e + "\n" for e in errs)


# -- ruling 7: one object under --json with no --yes -----------------------------------------------

class YesTest(World):
    def test_a_job_under_json_with_no_yes_is_one_object(self):
        path = self.file(READER)
        for stdin in (io.StringIO(), Tty()):
            rc, out, err = self.fan(path, "--json", stdin=stdin)
            lines = out.splitlines()
            self.assertEqual((rc, len(lines)), (2, 1), out)
            obj = json.loads(lines[0])
            self.assertEqual((obj["schema"], obj["code"]), (CLI.ERROR_SCHEMA, "yes.need"))
            self.assertIn("--yes", obj["fix"])
            self.assertIn("agentik agents fanout plan %s --json" % path, obj["fix"])
            self.assertEqual(err, obj["text"] + "\n")
            self.assertIn("never asks", obj["text"])

    def test_a_resume_under_json_with_no_yes_is_one_object(self):
        info = {"from": "c1", "first": "c1", "base": "a" * 40, "budget_usd": 1.0,
                "spent_usd": 0.0, "kept": [], "notes": []}
        with mock.patch.object(RESUME, "plan", return_value=(dict(READER, id="c1-r2"), info)):
            rc, out, _err = self.fan("resume", "c1", "--json")
        lines = out.splitlines()
        self.assertEqual((rc, len(lines)), (2, 1), out)
        obj = json.loads(lines[0])
        self.assertEqual(obj["code"], "yes.need")
        self.assertIn("--yes", obj["fix"])
        self.assertIn("agentik agents fanout resume c1 --dry-run --json", obj["fix"])

    def test_without_json_nothing_moves(self):
        path = self.file(READER)
        rc, out, err = self.fan(path)
        self.assertEqual(rc, 2)
        self.assertIn("r1", out)
        self.assertEqual(err, messages.say("yes.need") + "\n")


if __name__ == "__main__":
    unittest.main()
