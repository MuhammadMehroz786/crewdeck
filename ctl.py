#!/usr/bin/env python3
"""Control Claude Code sessions in the private tmux server `ctl`."""
import argparse
import contextlib
import secrets
import json
import os
import pathlib
import re
import subprocess
import sys
import threading
import time

from screen import parse

NAME = re.compile(r"[a-z0-9-]{1,30}")
STATE = pathlib.Path(__file__).with_name("state.json")
# Options that approve more than the one prompt shown.
WIDENING = re.compile(r"always|auto mode|don.t ask|all edits|during this session", re.I)
SHELLS = {"zsh", "bash", "sh", "fish", "-zsh", "-bash"}


class Refused(Exception):
    pass


class Tmux:
    def _run(self, *args):
        r = subprocess.run(["tmux", "-L", "ctl", *args], capture_output=True, text=True)
        if r.returncode:
            raise Refused(f"tmux: {r.stderr.strip()}")
        return r.stdout

    def capture(self, name):
        return self._run("capture-pane", "-p", "-e", "-t", f"={name}:")

    def keys(self, name, *keys):
        self._run("send-keys", "-t", f"={name}:", *keys)

    def literal(self, name, text):
        self._run("send-keys", "-t", f"={name}:", "-l", "--", text)

    def paste(self, name, text):
        """Bracketed paste: a prompt that has just appeared ignores it."""
        buf = f"ctl-{os.getpid()}-{secrets.token_hex(4)}"  # never share a buffer between callers
        subprocess.run(["tmux", "-L", "ctl", "load-buffer", "-b", buf, "-"],
                       input=text, text=True, capture_output=True, check=True)
        self._run("paste-buffer", "-p", "-d", "-b", buf, "-t", f"={name}:")

    def sessions(self):
        try:
            return self._run("list-sessions", "-F", "#{session_name}").split()
        except Refused as e:
            if "no server running" in str(e) or "No such file" in str(e):
                return []
            raise

    def new(self, name, cwd):
        self._run("new-session", "-d", "-s", name, "-x", "200", "-y", "50", "-c", cwd)

    def kill(self, name):
        self._run("kill-session", "-t", f"={name}")

    def command(self, name):
        return self._run("display-message", "-p", "-t", f"={name}:", "#{pane_current_command}").strip()

    def pane_pid(self, name):
        return int(self._run("display-message", "-p", "-t", f"={name}:", "#{pane_pid}").strip())

    def pause(self, seconds):
        time.sleep(seconds)


QUIT_WORDS = {"exit", "quit", ":q", ":q!", ":wq", "logout", "bye"}
HERE = pathlib.Path(__file__).resolve().parent


def _head_pane_pid():
    r = subprocess.run(["tmux", "-L", "ctl", "display-message", "-p", "-t", "=head:", "#{pane_pid}"],
                       capture_output=True, text=True)
    return int(r.stdout.strip()) if r.returncode == 0 and r.stdout.strip().isdigit() else None


def actor():
    """Who is calling. Anything running inside the head's pane is the head, whatever its environment says."""
    pane = _head_pane_pid()
    if pane:
        table, pid = processes(), os.getpid()
        for _ in range(50):
            if pid == pane:
                return "head"
            if pid not in table:
                break
            pid = table[pid][0]
    return os.environ.get("CTL_ACTOR", "cli")


@contextlib.contextmanager
def session_lock(name, folder=None):
    """One action at a time per session, across the page, the head and the command line."""
    import fcntl
    d = folder or HERE / ".locks"
    d.mkdir(exist_ok=True)
    with open(d / f"{name}.lock", "w") as f:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise Refused(f"another action on {name} is in progress; nothing sent")
        yield


def check_name(name):
    if not NAME.fullmatch(name):
        raise Refused(f"invalid session name {name!r}; nothing sent")


def look(tmux, name):
    return parse(tmux.capture(name))


def _require_free_box(screen):
    if screen.state != "idle":
        raise Refused(f"session is {screen.state}; message not sent")
    if screen.draft:
        raise Refused(f"input box holds an unsent draft {screen.draft!r}; message not sent")


def _type_and_enter(tmux, name, text):
    _require_free_box(look(tmux, name))
    tmux.paste(name, text)
    tmux.pause(1)
    now = look(tmux, name)
    squash = lambda s: "".join(s.split())
    if now.state != "idle" or not (squash(now.draft) == squash(text) or "[Pasted text" in now.draft):
        raise Refused(f"screen changed after typing (state {now.state}); Return not pressed, "
                      "text may be left in the input box")
    tmux.keys(name, "Enter")


