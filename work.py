"""Git work for hires: their own worktree, the diff of what they changed, commit, and push with a draft PR."""
import os
import pathlib
import re
import stat
import subprocess

ROOT = pathlib.Path.home() / "sc-worktrees"
MAX_LINES = 4000
MAX_LINE_CHARS = 2000
MAX_NEW_FILE = 200_000
MAX_UNTRACKED = 50
SENSITIVE = re.compile(r"(^|/)(\.env(\..*)?|.*\.pem|.*\.key|id_rsa.*|id_ed25519.*|credentials.*|\.npmrc|.*secret.*)$", re.I)
# Never wait on a credential prompt, never take git's optional index lock while an agent is working.
ENV = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_OPTIONAL_LOCKS": "0", "GH_PROMPT_DISABLED": "1",
       "GIT_ASKPASS": "true", "SSH_ASKPASS": "true"}


class WorkError(Exception):
    pass


def _run(args, cwd=None, timeout=30):
    try:
        return subprocess.run(args, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, env=ENV, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise WorkError(f"{args[0]} took longer than {timeout} seconds and was stopped")


def _last_line(r, fallback):
    text = (r.stderr or r.stdout or "").strip()
    return text.splitlines()[-1] if text else fallback


def _git(cwd, *args, check=True, timeout=30):
    r = _run(["git", "-C", str(cwd), *args], timeout=timeout)
    if check and r.returncode:
        raise WorkError(_last_line(r, "git failed"))
    return r


def create_worktree(folder, name, root=None):
    """Branch sc/<name> from the repo's current commit, checked out in its own folder outside the repo."""
    folder = pathlib.Path(folder).resolve()
    top = _git(folder, "rev-parse", "--show-toplevel", check=False)
    if top.returncode:
        raise WorkError(f"{folder} is not inside a git repository")
    top = pathlib.Path(top.stdout.strip()).resolve()
    base = _git(top, "rev-parse", "HEAD").stdout.strip()
    base_branch = _git(top, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip()
    branch = f"sc/{name}"
    if _git(top, "rev-parse", "--verify", "-q", f"refs/heads/{branch}", check=False).returncode == 0:
        raise WorkError(f"{name} already has a branch {branch} from an earlier hire; pick another name, "
                        f"or merge or delete that branch first")
    path = pathlib.Path(root or ROOT) / f"{top.name}-{name}"
    if path.exists():
        raise WorkError(f"{path} already exists")
    path.parent.mkdir(parents=True, exist_ok=True)
    _git(top, "worktree", "add", "-q", "-b", branch, str(path), base)
    rel = folder.relative_to(top)
    return {"repo": str(top), "path": str(path), "branch": branch, "base": base, "base_branch": base_branch,
            "cwd": str(path / rel) if str(rel) != "." else str(path)}


HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@(.*)$")


def _trim(text):
    return text if len(text) <= MAX_LINE_CHARS else text[:MAX_LINE_CHARS] + " …(line cut short)"


def _parse(text):
    files, f, h, old, new = [], None, None, 0, 0
    for line in text.split("\n"):
        if line.startswith("diff --git "):
            # Paths come from the ---/+++/rename lines below; the header is only a fallback (it is ambiguous with spaces).
            m = re.match(r"diff --git a/(.*?) b/(.*)$", line)
            f = {"path": m.group(2) if m else line[11:], "status": "modified", "hunks": [], "binary": False}
            files.append(f)
            h = None
        elif f is None:
            continue
        elif h is None and line.startswith("new file mode"):
            f["status"] = "added"
        elif h is None and line.startswith("deleted file mode"):
            f["status"] = "deleted"
        elif h is None and line.startswith("rename from "):
            f["status"], f["from"] = "renamed", line[12:]
        elif h is None and line.startswith("rename to "):
            f["path"] = line[10:]
        elif h is None and line.startswith("--- a/"):
            f["path"] = line[6:].removesuffix("\t")  # git adds a tab after names with spaces
        elif h is None and line.startswith("+++ b/"):
            f["path"] = line[6:].removesuffix("\t")
        elif h is None and line.startswith("Binary files"):
            f["binary"] = True
        elif line.startswith("@@"):
            m = HUNK.match(line)
            if m:
                old, new = int(m.group(1)), int(m.group(2))
                h = {"header": line, "lines": []}
                f["hunks"].append(h)
        elif h is not None and line[:1] in (" ", "+", "-"):
            kind = {" ": "ctx", "+": "add", "-": "del"}[line[0]]
            h["lines"].append({"kind": kind, "text": _trim(line[1:]), "old": old if kind != "add" else None,
                               "new": new if kind != "del" else None})
            old += kind != "add"
            new += kind != "del"
    return files


def _untracked(path):
    out = _git(path, "ls-files", "-z", "--others", "--exclude-standard").stdout
    return [n for n in out.split("\0") if n]


def diff_hidden(path):
    return max(0, len(_untracked(path)) - MAX_UNTRACKED)


def diff(path, base):
    """Everything changed since base (or since HEAD): commits, staged and unstaged edits, and new files."""
    target = base or "HEAD"
    files = _parse(_git(path, "-c", "core.quotepath=off", "diff", "--no-color", "--no-ext-diff",
                        "--src-prefix=a/", "--dst-prefix=b/", "-U3", target).stdout)
    for name in _untracked(path)[:MAX_UNTRACKED]:
        p = pathlib.Path(path) / name
        entry = {"path": name, "status": "added", "hunks": [], "binary": False}
        files.append(entry)
        try:
            st = os.lstat(p)
            if not stat.S_ISREG(st.st_mode):
                entry["special"] = "link" if stat.S_ISLNK(st.st_mode) else "special file"
                continue
            if st.st_size > MAX_NEW_FILE:
                entry["too_big"] = True
                continue
            text = p.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            entry["binary"] = True
            continue
        except OSError:
            continue
        rows = text.split("\n")
        if rows and rows[-1] == "":
            rows.pop()
        lines = [{"kind": "add", "text": _trim(t), "old": None, "new": i} for i, t in enumerate(rows, 1)]
        entry["hunks"] = [{"header": f"@@ -0,0 +1,{len(lines)} @@", "lines": lines}]
    budget = MAX_LINES
    for f in files:
        for h in f["hunks"]:
            if budget <= 0:
                h["lines"], f["truncated"] = [], True
            elif len(h["lines"]) > budget:
                h["lines"], f["truncated"] = h["lines"][:budget], True
            budget -= len(h["lines"])
    return files


def pending(path):
    """What "Commit all" would take: every changed and new file, and any that look like secrets."""
    out = _git(path, "-c", "core.quotepath=off", "status", "--porcelain", "-z", "--untracked-files=all").stdout
    names, parts, i = [], out.split("\0"), 0
    while i < len(parts):
        entry = parts[i]
        if len(entry) > 3:
            names.append(entry[3:])
            if entry[0] in "RC":
                i += 1  # a rename carries its old path as the next field
        i += 1
    return {"count": len(names), "sensitive": [n for n in names if SENSITIVE.search(n)]}


def commit(path, message):
    message = (message or "").strip()
    if not message:
        raise WorkError("a commit message is required")
    _git(path, "add", "-A")
    if _git(path, "diff", "--cached", "--quiet", check=False).returncode == 0:
        raise WorkError("nothing to commit")
    _git(path, "commit", "-q", "-m", message)
    return _git(path, "rev-parse", "--short", "HEAD").stdout.strip()


def remove_worktree(wt):
    """Remove the folder. Keep the branch if it has commits the base does not. Refuses uncommitted work.

    If the agent left its branch (detached HEAD, another branch), its commits are first put on the branch,
    or on a rescue branch, so nothing committed is ever left unreachable."""
    if _git(wt["path"], "status", "--porcelain").stdout.strip():
        raise WorkError("the worktree has uncommitted changes; commit or discard them first")
    head = _git(wt["path"], "rev-parse", "HEAD").stdout.strip()
    on_branch = _git(wt["path"], "symbolic-ref", "-q", "HEAD", check=False).stdout.strip() == f"refs/heads/{wt['branch']}"
    count = lambda ref: int(_git(wt["repo"], "rev-list", "--count", f"{wt['base']}..{ref}").stdout.strip() or 0)
    if not on_branch and _git(wt["repo"], "merge-base", "--is-ancestor", head, wt["branch"], check=False).returncode:
        if count(wt["branch"]) == 0:
            _git(wt["repo"], "branch", "-f", wt["branch"], head)  # the branch had nothing; let it carry the work
        else:
            _git(wt["repo"], "branch", f"{wt['branch']}-rescue-{head[:7]}", head)
    ahead = count(wt["branch"])
    _git(wt["repo"], "worktree", "remove", wt["path"])
    if not ahead:
        _git(wt["repo"], "branch", "-D", wt["branch"])
    return ahead > 0 or not on_branch


def push_and_pr(wt, title):
    """Push the branch and open a draft pull request against the branch it started from."""
    title = (title or "").strip()
    if not title:
        raise WorkError("a pull request title is required")
    if wt.get("base_branch") in (None, "", "HEAD"):
        raise WorkError("this copy started from a detached commit, so there is no base branch to open a PR against")
    if _git(wt["path"], "remote", check=False).stdout.strip() == "":
        raise WorkError("this repository has no remote to push to")
    _git(wt["path"], "push", "-u", "origin", wt["branch"], timeout=120)
    r = _run(["gh", "pr", "create", "--draft", "--head", wt["branch"], "--base", wt["base_branch"],
              "--title", title, "--body", "Opened from Crewdeck."], cwd=wt["path"], timeout=120)
    if r.returncode:
        raise WorkError(_last_line(r, "gh failed"))
    return r.stdout.strip().splitlines()[-1]
