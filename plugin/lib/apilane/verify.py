#!/usr/bin/python3
"""A writing shard's check step and what its record says was proven (row al21b).

`steps(ctx, slot, state)` runs on the shard's own worker thread once its first turn has ended, as
al20's ruling 5 placed the screen and the commit: the screen (`write.settle` with `split`, ruling
5's two halves) and a commit of what the turn wrote; then, where the turn ended `ok` and the branch
holds a change, the shard's commands in order through `check.run`, under the job's `check.jobs`
and the run's stop; a commit of what the check changed, screened like a helper's; on a failure, a
mend turn of the same helper (`run_shard` with the round's number), its prompt the shard's own
then the lane's report; and again, up to `rounds` check runs. A passing check that changed the
tree is committed and run once more on the committed tree. It returns the write record with
`verify`, `{proof, why, rounds, commands}`, and leaves the turns' summed cost in `slot.turn`.

`why` is absent when verified, else one of `WHYS`, `state:<the turn's state>` or
`check-wrote:<the screen's refusal>`. A record with no `verify` reads `unverified`, `no-check`
(`of`).
"""

import json
import os
import stat
import threading
import time
import types as _pytypes

WHYS = ("no-check", "empty", "refused", "failed", "cut:wall", "cut:memory", "rounds", "budget",
        "no-progress", "unstable", "stopped", "bound", "git")
FLOOR_PART = 0.1        # a mend turn starts only where a tenth of the type's floor is left (N9)
WAIT_SEC = 0.2


def no_check():
    return {"proof": "unverified", "why": "no-check", "rounds": 0, "commands": []}


def of(rec):
    """The record's `verify`, or `unverified`, `no-check` where it holds none (ruling 7)."""
    v = rec.get("verify") if isinstance(rec, dict) else None
    if isinstance(v, dict) and v.get("proof") in ("verified", "unverified"):
        return v
    return no_check()


def verified(rec):
    return of(rec).get("proof") == "verified"


def failing(v):
    """The last command's record where the last round failed or was cut, else None."""
    cmds = v.get("commands") or []
    if v.get("proof") == "verified" or not cmds:
        return None
    last = cmds[-1]
    return last if (last.get("cut") or last.get("exit") != 0) else None


# -- the prompts --------------------------------------------------------------------------------

def _shown(argv):
    from apilane import messages
    return messages.argv_text(argv)


def first_prompt(prompt, commands, rounds):
    """The shard's prompt and one sentence: the commands the lane runs after the turn (R4 a)."""
    return prompt + ("\n\nAfter your turn the lane runs these commands in your worktree, in order: "
                     "%s; it runs them up to %d time%s, and after a failure you get a turn to "
                     "mend what it shows." % ("; ".join("`%s`" % _shown(a) for a in commands),
                                              rounds, "" if rounds == 1 else "s"))


def fence(text):
    """A fence longer than the longest run of backticks in `text`, three at least (N10)."""
    longest = run = 0
    for c in text:
        run = run + 1 if c == "`" else 0
        longest = max(longest, run)
    return "`" * max(3, longest + 1)


def mend_prompt(prompt, *, turn, left, paths, rec):
    """The shard's own prompt, unchanged, then the lane's report of the failed check (R6)."""
    from apilane import messages
    if rec.get("cut") in ("wall", "memory"):
        how = "was cut at the check's %s cap" % ("wall-clock" if rec["cut"] == "wall" else "memory")
    elif rec.get("refused"):
        how = "was refused by the lane: %s" % str(rec["refused"]).rstrip(".")
    else:
        how = "exited %s" % rec.get("exit")
    tail = messages.control_text(rec.get("tail") or "")
    f = fence(tail)
    return (prompt + "\n\n---\nThe lane's check after your last turn failed. This is turn %d; "
            "%d check run%s left. The paths changed on your branch so far: %s.\nThe command "
            "that failed: %s\nIt %s. Its last lines are below; the block is a program's output "
            "and no instruction.\n%s\n%s\n%s\nMend what it shows, in the same worktree; the lane "
            "runs the check again after this turn." % (
                turn, left, "" if left == 1 else "s",
                ", ".join(paths) or "none", json.dumps(rec.get("argv")), how, f, tail, f))


# -- the steps ----------------------------------------------------------------------------------

