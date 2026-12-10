#!/usr/bin/python3
"""Packet mc2-macos-hardening: the check's macOS profile keeps signals and process reads in its own
sandbox, and a sweep ends a process that left the check's group (`swept`).

Run as `python3 tests/test_mc2_macos_hardening.py [Class]`. Every command runs in a temp home under
this platform's real wall; the classes that need sandbox-exec skip elsewhere with their reason. No
test starts a CLI, reads the live state or sends a byte off the machine.
"""

import importlib.util
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al2_wall as al2  # noqa: E402  (its temp home and its real interpreter)

REPO = al2.REPO
PIN = "25cd679"     # main at the cut; its wall.py is 0cb9cfc's, the design record's base
wall = al2.load("wall")
check = al2.load("check")
probe = al2.load("probe")
PY = al2.FAKE_PY
BACKEND = wall.backend()
MAC = BACKEND == "sandbox-exec"


def pin_module(name):
    """The pin's `apilane/<name>.py` as a module, or None where git or the commit is not here."""
    try:
        done = subprocess.run(["git", "-C", REPO, "show", "%s:plugin/lib/apilane/%s.py" % (PIN, name)],
                              capture_output=True, timeout=30)
    except OSError:
        return None
    if done.returncode != 0:
        return None
    folder = tempfile.mkdtemp(prefix="mc2-pin-")
    try:
        path = os.path.join(folder, "%s_pin.py" % name)
        with open(path, "wb") as fh:
            fh.write(done.stdout)
        spec = importlib.util.spec_from_file_location("mc2_%s_pin" % name, path)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod
    finally:
        shutil.rmtree(folder, True)


class ProfileTest(unittest.TestCase):
    """Lines 6 and 7: the CLI's profiles as at the pin; `contain` adds four rules on sandbox-exec
    and nothing on bwrap."""

    def setUp(self):
        self.home = al2.Home(self)
        self.w = self.home.mkdir("wt")
        self.r = self.home.mkdir("ro")
        os.makedirs(os.path.join(self.w, ".git"))
        self.tag = os.path.join(self.home.mkdir("run", "check-tag"), "a" * 32)
        self.argv = [PY, "-c", "pass"]

    def kw(self, net):
        return dict(read=[self.r], write=[self.w], net=net, home=self.home.root)

    def test_without_contain_each_profile_equals_the_pins(self):
        pin = pin_module("wall")
        if pin is None:
            self.skipTest("the pin %s is not in this checkout" % PIN)
        for net in wall.NETS:
            self.assertEqual(wall._sandbox_exec_wrap(self.argv, **self.kw(net)),
                             pin._sandbox_exec_wrap(self.argv, **self.kw(net)), net)
            self.assertEqual(wall._bwrap_wrap(self.argv, **self.kw(net)),
                             pin._bwrap_wrap(self.argv, **self.kw(net)), net)
            if BACKEND:
                self.assertEqual(wall.wrap(self.argv, **self.kw(net)),
                                 pin.wrap(self.argv, **self.kw(net)), net)

    def test_contain_adds_the_four_rules_after_the_secret_roots(self):
        plain = wall._sandbox_exec_wrap(self.argv, **self.kw("none"))
        tagged = wall._sandbox_exec_wrap(self.argv, contain=self.tag, **self.kw("none"))
        self.assertEqual(plain[0:2], tagged[0:2])
        self.assertEqual(plain[3:], tagged[3:])
        lines = tagged[2].split("\n")
        folder = os.path.dirname(self.tag)
        added = ["(deny signal process-info*)",
                 "(allow signal process-info* (target same-sandbox))",
                 '(deny file-read* (subpath "%s") (subpath "/System/Volumes/Data%s"))'
                 % (folder, folder),
                 '(allow file-read* (literal "%s") (literal "/System/Volumes/Data%s"))'
                 % (self.tag, self.tag)]
        i = lines.index(added[0])
        self.assertEqual(lines[i:i + 4], added)
        self.assertIn("(deny file-read* file-write*", lines[i - 1], "after the secret roots")
        self.assertEqual([x for x in lines if x not in added], plain[2].split("\n"))

    def test_bwrap_argv_is_unchanged_by_contain(self):
        for net in wall.NETS:
            self.assertEqual(wall._bwrap_wrap(self.argv, contain=self.tag, **self.kw(net)),
                             wall._bwrap_wrap(self.argv, **self.kw(net)), net)

    def test_contain_is_an_absolute_normal_path(self):
        if not BACKEND:
            self.skipTest("no wall is proved on this platform")
        for bad in ("rel/tag", self.tag + "/", "/x/../y", 3):
            with self.assertRaises(ValueError):
                wall.wrap(self.argv, contain=bad, **self.kw("none"))


if __name__ == "__main__":
    unittest.main()
