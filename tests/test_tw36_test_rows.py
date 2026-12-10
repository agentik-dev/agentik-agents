#!/usr/bin/python3
"""Row tw36-test-rows: the rows whose case is not in another row's test file. Run as
`python3 tests/test_tw36_test_rows.py [Class]`. No test starts the real claude: the server is the
lane's own body run by this interpreter's system twin, every folder a throwaway. Stdlib, 3.9.

- n346: `tw2.Server.hear` reads lines from its own buffer, so two lines in one write are both
  heard.
"""
import os
import shutil
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al22_check_tool as al22  # noqa: E402  (its server body)
import test_tw2_checktool as tw2  # noqa: E402  (the server spoken to over its pipes)

CT, PY = al22.CT, al22.PY


# -- n346 --------------------------------------------------------------------------------------
class HearTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tw36-server-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.srv = tw2.Server(self, CT.config(python=PY, tool_dir=self.dir, shown=["make test"],
                                              cap_sec=5))

    def test_two_lines_in_one_write_are_both_heard(self):
        self.srv.raw(b'{"jsonrpc":"2.0","id":1,"method":"ping"}\n'
                     b'{"jsonrpc":"2.0","id":2,"method":"ping"}\n')
        time.sleep(0.5)     # both answers in the pipe before the first read, as one write
        self.assertEqual(self.srv.hear(sec=2)["id"], 1)
        self.assertEqual(self.srv.hear(sec=2)["id"], 2)
        self.assertTrue(self.srv.quiet(0.2))
        self.srv.say({"jsonrpc": "2.0", "id": 3, "method": "ping"})
        self.assertEqual(self.srv.hear(), {"jsonrpc": "2.0", "id": 3, "result": {}})


if __name__ == "__main__":
    unittest.main()