def validate_message(name, message, allow_shell=False):
    check_name(name)
    if allow_shell and (actor() == "head" or not message.lstrip().startswith("!")):
        raise Refused("shell commands can only be sent by you from the page, and must start with '!'; nothing sent")
    if actor() == "head" and name == "head":
        raise Refused("the head cannot message itself")
    if message.strip().lower() in QUIT_WORDS:
        raise Refused("that word would quit the session; nothing sent")
    if message.rstrip().endswith("\\"):
        raise Refused("a trailing backslash turns Return into a new line; nothing sent")
    if not message.strip():
        raise Refused("empty message; nothing sent")
    if any(not c.isprintable() for c in message):
        raise Refused("message has a newline or control character; nothing sent")
    if message.lstrip().startswith("!") and not allow_shell:
        raise Refused("'!' runs a shell command with no prompt; nothing sent")
    if message.lstrip().startswith(("/", "#", "&")):
        raise Refused("messages starting with / # or & run commands; nothing sent")
    if message.split()[-1].startswith("@"):
        raise Refused("a trailing @ word opens the file picker; nothing sent")
    if "Esc to cancel" in message:
        raise Refused("'Esc to cancel' in a message confuses the screen reader; nothing sent")


def send(tmux, name, message, allow_shell=False):
    validate_message(name, message, allow_shell)
    with session_lock(name):
        _type_and_enter(tmux, name, message)
        still = lambda a: a.state == "idle" and ("".join(a.draft.split()) == "".join(message.split())
                                                 or "[Pasted text" in a.draft)
        tmux.pause(2)
        after = look(tmux, name)
        if still(after):
            tmux.keys(name, "Enter")  # a long paste sometimes needs a second Return
            tmux.pause(2)
            after = look(tmux, name)
    if still(after):
        raise Refused("message is still in the input box; not sent")
    return after


def queued():
    return load_state().get("queue", [])


def enqueue(name, message, by=None, session_id=None):
    """Keep a message until the session is free; the page's monitor delivers it to that same conversation."""
    validate_message(name, message)
    item = {"id": secrets.token_hex(4), "name": name, "text": message, "actor": by or actor(), "at": time.time(),
            "session_id": session_id}
    update_state("queue", lambda q: q + [item], [])
    return item["id"]


def unqueue(item_id):
    update_state("queue", lambda q: [x for x in q if x["id"] != item_id], [])


def answer(tmux, name, prompt_id, option, widen=False, info=None):
    check_name(name)
    with session_lock(name):
        return _answer(tmux, name, prompt_id, option, widen, info if info is not None else {})


def _answer(tmux, name, prompt_id, option, widen, info):
    s = look(tmux, name)
    if s.state != "dialog":
        raise Refused(f"no prompt is open (session is {s.state}); answer not sent")
    if s.prompt_id != prompt_id:
        raise Refused(f"the prompt changed (now {s.prompt_id}); answer not sent")
    if not 1 <= option <= len(s.options):
        raise Refused(f"no option {option}; answer not sent")
    info.update(label=s.options[option - 1], prompt=s.dialog, prompt_id=s.prompt_id)
    if actor() == "head":
        if name not in hired():
            raise Refused(f"the head answers prompts only for agents it hired; {name} is the user's to answer")
        if WIDENING.search(s.options[option - 1]):
            raise Refused("the head never chooses options that approve more than this one prompt")
    if WIDENING.search(s.options[option - 1]) and name == "head":
        raise Refused("the head's prompts are answered one at a time; widening options are refused for it")
    if WIDENING.search(s.options[option - 1]) and not widen:
        raise Refused(f"option {option} approves more than this prompt; "
                      "add --widen only if the user chose it. Answer not sent")
    step = "Down" if option > s.selected else "Up"
    for _ in range(abs(option - s.selected)):
        tmux.keys(name, step)
    tmux.pause(1)
    now = look(tmux, name)
    if now.state != "dialog" or now.prompt_id != prompt_id or now.selected != option:
        raise Refused("prompt or highlight not as expected; Return not pressed, answer not sent")
    tmux.keys(name, "Enter")
    tmux.pause(2)
    return look(tmux, name)


def interrupt(tmux, name):
    check_name(name)
    s = look(tmux, name)
    if s.state != "working":
        raise Refused(f"session is {s.state}; Escape not sent")
    with session_lock(name):
        tmux.keys(name, "Escape")
    tmux.pause(2)
    return look(tmux, name)


def close(tmux, name, restarting=False):
    check_name(name)
    if actor() == "head" and name not in hired():
        raise Refused(f"the head closes only agents it hired; {name} is the user's to close")
    with session_lock(name):
        _type_and_enter(tmux, name, "/exit")
    for _ in range(20):
        tmux.pause(1)
        if tmux.command(name) in SHELLS:
            last = look(tmux, name)
            tmux.kill(name)
            if restarting:
                return last  # coming straight back: keep its queue, hire record and copy of the code
            if name in hired():
                update_state("hired", lambda h: [n for n in h if n != name], [])
            update_state("queue", lambda q: [x for x in q if x["name"] != name], [])
            wt = worktrees().get(name)
            if wt:
                import work
                try:
                    work.remove_worktree(wt)  # keeps the branch if it has commits
                    _remember("worktrees", name, None)
                except work.WorkError:
                    pass  # uncommitted work: leave the folder for the user
            return last
    raise Refused("Claude is still running after /exit; session left open")


