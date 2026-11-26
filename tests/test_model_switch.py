import json, pathlib, tempfile, unittest
from unittest import mock
import ctl, server
from fakes import FakeTmux, IDLE, WORKING, typed

SID = "11111111-2222-3333-4444-555555555555"
TOKEN = "t" * 32
POST = {"Host": "127.0.0.1:8770", "Cookie": f"ctl={TOKEN}", "X-Ctl": "1", "Origin": "http://127.0.0.1:8770"}


class SwitchTest(unittest.TestCase):
    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        for p in (mock.patch.object(ctl, "STATE", d / "state.json"), mock.patch.object(ctl, "actor", return_value="you"),
                  mock.patch.object(ctl, "session_id_of", return_value=SID), mock.patch.object(ctl, "start_dir", return_value="/tmp"),
                  mock.patch.object(ctl, "official_status", return_value={}), mock.patch.object(ctl, "live_records", return_value={})):
            p.start(); self.addCleanup(p.stop)

    def tmux(self):
        t = FakeTmux(IDLE, IDLE, typed("/exit"), IDLE, commands=("zsh",), names=["w1"])
        t.kill = lambda n: (t.killed.append(n), t.names.remove(n))
        return t

    def test_restarts_the_same_conversation_on_the_new_model(self):
        ctl.update_state("launch", lambda l: {**l, "w1": "claude --permission-mode auto --model claude-haiku-5-5"}, {})
        t = self.tmux()
        ctl.switch_model(t, "w1", "opus")
        cmd = t.sent[-2][1]
        self.assertIn(f"--resume {SID}", cmd)
        self.assertIn("--model claude-opus-5-5", cmd)
        self.assertNotIn("haiku", cmd)
        self.assertIn("--permission-mode auto", cmd)
        self.assertEqual(ctl.models()["w1"], "opus")

    def test_never_uses_the_global_model_command(self):
        t = self.tmux()
        ctl.switch_model(t, "w1", "sonnet")
        self.assertFalse(any(isinstance(x, tuple) and x[1].startswith("/model") for x in t.sent))

    def test_keeps_queue_hire_and_copy(self):
        ctl.update_state("hired", lambda h: h + ["w1"], [])
        cwd = tempfile.mkdtemp()
        ctl.update_state("worktrees", lambda w: {**w, "w1": {"path": cwd, "cwd": cwd, "branch": "sc/w1", "base": "b", "repo": "/r"}}, {})
        t = self.tmux()
        ctl.switch_model(t, "w1", "sonnet")
        self.assertEqual((ctl.hired(), list(ctl.worktrees())), (["w1"], ["w1"]))
        self.assertEqual(t.made[-1], ("w1", cwd))

    def test_refuses_busy_unknown_model_and_head_on_others(self):
        with self.assertRaises(ctl.Refused):
            ctl.switch_model(FakeTmux(WORKING, names=["w1"]), "w1", "opus")
        with self.assertRaises(ctl.Refused):
            ctl.switch_model(self.tmux(), "w1", "gpt-5")
        with mock.patch.object(ctl, "actor", return_value="head"):
            with self.assertRaisesRegex(ctl.Refused, "hired"):
                ctl.switch_model(self.tmux(), "w1", "opus")

    def test_page_endpoint(self):
        a = server.App(self.tmux(), None, TOKEN, 8770, log=lambda *a, **k: None)
        s, _, b = a.handle("POST", "/api/model", POST, json.dumps({"name": "w1", "model": "haiku"}).encode())
        self.assertEqual(s, 200, b)


if __name__ == "__main__":
    unittest.main()
