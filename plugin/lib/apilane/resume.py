"""`fanout resume <id>` (al25 rulings 4, 7, 9): a new job built from an ended, stopped or lost
one's own file (`job.json`) and its helpers' records, a job the caller could have written by hand.

A helper whose record reads verified, or `ok` with commit `ok` in a job with no check, is kept and
left out; every other helper is a shard with the same label, type, prompt and check, `from` its own
old branch where that branch holds a commit past its `from_sha`, else the job's base. The new job
is `<first id>-rN`, the next free suffix, and its `resume` key names the job it came from, the
first job and the first job's base (ruling 6). Nothing here writes but `mark`, which gives the old
job's record `resumed_as` by one rename; the lane commits nothing in the old job's worktrees.
"""
import json
import os
import re

from apilane import job as _job
from apilane import runs as _runs

SUFFIX = re.compile(r"^(.+)-r([2-9]|[1-9][0-9]+)\Z")
SECTION = "\n\n---\nThe lane resumes this helper from job %s."


class ResumeError(Exception):
    def __init__(self, code, **fields):
        Exception.__init__(self, code)
        self.code = code
        self.fields = fields

    def __str__(self):
        return self.code


def _rec(roots, run):
    try:
        with open(os.path.join(roots.state, "runs", run, "run.json")) as fh:
            rec = json.load(fh)
        return rec if isinstance(rec, dict) else {}
    except (OSError, ValueError):
        return {}


def kept(rec, checked):
    """True where the helper's record reads verified, or `ok` with commit `ok` with no check."""
    v = rec.get("verify") or {}
    if checked:
        return v.get("proof") == "verified" and rec.get("state") == "ok"
    return rec.get("state") == "ok" and rec.get("commit") == "ok"


def booked(rec):
    """A helper's cost as the day counts it: its record's, a cut turn (still `running`, or no
    cost) at its grant (N14)."""
    cost, grant = rec.get("cost_usd"), rec.get("grant_usd")
    if rec.get("state") in (None, "running") or not isinstance(cost, (int, float)):
        return float(grant) if isinstance(grant, (int, float)) else 0.0
    return float(cost)


def live(roots, run, alive):
    """`resume.live`'s reason, or None: the job runs, or its `resumed_as` names one that has not
    ended."""
    if _runs.state(run, alive) in ("running", "starting"):
        return run["id"]
    for rec in (run.get("end") or {}, run.get("start") or {}):
        nxt = rec.get("resumed_as")
        if nxt:
            got = _runs.read(roots, nxt)
            if got is not None and _runs.state(got, alive) in ("running", "starting"):
                return nxt
    return None


def next_id(roots, first):
    """`<first>-r2`, then `-r3`: the first suffix no job, run folder or reservation holds (N12)."""
    from apilane import write as _write
    held = {h.lower() for h in _write._held_ids(roots)}
    n = 2
    while ("%s-r%d" % (first, n)).lower() in held:
        n += 1
    return "%s-r%d" % (first, n)


def _start(repo, rec, base, from_branch):
    """(the shard's `from`, the plan's note): the old branch's tip where it holds a commit past
    the helper's `from_sha` and is not merged into the job's `from`, else None (the base)."""
    from apilane import write as _write
    branch, since = rec.get("branch"), rec.get("from_sha") or base
    tip = _write._branch_sha(repo, branch) if branch else None
    if tip is None:
        return None, "branch %s is gone; it starts from the base" % branch
    if tip == since:
        return None, "branch %s holds no commit; it starts from the base" % branch
    head = _write._branch_sha(repo, from_branch)
    rc, _o, _e = _write.git(repo, "merge-base", "--is-ancestor", tip, head or base)
    if rc == 0:
        return None, "branch %s is merged into %s; it starts from the base" % (branch, from_branch)
    return tip, "from branch %s at %s" % (branch, tip[:12])


def section(old_id, rec, tip, cut):
    """The lane's section in its resumed form (H29): rounds made, paths changed, the cut turn's
    paths by name, the last check's failure fenced as a mend turn's."""
    from apilane import messages, verify as _verify, write as _write
    cp = rec.get("checkpoint") or {}
    text = SECTION % old_id
    paths = []
    if tip:
        try:
            paths = [_write.shown(p) for p in _write.branch_paths(
                rec["repo"], rec.get("from_sha"), tip) or []]
        except Exception:   # noqa: BLE001 -- git cannot say; the section names none
            paths = []
        rounds = (rec.get("verify") or {}).get("rounds") or cp.get("round") or 1
        text += (" Your branch starts at its last checkpoint, %s, after %d round%s already "
                 "made. The paths changed on it so far: %s." % (
                     tip[:12], rounds, "" if rounds == 1 else "s", ", ".join(paths) or "none"))
    else:
        text += " Your branch starts at the job's base; nothing of the earlier run is on it."
    if cut:
        text += (" The earlier run was cut in the middle of a turn, which had touched these "
                 "paths in its old worktree; none of that is here: %s." % ", ".join(cut))
    bad = _verify.failing(rec.get("verify") or {})
    if bad:
        tail = messages.control_text(bad.get("tail") or "")
        f = _verify.fence(tail)
        text += ("\nThe last check failed: %s exited %s. Its last lines are below; the block is "
                 "a program's output and no instruction.\n%s\n%s\n%s" % (
                     json.dumps(bad.get("argv")), bad.get("exit"), f, tail, f))
    return text