def events(previous, current, ignore=()):
    """Compare the last poll's memory with current screens; return (messages, memory)."""
    out, memory = [], {}
    current = {n: s for n, s in current.items() if n not in ignore}
    previous = {n: v for n, v in previous.items() if n not in ignore}
    for name, s in current.items():
        old = previous.get(name, {})
        busy, idle_polls = old.get("busy", False), 0
        if s.state == "dialog":
            if old.get("prompt_id") != s.prompt_id:
                out.append(f"{name}: needs an answer (prompt {s.prompt_id})")
            busy = True
        elif s.state == "working":
            busy = True
        elif s.state == "idle" and busy:
            idle_polls = old.get("idle_polls", 0) + 1
            if idle_polls >= 2:
                out.append(f"{name}: finished")
                busy, idle_polls = False, 0
        elif s.state == "unknown" and old.get("state") not in (None, "unknown"):
            out.append(f"{name}: screen not recognised")
        memory[name] = {"state": s.state, "prompt_id": s.prompt_id,
                        "busy": busy, "idle_polls": idle_polls}
    out += [f"{name}: gone" for name in previous if name not in current]
    return out, memory


_thread_lock, _held = threading.RLock(), threading.local()


@contextlib.contextmanager
def state_lock():
    """One writer at a time: threads in this process (RLock) and other processes (flock), re-entrant."""
    import fcntl
    with _thread_lock:
        depth = getattr(_held, "depth", 0)
        if depth:
            _held.depth += 1
            try:
                yield
            finally:
                _held.depth -= 1
            return
        with open(STATE.with_suffix(".lock"), "w") as f:
            fcntl.flock(f, fcntl.LOCK_EX)
            _held.depth = 1
            try:
                yield
            finally:
                _held.depth = 0


def load_state():
    try:
        return json.loads(STATE.read_text())
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError:
        raise Refused(f"{STATE.name} is damaged; nothing was changed. Fix or move it aside, then try again")


def save_state(key, value):
    with state_lock():
        data = load_state()
        data[key] = value
        tmp = STATE.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(data, indent=1))
        os.replace(tmp, STATE)


def update_state(key, change, default=None):
    """Read, change and write one key while holding the lock, so parallel writers never lose each other's work."""
    with state_lock():
        current = json.loads(json.dumps(load_state().get(key, default)))
        new = change(current)
        save_state(key, new)
        return new


MODELS = {"fable": "claude-fable-5-2", "opus": "claude-opus-5-5", "sonnet": "claude-sonnet-5-5", "haiku": "claude-haiku-5-5"}


_official_cache = {}


def official_status(max_age=4.0):
    """sessionId -> Claude Code's own view of a session (status busy/idle/waiting, waitingFor). Cached briefly."""
    now = time.time()
    if _official_cache and now - _official_cache.get("at", 0) < max_age:
        return _official_cache["data"]
    try:
        r = subprocess.run(["claude", "agents", "--json"], capture_output=True, text=True, timeout=15)
        rows = json.loads(r.stdout) if r.returncode == 0 else []
    except (OSError, ValueError, subprocess.TimeoutExpired):
        rows = []
    data = {a["sessionId"]: a for a in rows if isinstance(a, dict) and a.get("sessionId")}
    _official_cache.update(at=now, data=data)
    return data


def hired():
    return load_state().get("hired", [])


def models():
    return load_state().get("models", {})


def _remember(key, name, value):
    def change(current):
        if value:
            current[name] = value
        else:
            current.pop(name, None)
        return current
    update_state(key, change, {})


def head_command(has_history):
    """The head runs in auto mode: Claude's own safety check stands in for most prompts."""
    return "claude --permission-mode auto" + (" --continue" if has_history else "")


def roles():
    return load_state().get("roles", {})


def _clean(text, limit, what):
    text = text.strip()
    if len(text) > limit or any(not c.isprintable() for c in text):
        raise Refused(f"a {what} must be one line of at most {limit} characters")
    return text


def set_role(name, role):
    check_name(name)
    _remember("roles", name, _clean(role, 30, "role"))


def labels():
    return load_state().get("labels", {})


def set_label(name, label):
    """A display name for a chat. The tmux name stays the address."""
    check_name(name)
    _remember("labels", name, _clean(label, 60, "name"))


def mark_busy(name):
    """So a task that ends before the next poll is still reported as finished (to every watcher)."""
    def change(memory):
        memory[name] = {**memory.get(name, {}), "busy": True, "idle_polls": 0,
                        "prompt_id": memory.get(name, {}).get("prompt_id")}
        return memory
    with state_lock():
        for key in [k for k in load_state() if k.startswith("watch-")] or ["watch-cli"]:
            update_state(key, change, {})


