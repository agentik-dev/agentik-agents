#!/usr/bin/python3
"""Row tw39-term-signal: the live region's signal handler and two CLI rows, n349, n354, n355.

n349: a SIGINT or SIGTERM that lands while the live region's own write is in flight never
writes to the stream that write holds (it raised `RuntimeError: reentrant call` and `watch` gave
1): the cursor is owed and `close` shows it after the frame. n354: `_line_out` off the main
thread makes no `signal.signal` call. n355: `run.starting` has one field set, `{"id", "exit"}`,
from `fanout stop` as from `--detach`.

Run as `python3 tests/test_tw39_term_signal.py [Class]`. Each held write is a real
`BufferedWriter` over a stand-in raw stream that raises the signal inside its own `write`, so the
handler runs while the buffer's lock is held. Stdlib, 3.9.
"""
import io
import json
import os
import signal
import subprocess
import sys
import textwrap
import threading
import types
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
LIB = os.path.join(os.path.dirname(HERE), "plugin", "lib")
sys.path.insert(0, LIB)
from agentik_term import term  # noqa: E402
from apilane import cli as CLI  # noqa: E402
from apilane import runs as RUNS  # noqa: E402

PY = "/usr/bin/python3" if os.path.exists("/usr/bin/python3") else sys.executable


class _Held(io.RawIOBase):
    """A raw stream whose first write raises `sig` inside itself, under the buffer's lock."""

    def __init__(self, sig):
        io.RawIOBase.__init__(self)
        self.sig, self.armed, self.data = sig, True, bytearray()

    def writable(self):
        return True

    def write(self, b):
        if self.armed:
            self.armed = False
            signal.raise_signal(self.sig)
        self.data += bytes(b)
        return len(b)


def _region(sig):
    raw = _Held(sig)
    text = io.TextIOWrapper(io.BufferedWriter(raw), encoding="utf-8")
    stream = term._Stream(text, False)
    mode = term.Mode(surface=term.SURFACE_SCREEN, redraw=True)
    return raw, term.LiveRegion(stream=stream, mode=mode, cursor=True, install_signals=True)


class _Signals(unittest.TestCase):
    def setUp(self):
        for sig in (signal.SIGINT, signal.SIGTERM):
            self.addCleanup(signal.signal, sig, signal.getsignal(sig))
        signal.signal(signal.SIGINT, signal.default_int_handler)


class HeldWriteTest(_Signals):
    def test_a_sigint_in_the_draws_write_ends_by_keyboardinterrupt(self):
        raw, region = _region(signal.SIGINT)
        with self.assertRaises(KeyboardInterrupt):
            region.draw(["row one", "row two"])
        region.close()
        out = bytes(raw.data).decode()
        self.assertIn("row two", out)
        self.assertTrue(out.endswith(term.SHOW_CURSOR), repr(out[-20:]))
        self.assertLess(out.index(term.HIDE_CURSOR), out.rindex(term.SHOW_CURSOR))
        self.assertIs(signal.getsignal(signal.SIGINT), signal.default_int_handler)

    def test_a_sigterm_in_the_draws_write_goes_to_the_previous_handler(self):
        got = []
        signal.signal(signal.SIGTERM, lambda signum, _frame: got.append(signum))
        raw, region = _region(signal.SIGTERM)
        region.draw(["row one"])
        self.assertEqual(got, [signal.SIGTERM])
        region.close()
        self.assertTrue(bytes(raw.data).decode().endswith(term.SHOW_CURSOR))

    def test_a_default_sigterm_in_the_draws_write_ends_by_the_signal(self):
        code = textwrap.dedent("""
            import io, signal, sys
            sys.path.insert(0, %r)
            sys.path.insert(0, %r)
            import test_tw39_term_signal as t
            signal.signal(signal.SIGTERM, signal.SIG_DFL)
            raw, region = t._region(signal.SIGTERM)
            region.draw(["row one"])
            sys.exit(3)
        """ % (LIB, HERE))
        p = subprocess.run([PY, "-c", code], capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, -signal.SIGTERM, p.stderr)
        self.assertNotIn("reentrant", p.stderr)


class OutsideAWriteTest(_Signals):
    def test_a_sigint_between_draws_shows_the_cursor_at_once(self):
        raw, region = _region(signal.SIGINT)
        raw.armed = False
        region.draw(["row one"])
        with self.assertRaises(KeyboardInterrupt):
            signal.raise_signal(signal.SIGINT)
        self.assertTrue(bytes(raw.data).decode().endswith(term.SHOW_CURSOR))
        n = len(raw.data)
        region.close()
        self.assertEqual(len(raw.data), n)


class LineOutThreadTest(unittest.TestCase):
    def test_off_the_main_thread_no_signal_call_is_made(self):
        out, calls = io.StringIO(), []
        real = signal.signal

        def spy(*a):
            calls.append(a)
            return real(*a)
        with mock.patch.object(CLI.signal, "signal", spy):
            t = threading.Thread(target=CLI._line_out, args=(out, "a line"))
            t.start()
            t.join(30)
        self.assertEqual(out.getvalue(), "a line\n")
        self.assertEqual(calls, [])


class StartingFieldsTest(unittest.TestCase):
    def test_stop_json_gives_detachs_field_set(self):
        run = {"id": "p1", "end": None, "start": None}
        out, err = io.StringIO(), []
        parts = types.SimpleNamespace(alive=lambda pid, started: True)
        with mock.patch.object(RUNS, "resolve", lambda *a: run), \
                mock.patch.object(RUNS, "state", lambda *a, **k: "starting"):
            rc = CLI.run_verbs(("stop", ["p1"], True), None, parts, out, err.append)
        obj = json.loads(out.getvalue())
        self.assertEqual(rc, 124)
        self.assertEqual((obj["code"], obj["fields"]), ("run.starting", {"exit": 124, "id": "p1"}))
        self.assertEqual(len(err), 1)
        self.assertTrue(err[0].startswith("fan-out p1: still starting"), err[0])


if __name__ == "__main__":
    unittest.main()