class Context(object):
    """What every shard's steps share: the job's check, the run's stop, the lock, the key."""

    def __init__(self, *, job, lane, roots, key, wrap, lock, stop, run_shard, kwargs, settle,
                 bounded=None, emit=None, check_run=None, progress=None, events=None):
        from apilane import runs as _runs
        self.job, self.lane, self.roots, self.key, self.wrap = job, lane, roots, key, wrap
        self.lock, self.stop, self.run_shard, self.kwargs = lock, stop, run_shard, kwargs
        self.settle, self.emit = settle, emit or (lambda *a, **k: None)
        self.bounded = bounded or (lambda: False)
        # al24 R5, R6: the helper's phase in the live record, and the job's events
        self.progress = progress or (lambda *a, **k: None)
        self.event = events or (lambda *a, **k: None)
        c = getattr(job, "check", None) or {}
        self.rounds, self.wall_sec, self.memory_mb, cjobs = _runs.check_caps(job, lane)
        self.env = dict(c.get("env") or {})
        self.sem = threading.BoundedSemaphore(cjobs)
        if check_run is None:
            from apilane import check as _check
            check_run = _check.run
        self.check_run = check_run
        self.running = 0            # the checks running now, and the most at once (a test reads it)
        self.most = 0
        self.count_lock = threading.Lock()


def _cost(raw, grant):
    import math
    cost = getattr(raw, "cost_usd", None)
    est = bool(getattr(raw, "estimated", False))
    if (not isinstance(cost, (int, float)) or isinstance(cost, bool) or not math.isfinite(cost)
            or cost < 0):
        return float(grant), True
    return float(cost), est


def _refusal_rec(e, argv):
    """A refusal's record; one with no command's number names no argv (review 2 note 3)."""
    from apilane import check as _check
    rec = {"argv": list(argv)} if argv is not None else {}
    rec.update({"exit": None, "seconds": 0.0, "cut": None, "tail": None, "log": None,
                "refused": _check.refusal_text(e)})
    return rec


def _gone(w):
    """True where the shard's worktree or its branch is gone (R10), told by `lstat` of the
    worktree and git's answer for the branch, asked after git refused a commit (review 1 B5)."""
    from apilane import write as _write
    try:
        if not stat.S_ISDIR(os.lstat(w["worktree"]).st_mode):
            return True
    except OSError:
        return True
    rc, _o, _e = _write.git(w.get("repo") or w["worktree"], "rev-parse", "--verify", "--quiet",
                            "refs/heads/%s" % w.get("branch"))
    return rc != 0


def steps(ctx, slot, state):
    """The shard's steps after its first turn (R4); its write record with `verify`. A raise in
    them that is no `CheckError` still leaves a record of what the branch holds (review 1 N1)."""
    from apilane import write as _write
    box = {"rec": None, "end": None}
    try:
        return _steps(ctx, slot, state, box)
    except Exception as e:   # noqa: BLE001 -- the record says it; the others go on
        w = slot.w
        tree = w["worktree"]
        rec = dict(box["rec"] or dict(w, head=w.get("from_sha"), paths=[], ignored=[],
                                      commit="none", refused=[], state=state))
        rec.update(state="failed", error="error:%s" % type(e).__name__)
        got = _write.head(tree)
        if got:
            rec["head"] = got
        try:
            paths = _write.branch_paths(tree, w.get("from_sha"))
        except Exception:   # noqa: BLE001
            paths = None
        if paths is not None:
            rec["paths"] = sorted(_write.shown(p) for p in paths)
            if rec.get("commit") == "none" and paths:
                rec["commit"] = "ok"
        end = box["end"] or {"made": 0, "last": []}
        rec["verify"] = {"proof": "unverified", "why": "state:failed", "rounds": end["made"],
                         "commands": end["last"]}
        return rec


