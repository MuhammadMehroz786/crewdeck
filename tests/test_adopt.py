import unittest
import ctl
from fakes import FakeTmux, IDLE

OWN = "11111111-1111-1111-1111-111111111111"
OLD = "22222222-2222-2222-2222-222222222222"
def rec(sid=OLD, status="idle", pid=500):
    return {"pid": pid, "sessionId": sid, "status": status, "cwd": "/tmp"}


class CheckAdoptTest(unittest.TestCase):
    def test_refuses_while_alive(self):
        with self.assertRaisesRegex(ctl.Refused, "still running"):
            ctl.check_adopt(rec(), OWN)

    def test_refuses_master(self):
        with self.assertRaisesRegex(ctl.Refused, "master"):
            ctl.check_adopt(rec(OWN), OWN)

    def test_ok_after_exit(self):
        ctl.check_adopt(None, OWN)


class PreflightTest(unittest.TestCase):
    def test_warns_about_shell_status_and_background(self):
        w = " ".join(ctl.warnings_for(rec(status="shell"), ["until grep x; do sleep 20; done"]))
        self.assertIn("shell", w); self.assertIn("until grep x", w)

    def test_warns_busy(self):
        self.assertIn("busy", " ".join(ctl.warnings_for(rec(status="busy"), [])))

    def test_idle_clean(self):
        self.assertEqual(ctl.warnings_for(rec(), []), [])


class StartTest(unittest.TestCase):
    def test_new(self):
        t = FakeTmux(IDLE, names=[])
        ctl.start(t, "s2", "/tmp", "claude")
        self.assertEqual(t.made, [("s2", "/tmp")])
        self.assertEqual(t.sent, [("text", ctl.with_hooks("claude")), "Enter"])

    def test_existing_name(self):
        t = FakeTmux(IDLE, names=["s2"])
        with self.assertRaises(ctl.Refused):
            ctl.start(t, "s2", "/tmp", "claude")
        self.assertEqual((t.made, t.sent), ([], []))

    def test_bad_folder(self):
        t = FakeTmux(IDLE, names=[])
        with self.assertRaises(ctl.Refused):
            ctl.start(t, "s2", "/no/such/dir", "claude")
        self.assertEqual(t.made, [])

    def test_resume_command_rejects_shell_text(self):
        for bad in ("x; rm -rf /", "$(id)", "", OLD + " --dangerously-skip-permissions"):
            with self.assertRaises(ctl.Refused):
                ctl.resume_command(bad)
        self.assertEqual(ctl.resume_command(OLD), f"claude --resume {OLD}")


class AttachCommandTest(unittest.TestCase):
    def test_survives_zsh(self):
        import subprocess
        out = subprocess.run(["zsh", "-f", "-c", "print -rl -- " + ctl.attach_command("live-test")],
                             capture_output=True, text=True)
        self.assertEqual(out.stdout.split(), ["tmux", "-L", "ctl", "attach", "-t", "=live-test"])


if __name__ == "__main__":
    unittest.main()
