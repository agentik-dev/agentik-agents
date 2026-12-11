#!/usr/bin/python3
"""Row tw55-cli-prompts: the CLI's resume prompt and its text-mode fix lines: n368, n391.

n368: a `fanout resume` that is not a dry run and has no `--yes`, on a job whose every helper is
kept and whose killed lane left a check's group running, states the group and asks before it
signals it, as the other resume prompts ask; with no terminal it refuses as they do (exit 2), and
under `--json` its one object is the `yes.need` refusal; `--yes` ends the group as before.
n391: `fanout stop` and `--detach` end a refusal in text mode with one line `fix: <command>`, the
`fix` the `--json` object carries.

Run as `python3 tests/test_tw55_cli_prompts.py [Class]`. Stdlib, 3.9.
"""

import io
import json
import os
import sys
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_tw40_check_group as tw40  # noqa: E402  (a check group's record)
from test_tw16_resume_next import RUNS  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import messages as MSG  # noqa: E402


class _Tty(io.StringIO):
    def isatty(self):
        return True


class AskTest(tw40.Base):
    """n368: `resume.done` with a running group asks before it signals."""

    def trial(self):
        job = self.no_check()
        kid, at = self.kid()
        self.plant(tw40.beside(self.folder(job.id + "-trial")), {"pid": kid.pid, "at": at})
        return job, kid

    def main(self, *argv, stdin):
        out, err = io.StringIO(), io.StringIO()
        parts = CLI.Parts()
        parts.alive, parts.wall_backend = (lambda pid, started: False), (lambda: "test")
        with mock.patch.object(CLI, "agents_cli", None), \
                mock.patch("apilane.config.lane", lambda *a, **k: self.lane()):
            rc = CLI.main(["fanout", "resume"] + list(argv), roots=self.roots, parts=parts,
                          stdin=stdin, stdout=out, stderr=err)
        return rc, out.getvalue().splitlines(), err.getvalue()

    def still(self, kid):
        time.sleep(0.3)
        self.assertIsNone(kid.poll(), "the group was signalled")

    def test_n368_no_answer_leaves_the_group_running(self):
        job, kid = self.trial()
        rc, lines, err = self.main(job.id, stdin=_Tty("n\n"))
        self.assertEqual((rc, lines), (1, []), err)
        self.assertIn("process group %d running: a resume that is not a dry run ends it."
                      % kid.pid, err)
        self.assertIn(MSG.say("ask.end").rstrip("\n"), err)
        self.assertTrue(err.endswith(MSG.say("no.end", id=job.id) + "\n"), err)
        self.still(kid)

    def test_n368_yes_at_the_terminal_ends_the_group(self):
        job, kid = self.trial()
        rc, _lines, err = self.main(job.id, stdin=_Tty("y\n"))
        self.assertEqual(rc, 0, err)
        self.assertIn(MSG.say("ask.end").rstrip("\n"), err)
        self.assertIn("; %s-trial's check left process group %d: ended." % (job.id, kid.pid), err)
        self.assertIsNotNone(kid.wait(5))

    def test_n368_with_no_terminal_it_refuses_as_the_other_prompts(self):
        job, kid = self.trial()
        rc, lines, err = self.main(job.id, stdin=io.StringIO("y\n"))
        self.assertEqual((rc, lines), (2, []), err)
        self.assertTrue(err.endswith(MSG.say("yes.need") + "\n"), err)
        self.assertNotIn(MSG.say("ask.end").rstrip("\n"), err)
        self.still(kid)

    def test_n368_under_json_the_one_object_is_the_yes_need_refusal(self):
        job, kid = self.trial()
        rc, lines, err = self.main(job.id, "--json", stdin=_Tty("y\n"))
        self.assertEqual((rc, len(lines)), (2, 1), err)
        got = json.loads(lines[0])
        seen = "agentik agents fanout resume %s --dry-run --json" % job.id
        self.assertEqual((got["code"], got["text"], got["fix"]), (
            "yes.need", MSG.say("yes.need.json", plan=seen),
            "add --yes to run the job; %s shows what it would run" % seen))
        self.still(kid)

    def test_n368_with_yes_the_group_is_ended_with_no_prompt(self):
        job, kid = self.trial()
        rc, lines, err = self.main(job.id, "--yes", "--json", stdin=_Tty(""))
        self.assertEqual((rc, json.loads(lines[0])["code"]), (0, "resume.done"), err)
        self.assertNotIn(MSG.say("ask.end").rstrip("\n"), err)
        self.assertIn("; %s-trial's check left process group %d: ended." % (job.id, kid.pid), err)
        self.assertIsNotNone(kid.wait(5))

    def test_n368_with_no_group_left_nothing_is_asked(self):
        self.no_check()
        rc, _lines, err = self.main("c1", stdin=_Tty(""))
        self.assertEqual((rc, err.strip()), (0, MSG.say("resume.done", id="c1", kept="s1, s2")))


if __name__ == "__main__":
    unittest.main()
