import os, pathlib, subprocess, tempfile, unittest
import work


def git(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], capture_output=True, text=True, check=True).stdout


def repo():
    d = pathlib.Path(tempfile.mkdtemp()) / "proj"
    d.mkdir()
    git(d, "init", "-q", "-b", "main")
    git(d, "config", "user.email", "t@example.com"); git(d, "config", "user.name", "T")
    (d / "app.py").write_text("one\ntwo\nthree\n")
    git(d, "add", "-A"); git(d, "commit", "-qm", "start")
    return d


class WorktreeTest(unittest.TestCase):
    def setUp(self):
        self.repo = repo()
        self.home = pathlib.Path(tempfile.mkdtemp())

    def test_create_records_branch_and_base(self):
        wt = work.create_worktree(self.repo, "writer-1", root=self.home)
        self.assertEqual(wt["branch"], "sc/writer-1")
        self.assertEqual(wt["base"], git(self.repo, "rev-parse", "HEAD").strip())
        self.assertTrue((pathlib.Path(wt["path"]) / "app.py").exists())
        self.assertEqual(pathlib.Path(wt["path"]).parent, self.home)

    def test_from_a_subfolder_uses_the_repo_root(self):
        (self.repo / "sub").mkdir()
        wt = work.create_worktree(self.repo / "sub", "w2", root=self.home)
        self.assertEqual(wt["repo"], str(self.repo.resolve()))
        self.assertTrue(wt["cwd"].endswith("/sub"))

    def test_not_a_repo(self):
        with self.assertRaises(work.WorkError):
            work.create_worktree(pathlib.Path(tempfile.mkdtemp()), "w3", root=self.home)

    def test_diff_covers_commits_edits_and_new_files(self):
        wt = work.create_worktree(self.repo, "w4", root=self.home)
        p = pathlib.Path(wt["path"])
        (p / "app.py").write_text("one\nTWO\nthree\n")
        git(p, "commit", "-qam", "edit")
        (p / "app.py").write_text("one\nTWO\nthree\nfour\n")
        (p / "new.txt").write_text("hello\n")
        files = {f["path"]: f for f in work.diff(wt["path"], wt["base"])}
        self.assertEqual(set(files), {"app.py", "new.txt"})
        lines = [(l["kind"], l["text"]) for h in files["app.py"]["hunks"] for l in h["lines"]]
        self.assertIn(("del", "two"), lines); self.assertIn(("add", "TWO"), lines); self.assertIn(("add", "four"), lines)
        self.assertEqual(files["new.txt"]["status"], "added")
        new_lines = [l for h in files["app.py"]["hunks"] for l in h["lines"] if l["kind"] == "add"]
        self.assertTrue(all(isinstance(l["new"], int) for l in new_lines))
        # the diff must not change the index
        self.assertEqual(git(p, "diff", "--cached", "--name-only").strip(), "")

    def test_commit_everything(self):
        wt = work.create_worktree(self.repo, "w5", root=self.home)
        p = pathlib.Path(wt["path"])
        (p / "x.txt").write_text("x\n")
        sha = work.commit(wt["path"], "Add x")
        self.assertEqual(git(p, "log", "-1", "--format=%s").strip(), "Add x")
        self.assertTrue(sha)
        with self.assertRaises(work.WorkError):
            work.commit(wt["path"], "nothing to commit")
        with self.assertRaises(work.WorkError):
            work.commit(wt["path"], "")

    def test_remove_keeps_branch_with_commits(self):
        wt = work.create_worktree(self.repo, "w6", root=self.home)
        (pathlib.Path(wt["path"]) / "y.txt").write_text("y\n")
        work.commit(wt["path"], "y")
        kept = work.remove_worktree(wt)
        self.assertTrue(kept)
        self.assertFalse(pathlib.Path(wt["path"]).exists())
        self.assertIn("sc/w6", git(self.repo, "branch", "--list", "sc/w6"))

    def test_remove_deletes_branch_without_commits(self):
        wt = work.create_worktree(self.repo, "w7", root=self.home)
        self.assertFalse(work.remove_worktree(wt))
        self.assertEqual(git(self.repo, "branch", "--list", "sc/w7").strip(), "")

    def test_remove_refuses_uncommitted_changes(self):
        wt = work.create_worktree(self.repo, "w8", root=self.home)
        (pathlib.Path(wt["path"]) / "z.txt").write_text("z\n")
        with self.assertRaises(work.WorkError):
            work.remove_worktree(wt)
        self.assertTrue(pathlib.Path(wt["path"]).exists())

    def test_plain_repo_diff_against_head(self):
        (self.repo / "app.py").write_text("one\ntwo\nthree\nmore\n")
        files = work.diff(str(self.repo), None)
        self.assertEqual([f["path"] for f in files], ["app.py"])


if __name__ == "__main__":
    unittest.main()