def watch_lock(actor, folder=None):
    """One watcher per actor: two at once would both report the same event."""
    import fcntl
    path = (folder or pathlib.Path(__file__).parent) / f".watch-{actor}.lock"
    f = open(path, "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()
        raise Refused(f"a watch for {actor} is already running; wait for it instead of starting another")
    return f


def watch(tmux, interval):
    actor = os.environ.get("CTL_ACTOR", "cli")
    lock = watch_lock(actor)
    key = f"watch-{actor}"
    while True:
        screens = {}
        for name in tmux.sessions():
            try:
                screens[name] = look(tmux, name)
            except Refused:
                pass
        found, memory = events(load_state().get(key, {}), screens, ignore={actor})
        save_state(key, memory)
        if found:
            print("\n".join(found))
            lock.close()
            return
        tmux.pause(interval)


SESSIONS = pathlib.Path.home() / ".claude" / "sessions"
PROJECTS = pathlib.Path.home() / ".claude" / "projects"
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def live_records():
    """sessionId -> record, for Claude processes that are still alive."""
    out = {}
    table = None
    for f in sorted(SESSIONS.glob("*.json")):
        try:
            r = json.loads(f.read_text())
            os.kill(r["pid"], 0)
        except (ValueError, KeyError, TypeError, OSError):
            continue
        table = table if table is not None else processes()
        if "claude" not in table.get(r["pid"], (0, ""))[1]:
            continue  # stale record whose pid now belongs to something else
        out[r["sessionId"]] = r
    return out


def processes():
    """pid -> (parent pid, command)."""
    text = subprocess.run(["ps", "-axww", "-o", "pid=,ppid=,command="],
                          capture_output=True, text=True).stdout
    rows = (l.split(None, 2) for l in text.splitlines())
    return {int(r[0]): (int(r[1]), r[2]) for r in rows if len(r) == 3}


def own_session_id(records):
    by_pid = {r["pid"]: sid for sid, r in records.items()}
    table, pid = processes(), os.getpid()
    while pid in table:
        if pid in by_pid:
            return by_pid[pid]
        pid = table[pid][0]
    return os.environ.get("CTL_MASTER") or None


def background_shells(pid):
    found = []
    for parent, command in processes().values():
        if parent == pid and "shell-snapshots" in command:
            found.append(command.partition("eval ")[2][:200] or command[:200])
    return found


def start_dir(session_id, fallback):
    """The folder the conversation was started in; --resume only finds it from there."""
    for path in PROJECTS.glob(f"*/{session_id}.jsonl"):
        with open(path, errors="ignore") as f:
            for line in f:
                try:
                    cwd = json.loads(line).get("cwd")
                except (ValueError, AttributeError):
                    continue
                if cwd:
                    return cwd
    return fallback


def check_adopt(record, own_id):
    if record is None:
        return
    if record["sessionId"] == own_id:
        raise Refused("that is the master session; it cannot move itself")
    raise Refused(f"the old session is still running (pid {record['pid']}); type /exit in its window first")


def warnings_for(record, shells):
    out = []
    if record.get("status") not in (None, "idle"):
        out.append(f"session status is {record['status']}, not idle")
    out += [f"background command that will stop or be orphaned on exit: {c}" for c in shells]
    return out


def resume_command(session_id):
    if not UUID.fullmatch(session_id):
        raise Refused("not a session id; nothing typed")
    return f"claude --resume {session_id}"


def require_new_name(tmux, name):
    check_name(name)
    if name in tmux.sessions():
        raise Refused(f"a session called {name} already exists")


HOOK_SETTINGS = HERE / "hooks" / "settings.json"
GUARDED_SETTINGS = HERE / "hooks" / "guarded-settings.json"  # same hooks plus guard.py: no pushing or PRs


def user_name():
    """What the head calls the person it works for: config.json {"user_name": ...}, else the Mac account's first name."""
    try:
        return json.loads((HERE / "config.json").read_text())["user_name"]
    except (OSError, ValueError, KeyError):
        pass
    try:
        full = subprocess.run(["id", "-F"], capture_output=True, text=True).stdout.strip()
        return full.split()[0] if full else "the user"
    except (OSError, IndexError):
        return "the user"


def write_settings():
    """Write the files that hold absolute paths, for wherever this folder lives. Safe to run again."""
    py = lambda script: f"python3 {HERE / script}"
    h = lambda script: {"type": "command", "command": py(script), "timeout": 5}
    hooks = {e: [{"hooks": [h("hook.py")]}] for e in ("Stop", "StopFailure", "Notification", "PermissionRequest")}
    (HERE / "hooks").mkdir(exist_ok=True)
    HOOK_SETTINGS.write_text(json.dumps({"hooks": hooks}, indent=2))
    GUARDED_SETTINGS.write_text(json.dumps({"hooks": {**hooks, "PreToolUse": [{"matcher": "Bash", "hooks": [h("guard.py")]}]}}, indent=2))
    head, ctl_py, home = HERE / "head", HERE / "ctl.py", pathlib.Path.home()
    (head / ".claude").mkdir(parents=True, exist_ok=True)
    deny = [f"Bash(python3 {ctl_py} adopt:*)", "Bash(tmux:*)", "Bash(osascript:*)", f"Edit({HERE}/**)", f"Write({HERE}/**)",
            f"Edit({home}/.claude/**)", f"Write({home}/.claude/**)", f"Bash({ctl_py} answer:*)", "Bash(python3 ./ctl.py answer:*)",
            "Bash(python3 ../ctl.py answer:*)", "Bash(python3 -c:*)", "Bash(/opt/homebrew/bin/tmux:*)", "Bash(env:*)", "Bash(curl:*)",
            f"Read({HERE}/token.txt)", f"Read({HERE}/server.out)", f"Read({HERE}/state.json)", f"Edit({HERE}/state.json)",
            "Bash(git push:*)", "Bash(gh pr create:*)", "Bash(gh pr merge:*)", "Bash(git -C * push:*)"]
    (head / ".claude" / "settings.json").write_text(json.dumps(
        {"env": {"CTL_ACTOR": "head"}, "permissions": {"allow": [f"Bash(python3 {ctl_py}:*)"], "deny": deny}}, indent=2))
    template = (head / "CLAUDE.template.md").read_text()
    (head / "CLAUDE.md").write_text(template.replace("{{CTL}}", str(ctl_py)).replace("{{HERE}}", str(HERE)).replace("{{USER}}", user_name()))


def with_hooks(command, guarded=False):
    """Every Claude we start reports Stop, failures, notifications and permission requests to the page."""
    settings = GUARDED_SETTINGS if guarded else HOOK_SETTINGS
    return command.replace("claude", f"claude --settings {settings}", 1) if command.startswith("claude") else command


def start(tmux, name, cwd, command, allow_head=False, guarded=False):
    if name == "head" and not allow_head:
        raise Refused("the name head is reserved for the head")
    require_new_name(tmux, name)
    if not os.path.isdir(cwd):
        raise Refused(f"no such folder: {cwd}")
    tmux.new(name, cwd)
    update_state("launch", lambda l: {**l, name: command}, {})  # remembered so a model switch can relaunch it alike
    tmux.literal(name, with_hooks(command, guarded))
    tmux.keys(name, "Enter")
    tmux.pause(12)
    return look(tmux, name)


LANES = ("todo", "doing", "review", "done")


def tasks():
    return load_state().get("tasks", [])


def add_task(title, detail="", assignee=None, by=None):
    title, detail = _clean(title or "", 120, "task title"), _clean(detail or "", 1000, "task detail")
    if not title:
        raise Refused("a task needs a title")
    if assignee:
        check_name(assignee)
    t = {"id": secrets.token_hex(3), "title": title, "detail": detail, "lane": "todo", "assignee": assignee or None,
         "by": by or actor(), "at": time.time()}
    update_state("tasks", lambda ts: ts + [t], [])
    return t["id"]


def _change_task(task_id, **fields):
    def change(ts):
        if not any(t["id"] == task_id for t in ts):
            raise Refused(f"no task {task_id}")
        return [dict(t, **fields, at=time.time()) if t["id"] == task_id else t for t in ts]
    update_state("tasks", change, [])


def move_task(task_id, lane):
    if lane not in LANES:
        raise Refused(f"lane must be one of {', '.join(LANES)}")
    _change_task(task_id, lane=lane)


def assign_task(task_id, name):
    if name:
        check_name(name)
    _change_task(task_id, assignee=name or None)


def delete_task(task_id):
    update_state("tasks", lambda ts: [t for t in ts if t["id"] != task_id], [])


def worktrees():
    return load_state().get("worktrees", {})


def recruit(tmux, name, cwd, role=None, label=None, model=None, worktree=False):
    """Start an agent. Agents the head hires run in auto mode and the head manages them."""
    role, label = _clean(role or "", 30, "role"), _clean(label or "", 60, "name")
    model = (model or "").strip().lower()
    old = worktrees().get(name)
    if old:
        raise Refused(f"an earlier {name}'s copy of the code is still at {old['path']}; review and remove it "
                      f"(Left-over copies on the page) or pick another name")
    if model and model not in MODELS:
        raise Refused(f"unknown model {model!r}; choose one of {', '.join(MODELS)}")
    command = "claude"
    if actor() == "head":
        real = pathlib.Path(os.path.realpath(cwd))
        for guarded in (HERE, pathlib.Path(os.path.realpath(pathlib.Path.home() / ".claude"))):
            if real == guarded or guarded in real.parents:
                raise Refused(f"agents cannot be started in {guarded}")
        command = "claude --permission-mode auto"
    if model:
        command += f" --model {MODELS[model]}"
    guarded = actor() == "head"
    if worktree:
        import work
        require_new_name(tmux, name)
        try:
            wt = work.create_worktree(cwd, name)
        except work.WorkError as e:
            raise Refused(f"could not give {name} its own copy: {e}")
        _remember("worktrees", name, wt)  # recorded before starting, so it is never lost track of
        try:
            s = start(tmux, name, wt["cwd"], command, guarded=guarded)
        except Exception:
            if name in tmux.sessions():
                tmux.kill(name)
            try:
                work.remove_worktree(wt)
                _remember("worktrees", name, None)
            except work.WorkError:
                pass  # leave the record so the copy shows up under Left-over copies
            raise
    else:
        s = start(tmux, name, cwd, command, guarded=guarded)
    if actor() == "head":
        update_state("hired", lambda h: sorted(set(h) | {name}), [])
    if model:
        _remember("models", name, model)
    if role:
        set_role(name, role)
    if label:
        set_label(name, label)
    return s


def switch_model(tmux, name, model):
    """Relaunch an agent on another model, resuming the same conversation. Affects only this agent.

    Claude Code's /model command would also change the default model for every new session, so it is never used."""
    check_name(name)
    model = (model or "").strip().lower()
    if model not in MODELS:
        raise Refused(f"unknown model {model!r}; choose one of {', '.join(MODELS)}")
    if actor() == "head" and name not in hired():
        raise Refused(f"the head changes models only for agents it hired; {name} is the user's")
    s = look(tmux, name)
    if s.state != "idle" or s.draft:
        raise Refused(f"{name} must be idle with nothing typed to switch models; nothing changed")
    sid = session_id_of(tmux, name)
    if not sid:
        raise Refused(f"could not find {name}'s conversation, so it was not restarted")
    wt = worktrees().get(name)
    cwd = wt["cwd"] if wt else start_dir(sid, None)
    if not cwd or not os.path.isdir(cwd):
        raise Refused(f"could not find the folder {name} works in; nothing changed")
    base = load_state().get("launch", {}).get(name) or ("claude --permission-mode auto" if name == "head" else "claude")
    base = re.sub(r"\s--(model|resume)\s+\S+|\s--continue\b", "", base)
    close(tmux, name, restarting=True)
    out = start(tmux, name, cwd, f"{base} --resume {sid} --model {MODELS[model]}",
                allow_head=name == "head", guarded=name == "head" or name in hired())
    _remember("models", name, model)
    return out


def adopt(tmux, name, session_id, check_only):
    command = resume_command(session_id)
    require_new_name(tmux, name)
    records = live_records()
    record, own = records.get(session_id), own_session_id(records)
    if session_id == own:
        raise Refused("that is the master session; it cannot move itself")
    saved = load_state().get("adopt", {})
    if check_only:
        if record is None:
            raise Refused("no running session has that id")
        saved[session_id] = {"cwd": start_dir(session_id, record["cwd"])}
        save_state("adopt", saved)
        found = warnings_for(record, background_shells(record["pid"]))
        print("\n".join(f"warning: {w}" for w in found) or "no warnings")
        print(f"folder: {saved[session_id]['cwd']}\nNow type /exit in its window, then run adopt without --check.")
        return None
    check_adopt(record, own)
    if session_id not in saved:
        raise Refused("run adopt --check first, while the old session is still open")
    return start(tmux, name, saved[session_id]["cwd"], command)


def attach_command(name):
    return f"tmux -L ctl attach -t '={name}'"


def open_window(tmux, name):
    check_name(name)
    if name not in tmux.sessions():
        raise Refused(f"no session called {name}")
    subprocess.run(["osascript", "-e",
                    f'tell application "Terminal" to do script "{attach_command(name)}"',
                    "-e", 'tell application "Terminal" to activate'],
                   check=True, capture_output=True)


def session_id_of(tmux, name):
    """The Claude conversation id running in a tmux session, if any."""
    try:
        shell = tmux.pane_pid(name)
    except (Refused, ValueError):
        return None
    by_pid = {r["pid"]: sid for sid, r in live_records().items()}
    for pid, (parent, command) in processes().items():
        if parent == shell and pid in by_pid:
            return by_pid[pid]
    for pid, (parent, command) in processes().items():
        m = re.search(r"--resume\s+(" + UUID.pattern + ")", command)
        if parent == shell and m:
            return m.group(1)
    return None


def tty_of(pid):
    t = subprocess.run(["ps", "-o", "tty=", "-p", str(pid)], capture_output=True, text=True).stdout.strip()
    return f"/dev/{t}" if t and t != "??" else None


class Terminal:
    """Terminal.app tabs, found by their tty. Used only to /exit a session being moved."""
    def _tab(self, tty, body):
        script = f'''tell application "Terminal"
repeat with w in windows
repeat with i from 1 to count of tabs of w
if tty of tab i of w is "{tty}" then
set tb to tab i of w
{body}
end if
end repeat
end repeat
error "no Terminal tab on {tty}"
end tell'''
        r = subprocess.run(["osascript", "-e", script], capture_output=True, text=True)
        if r.returncode:
            raise Refused(r.stderr.strip())
        return r.stdout

    def contents(self, tty):
        # "history" (scrollback plus screen): "contents of <variable>" would return the reference, not the text
        text = self._tab(tty, "return history of tb")
        return "\n".join(text.rstrip("\n").split("\n")[-60:])

    def type_line(self, tty, text):
        self._tab(tty, f'do script "{text}" in tb\nreturn ""')


def move(tmux, terminal, name, session_id):
    """Exit a Claude session open in a Terminal window and resume it in tmux."""
    command = resume_command(session_id)
    require_new_name(tmux, name)
    records = live_records()
    record = records.get(session_id)
    if record is None:
        raise Refused("no running session has that id")
    if session_id == own_session_id(records):
        raise Refused("that is the master session; it cannot move itself")
    shells = background_shells(record["pid"])
    if shells:
        raise Refused(f"it has background work running ({shells[0][:80]}); wait for it to finish")
    tty = tty_of(record["pid"])
    if not tty:
        raise Refused("could not find its terminal")
    s = parse(terminal.contents(tty))
    if s.state != "idle" or s.draft:
        raise Refused(f"its screen is {s.state}" + (f" with an unsent draft {s.draft!r}" if s.draft else "")
                      + "; nothing sent")
    cwd = start_dir(session_id, record["cwd"])
    if not os.path.isdir(cwd):
        raise Refused(f"its folder {cwd} no longer exists; nothing sent")
    terminal.type_line(tty, "/exit")
    for _ in range(20):
        time.sleep(1)
        if session_id not in live_records():
            return start(tmux, name, cwd, command)
    raise Refused("it is still running after /exit; check its window")


def log_action(args):
    details = {k: v for k, v in vars(args).items() if k != "cmd"}
    with open(pathlib.Path(__file__).with_name("actions.log"), "a") as f:
        f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                            "actor": actor(),
                            "action": args.cmd, **details}) + "\n")