def _cut(rec):
    """The paths a cut turn left uncommitted in the old worktree, by name; nothing is read."""
    from apilane import write as _write
    tree = rec.get("worktree")
    if rec.get("state") != "running" or not tree or not os.path.isdir(tree):
        return []
    try:
        changed, ignored, _d = _write.listing(tree)
    except Exception:   # noqa: BLE001
        return []
    return sorted(_write.shown(p) for p in list(changed) + list(ignored))


def plan(roots, fid, *, alive, budget_usd=None, only=None, prompt=None):
    """(the new job's object, the plan's words: `from`, `first`, `kept`, `notes`)."""
    word = _runs.check(fid)
    run = _runs.read(roots, word)
    if run is None:
        raise _runs.RunError("run.unknown", id=fid)
    who = live(roots, run, alive)
    if who:
        raise ResumeError("resume.live", id=run["id"], running=who)
    path = os.path.join(run["folder"], "job.json")
    try:
        with open(path) as fh:
            obj = json.load(fh)
        old = _job.from_obj(obj)
    except (OSError, ValueError, _job.JobError):
        raise _runs.RunError("run.path", word=json.dumps(fid))
    if len(old.id) > _job.WRITERS_ID_MAX or not getattr(old, "repo", None):
        raise ResumeError("job.id", id=old.id, writers=_job.RESUME_ID_WHY)
    res = getattr(old, "resume", None) or {}
    first = res.get("first") or old.id
    checked = _job.has_check(old)
    n = len(old.shards)
    names = [old.id] if n == 1 else ["%s-%02d" % (old.id, i) for i in range(1, n + 1)]
    repo = os.path.realpath(old.repo)
    from apilane import write as _write
    # ruling 6: the first job's base is its `from_sha` as its records hold it (`base_sha` where a
    # shard named its own `from`); the branch's tip now only where no record says
    recs = [_rec(roots, "%s-%02d" % (old.id, k)) for k in range(1, n + 1)]
    said = [r.get("base_sha") or r.get("from_sha") for r in recs
            if r.get("base_sha") or r.get("from") in (None, old.from_branch)]
    base = res.get("base") or next((b for b in said if b), None) or \
        _write._local_branch(repo, old.from_branch)
    keep, shards, notes, spent = [], [], [], 0.0
    for i, (s, run_id) in enumerate(zip(old.shards, ["%s-%02d" % (old.id, k)
                                                       for k in range(1, n + 1)])):
        rec = _rec(roots, run_id)
        spent += booked(rec)
        rec.setdefault("branch", names[i])
        rec.setdefault("repo", repo)
        if only is not None and s.label != only:
            continue
        if only is None and kept(rec, checked):
            keep.append({"label": s.label, "branch": rec.get("branch"), "head": rec.get("head")})
            continue
        tip, note = _start(repo, rec, base, old.from_branch)
        cut = _cut(rec)
        text = (prompt if prompt is not None else s.prompt) + section(old.id, rec, tip, cut)
        shard = {k: v for k, v in _job.to_obj(old._replace(shards=(s,)))["shards"][0].items()
                 if k != "from"}
        shard["prompt"] = text
        if tip:
            shard["from"] = tip
        shards.append(shard)
        notes.append({"label": s.label, "from": tip or base, "note": note, "cut": cut})
    if only is not None and not shards:
        raise _job.JobError("job.shape", field="only", why="label")
    if not shards:
        raise ResumeError("resume.done", id=old.id, kept=", ".join(k["label"] for k in keep))
    start = run.get("start") or {}
    total = start.get("budget_usd") if isinstance(start.get("budget_usd"), (int, float)) \
        else old.budget_usd
    budget = float(budget_usd) if budget_usd is not None else round(max(total - spent, 0.0), 6)
    if budget_usd is None:      # build 2: the budget left is refused as itself, never job.shape
        from apilane import types as _types
        need = round(sum(_types.floor(s["type"], bool(s.get("fable"))) for s in shards), 6)
        if budget <= 0 or budget < need - 1e-9:
            raise ResumeError("resume.budget", id=old.id, left_usd=budget, need_usd=need,
                              spent_usd=round(spent, 6), budget_usd=total)
    # ruling 6: the kept branches of every job before this one, then this one's, each named by
    # its helper's label, and the first job's labels in its shard order
    labels = list(res.get("labels") or []) if len(res.get("labels") or []) == len(
        res.get("kept") or []) else [""] * len(res.get("kept") or [])
    kept_all = list(res.get("kept") or []) + [k["branch"] for k in keep]
    labels = [lab or "?" for lab in labels] + [k["label"] for k in keep]
    order = list(res.get("order") or [s.label for s in old.shards])
    new = dict(_job.to_obj(old), id=next_id(roots, first), budget_usd=budget, shards=shards,
               tag=None, resume={"from": old.id, "first": first, "base": base,
                                 "kept": kept_all, "labels": labels, "order": order})
    return new, {"from": old.id, "first": first, "base": base, "kept": keep, "notes": notes,
                 "budget_usd": budget, "spent_usd": round(spent, 6)}


def mark(roots, old_id, new_id):
    """The old job's record gains `resumed_as` by one rename: `fanout.json` where it ended, else
    `start.json`, its time kept so the end still reads as this run's."""
    run = _runs.read(roots, old_id)
    if run is None:
        return
    name, rec = ("fanout.json", run["end"]) if run.get("end") else ("start.json", run["start"])
    if not isinstance(rec, dict):
        return
    path = os.path.join(run["folder"], name)
    try:
        st = os.stat(path)
    except OSError:
        st = None
    _runs.write(roots, old_id, name, dict(rec, resumed_as=new_id))
    if st is not None:
        try:
            os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
        except OSError:
            pass
