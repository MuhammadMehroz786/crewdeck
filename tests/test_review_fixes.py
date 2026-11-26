import unittest
import ctl
import screen
from screen import parse
from fakes import FakeTmux, IDLE, PERM, load, perm_at, typed

CMD_LINE = next(l for l in PERM.split("\n") if "touch " in l and "│" in l)
def with_command(*lines):
    return PERM.replace(CMD_LINE, "\n".join(" │ " + l for l in lines))


class HiddenCommandTest(unittest.TestCase):  # C-1
    def test_dashed_line_inside_command_hides_nothing(self):
        rule = "─" * 30
        bad = parse(with_command("rm -rf ~/client-project && cat <<EOF", rule, "EOF").replace(" │ " + rule, " " + rule))
        ok = parse(with_command("echo harmless && cat <<EOF", rule, "EOF").replace(" │ " + rule, " " + rule))
        self.assertIn("rm -rf ~/client-project", bad.dialog)
        self.assertNotEqual(bad.prompt_id, ok.prompt_id)


class NumberedCommandTest(unittest.TestCase):  # I-3
    def test_numbered_list_in_command_is_not_options(self):
        listed = "   git commit -m 'x\n   1. first change\n   2. second change'"
        s = parse(PERM.replace(CMD_LINE, listed))
        self.assertEqual((s.state, len(s.options), s.selected), ("dialog", 4, 1))


class ModeTest(unittest.TestCase):  # I-5 and long paste
    def test_accept_edits(self):
        self.assertEqual((parse(load("accept_edits")).state, parse(load("accept_edits")).draft), ("idle", ""))
        self.assertEqual(parse(load("accept_edits_draft")).draft, "abc")

    def test_bypass(self):
        t = load("accept_edits").replace("accept edits on", "bypass permissions on").replace("(shift+tab to cycle)", "")
        self.assertEqual(parse(t).state, "idle")

    def test_long_paste(self):
        s = parse(load("long_draft"))
        self.assertEqual((s.state, s.draft), ("idle", "[Pasted text #1]"))


class WideningTest(unittest.TestCase):  # I-2
    def test_standing_approvals_need_widen(self):
        for n in (2, 3):
            t = FakeTmux(PERM)
            with self.assertRaisesRegex(ctl.Refused, "--widen"):
                ctl.answer(t, "s1", parse(PERM).prompt_id, n)
            self.assertEqual(t.sent, [])

    def test_widen_allows(self):
        t = FakeTmux(PERM, perm_at(2), IDLE)
        ctl.answer(t, "s1", parse(PERM).prompt_id, 2, widen=True)
        self.assertEqual(t.sent, ["Down", "Enter"])


class SendHardeningTest(unittest.TestCase):  # I-1, I-4, I-6
    def refused(self, msg):
        t = FakeTmux(IDLE, typed(msg), IDLE)
        with self.assertRaises(ctl.Refused):
            ctl.send(t, "s1", msg)
        self.assertEqual(t.sent, [])

    def test_prefixes(self):
        for m in ("/clear", "  /e", "# remember this", "& run in background", "look at @src", "press Esc to cancel"):
            self.refused(m)

    def test_text_is_pasted_not_typed(self):
        t = FakeTmux(IDLE, typed("pick 2 please"), IDLE)
        ctl.send(t, "s1", "pick 2 please")
        self.assertEqual(t.sent, [("paste", "pick 2 please"), "Enter"])

    def test_still_in_box_after_return_is_reported(self):
        t = FakeTmux(IDLE, typed("hello"), typed("hello"))
        with self.assertRaisesRegex(ctl.Refused, "not sent"):
            ctl.send(t, "s1", "hello")

    def test_long_paste_still_in_box_is_reported(self):
        stuck = load("long_draft")
        with self.assertRaisesRegex(ctl.Refused, "not sent"):
            ctl.send(FakeTmux(IDLE, stuck, stuck), "s1", "word " * 400)


if __name__ == "__main__":
    unittest.main()
