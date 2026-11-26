import unittest
from unittest import mock
import ctl
from fakes import FakeTmux, IDLE, PERM, WORKING, typed

OWN = "11111111-1111-1111-1111-111111111111"
OLD = "22222222-2222-2222-2222-222222222222"


class FakeTerminal:
    def __init__(self, screen, exits=True):
        self.screen, self.exits, self.sent = screen, exits, []
    def contents(self, tty): return self.screen
    def type_line(self, tty, text): self.sent.append((tty, text))


def records(alive):
    return {OLD: {"pid": 500, "sessionId": OLD, "status": "idle", "cwd": "/tmp", "name": "dev-x"},
            OWN: {"pid": 400, "sessionId": OWN, "status": "busy", "cwd": "/tmp", "name": "dev-me"}} if alive else \
           {OWN: {"pid": 400, "sessionId": OWN, "status": "busy", "cwd": "/tmp", "name": "dev-me"}}


class MoveTest(unittest.TestCase):
    def setUp(self):
        self.calls = 0
        def live():
            self.calls += 1
            return records(alive=self.calls == 1 or not self.term.exits)
        p = [mock.patch.object(ctl, "live_records", side_effect=live),
             mock.patch.object(ctl, "own_session_id", return_value=OWN),
             mock.patch.object(ctl, "tty_of", return_value="/dev/ttys099"),
             mock.patch.object(ctl, "background_shells", return_value=[]),
             mock.patch.object(ctl, "start_dir", return_value="/tmp"),
             mock.patch.object(ctl, "save_state"), mock.patch.object(ctl, "load_state", return_value={})]
        for x in p:
            x.start(); self.addCleanup(x.stop)

    def move(self, screen, sid=OLD, exits=True):
        self.term = FakeTerminal(screen, exits)
        self.tmux = FakeTmux(IDLE, names=[])
        return ctl.move(self.tmux, self.term, "x", sid)

    def test_ok(self):
        self.move(IDLE)
        self.assertEqual(self.term.sent, [("/dev/ttys099", "/exit")])
        self.assertEqual(self.tmux.made, [("x", "/tmp")])
        self.assertEqual(self.tmux.sent, [("text", ctl.with_hooks(f"claude --resume {OLD}")), "Enter"])

    def test_refuses_master(self):
        with self.assertRaisesRegex(ctl.Refused, "master"):
            self.move(IDLE, sid=OWN)
        self.assertEqual(self.term.sent, [])

    def test_refuses_unsafe_screens(self):
        for scr in (PERM, WORKING, typed("half a message")):
            self.calls = 0
            with self.assertRaises(ctl.Refused):
                self.move(scr)
            self.assertEqual(self.term.sent, [])

    def test_background_work_blocks(self):
        with mock.patch.object(ctl, "background_shells", return_value=["until grep x; do sleep 20; done"]):
            with self.assertRaisesRegex(ctl.Refused, "background"):
                self.move(IDLE)
        self.assertEqual(self.term.sent, [])

    def test_does_not_exit(self):
        with mock.patch.object(ctl.time, "sleep"):
            with self.assertRaisesRegex(ctl.Refused, "still running"):
                self.move(IDLE, exits=False)
        self.assertEqual(self.tmux.made, [])


class SessionIdTest(unittest.TestCase):
    def test_from_pane(self):
        t = FakeTmux(IDLE)
        t.pane_pid = lambda name: 52914
        with mock.patch.object(ctl, "processes", return_value={52946: (52914, "claude --resume x"), 1: (0, "launchd")}), \
             mock.patch.object(ctl, "live_records", return_value={OLD: {"pid": 52946, "sessionId": OLD}}):
            self.assertEqual(ctl.session_id_of(t, "s1"), OLD)

    def test_from_resume_command_before_record_exists(self):
        t = FakeTmux(IDLE)
        t.pane_pid = lambda name: 52914
        with mock.patch.object(ctl, "processes", return_value={52946: (52914, f"claude --resume {OLD}")}), \
             mock.patch.object(ctl, "live_records", return_value={}):
            self.assertEqual(ctl.session_id_of(t, "s1"), OLD)

    def test_none_when_no_claude(self):
        t = FakeTmux(IDLE)
        t.pane_pid = lambda name: 52914
        with mock.patch.object(ctl, "processes", return_value={}), mock.patch.object(ctl, "live_records", return_value={}):
            self.assertIsNone(ctl.session_id_of(t, "s1"))


if __name__ == "__main__":
    unittest.main()


class MasterEnvTest(unittest.TestCase):
    def test_env_names_master_when_not_an_ancestor(self):
        with mock.patch.dict(ctl.os.environ, {"CTL_MASTER": OLD}), mock.patch.object(ctl, "processes", return_value={}):
            self.assertEqual(ctl.own_session_id({OLD: {"pid": 1, "sessionId": OLD}}), OLD)


class TerminalScriptTest(unittest.TestCase):
    def test_reads_history_of_an_indexed_tab(self):
        # `contents of <loop variable>` returns the reference text ("tab 1 of window id ..."), seen live 2026-11-26
        with mock.patch.object(ctl.subprocess, "run", return_value=mock.Mock(returncode=0, stdout="a\nb\n", stderr="")) as run:
            self.assertEqual(ctl.Terminal().contents("/dev/ttys099"), "a\nb")
        script = run.call_args.args[0][2]
        self.assertIn("history of tb", script)
        self.assertIn("set tb to tab i of w", script)
        self.assertNotIn("contents of t", script)
