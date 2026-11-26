import os, unittest
from unittest import mock
import ctl
from screen import parse
from fakes import FakeTmux, IDLE, PERM, perm_at, typed

PID = parse(PERM).prompt_id
HEAD = {"CTL_ACTOR": "head"}


class AutonomyTest(unittest.TestCase):
    def setUp(self):
        self.store = {}
        p = [mock.patch.object(ctl, "load_state", side_effect=lambda: dict(self.store)),
             mock.patch.object(ctl, "save_state", side_effect=lambda k, v: self.store.__setitem__(k, v))]
        for x in p:
            x.start(); self.addCleanup(x.stop)

    def test_head_hires_in_auto_mode_and_remembers_them(self):
        t = FakeTmux(IDLE, names=[])
        with mock.patch.dict(os.environ, HEAD):
            ctl.recruit(t, "w1", "/tmp")
        self.assertEqual(t.sent[0], ("text", ctl.with_hooks("claude --permission-mode auto", guarded=True)))
        self.assertEqual(ctl.hired(), ["w1"])

    def test_page_recruits_are_not_the_heads(self):
        ctl.recruit(FakeTmux(IDLE, names=[]), "w2", "/tmp")
        self.assertEqual(ctl.hired(), [])

    def test_head_answers_prompts_of_its_own_hires(self):
        self.store["hired"] = ["w1"]
        t = FakeTmux(PERM, perm_at(4), IDLE)
        with mock.patch.dict(os.environ, HEAD):
            ctl.answer(t, "w1", PID, 4)
        self.assertEqual(t.sent, ["Down", "Down", "Down", "Enter"])

    def test_head_cannot_answer_for_your_sessions(self):
        t = FakeTmux(PERM)
        with mock.patch.dict(os.environ, HEAD):
            with self.assertRaisesRegex(ctl.Refused, "hired"):
                ctl.answer(t, "billing", PID, 1)
        self.assertEqual(t.sent, [])

    def test_head_never_widens_even_for_hires(self):
        self.store["hired"] = ["w1"]
        for n in (2, 3):
            t = FakeTmux(PERM)
            with mock.patch.dict(os.environ, HEAD):
                with self.assertRaises(ctl.Refused):
                    ctl.answer(t, "w1", PID, n, widen=True)
            self.assertEqual(t.sent, [])

    def test_head_closes_only_its_hires(self):
        self.store["hired"] = ["w1"]
        with mock.patch.dict(os.environ, HEAD):
            with self.assertRaisesRegex(ctl.Refused, "hired"):
                ctl.close(FakeTmux(IDLE), "billing")
            t = FakeTmux(IDLE, typed("/exit"), commands=("zsh",))
            ctl.close(t, "w1")
        self.assertEqual(t.killed, ["w1"])
        self.assertEqual(ctl.hired(), [])

    def test_head_start_command_resumes_in_auto_mode(self):
        self.assertEqual(ctl.head_command(has_history=True), "claude --permission-mode auto --continue")
        self.assertEqual(ctl.head_command(has_history=False), "claude --permission-mode auto")


    def test_model_is_chosen_at_hire_and_remembered(self):
        t = FakeTmux(IDLE, names=[])
        with mock.patch.dict(os.environ, HEAD):
            ctl.recruit(t, "w3", "/tmp", model="haiku")
        self.assertEqual(t.sent[0], ("text", ctl.with_hooks("claude --permission-mode auto --model claude-haiku-5-5", guarded=True)))
        self.assertEqual(ctl.models(), {"w3": "haiku"})

    def test_unknown_model_refused_before_starting(self):
        t = FakeTmux(IDLE, names=[])
        for bad in ("gpt-5", "opus; rm -rf /", "claude-opus-5-5 --dangerously-skip-permissions"):
            with self.assertRaises(ctl.Refused):
                ctl.recruit(t, "w4", "/tmp", model=bad)
        self.assertEqual(t.made, [])


if __name__ == "__main__":
    unittest.main()


class ActorDetectionTest(unittest.TestCase):
    def test_process_inside_head_pane_is_the_head_whatever_its_env_says(self):
        table = {10: (1, "tmux"), 20: (10, "zsh"), 30: (20, "claude --permission-mode auto"), 40: (30, "zsh -c ..."), 50: (40, "python3 ctl.py answer")}
        with mock.patch.dict(os.environ, {"CTL_ACTOR": "cli"}), mock.patch.object(ctl.os, "getpid", return_value=50), \
             mock.patch.object(ctl, "processes", return_value=table), mock.patch.object(ctl, "_head_pane_pid", return_value=20):
            self.assertEqual(ctl.actor(), "head")

    def test_outside_head_pane_uses_env(self):
        with mock.patch.dict(os.environ, {"CTL_ACTOR": "cli"}), mock.patch.object(ctl.os, "getpid", return_value=50), \
             mock.patch.object(ctl, "processes", return_value={50: (1, "python3")}), mock.patch.object(ctl, "_head_pane_pid", return_value=20):
            self.assertEqual(ctl.actor(), "cli")
