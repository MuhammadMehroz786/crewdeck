import unittest
import ctl
from screen import parse
from fakes import FakeTmux, IDLE, WORKING, UNKNOWN, PERM, perm_at, typed

PID = parse(PERM).prompt_id


class Base(unittest.TestCase):
    def refused(self, tmux, fn, *args, sent=()):
        with self.assertRaises(ctl.Refused):
            fn(tmux, "s1", *args)
        self.assertEqual(tmux.sent, list(sent))


class SendTest(Base):
    def test_refused_screens(self):
        for scr in (PERM, UNKNOWN, WORKING, typed("half written")):
            self.refused(FakeTmux(scr), ctl.send, "hello")

    def test_refused_messages(self):
        for msg in ("!rm -rf x", "  !ls", "one\ntwo", "a\rb", "esc\x1b", "", "   "):
            self.refused(FakeTmux(IDLE), ctl.send, msg)

    def test_dialog_appears_before_return(self):
        self.refused(FakeTmux(IDLE, PERM), ctl.send, "hello", sent=[("paste", "hello")])

    def test_box_shows_something_else(self):
        self.refused(FakeTmux(IDLE, typed("other words")), ctl.send, "hello", sent=[("paste", "hello")])

    def test_ok(self):
        t = FakeTmux(IDLE, typed("hello there"), WORKING)
        self.assertEqual(ctl.send(t, "s1", "hello there").state, "working")
        self.assertEqual(t.sent, [("paste", "hello there"), "Enter"])


class AnswerTest(Base):
    def test_wrong_id(self):
        self.refused(FakeTmux(PERM), ctl.answer, "deadbeef", 1)

    def test_out_of_range(self):
        for n in (0, 5, -1):
            self.refused(FakeTmux(PERM), ctl.answer, PID, n)

    def test_no_dialog(self):
        self.refused(FakeTmux(IDLE), ctl.answer, PID, 1)

    def test_moves_then_confirms(self):
        t = FakeTmux(PERM, perm_at(4), IDLE)
        ctl.answer(t, "s1", PID, 4)
        self.assertEqual(t.sent, ["Down", "Down", "Down", "Enter"])

    def test_confirms_highlighted(self):
        t = FakeTmux(PERM, PERM, IDLE)
        ctl.answer(t, "s1", PID, 1)
        self.assertEqual(t.sent, ["Enter"])

    def test_highlight_not_moved(self):
        self.refused(FakeTmux(PERM, PERM), ctl.answer, PID, 4, sent=["Down", "Down", "Down"])

    def test_prompt_changed_after_move(self):
        other = perm_at(4).replace("fixture-perm.txt", "another-file.txt")
        self.refused(FakeTmux(PERM, other), ctl.answer, PID, 4, sent=["Down", "Down", "Down"])


class InterruptCloseTest(Base):
    def test_interrupt_working(self):
        t = FakeTmux(WORKING, IDLE)
        ctl.interrupt(t, "s1")
        self.assertEqual(t.sent, ["Escape"])

    def test_interrupt_refused(self):
        for scr in (PERM, IDLE, UNKNOWN):
            self.refused(FakeTmux(scr), ctl.interrupt)

    def test_close_refused(self):
        for scr in (PERM, WORKING, UNKNOWN, typed("draft")):
            t = FakeTmux(scr)
            self.refused(t, ctl.close)
            self.assertEqual(t.killed, [])

    def test_close_ok(self):
        t = FakeTmux(IDLE, typed("/exit"), UNKNOWN, commands=("2.1.332", "zsh"))
        ctl.close(t, "s1")
        self.assertEqual(t.sent, [("paste", "/exit"), "Enter"])
        self.assertEqual(t.killed, ["s1"])

    def test_close_claude_still_running(self):
        t = FakeTmux(IDLE, typed("/exit"), IDLE, commands=("2.1.332",))
        with self.assertRaises(ctl.Refused):
            ctl.close(t, "s1")
        self.assertEqual(t.killed, [])


class NameTest(unittest.TestCase):
    def test_invalid_name_never_reaches_tmux(self):
        class Explodes:
            def __getattr__(self, item): raise AssertionError("tmux was called")
        for bad in ("A", "a b", "a:b", "=x", "", "x" * 31, "a\n"):
            for fn, args in ((ctl.send, ("hi",)), (ctl.answer, ("id", 1)), (ctl.interrupt, ()), (ctl.close, ())):
                with self.assertRaises(ctl.Refused):
                    fn(Explodes(), bad, *args)
