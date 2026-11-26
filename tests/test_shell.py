import json, unittest
from unittest import mock
import ctl, server
from fakes import FakeTmux, IDLE, WORKING, load

TOKEN = "t" * 32
POST = {"Host": "127.0.0.1:8770", "Cookie": f"ctl={TOKEN}", "X-Ctl": "1", "Origin": "http://127.0.0.1:8770"}
SHELL = load("shell_mode")


class ShellTest(unittest.TestCase):
    def setUp(self):
        for p in (mock.patch.object(ctl, "official_status", return_value={}), mock.patch.object(ctl, "session_id_of", return_value=None),
                  mock.patch.object(ctl, "queued", return_value=[]), mock.patch.object(ctl, "mark_busy")):
            p.start(); self.addCleanup(p.stop)

    def post(self, a, body):
        s, _, b = a.handle("POST", "/api/send", POST, json.dumps(body).encode())
        return s, json.loads(b)

    def test_plain_send_still_refuses_bang(self):
        a = server.App(FakeTmux(IDLE, names=["s1"]), None, TOKEN, 8770, log=lambda *a, **k: None)
        s, b = self.post(a, {"name": "s1", "text": "! echo shell-mode-works"})
        self.assertEqual(s, 409); self.assertEqual(a.tmux.sent, [])

    def test_page_can_run_a_confirmed_shell_command(self):
        logged = []
        a = server.App(FakeTmux(IDLE, IDLE, SHELL, WORKING, names=["s1"]), None, TOKEN, 8770, log=lambda *x, **k: logged.append((x, k)))
        s, b = self.post(a, {"name": "s1", "text": "! echo shell-mode-works", "shell": True})
        self.assertEqual(s, 200)
        self.assertEqual(a.tmux.sent, [("paste", "! echo shell-mode-works"), "Enter"])
        self.assertEqual(logged[-1][0][1], "shell")

    def test_shell_command_is_never_queued(self):
        a = server.App(FakeTmux(WORKING, names=["s1"]), None, TOKEN, 8770, log=lambda *a, **k: None)
        with mock.patch.object(ctl, "enqueue") as q:
            s, b = self.post(a, {"name": "s1", "text": "! ls", "shell": True})
        self.assertEqual(s, 409); q.assert_not_called(); self.assertEqual(a.tmux.sent, [])

    def test_shell_flag_needs_a_bang_command(self):
        with self.assertRaises(ctl.Refused):
            ctl.send(FakeTmux(IDLE), "s1", "/clear", allow_shell=True)

    def test_head_can_never_use_shell(self):
        with mock.patch.object(ctl, "actor", return_value="head"):
            with self.assertRaises(ctl.Refused):
                ctl.send(FakeTmux(IDLE), "s1", "! ls", allow_shell=True)

    def test_cli_has_no_shell_flag(self):
        with self.assertRaises(SystemExit):
            ctl.build_parser().parse_args(["send", "s1", "! ls", "--shell"])


if __name__ == "__main__":
    unittest.main()
