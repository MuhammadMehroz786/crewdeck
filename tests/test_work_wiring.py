import json, os, pathlib, tempfile, unittest
from unittest import mock
import ctl, server, work
from fakes import FakeTmux, IDLE, typed
from test_work import repo, git

TOKEN = "t" * 32
GOOD = {"Host": "127.0.0.1:8770", "Cookie": f"ctl={TOKEN}"}
POST = {**GOOD, "X-Ctl": "1", "Origin": "http://127.0.0.1:8770"}


class Wired(unittest.TestCase):
    def setUp(self):
        d = pathlib.Path(tempfile.mkdtemp())
        self.repo = repo()
        for p in (mock.patch.object(ctl, "STATE", d / "state.json"), mock.patch.object(work, "ROOT", d / "wt"),
                  mock.patch.object(ctl, "official_status", return_value={}), mock.patch.object(ctl, "live_records", return_value={}),
                  mock.patch.object(ctl, "actor", return_value="you"), mock.patch.object(ctl, "session_id_of", return_value=None)):
            p.start(); self.addCleanup(p.stop)

    def hire(self, name="w1"):
        t = FakeTmux(IDLE, names=[])
        ctl.recruit(t, name, str(self.repo), worktree=True)
        return t

    def app(self, names=("w1",)):
        return server.App(FakeTmux(IDLE, names=list(names)), None, TOKEN, 8770, log=lambda *a, **k: None)


class RecruitWorktreeTest(Wired):
    def test_hire_starts_in_its_own_worktree(self):
        t = self.hire()
        wt = ctl.worktrees()["w1"]
        self.assertEqual(t.made, [("w1", wt["cwd"])])
        self.assertTrue(pathlib.Path(wt["path"], "app.py").exists())

    def test_close_removes_a_clean_worktree(self):
        self.hire()
        path = ctl.worktrees()["w1"]["path"]
        ctl.close(FakeTmux(IDLE, typed("/exit"), commands=("zsh",)), "w1")
        self.assertFalse(pathlib.Path(path).exists())
        self.assertNotIn("w1", ctl.worktrees())

    def test_close_keeps_a_worktree_with_uncommitted_work(self):
        self.hire()
        path = ctl.worktrees()["w1"]["path"]
        pathlib.Path(path, "wip.txt").write_text("unsaved\n")
        ctl.close(FakeTmux(IDLE, typed("/exit"), commands=("zsh",)), "w1")
        self.assertTrue(pathlib.Path(path, "wip.txt").exists())
        self.assertIn("w1", ctl.worktrees())


class PageWorkTest(Wired):
    def test_diff_review_commit(self):
        self.hire()
        a = self.app()
        path = pathlib.Path(ctl.worktrees()["w1"]["path"])
        (path / "app.py").write_text("one\nTWO\nthree\n")
        s, _, b = a.handle("GET", "/api/diff?name=w1", GOOD, b"")
        d = json.loads(b)
        self.assertEqual((s, d["worktree"]["branch"], [f["path"] for f in d["files"]]), (200, "sc/w1", ["app.py"]))
        s, _, b = a.handle("POST", "/api/commit", POST, json.dumps({"name": "w1", "message": "Shout two"}).encode())
        self.assertEqual(s, 200)
        self.assertEqual(git(path, "log", "-1", "--format=%s").strip(), "Shout two")

    def test_review_comments_become_one_message(self):
        self.assertEqual(server.review_message([{"path": "app.py", "line": 2, "text": "use lower case"},
                                                {"path": "new.txt", "line": 1, "text": "remove this file"}]),
                         "Review comments on your changes: app.py line 2: use lower case; new.txt line 1: remove this file")
        with self.assertRaises(ValueError):
            server.review_message([])

    def test_review_is_sent_or_queued(self):
        self.hire()
        a = self.app()
        from screen import parse
        with mock.patch.object(ctl, "send", return_value=parse(IDLE)) as send, mock.patch.object(ctl, "mark_busy"):
            s, _, _ = a.handle("POST", "/api/review", POST, json.dumps({"name": "w1", "comments": [{"path": "a", "line": 1, "text": "fix"}]}).encode())
        self.assertEqual(s, 200)
        send.assert_called_once()

    def test_pr_needs_a_remote(self):
        self.hire()
        a = self.app()
        s, _, b = a.handle("POST", "/api/pr", POST, json.dumps({"name": "w1", "title": "My change"}).encode())
        self.assertEqual(s, 409); self.assertIn("remote", json.loads(b)["error"])

    def test_commit_only_for_worktrees(self):
        a = self.app(names=("plain",))
        s, _, _ = a.handle("POST", "/api/commit", POST, json.dumps({"name": "plain", "message": "x"}).encode())
        self.assertEqual(s, 409)


if __name__ == "__main__":
    unittest.main()
