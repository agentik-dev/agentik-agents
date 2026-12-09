#!/usr/bin/python3
"""Packet al24-progress-events: the turn read as a stream (rulings 2, 3), the probe in that format
(4), each helper's phase (5), the job's events (6), `fanout watch` (7), the result a harness reads
(8), one object an answer (9), and the CLI's own traffic switched off (carried).

Run as `python3 tests/test_al24_progress_events.py [Class]`. No test starts the real claude: each
turn is the suite's fake CLI or a stand-in, each key made up, each home a temp folder. Stdlib, 3.9.
"""
import io
import json
import os
import sys
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al1_run as al1  # noqa: E402  (its temp home, the fake CLI on a bare PATH)
from apilane import env as ENV  # noqa: E402
from apilane import run as RUN  # noqa: E402

KEY = al1.KEY
AGE = al1.AGE
ANSWER = "The answer is in a.py at line 1, where the reader opens it."


def tool(name, path, mid):
    return json.dumps({"type": "assistant", "message": {"id": mid, "content": [
        {"type": "tool_use", "id": "t-" + mid, "name": name, "input": {"file_path": path}}]}})


def user(text):
    return json.dumps({"type": "user", "message": {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "t", "content": text}]}})


def result(**kw):
    obj = {"type": "result", "subtype": "success", "is_error": False,
           "terminal_reason": "completed", "result": ANSWER, "total_cost_usd": 0.0421,
           "num_turns": 2, "written_at": "2026-12-08T00:00:00Z",
           "model_usage_since_last_result": {}}
    obj.update(kw)
    return json.dumps(obj)


class Stream(al1.World):
    """al1's world; a turn whose stdout is a scripted stream."""

    def turn(self, lines, *, tick=None, note=None, timeout=30, stop=None):
        script = os.path.join(self.root, "stream.txt")
        with open(script, "w") as fh:
            fh.write("\n".join(lines) + "\n")
        shard = al1.pytypes.SimpleNamespace(
            label="s", type="explore",
            prompt="fake-mode: stream\nfake-stream: %s\nfake-record: %s\n" % (script, self.rec))
        t0 = time.monotonic()
        r = RUN.run_shard(shard, grant_usd=0.5, fanout="f1", number=1, session="sess-1",
                          roots=self.roots, lane=self.lane,
                          claude=al1.mod("argv").find_claude(self.bin), dirs=[self.work],
                          timeout_sec=timeout, wrap=self.stand_in, key=self.key, tick=tick,
                          note=note, stop=stop)
        self.took = time.monotonic() - t0
        return r

    @property
    def run_dir(self):
        return os.path.join(self.roots.state, "runs", "f1-01")

    def events(self):
        with open(os.path.join(self.run_dir, "events-1.jsonl"), "rb") as fh:
            return fh.read().splitlines()

    def run_rec(self):
        with open(os.path.join(self.run_dir, "run.json")) as fh:
            return json.load(fh)


# -- rulings 2 and 3: the turn read as it runs -----------------------------------------------
class StreamTest(Stream):
    def test_last_and_turns_move_as_the_stream_runs(self):
        a, b = os.path.join(self.work, "a.py"), os.path.join(self.work, "b.py")
        seen = []
        r = self.turn([tool("Read", a, "m1"), "sleep 0.6", tool("Grep", b, "m2"), "sleep 0.6",
                       result()], note=lambda **f: seen.append((time.monotonic(), f)))
        self.assertEqual(r.state, "ok")
        self.assertEqual([f for _t, f in seen], [{"turns": 1, "last": "Read " + a},
                                                 {"turns": 2, "last": "Grep " + b}])
        self.assertLess(seen[0][0], seen[1][0] - 0.4, "the first note came as its line came")
        self.assertEqual(self.run_rec()["stream"], {"lines": 4, "bad": 0, "dropped": 0,
                                                    "turns": 2})
        self.assertEqual(os.stat(os.path.join(self.run_dir, "events-1.jsonl")).st_mode & 0o777,
                         0o600)

    def test_a_stream_with_no_result_line_is_a_missing_envelope(self):
        r = self.turn([tool("Read", "a.py", "m1")])
        self.assertEqual((r.state, r.reason, r.result_path), ("failed", "invalid:envelope", None))
        self.assertEqual(len(self.events()), 2)

    def test_a_line_that_is_no_json_is_kept_and_counted(self):
        r = self.turn(["not json {", "[1, 2]", result()])
        self.assertEqual(r.state, "ok")
        self.assertEqual(self.run_rec()["stream"]["bad"], 2)
        self.assertIn(b"not json {", self.events())

    def test_last_shows_control_characters_and_is_cut_to_120_bytes(self):
        self.assertEqual(RUN.last_of({"name": "Read", "input": {"file_path": "a\x1bb\nc\x7f"}}),
                         "Read a\\x1bb\\x0ac\\x7f")
        long = RUN.last_of({"name": "Read", "input": {"file_path": "é" * 300}})
        self.assertLessEqual(len(long.encode()), 120)
        self.assertEqual(long, ("Read " + "é" * 300).encode()[:120].decode("utf-8", "ignore"))
        tree = os.path.join(self.root, "wt")
        self.assertEqual(RUN.last_of({"name": "Edit", "input": {"file_path": tree + "/x/y.py"}},
                                     tree), "Edit x/y.py")
        self.assertEqual(RUN.last_of({"name": "Glob", "input": {}}), "Glob")

    def test_result_json_is_the_json_formats_envelope(self):
        r = self.run_mode("cost")
        with open(r.result_path) as fh:
            streamed = json.load(fh)
        import subprocess
        out = subprocess.run([al1.FAKE, "--output-format", "json", "--print"],
                             input=b"fake-mode: cost\n", capture_output=True).stdout
        self.assertEqual(streamed, json.loads(out))
        self.assertEqual(RUN._envelope(out.decode()), streamed)

    def test_result_json_keeps_the_streams_two_added_keys(self):
        r = self.turn([result()])
        with open(r.result_path) as fh:
            got = json.load(fh)
        self.assertEqual(got, json.loads(result()))
        self.assertIn("written_at", got)     # the packet's choice: the line as the CLI wrote it


