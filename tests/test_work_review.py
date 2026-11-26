import os, pathlib, subprocess, tempfile, unittest
from unittest import mock
import work
from test_work import repo, git


class Base(unittest.TestCase):
    def setUp(self):
        self.repo = repo()
        self.home = pathlib.Path(tempfile.mkdtemp())
        self.wt = work.create_worktree(self.repo, "w1", root=self.home)
        self.p = pathlib.Path(self.wt["path"])


class DetachedTest(Base):
    def test_commit_on_detached_head_is_rescued_not_lost(self):
        git(self.p, "checkout", "-q", "--detach")
        (self.p / "x.txt").write_text("x\n")
        git(self.p, "add", "-A"); git(self.p, "commit", "-qm", "detached work")
        sha = git(self.p, "rev-parse", "HEAD").strip()
        kept = work.remove_worktree(self.wt)
        self.assertTrue(kept)
        branches = git(self.repo, "branch", "--contains", sha)
        self.assertIn("sc/w1", branches)


class PathsTest(Base):
    def test_odd_names_and_prefix_config(self):
        git(self.repo, "config", "diff.mnemonicPrefix", "true")
        for name in ("café.txt", "x b/y.txt"):
            f = self.p / name
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text("1\n")
        git(self.p, "add", "-A"); git(self.p, "commit", "-qm", "add")
        (self.p / "café.txt").write_text("2\n"); (self.p / "x b" / "y.txt").write_text("2\n")
        (self.p / "naïve new.txt").write_text("new\n")
        paths = sorted(f["path"] for f in work.diff(self.wt["path"], self.wt["base"]))
        self.assertEqual(paths, ["café.txt", "naïve new.txt", "x b/y.txt"])

    def test_non_utf8_file_does_not_break_the_diff(self):
        (self.p / "latin.txt").write_bytes("caf\xe9\n".encode("latin-1"))
        git(self.p, "add", "-A"); git(self.p, "commit", "-qm", "latin")
        files = work.diff(self.wt["path"], self.wt["base"])
        self.assertEqual([f["path"] for f in files], ["latin.txt"])

    def test_symlink_is_not_followed(self):
        os.symlink("/etc/hosts", self.p / "link")
        f = [f for f in work.diff(self.wt["path"], self.wt["base"]) if f["path"] == "link"][0]
        self.assertFalse(any(l["text"] for h in f["hunks"] for l in h["lines"]))

    def test_form_feed_does_not_split_lines(self):
        (self.p / "ff.txt").write_text("A\fB\nC\n")
        lines = [l["text"] for f in work.diff(self.wt["path"], self.wt["base"]) for h in f["hunks"] for l in h["lines"]]
        self.assertEqual(lines, ["A\fB", "C"])

    def test_huge_line_is_trimmed(self):
        (self.p / "app.py").write_text("one\n" + "x" * 300_000 + "\nthree\n")
        text = [l["text"] for f in work.diff(self.wt["path"], self.wt["base"]) for h in f["hunks"] for l in h["lines"] if l["kind"] == "add"][0]
        self.assertLess(len(text), 5000)


class CommitPreviewTest(Base):
    def test_summary_counts_everything_and_flags_secrets(self):
        for i in range(61):
            (self.p / f"f{i}.txt").write_text("x\n")
        (self.p / ".env").write_text("KEY=1\n")
        s = work.pending(self.wt["path"])
        self.assertEqual(s["count"], 62)
        self.assertEqual(s["sensitive"], [".env"])
        files = work.diff(self.wt["path"], self.wt["base"])
        self.assertLessEqual(len(files), 51)
        self.assertTrue(any(f.get("more_hidden") for f in files) or work.diff_hidden(self.wt["path"]) > 0)


class NoHangTest(Base):
    def test_git_never_prompts(self):
        with mock.patch.object(work.subprocess, "run", wraps=subprocess.run) as run:
            work.diff(self.wt["path"], self.wt["base"])
        kw = run.call_args.kwargs
        self.assertEqual(kw["stdin"], subprocess.DEVNULL)
        self.assertEqual(kw["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertEqual(kw["env"]["GIT_OPTIONAL_LOCKS"], "0")
        self.assertTrue(kw["timeout"])

    def test_pr_refuses_detached_base(self):
        wt = dict(self.wt, base_branch="HEAD")
        git(self.p, "remote", "add", "origin", "/nonexistent")
        with self.assertRaisesRegex(work.WorkError, "branch"):
            work.push_and_pr(wt, "title")

    def test_rehire_with_kept_branch_says_so(self):
        (self.p / "k.txt").write_text("k\n"); work.commit(self.wt["path"], "keep")
        work.remove_worktree(self.wt)
        with self.assertRaisesRegex(work.WorkError, "already has a branch"):
            work.create_worktree(self.repo, "w1", root=self.home)


if __name__ == "__main__":
    unittest.main()