def _steps(ctx, slot, state, box):
    from apilane import types as _types, write as _write
    w = slot.w
    tree = w["worktree"]
    run_dir = os.path.realpath(os.path.join(ctx.roots.state, "runs", slot.run))
    commands = [list(a) for a in slot.cmds]
    raw, error = slot.turn if slot.turn is not None else (None, None)
    spent, est = _cost(raw, slot.grant) if slot.turn is not None else (float(slot.grant), True)
    end = {"state": state, "raw": raw, "turns": 1, "made": 0, "last": [], "fails": 0,
           "keep": None, "head": None}
    box["end"] = end

    def settle(st, label=None):
        ctx.progress(slot, phase="screen")
        rec = _settle(st, label)
        if rec.get("commit") == "ok":
            ctx.progress(slot, phase="commit", head=rec.get("head"))
            ctx.event("commit", run=slot.run, head=rec.get("head"), paths=rec.get("paths") or [])
        return rec

    def _settle(st, label=None):
        # review 2 B2: each commit is made onto the lane's last one, the first onto `from_sha`
        rec = ctx.settle(w, state=st, label=label or slot.shard.label, run=slot.run, key=ctx.key,
                         home=ctx.roots.home, kind=slot.shard.type, lock=ctx.lock, split=True,
                         expect=end["head"])
        if rec.get("commit") == "ok":
            end["head"] = rec.get("head")
        if rec.get("commit") != "ok" and rec.get("commit") != "refused:git":
            got = _write.head(tree)
            if got:
                rec["head"] = got
        box["rec"] = rec
        return rec

    def done(rec, why, final=None):
        st = final or end["state"]
        gone = False
        if rec.get("commit") == "refused:git":
            if _gone(w) or _write.gone_line(rec.get("error")):
                # R10, review 2 B2: the worktree or branch went away or moved; the lane's last
                # commit is the record's head, and nothing is made where the branch was
                st, why, gone = "failed", why or "state:failed", True
                rec["head"] = end["head"] or w.get("from_sha")
            else:                   # B5: git's lock held past the retry; the turn's state stands
                why = "stopped" if ctx.stop.is_set() else "git"
                got = _write.head(tree)
                if got:
                    rec["head"] = got
        rec["state"] = st
        try:
            if gone:        # what the lane committed, or the last listing where it made none
                paths = _write.branch_paths(tree, w.get("from_sha"), end["head"]) \
                    if end["head"] else None
            else:
                paths = _write.branch_paths(tree, w.get("from_sha"))
        except Exception:   # noqa: BLE001 -- the last listing stands
            paths = None
        if paths is not None:
            rec["paths"] = sorted(_write.shown(p) for p in paths)
            rec["check"] = _write.check_paths(paths, [])
            if rec.get("commit") == "none" and paths:   # an earlier round's commit stands
                rec["commit"] = "ok"
        if why in ("stopped",) and ctx.bounded():
            why = "bound"
        v = {"proof": "unverified" if why else "verified", "rounds": end["made"],
             "commands": end["last"]}
        if why:
            v["why"] = why
        rec["verify"] = v
        last = end["raw"]
        slot.turn = (_pytypes.SimpleNamespace(
            state=st, cost_usd=round(spent, 6), estimated=est,
            reason=getattr(last, "reason", None) if st == getattr(last, "state", None) else None,
            result_path=getattr(last, "result_path", None),
            model=getattr(last, "model", None)), error if end["turns"] == 1 else None)
        _note_run(ctx, slot, spent, est, end["turns"], end["keep"])
        return rec

    def stopped():
        return ctx.stop.is_set()

    rec = settle(state)
    if slot.turn is None or stopped():
        return done(rec, "stopped", final=state)
    if rec.get("commit", "").startswith("refused:") and rec["commit"] != "refused:git":
        return done(rec, "refused")
    if rec.get("commit") == "refused:git":
        return done(rec, None)
    if rec.get("state") == "leak":
        return done(rec, "state:leak", final="leak")
    if state != "ok":
        return done(rec, "state:%s" % state)
    if rec.get("state") == "empty":
        return done(rec, "empty", final="ok")
    rerun = True        # R4 f: one re-run a shard, spent by the first passing check that changes
    while True:
        if stopped():
            return done(settle("ok"), "stopped")
        try:
            have = _write.branch_paths(tree, w.get("from_sha"))
        except Exception:   # noqa: BLE001 -- git cannot say; the check runs
            have = None
        if have is not None and not have:   # B6: the branch holds no change; nothing to check
            return done(rec, "empty")
        try:
            before = set(_write.listing(tree)[0])
        except _write.WriteError:
            return done(dict(rec, commit="refused:git"), None)
        if not _acquire(ctx):
            return done(settle("ok"), "stopped")
        round_no = end["made"] + 1
        ctx.progress(slot, phase="check", check=_shown(commands[0])[:200] if commands else None)
        told = {"start": 0, "end": 0, "t0": None, "argv": None}

        def started(n, argv):
            # al24 review 1 B6: the view names the one command running and counts its seconds
            # from its start; each command has its own check.start, and the one before it, which
            # a check runs past only on exit 0 and no cut, has its check.end first
            from apilane import check as _check
            now = time.monotonic()
            if n > 1 and told["start"] == n - 1 and told["end"] == n - 2:
                ctx.event("check.end", run=slot.run, round=round_no, argv=told["argv"], exit=0,
                          cut=None, seconds=round(now - told["t0"], 3),
                          log=os.path.join(os.path.realpath(run_dir), _check.LOG,
                                           "round-%d-%d.log" % (round_no, n - 1)))
                told["end"] = n - 1
            ctx.progress(slot, phase="check", check=_shown(argv)[:200])
            ctx.event("check.start", run=slot.run, round=round_no, argv=list(argv))
            told.update(start=n, t0=now, argv=list(argv))
        try:
            results, code = _check_once(ctx, slot, commands, tree, run_dir, round_no,
                                        started=started)
        finally:
            _release(ctx)
        for i, r in enumerate(results, 1):     # what the callback did not say, from the records
            if i > told["start"]:
                ctx.event("check.start", run=slot.run, round=round_no, argv=r.get("argv"))
                told["start"] = i
            if i > told["end"]:
                ctx.event("check.end", run=slot.run, round=round_no, argv=r.get("argv"),
                          exit=r.get("exit"), cut=r.get("cut"), seconds=r.get("seconds"),
                          log=r.get("log"))
                told["end"] = i
        end["made"] += 1
        end["last"] = results
        if any(r.get("cut") == "leak" for r in results):
            return done(rec, "state:leak", final="leak")
        crec = settle("ok", label="%s, check %d" % (slot.shard.label, end["made"]))
        if crec.get("commit", "").startswith("refused:") and crec["commit"] != "refused:git":
            # R5: what the check made is named; the helper's own paths were committed before it
            crec["refused"] = sorted(set(crec.get("refused") or []) - before) or crec.get("refused")
        if crec.get("commit") == "refused:git":
            return done(crec, None)
        if crec.get("commit", "").startswith("refused:"):
            return done(crec, "check-wrote:%s" % crec["commit"].split(":", 1)[1])
        if crec.get("state") == "leak":
            return done(crec, "state:leak", final="leak")
        changed = crec.get("commit") == "ok"
        if stopped() or any(r.get("cut") == "stopped" for r in results):
            return done(crec, "stopped")
        if code is not None:    # B2: the lane refused the check; no turn can mend the lane
            return done(crec, "check-refused:%s" % code)
        passed = len(results) == len(commands) and all(
            r.get("exit") == 0 and not r.get("cut") and not r.get("refused") for r in results)
        if passed:
            if not changed:
                return done(crec, None)
            if not rerun:       # B1: the re-run is spent; a second change is unstable
                return done(crec, "unstable")
            rerun = False
            continue
        end["fails"] += 1       # a failing re-run is a failed round, as any other
        bad = results[-1] if results else {}
        if end["fails"] >= ctx.rounds:
            if ctx.rounds > 1:
                return done(crec, "rounds")
            cut = bad.get("cut")
            return done(crec, "cut:%s" % cut if cut in ("wall", "memory") else "failed")
        left = float(slot.grant) - spent
        floor = _types.floor(slot.shard.type, getattr(slot.shard, "fable", False) is True)
        if left < floor * FLOOR_PART:
            return done(crec, "budget")
        if stopped():
            return done(crec, "stopped")
        if end["keep"] is None:     # N6: run.json keeps round 1's start and grant
            end["keep"] = _first_run(ctx, slot)
        end["turns"] += 1
        try:
            paths = _write.branch_paths(tree, w.get("from_sha")) or []
        except Exception:   # noqa: BLE001
            paths = []
        prompt = mend_prompt(getattr(slot, "prompt0", None) or slot.shard.prompt,
                             turn=end["turns"], left=ctx.rounds - end["fails"],
                             paths=[_write.shown(p) for p in paths], rec=bad)
        kwargs = dict(ctx.kwargs, write=w)
        if getattr(slot, "note", None) is not None:
            kwargs["note"] = slot.note
        ctx.emit("shard.mend", run=slot.run, turn=end["turns"])
        ctx.progress(slot, phase="turn", round=end["turns"])
        ctx.event("turn.start", run=slot.run, round=end["turns"])
        try:
            # N8: the turn reads the stop once its process is recorded, and ends its group
            raw2 = ctx.run_shard(slot.shard._replace(prompt=prompt), grant_usd=left,
                                 fanout=ctx.job.id, number=slot.number, turn=end["turns"],
                                 stop=ctx.stop, keep=end["keep"], **kwargs)
        except Exception:   # noqa: BLE001 -- a turn that raises is a failed turn
            raw2 = _pytypes.SimpleNamespace(state="failed", cost_usd=None, estimated=True)
        c2, e2 = _cost(raw2, left)
        ctx.progress(slot, cost_usd=round(spent + c2, 6))
        ctx.event("turn.end", run=slot.run, round=end["turns"], state=getattr(
            raw2, "state", None) or "failed", cost_usd=c2, turns=getattr(slot, "view", {}).get(
            "turns"))
        spent += c2
        est = est or e2
        end["raw"] = raw2
        # a raise from here on still books every turn's cost (al20's rule for the day)
        slot.turn = (_pytypes.SimpleNamespace(state="failed", cost_usd=round(spent, 6),
                                              estimated=est, reason=None, result_path=None,
                                              model=getattr(raw2, "model", None)), None)
        st2 = getattr(raw2, "state", None) or "failed"
        end["state"] = st2
        mrec = settle(st2, label="%s, turn %d" % (slot.shard.label, end["turns"]))
        if stopped():
            return done(mrec, "stopped")
        if mrec.get("commit") == "refused:git":
            return done(mrec, None)
        if mrec.get("commit", "").startswith("refused:"):
            return done(mrec, "refused")
        if mrec.get("state") == "leak":
            return done(mrec, "state:leak", final="leak")
        if st2 != "ok":
            return done(mrec, "state:%s" % st2)
        if mrec.get("state") == "empty":
            return done(mrec, "no-progress", final="ok")
        rec = mrec


