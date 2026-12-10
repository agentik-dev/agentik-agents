#!/usr/bin/python3
"""Row tw23-check-rpc: two rows of the in-turn check tool (`apilane.checktool`, row al22).
Run as `python3 tests/test_tw23_check_rpc.py [Class]`. No test starts the real claude: the server
is the lane's own body run by this interpreter's system twin, every folder a throwaway. Stdlib,
3.9.

- n257: an object with an `id` and no `method` is answered -32600; a client's response object
  (`id` with `result` or `error`) gets no answer.
- n180: a call's command logs keep the command's index in their name, `round-<k>-<n>.log`, as
  `check.run` names a round's logs, and the shard's rounds count on from there.
"""
import os
import select
import shutil
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, HERE)
import test_al22_check_tool as al22  # noqa: E402  (its server body and its tool's world)
import test_tw2_checktool as tw2  # noqa: E402  (the server spoken to over its pipes)

CT, PY = al22.CT, al22.PY


# -- n257 --------------------------------------------------------------------------------------
class NoMethodTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="tw23-server-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.srv = tw2.Server(self, CT.config(python=PY, tool_dir=self.dir, shown=["make test"],
                                              cap_sec=5))

    def quiet(self, sec=0.5):
        r, _w, _x = select.select([self.srv.proc.stdout], [], [], sec)
        return not r

    def test_an_id_with_no_method_is_an_invalid_request(self):
        self.srv.raw(b'{"jsonrpc":"2.0","id":3}\n')
        got = self.srv.hear()
        self.assertEqual((got["id"], got["error"]["code"]), (3, -32600))

    def test_a_clients_response_gets_no_answer_and_the_next_request_does(self):
        self.srv.raw(b'{"jsonrpc":"2.0","id":4,"result":{}}\n')
        self.srv.raw(b'{"jsonrpc":"2.0","id":5,"error":{"code":-1,"message":"x"}}\n')
        self.assertTrue(self.quiet())
        self.srv.say({"jsonrpc": "2.0", "id": 6, "method": "ping"})
        self.assertEqual(self.srv.hear(), {"jsonrpc": "2.0", "id": 6, "result": {}})

    def test_the_rest_is_as_before(self):       # probe_rpc.py's other cases
        self.srv.say({"jsonrpc": "2.0", "id": 0, "method": "server/discover"})
        self.assertEqual(self.srv.hear()["error"]["code"], -32601)
        self.srv.say({"jsonrpc": "2.0", "method": "notifications/x"})
        self.srv.say({"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertTrue(self.quiet())
        self.srv.raw(b'{"jsonrpc":"2.0","id":2,"method":"tools/list"}\r\n')
        self.assertIn("tools", self.srv.hear()["result"])
        self.srv.raw(b"null\n")
        self.assertEqual(self.srv.hear()["error"]["code"], -32600)


# -- n180 --------------------------------------------------------------------------------------
class LogNameTest(al22.Tool):
    def test_a_calls_logs_keep_each_commands_index_and_the_rounds_count_on(self):
        cmds = [al22.sh("true"), al22.sh("true"), al22.sh("true")]
        answers, dirs = [], []

        def script(h, n, turn):
            al22.put(h.tree, "ok.txt")
            answers.append((h.ask(), h.ask([2])))
            dirs.append(h.run_dir)
        self.tool({"commands": cmds, "rounds": 1}, script)
        self.assertTrue(all(a and not a["error"] for a in answers[0]), answers)
        got = sorted(os.listdir(os.path.join(dirs[0], "log")))
        self.assertEqual(got, ["round-1-1.log", "round-1-2.log", "round-1-3.log",
                               "round-2-1.log",
                               "round-3-1.log", "round-3-2.log", "round-3-3.log"])


if __name__ == "__main__":
    unittest.main()