class LeakTest(Stream):
    def test_the_key_in_a_stream_line_ends_the_turn_leak_and_leaves_no_events_file(self):
        r = self.turn([tool("Read", "a.py", "m1"), user("the key: " + KEY), "sleep 20",
                       result()])
        self.assertEqual(r.state, "leak")
        self.assertLess(self.took, 15)
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "events-1.jsonl")))
        self.assertEqual(self.run_rec()["state"], "leak")
        for name in os.listdir(self.run_dir):
            if os.path.isfile(os.path.join(self.run_dir, name)):
                with open(os.path.join(self.run_dir, name), "rb") as fh:
                    self.assertNotIn(KEY.encode(), fh.read(), name)

    def test_the_age_prefix_in_a_tool_result_is_no_leak(self):
        r = self.turn([tool("Read", "write.py", "m1"), user("AGE = %r" % AGE), result()])
        self.assertEqual(r.state, "ok")
        self.assertIn(AGE.encode(), b"\n".join(self.events()))

    def test_the_age_prefix_in_the_result_line_is_a_leak(self):
        r = self.turn([result(result="found " + AGE)])
        self.assertEqual(r.state, "leak")
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "events-1.jsonl")))

    def test_past_the_bound_lines_are_counted_and_dropped(self):
        with mock.patch.object(RUN, "STREAM_CAP", 2000):
            r = self.turn(["repeat 40 " + user("x" * 60), result()])
        self.assertEqual(r.state, "ok")
        rec = self.run_rec()["stream"]
        self.assertLessEqual(sum(len(l) + 1 for l in self.events()), 2000)
        self.assertGreater(rec["dropped"], 0)
        self.assertEqual(rec["lines"], 42)

    def test_a_dropped_line_is_scanned_first(self):
        with mock.patch.object(RUN, "STREAM_CAP", 2000):
            r = self.turn(["repeat 40 " + user("x" * 60), user(KEY), result()])
        self.assertEqual(r.state, "leak")
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "events-1.jsonl")))


class PipeTest(Stream):
    def test_a_full_stderr_pipe_does_not_stall_the_turn(self):
        r = self.turn(["stderr 1000000", tool("Read", "a.py", "m1"), result()], timeout=20)
        self.assertEqual(r.state, "ok")
        self.assertEqual(os.path.getsize(os.path.join(self.run_dir, "stderr.txt")), 1000000)
        self.assertFalse([n for n in os.listdir(self.run_dir) if n.endswith(".part")])

    def test_a_slow_tick_loses_no_line_and_fills_no_pipe(self):
        calls = []

        def tick():
            calls.append(time.monotonic())
            if len(calls) == 1:
                time.sleep(1.5)     # a check's wall, while the CLI writes past a pipe's size
            return 0.0
        r = self.turn(["repeat 3000 " + user("y" * 200), result()], tick=tick)
        self.assertEqual(r.state, "ok")
        self.assertEqual(self.run_rec()["stream"]["lines"], 3002)
        self.assertEqual(len(self.events()), 3002)

    def test_the_tick_is_called_and_moves_the_deadline(self):
        calls = []

        def tick():
            calls.append(time.monotonic())
            return 0.5
        r = self.turn(["sleep 2.5", result()], tick=tick, timeout=1)
        self.assertEqual(r.state, "ok")
        gaps = [b - a for a, b in zip(calls, calls[1:])]
        self.assertTrue(gaps and max(gaps) < 0.5, gaps)

    def test_no_tick_the_deadline_holds(self):
        r = self.turn(["sleep 20", result()], timeout=1)
        self.assertEqual(r.state, "timeout")
        self.assertLess(self.took, 12)

    def test_a_stop_set_while_the_turn_runs_ends_its_group(self):
        stop = threading.Event()
        threading.Timer(0.5, stop.set).start()
        r = self.turn(["sleep 20", result()], stop=stop)
        self.assertNotEqual(r.state, "ok")
        self.assertLess(self.took, 12)


class EnvTest(Stream):
    def test_the_switch_is_in_every_turns_environment(self):
        e = ENV.build(key=KEY, run_dir="/r", home="/h", path="/usr/bin")
        self.assertEqual(e["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"], "1")
        self.run_mode("cost")
        with open(self.rec) as fh:
            self.assertEqual(json.load(fh)["env"]["CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC"], "1")
        self.assertFalse(os.path.exists(os.path.join(self.run_dir, "config", "telemetry")))


if __name__ == "__main__":
    unittest.main()