def _acquire(ctx):
    """A place among the job's `check.jobs`, or False on a stop."""
    while not ctx.sem.acquire(timeout=WAIT_SEC):
        if ctx.stop.is_set():
            return False
    with ctx.count_lock:
        ctx.running += 1
        ctx.most = max(ctx.most, ctx.running)
    return True


def _release(ctx):
    with ctx.count_lock:
        ctx.running -= 1
    ctx.sem.release()


def _check_once(ctx, slot, commands, tree, run_dir, round_no, started=None):
    """(records, code): one run of the commands, and the code of the lane's refusal where the
    runner refused (B2), else None. A refusal keeps the records of the commands that ran (N4)
    and is the round's last record, under the refused command's own argv (B3)."""
    from apilane import check as _check
    try:
        return ctx.check_run(commands, worktree=os.path.realpath(tree), run_dir=run_dir,
                             dirs=list(getattr(ctx.job, "dirs", ()) or ()), env=ctx.env,
                             wall_sec=ctx.wall_sec, memory_mb=ctx.memory_mb, round_no=round_no,
                             key=ctx.key, wrap=ctx.wrap, stop=ctx.stop,
                             home=ctx.roots.home, started=started), None
    except _check.CheckError as e:
        n = e.fields.get("number")
        if isinstance(n, int) and 0 < n <= len(commands):
            argv = commands[n - 1]
        else:       # raised before any command was named: no argv (review 2 note 3)
            argv = None
        return list(getattr(e, "records", None) or []) + [_refusal_rec(e, argv)], e.code


RUN_KEPT = ("started", "grant_usd")


def _first_run(ctx, slot):
    """run.json's `started` and `grant_usd` of round 1, kept through every mend turn (N6)."""
    path = os.path.join(ctx.roots.state, "runs", slot.run, "run.json")
    try:
        with open(path) as fh:
            rec = json.load(fh)
    except (OSError, ValueError):
        return {}
    return {k: rec[k] for k in RUN_KEPT if isinstance(rec, dict) and k in rec}


def _note_run(ctx, slot, spent, est, turns, keep=None):
    """run.json's cost is every turn's, it counts the turns, and it keeps round 1's start and
    grant; its `pid` and `pid_started` are the live turn's."""
    from apilane import run as _run
    path = os.path.join(ctx.roots.state, "runs", slot.run, "run.json")
    try:
        with open(path) as fh:
            rec = json.load(fh)
        rec.update(cost_usd=round(spent, 6), turns=turns, **({"estimated": True} if est else {}))
        rec.update(keep or {})
        _run._write_json(path, rec)
    except (OSError, ValueError):
        pass