def describe(name, s):
    out = f"{name}: {s.state}"
    if s.state == "dialog":
        out += f"  prompt {s.prompt_id}\n{s.dialog}\n"
        out += "\n".join(f"  [{i}] {o}" + ("  (highlighted)" if i == s.selected else "")
                         for i, o in enumerate(s.options, 1))
    elif s.draft:
        out += f"  unsent draft: {s.draft!r}"
    return out


def build_parser():
    p = argparse.ArgumentParser(prog="ctl")
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list")
    r = sub.add_parser("read")
    r.add_argument("name")
    r.add_argument("--lines", type=int, default=60)
    s = sub.add_parser("send")
    s.add_argument("name")
    s.add_argument("text")
    s.add_argument("--queue", action="store_true", help="deliver when the session is next free")
    a = sub.add_parser("answer")
    a.add_argument("name")
    a.add_argument("prompt_id")
    a.add_argument("option", type=int)
    a.add_argument("--widen", action="store_true")
    for c in ("interrupt", "close"):
        sub.add_parser(c).add_argument("name")
    h = sub.add_parser("history")
    h.add_argument("name")
    h.add_argument("--limit", type=int, default=30)
    sub.add_parser("others")
    mo = sub.add_parser("model", help="switch an agent to another model, keeping its conversation")
    mo.add_argument("name")
    mo.add_argument("model", choices=list(MODELS))
    ro = sub.add_parser("role")
    ro.add_argument("name")
    ro.add_argument("role")
    lb = sub.add_parser("label")
    lb.add_argument("name")
    lb.add_argument("label")
    w = sub.add_parser("watch")
    w.add_argument("--interval", type=int, default=5)
    n = sub.add_parser("new")
    n.add_argument("name")
    n.add_argument("--cwd", default=str(pathlib.Path.home()))
    n.add_argument("--role", default="")
    n.add_argument("--label", default="")
    n.add_argument("--model", default="", help="fable, opus, sonnet or haiku")
    n.add_argument("--worktree", action="store_true", help="give the agent its own git branch and folder")
    tk = sub.add_parser("task", help="the task board: add, list, move, assign")
    tk.add_argument("verb", choices=["add", "list", "move", "assign"])
    tk.add_argument("args", nargs="*")
    tk.add_argument("--detail", default="")
    tk.add_argument("--assign", default="")
    df = sub.add_parser("diff")
    df.add_argument("name")
    cm = sub.add_parser("commit")
    cm.add_argument("name")
    cm.add_argument("message")
    sub.add_parser("open").add_argument("name")
    ad = sub.add_parser("adopt")
    ad.add_argument("name")
    ad.add_argument("session_id")
    ad.add_argument("--check", action="store_true")
    return p


