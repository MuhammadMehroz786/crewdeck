import json, os, pathlib, subprocess, sys, tempfile, unittest
from unittest import mock
import ctl, server, work
from fakes import FakeTmux, IDLE, typed
from test_work import repo, git
from test_work_wiring import Wired, TOKEN, GOOD, POST

HERE = pathlib.Path(ctl.__file__).parent


class KeptCopyTest(Wired):
    def test_kept_copy_blocks_rehire_and_is_reported(self):
        self.hire()
        path = ctl.worktrees()["w1"]["path"]
        pathlib.Path(path, "wip.txt").write_text("unsaved\n")
        a = self.app()
        a.tmux.screens = [IDLE, typed("/exit"), IDLE]; a.tmux.commands = ["zsh"]
        with mock.patch.object(ctl, "close", wraps=ctl.close):
            s, _, b = a.handle("POST", "/api/close", POST, json.dumps({"name": "w1"}).encode())
        self.assertEqual(json.loads(b).get("kept"), path)
        self.assertEqual(a.notifications()[-1]["kind"], "kept")
        with self.assertRaisesRegex(ctl.Refused, "earlier"):
            ctl.recruit(FakeTmux(IDLE, names=[]), "w1", str(self.repo))

    def test_leftover_copy_can_be_reviewed_and_removed_once_clean(self):
        self.hire()
        a = self.app(names=())
        st = a.state()
        self.assertEqual([c["name"] for c in st["copies"]], ["w1"])
        s, _, b = a.handle("POST", "/api/copy-remove", POST, json.dumps({"name": "w1"}).encode())
        self.assertEqual(s, 200)
        self.assertEqual(ctl.worktrees(), {})

    def test_failed_start_leaves_nothing_behind(self):
        t = FakeTmux(IDLE, names=[])
        with mock.patch.object(ctl, "start", side_effect=RuntimeError("tmux broke")):
            with self.assertRaises(RuntimeError):
                ctl.recruit(t, "w2", str(self.repo), worktree=True)
        self.assertEqual(ctl.worktrees(), {})
        self.assertFalse(any((work.ROOT).glob("*w2*")) if work.ROOT.exists() else False)


class CommitPreviewApiTest(Wired):
    def test_diff_reports_what_commit_all_would_take(self):
        self.hire()
        path = pathlib.Path(ctl.worktrees()["w1"]["path"])
        (path / ".env").write_text("K=1\n")
        d = json.loads(self.app().handle("GET", "/api/diff?name=w1", GOOD, b"")[2])
        self.assertEqual(d["pending"], {"count": 1, "sensitive": [".env"]})


class GuardTest(unittest.TestCase):
    def run_guard(self, command):
        r = subprocess.run([sys.executable, str(HERE / "guard.py")], input=json.dumps(
            {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": command}}),
            capture_output=True, text=True)
        return r.returncode

    def test_blocks_publishing(self):
        for c in ("git push origin main", "git -c x=y push", "/usr/bin/git push", "cd x && git push -f",
                  "command git push", "bash -c 'git push'", "git send-pack x", "gh pr create --fill",
                  "gh pr merge 3", "gh api repos/a/b/pulls -f x=y", "gh pr ready 4", "GIT_DIR=x git push"):
            self.assertEqual(self.run_guard(c), 2, c)

    def test_allows_ordinary_work(self):
        for c in ("git status", "git commit -m 'push the button copy'", "npm test", "gh pr view 3", "echo pushover"):
            self.assertEqual(self.run_guard(c), 0, c)

    def test_head_and_its_hires_carry_the_guard(self):
        t = FakeTmux(IDLE, names=[])
        with mock.patch.object(ctl, "actor", return_value="head"), mock.patch.object(ctl, "load_state", return_value={}), \
             mock.patch.object(ctl, "save_state"), mock.patch.object(ctl, "update_state"):
            ctl.recruit(t, "w9", "/tmp")
        self.assertIn(str(ctl.GUARDED_SETTINGS), t.sent[0][1])
        self.assertIn(str(ctl.GUARDED_SETTINGS), ctl.with_hooks(ctl.head_command(False), guarded=True))
        self.assertNotIn(str(ctl.GUARDED_SETTINGS), ctl.with_hooks("claude"))

    def test_head_commits_only_its_hires(self):
        with mock.patch.object(ctl, "actor", return_value="head"), mock.patch.object(ctl, "hired", return_value=[]), \
             mock.patch.object(ctl, "worktrees", return_value={"mine": {"path": "/x", "base": "b", "branch": "sc/mine"}}):
            with self.assertRaisesRegex(ctl.Refused, "hired"):
                ctl.run(FakeTmux(IDLE), ctl.build_parser().parse_args(["commit", "mine", "msg"]))


class ReviewSideTest(unittest.TestCase):
    def test_removed_line_comments_say_so(self):
        self.assertIn("line 4 (removed)", server.review_message([{"path": "a", "line": 4, "side": "del", "text": "keep this"}]))

    def test_too_many_comments_are_refused_not_cut(self):
        with self.assertRaises(ValueError):
            server.review_message([{"path": "a", "line": i, "text": "x" * 200} for i in range(40)])


if __name__ == "__main__":
    unittest.main()
