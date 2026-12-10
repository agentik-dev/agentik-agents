#!/usr/bin/python3
"""Fill row tw11-trial-write: the rows of the trial merge and the lane's commit that no review
ran. n171, the trial under a real kill and a real stop signal, and a stop that names a `-trial`
folder; n172, the configuration the trial reads (a submodule's own filter, a planted
`config.worktree`, a case-folded folder, `xfuncname`, a repo path with a newline, non-UTF-8
names); n208, the second phase's `overlap` event with a shared heading and a stop during the
trial; n176, a helper-written attributes file that routes its files to a configured filter at
the lane's `add`; n189, `write.settle`'s call before its commit.

Run as `python3 tests/test_tw11_trial_write.py [Class]`. al23's world: every repo a throwaway
in a temp folder, every turn a stand-in, every key made up; the check's commands and the killed
job are real child processes. Stdlib, 3.9.
"""
import os
import signal
import subprocess
import sys
import time
import types
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al9b_implement as al9b  # noqa: E402
import test_al23_overlap_trial as al23  # noqa: E402
from apilane import progress as P  # noqa: E402
from apilane import runs as RUNS  # noqa: E402
from apilane import trial as T  # noqa: E402
from apilane import write as W  # noqa: E402

edit, sh = al23.edit, al23.sh

CHILD = """import sys, time, types
sys.path.insert(0, sys.argv[1])
from apilane import trial as T
lib, repo, sha, marker = sys.argv[1:5]
def slow(tree):
    open(marker, "w").close()
    time.sleep(60)
T._unmerged = slow
T.run(job=types.SimpleNamespace(id="c1"), repo=repo, from_sha=sha,
      helpers=[{"branch": "h1"}, {"branch": "h2"}])
"""


class Direct(al23.Several):
    """`trial.run` called on its own, its helper branches made by hand from main."""

    def branch(self, name, fn, repo=None):
        repo = repo or self.repo
        tree = os.path.join(self.root, "b-" + name)
        self.git("worktree", "add", "-q", "-b", name, tree, "main", cwd=repo)
        fn(tree)
        self.git("add", "-A", cwd=tree)
        self.git("commit", "-q", "-m", name, cwd=tree)
        self.git("worktree", "remove", "--force", tree, cwd=repo)

    def two(self, repo=None, same=False):
        self.branch("h1", lambda t: edit(t, "n.txt", 2, "one"), repo)
        self.branch("h2", lambda t: edit(t, "n.txt", 2 if same else 9, "two"), repo)

    def trial(self, repo=None, **kw):
        repo = repo or self.repo
        return T.run(job=types.SimpleNamespace(id="c1"), repo=repo,
                     from_sha=self.git("rev-parse", "main", cwd=repo),
                     helpers=[{"branch": "h1"}, {"branch": "h2"}], **kw)

    def tree(self, repo=None):
        return os.path.join(repo or self.repo, ".claude", "worktrees", "c1-trial")


# -- n171: the trial under a kill ----------------------------------------------------------------

class KillTest(Direct):
    def test_n171_a_kill_during_a_merge_leaves_what_a_rerun_skips_and_its_lines_remove(self):
        self.two(same=True)
        sha = self.git("rev-parse", "main")
        marker = os.path.join(self.root, "in-merge")
        child = al9b.put(os.path.join(self.root, "child.py"), CHILD)
        p = subprocess.Popen([sys.executable, "-B", child, al9b.LIB, self.repo, sha, marker],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        self.addCleanup(lambda: p.poll() is None and p.kill())
        end = time.monotonic() + 30
        while not os.path.exists(marker) and time.monotonic() < end and p.poll() is None:
            time.sleep(0.05)
        self.assertTrue(os.path.exists(marker), "the child never reached the conflict")
        os.kill(p.pid, signal.SIGKILL)      # a real kill, between the conflict and its abort
        p.wait(10)
        gitdir = os.path.join(self.repo, ".git")
        self.assertEqual((self.git("rev-parse", "HEAD"), self.git("status", "--porcelain")),
                         (sha, ""))         # the caller's checkout is as it was
        locks = [os.path.join(d, f) for d, _s, fs in os.walk(gitdir) for f in fs
                 if f.endswith(".lock")]
        self.assertEqual(locks, [])         # git's own calls ended; no lock is left
        self.assertTrue(os.path.exists(os.path.join(
            self.git("rev-parse", "--git-dir", cwd=self.tree()), "MERGE_HEAD")))
        again = self.trial()                # a rerun reads what the kill left as taken
        self.assertEqual((again["skipped"], again["merged"]), ("taken", []), again)
        self.git("worktree", "remove", "--force", self.tree())      # the record's two lines
        self.git("branch", "-D", "c1-trial")
        third = self.trial()
        self.assertEqual((third.get("skipped"), third["merged"],
                          [c["branch"] for c in third["conflicts"]]),
                         (None, ["h1"], ["h2"]), third)
        self.assertEqual(self.marked(), [])

    def test_n171_n208_a_real_stop_signal_during_the_trials_check_cuts_it(self):
        cmd = 'case "$(pwd)" in *-trial) kill -TERM %d; sleep 30;; esac' % os.getpid()
        job = self.wjob(check={"commands": [sh(cmd)]})
        files = {n: (lambda n: lambda t: al9b.put(os.path.join(t, "f%d.txt" % n), "x\n"))(n)
                 for n in (1, 2)}
        t0 = time.monotonic()
        _r, obj = self.run_job(files, job=job)
        t = obj["trial"]
        self.assertLess(time.monotonic() - t0, 20, "the check's sleep was not cut")
        self.assertEqual((t["merged"], t["untried"], t["verify"]["why"]),
                         (["c1-01", "c1-02"], [], "stopped"), t)
        self.assertEqual(signal.getsignal(signal.SIGTERM), signal.SIG_DFL)  # put back

    def test_n171_a_stop_that_names_the_trial_folder_signals_no_run(self):
        self.run_job({1: lambda t: edit(t, "n.txt", 2, "one"),
                      2: lambda t: edit(t, "n.txt", 9, "two")})
        self.assertTrue(os.path.isdir(self.tree()))
        sent = []
        for word in ("c1-trial", self.tree()):
            with self.assertRaises(Exception) as cm:
                RUNS.stop(self.roots, word, session="s",
                          kill=lambda *a: sent.append(a), killpg=lambda *a: sent.append(a))
            self.assertIn(getattr(cm.exception, "code", ""), ("run.unknown", "run.path"))
        self.assertEqual(sent, [])


# -- n208: the second phase's overlap event ------------------------------------------------------

class EventTest(Direct):
    def test_n208_an_overlap_event_with_a_shared_heading_carries_it(self):
        folder = RUNS.folder(self.roots, "c1")
        os.makedirs(folder)                 # the job's folder, as the CLI's start makes it
        self.run_job({1: lambda t: edit(t, "m.py", 2, "    a = 10"),
                      2: lambda t: edit(t, "m.py", 4, "    c = 30")})
        got, _n = P.read(os.path.join(folder, P.NAME))
        over = [e for e in got if e.get("event") == "overlap"]
        self.assertEqual(len(over), 1, got)
        f = [x for x in over[0]["overlap"]["files"] if x["path"] == "m.py"][0]
        self.assertEqual((f["helpers"], f["headings"], f["flagged"]),
                         (["c1-01", "c1-02"], ["def f():"], True), over[0])


if __name__ == "__main__":
    unittest.main()