def run(tmux, args):
    if args.cmd == "list":
        names = tmux.sessions()
        for n in names:
            print(describe(n, look(tmux, n)))
        if not names:
            print("no sessions in tmux")
        return
    if args.cmd == "read":
        check_name(args.name)
        raw = tmux.capture(args.name)
        from screen import strip
        shown = [l.rstrip() for l in strip(raw).split("\n") if l.strip()]
        print("\n".join(shown[-args.lines:]))
        print("---\n" + describe(args.name, parse(raw)))
        return
    if args.cmd == "history":
        import transcript
        check_name(args.name)
        sid = session_id_of(tmux, args.name)
        found = list(PROJECTS.glob(f"*/{sid}.jsonl")) if sid else []
        for m in transcript.messages(str(found[0]) if found else "", limit=args.limit):
            print(f"[{m['ts'][11:16]}] {m['role']}: {m['text']}\n")
        return
    if args.cmd == "task":
        a = args.args
        if args.verb == "add" and len(a) == 1:
            print(f"task {add_task(a[0], args.detail, args.assign or None)} added to todo")
        elif args.verb == "move" and len(a) == 2:
            move_task(a[0], a[1]); print(f"task {a[0]} moved to {a[1]}")
        elif args.verb == "assign" and len(a) in (1, 2):
            assign_task(a[0], a[1] if len(a) == 2 else ""); print(f"task {a[0]} assigned")
        elif args.verb == "list":
            for lane in LANES:
                for t in tasks():
                    if t["lane"] == lane:
                        print(f"{t['id']}  {lane:6} {t['assignee'] or '-':12} {t['title']}")
            return
        else:
            raise Refused("usage: task add TITLE [--detail D] [--assign NAME] | task move ID LANE | task assign ID [NAME] | task list")
        log_action(args)
        return
    if args.cmd in ("diff", "commit"):
        import work
        check_name(args.name)
        wt = worktrees().get(args.name)
        if not wt:
            raise Refused(f"{args.name} has no worktree of its own")
        if actor() == "head" and args.name not in hired():
            raise Refused(f"the head works only on agents it hired; {args.name}'s copy is the user's")
        try:
            if args.cmd == "commit":
                print(f"{args.name}: committed {work.commit(wt['path'], args.message)} on {wt['branch']}")
                log_action(args)
            else:
                for f in work.diff(wt["path"], wt["base"]):
                    adds = sum(l["kind"] == "add" for h in f["hunks"] for l in h["lines"])
                    dels = sum(l["kind"] == "del" for h in f["hunks"] for l in h["lines"])
                    print(f"{f['status']:9} {f['path']}  +{adds} -{dels}")
        except work.WorkError as e:
            raise Refused(str(e))
        return
    if args.cmd == "model":
        switch_model(tmux, args.name, args.model)
        log_action(args)
        print(f"{args.name}: now on {args.model}, same conversation")
        return
    if args.cmd == "role":
        set_role(args.name, args.role)
        print(f"{args.name}: role {args.role.strip()!r}")
        log_action(args)
        return
    if args.cmd == "label":
        set_label(args.name, args.label)
        print(f"{args.name}: named {args.label.strip()!r}" if args.label.strip() else f"{args.name}: name cleared")
        log_action(args)
        return
    if args.cmd == "others":
        inside = {session_id_of(tmux, n) for n in tmux.sessions()}
        for sid, r in live_records().items():
            if sid not in inside:
                print(f"{r.get('name')}  {r.get('status')}  {sid}  (in a Terminal window, read only)")
        return
    if args.cmd == "watch":
        watch(tmux, args.interval)
        return
    if args.cmd == "open":
        open_window(tmux, args.name)
        print(f"{args.name}: opened in a Terminal window")
        return
    if args.cmd == "new":
        s = recruit(tmux, args.name, args.cwd, args.role, args.label, args.model, args.worktree)
        log_action(args)
        print(describe(args.name, s))
        return
    if args.cmd == "adopt":
        s = adopt(tmux, args.name, args.session_id, args.check)
        log_action(args)
        if s:
            print(describe(args.name, s))
        return
    if args.cmd == "send" and args.queue:
        enqueue(args.name, args.text)
        log_action(args)
        print(f"{args.name}: queued; it will be delivered when the session is free")
        return
    if args.cmd == "send":
        s = send(tmux, args.name, args.text)
    elif args.cmd == "answer":
        s = answer(tmux, args.name, args.prompt_id, args.option, args.widen)
    elif args.cmd == "interrupt":
        s = interrupt(tmux, args.name)
    else:
        s = close(tmux, args.name)
        log_action(args)
        print(f"{args.name}: closed")
        return
    if args.cmd in ("send", "answer"):
        mark_busy(args.name)
    log_action(args)
    print(describe(args.name, s))


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        run(Tmux(), args)
    except Refused as e:
        print(f"refused: {e}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
