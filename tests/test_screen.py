import pathlib, unittest
from screen import parse

FIX = pathlib.Path(__file__).parent / "fixtures"
def load(n): return (FIX / f"{n}.txt").read_text()


class ParseTest(unittest.TestCase):
    def test_trust(self):
        s = parse(load("trust"))
        self.assertEqual((s.state, len(s.options), s.selected), ("dialog", 2, 1))
        self.assertEqual(s.options[1], "Yes, I trust this folder")

    def test_permission(self):
        s = parse(load("permission"))
        self.assertEqual((s.state, len(s.options), s.selected), ("dialog", 4, 1))
        self.assertEqual((s.options[0], s.options[3]), ("Yes", "No"))
        self.assertIn("touch /private/tmp/claude-501/-Users-you/00000000-0000-0000-0000-000000000000/scratchpad/fixture-perm.txt", s.dialog)

    def test_permission_narrow_window(self):
        s = parse(load("permission_narrow"))
        self.assertEqual((s.state, len(s.options), s.selected), ("dialog", 4, 1))
        self.assertEqual(s.options[3], "No")

    def test_id_survives_footer_change_when_highlight_moves(self):
        import screen
        moved = screen.strip(load("permission_moved")).replace("\xa0", " ")
        before = (moved.replace("❯ 2. Yes", "  2. Yes").replace("  1. Yes", "❯ 1. Yes")
                  .replace("Esc to cancel", "Esc to cancel · Tab to amend"))
        self.assertEqual((parse(before).selected, parse(moved).selected), (1, 2))
        self.assertEqual(parse(before).prompt_id, parse(moved).prompt_id)

    def _plain_permission(self):
        import screen
        return screen.strip(load("permission"))

    def test_id_ignores_highlight(self):
        t = self._plain_permission()
        moved = t.replace("❯ 1. Yes", "  1. Yes").replace("  4. No", "❯ 4. No")
        a, b = parse(t), parse(moved)
        self.assertEqual(b.selected, 4)
        self.assertEqual(a.prompt_id, b.prompt_id)

    def test_id_changes_with_command(self):
        t = self._plain_permission()
        other = t.replace("fixture-perm.txt", "another-file.txt")
        self.assertNotEqual(parse(t).prompt_id, parse(other).prompt_id)

    def test_idle_placeholder_is_empty(self):
        s = parse(load("idle"))
        self.assertEqual((s.state, s.draft), ("idle", ""))

    def test_suggestion_is_empty(self):
        s = parse(load("suggestion"))
        self.assertEqual((s.state, s.draft), ("idle", ""))

    def test_draft(self):
        s = parse(load("draft"))
        self.assertEqual((s.state, s.draft), ("idle", "unsent draft text"))

    def test_slash_menu_open(self):
        s = parse(load("slash_exit"))
        self.assertEqual((s.state, s.draft), ("idle", "/exit"))

    def test_exit_with_background_work_dialog(self):
        s = parse(load("exit_background"))
        self.assertEqual((s.state, len(s.options), s.selected), ("dialog", 3, 1))
        self.assertEqual(s.options[0], "Exit and stop tasks")
        self.assertIn("Restart watching sessions", s.dialog)

    def test_shell_mode_draft(self):
        s = parse(load("shell_mode"))
        self.assertEqual((s.state, s.draft), ("idle", "! echo shell-mode-works"))

    def test_working(self):
        self.assertEqual(parse(load("working")).state, "working")

    def test_reply_lookalike(self):
        self.assertEqual(parse(load("reply_lookalike")).state, "idle")

    def test_unknown(self):
        self.assertEqual(parse(load("unknown")).state, "unknown")

    def test_cut_off_dialog(self):
        t = self._plain_permission().replace("❯ 1. Yes", "")
        self.assertEqual(parse(t).state, "unknown")


if __name__ == "__main__":
    unittest.main()
