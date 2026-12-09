#!/usr/bin/python3
"""Packet al25-checkpoint-resume: the job's own file (ruling 3), a shard-level `from` (5), a
checkpoint commit a round and `run.json` at each phase (2), and `fanout resume` with its money,
refusals and ids (4, 7, 9), and a resumed job's base (6).

Run as `python3 tests/test_al25_checkpoint_resume.py [Class]`. No test starts the real claude:
every repo is a throwaway in a temp folder, every turn a stand-in, every key made up, the wall a
list's copy and the probe's verdict injected. Stdlib, 3.9.
"""
import io
import json
import os
import stat
import sys
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al21b_check_step as al21b  # noqa: E402  (its checks' world and stand-ins)
from apilane import cli as CLI  # noqa: E402
from apilane import fanout as F  # noqa: E402
from apilane import job as J  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from apilane import write as W  # noqa: E402

sh, put, obj = al21b.sh, al21b.put, al21b.obj
FAIL_ONCE = "test -f fixed.txt"


def mend(tree, n, turn):
    put(tree, "a.txt" if turn == 1 else "fixed.txt")


class World(al21b.Checks):
    def fan(self, job, writes=None, state="ok", cost=0.01, **kw):
        """al21b's stand-in turns, each writing `run.json` with the keys `keep` hands it, as the
        real turn does."""
        if "run_shard" in kw:
            return al21b.Checks.fan(self, job, writes=writes, state=state, cost=cost, **kw)
        self.calls, self.trees, self.prompts, self.keeps = [], {}, {}, {}

        def run_shard(shard, **k):
            n, turn = k["number"], k.get("turn") or 1
            run = "%s-%02d" % (k["fanout"], n)
            self.calls.append(("shard", n, turn))
            self.prompts[(n, turn)] = shard.prompt
            self.keeps[(n, turn)] = dict(k.get("keep") or {})
            run_dir = os.path.join(self.roots.state, "runs", run)
            os.makedirs(run_dir, exist_ok=True)
            al21b.RUN._write_json(os.path.join(run_dir, "run.json"), dict(
                {"id": run, "type": shard.type, "state": "running"},
                **{x: y for x, y in (k.get("keep") or {}).items() if x in al21b.RUN.KEEP}))
            self.trees[n] = k["write"]["worktree"]
            if writes:
                writes(k["write"]["worktree"], n, turn)
            st = state(n, turn) if callable(state) else state
            c = cost(n, turn) if callable(cost) else cost
            return al21b.al9b.ShardResult(shard.label, shard.type, st, c, False, None, None, "m")
        return al21b.Checks.fan(self, job, run_shard=run_shard, **kw)

    def sha(self, ref):
        return self.git("rev-parse", ref).strip()

    def body(self, branch="c1"):
        return self.git("log", "--format=%B%x00", "main.." + branch).split("\x00")

    def side(self, name="side", rel="side.txt"):
        """A branch `name` one commit past main."""
        self.git("checkout", "-q", "-b", name)
        put(self.repo, rel)
        self.git("add", rel)
        self.git("commit", "-q", "-m", "side")
        self.git("checkout", "-q", "main")
        return self.sha(name)

    def run_json(self, run="c1-01"):
        with open(os.path.join(self.roots.state, "runs", run, "run.json")) as fh:
            return json.load(fh)


# -- ruling 3: the job's own file ---------------------------------------------------------------

class JobFileTest(World):
    def test_a_run_writes_the_job_as_read_before_the_reservation(self):
        job = self.cjob({"commands": [["true"]]}, shards=2)
        RUNS.make(self.roots, job.id)
        path = os.path.join(RUNS.folder(self.roots, job.id), "job.json")
        seen = []
        real = F.ledger.reserve

        def reserve(*a, **k):
            seen.append(os.path.exists(path))
            return real(*a, **k)
        with mock.patch.object(F.ledger, "reserve", reserve):
            self.fan(job, writes=lambda t, n, k: put(t, "f%d.txt" % n))
        self.assertEqual(seen, [True])
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path) as fh:
            got = json.load(fh)
        self.assertEqual(got, J.to_obj(job))
        self.assertEqual(J.from_obj(got), job)
        self.assertEqual(got["shards"][0]["prompt"], "do it")     # whole, before the check's words

    def test_the_detached_childs_job_is_the_same_object(self):
        job = self.cjob({"commands": [["true"]]})
        self.assertEqual(CLI.job_obj(job), J.to_obj(job))

    def test_no_folder_no_file(self):
        self.fan(self.cjob({"commands": [["true"]]}), writes=lambda t, n, k: put(t, "x.txt"))
        self.assertFalse(os.path.exists(os.path.join(RUNS.folder(self.roots, "c1"), "job.json")))


# -- ruling 5: a shard-level `from` -------------------------------------------------------------

class FromTest(World):
    def job_from(self, *refs):
        o = obj(None, shards=len(refs), repo=self.repo)
        for s, ref in zip(o["shards"], refs):
            if ref is not None:
                s["from"] = ref
        return J.from_obj(o)

    def test_a_branch_and_a_commit_each_start_their_helper(self):
        side = self.side()
        base = self.sha("main")
        res = self.fan(self.job_from("side", side[:12], None),
                       writes=lambda t, n, k: put(t, "n%d.txt" % n))
        ws = self.writes_of(res)
        self.assertEqual([w["from_sha"] for w in ws], [side, side, base])
        self.assertEqual([w["base_sha"] for w in ws], [base] * 3)
        self.assertEqual([w["from"] for w in ws], ["side", side[:12], "main"])
        self.assertEqual(self.sha("c1-01~1"), side)
        self.assertEqual([w["commit"] for w in ws], ["ok"] * 3)

    def test_a_from_that_is_no_commit_is_refused(self):
        for ref in ("nope", "0" * 40, "main~1", "-x"):
            with self.assertRaises(W.WriteError) as e:
                W.plan(self.job_from(ref), self.lane(), self.roots)
            self.assertEqual(e.exception.code, "write.from", ref)
            self.assertEqual(e.exception.fields.get("from"), ref)

    def test_a_reading_shard_holds_no_from(self):
        o = {"schema": J.SCHEMA, "budget_usd": 1.0,
             "shards": [{"type": "review", "prompt": "p", "from": "main"}]}
        with self.assertRaises(J.JobError) as e:
            J.from_obj(o)
        self.assertEqual((e.exception.code, e.exception.fields.get("field")),
                         ("job.shape", "shards[0].from"))

    def test_a_shard_from_rides_in_the_job_file(self):
        job = self.job_from("side")
        self.assertEqual(J.to_obj(job)["shards"][0]["from"], "side")
        self.assertEqual(J.from_obj(J.to_obj(job)), job)


# -- ruling 2: a checkpoint is a commit ---------------------------------------------------------

class CheckpointTest(World):
    def test_each_round_is_a_commit_that_names_it(self):
        w, v, _r = self.one({"commands": [sh(FAIL_ONCE)]}, mend)
        self.assertEqual((v["proof"], v["rounds"]), ("verified", 2), w)
        self.assertEqual(self.log(), ["c1: s1, round 2", "c1: s1, round 1"])
        bodies = [b.strip().splitlines()[-1] for b in self.body() if b.strip()]
        self.assertEqual(bodies, ["api lane implement, run c1-01, state ok, check failed",
                                  "api lane implement, run c1-01, state ok, check not run"])

    def test_a_check_runs_own_commit_names_its_round_and_run(self):
        def writes(tree, n, turn):
            put(tree, "a.txt")
        w, v, _r = self.one({"commands": [sh("test -f g.txt || echo y > g.txt")]}, writes)
        self.assertEqual(self.log(), ["c1: s1, round 1, check 1", "c1: s1, round 1"], w)
        self.assertIn("check passed", self.body()[0])

    def test_run_json_names_the_round_the_head_and_the_money(self):
        w, _v, _r = self.one({"commands": [sh(FAIL_ONCE)]}, mend)
        cp = self.run_json()["checkpoint"]
        self.assertEqual((cp["round"], cp["head"]), (2, w["head"]), cp)
        self.assertEqual(cp["cost_usd"], 0.02)
        self.assertIn("phase", cp)
        self.assertIn("at", cp)

    def test_a_kill_between_rounds_leaves_the_branch_at_round_one_and_says_so(self):
        seen = {}

        def writes(tree, n, turn):
            if turn == 2:
                seen["cp"] = self.run_json()["checkpoint"]
                seen["log"] = self.log()
            mend(tree, n, turn)
        w, _v, _r = self.one({"commands": [sh(FAIL_ONCE)]}, writes)
        self.assertEqual(seen["log"], ["c1: s1, round 1"])
        self.assertEqual((seen["cp"]["round"], seen["cp"]["head"]),
                         (2, self.sha("c1~1")), seen["cp"])

    def test_a_job_of_one_round_with_no_check_keeps_mains_message(self):
        res = self.fan(self.cjob(None), writes=lambda t, n, k: put(t, "x.txt"))
        self.assertEqual(self.writes_of(res)[0]["commit"], "ok")
        self.assertEqual(self.git("log", "--format=%B", "main..c1").strip(),
                         "c1: s1\n\napi lane implement, run c1-01, state ok")


if __name__ == "__main__":
    unittest.main()
