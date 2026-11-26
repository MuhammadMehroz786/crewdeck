#!/usr/bin/env python3
"""Local web page for the controller. Listens on 127.0.0.1 only and needs the token link."""
import hmac
import os
import threading
import http.server
import json
import pathlib
import re
import secrets
import sys
import time
import urllib.parse

import ctl
import transcript
import work
from screen import strip

HERE = pathlib.Path(__file__).parent
TOKEN_FILE = HERE / "token.txt"
LOG = HERE / "actions.log"
NOTES = HERE / "notifications.json"
HEAD = "head"
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src https://fonts.gstatic.com; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
# A prompt that touches the controller itself could hand a session the keys to the others.
DANGER = __import__("re").compile(r"ctl\.py|tmux|osascript|token\.txt|server\.out|:8770|\.claude/|claude-controller", __import__("re").I)


def write_log(actor, action, **details):
    with open(LOG, "a") as f:
        f.write(json.dumps({"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "actor": actor,
                            "action": action, **details}) + "\n")  # noqa


def conversation_file(session_id):
    if not session_id:
        return None
    found = list(ctl.PROJECTS.glob(f"*/{session_id}.jsonl"))
    return str(found[0]) if found else None


VERBS = {"label": lambda e: f"named this chat \u201c{e.get('text') or e.get('label')}\u201d","answer": lambda e: f"answered option {e.get('option')}", "new": lambda e: "started this session",
         "move": lambda e: "moved this session in", "interrupt": lambda e: "interrupted it",
         "close": lambda e: "closed it", "start-head": lambda e: "started the head"}


def when(ts):
    """Log lines and conversation files use different time formats; return an aware datetime."""
    import datetime as dt
    for parse in (dt.datetime.fromisoformat, lambda s: dt.datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z")):
        try:
            t = parse(ts.replace("Z", "+00:00"))
            return t if t.tzinfo else t.astimezone()
        except (ValueError, AttributeError):
            pass
    return dt.datetime.min.replace(tzinfo=dt.timezone.utc)


def team_feed(log, msgs, limit=300):
    """One timeline: who said what to whom, from the action log and each session's replies."""
    out = []
    for e in log:
        if not isinstance(e, dict):
            continue
        if e.get("action") == "send":
            out.append({"from": e.get("actor"), "to": e.get("name"), "text": str(e.get("text", "")), "ts": e.get("ts", "")})
        elif e.get("action") in VERBS:
            out.append({"from": e.get("actor"), "to": e.get("name") or HEAD, "text": VERBS[e["action"]](e), "ts": e.get("ts", "")})
    for name, items in msgs.items():
        for m in items:
            if m["role"] == "assistant":
                out.append({"from": name, "to": "you" if name == HEAD else None, "text": m["text"], "ts": m["ts"]})
    out.sort(key=lambda f: when(f["ts"]))
    for f in out:
        f["iso"] = when(f["ts"]).isoformat()
        f["more"] = len(f["text"]) > 600
        if f["more"]:
            f["text"] = f["text"][:600].rstrip() + "…"
    return out[-limit:]


def reconcile(s, official):
    """Shown state from the screen (for prompt text and drafts) and Claude's own status (for everything else)."""
    out = {"state": s.state, "draft": s.draft}
    if s.state == "dialog":
        out["prompt"] = {"id": s.prompt_id, "dialog": s.dialog, "selected": s.selected,
                         "danger": bool(DANGER.search(s.dialog or "")),
                         "options": [{"n": i, "label": o, "widen": bool(ctl.WIDENING.search(o))}
                                     for i, o in enumerate(s.options, 1)]}
        return out
    if not official:
        return out
    if official.get("waitingFor"):
        out.update(state="dialog", waiting=official["waitingFor"])
    elif official.get("status") == "busy" and s.state == "unknown":
        out["state"] = "working"  # busy also covers background shells, so it only fills in for an unreadable screen
    elif official.get("status") == "idle" and s.state == "unknown":
        out["state"] = "idle"
    return out


def review_message(comments):
    parts = [f"{c['path']} line {int(c['line'])}{' (removed)' if c.get('side') == 'del' else ''}: {' '.join(str(c['text']).split())}"
             for c in comments if str(c.get("text", "")).strip()]
    if not parts:
        raise ValueError("no comments to send")
    msg = "Review comments on your changes: " + "; ".join(parts)
    if len(msg) > 3000:
        raise ValueError("too many comments for one message; send some now and the rest after")
    return msg


class App:
    def __init__(self, tmux, terminal, token, port, log=write_log):
        self.tmux, self.terminal, self.token, self.port, self.log = tmux, terminal, token, port, log
        self.hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        self.hook_events = []
        self.memory, self.sid_names, self.lock = {}, {}, threading.RLock()
        self.notes_path = NOTES
        try:
            self.notes = json.loads(self.notes_path.read_text())
        except (OSError, ValueError):
            self.notes = []

    # -- request handling -------------------------------------------------
    def handle(self, method, path, headers, body):
        url = urllib.parse.urlsplit(path)
        q = dict(urllib.parse.parse_qsl(url.query))
        if headers.get("Host") not in self.hosts:
            return self.json(403, {"error": "wrong host"})
        if method == "GET" and url.path == "/" and "token" in q:
            if not hmac.compare_digest(q["token"].encode(), self.token.encode()):
                return self.json(401, {"error": "bad token"})
            cookie = f"ctl={self.token}; HttpOnly; SameSite=Strict; Path=/"
            return 303, {"Location": "/", "Set-Cookie": cookie}, b""
        if method == "POST" and url.path == "/hook":
            return self.hook(headers, body)
        if not self.signed_in(headers):
            return self.json(401, {"error": "open the link from token.txt first"})
        if method == "POST":
            origin = headers.get("Origin")
            if headers.get("X-Ctl") != "1" or (origin and urllib.parse.urlsplit(origin).netloc not in self.hosts):
                return self.json(403, {"error": "cross-site request refused"})
            try:
                data = json.loads(body or b"{}")
                assert isinstance(data, dict)
            except (ValueError, AssertionError):
                return self.json(400, {"error": "bad request body"})
        try:
            if method == "GET" and url.path == "/":
                return 200, {"Content-Type": "text/html; charset=utf-8"}, (HERE / "web" / "index.html").read_bytes()
            if method == "GET" and url.path == "/app.js":
                return 200, {"Content-Type": "text/javascript; charset=utf-8"}, (HERE / "web" / "app.js").read_bytes()
            if method == "GET" and url.path == "/api/state":
                return self.json(200, self.state())
            if method == "GET" and url.path == "/api/history":
                return self.json(200, self.history(q))
            if method == "GET" and url.path == "/api/screen":
                ctl.check_name(q.get("name", ""))
                text = strip(self.tmux.capture(q["name"]))
                return self.json(200, {"screen": "\n".join(l.rstrip() for l in text.split("\n")).strip("\n")})
            if method == "GET" and url.path == "/api/team":
                return self.json(200, {"feed": self.team()})
            if method == "GET" and url.path == "/api/tasks":
                return self.json(200, {"tasks": ctl.tasks(), "lanes": list(ctl.LANES)})
            if method == "GET" and url.path == "/api/diff":
                ctl.check_name(q.get("name", ""))
                wt = ctl.worktrees().get(q["name"])
                if wt:
                    return self.json(200, {"worktree": {k: wt[k] for k in ("branch", "base", "base_branch", "path")},
                                           "files": work.diff(wt["path"], wt["base"]), "pending": work.pending(wt["path"]),
                                           "hidden": work.diff_hidden(wt["path"]), "running": q["name"] in self.tmux.sessions()})
                return self.json(200, {"worktree": None, "files": [],
                                       "note": "This agent works in a shared folder, not its own copy. Hire with its own copy to review its changes here."})
            if method == "GET" and url.path == "/api/queue":
                return self.json(200, {"items": [{k: q[k] for k in ("id", "name", "text", "at")} for q in ctl.queued()]})
            if method == "GET" and url.path == "/api/notifications":
                items = self.notifications()
                return self.json(200, {"items": items[-100:], "unread": sum(not n["read"] for n in items)})
            if method == "GET" and url.path == "/api/log":
                entries = []
                for line in (LOG.read_text().splitlines()[-200:] if LOG.exists() else []):
                    try:
                        e = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(e, dict):
                        entries.append(e)
                return self.json(200, {"entries": entries})
            if method == "POST" and url.path.startswith("/api/"):
                return self.json(200, self.act(url.path[5:], data))
        except (ctl.Refused, work.WorkError) as e:
            return self.json(409, {"error": str(e)})
        except (KeyError, TypeError, ValueError) as e:
            return self.json(400, {"error": f"bad request: {e}"})
        except Exception as e:  # keep the page alive; the reason is shown to the user
            return self.json(500, {"error": f"server error: {type(e).__name__}: {e}"})
        return self.json(404, {"error": "not found"})

    HOOK_EVENTS = {"Stop", "StopFailure", "Notification", "PermissionRequest"}

    def hook(self, headers, body):
        given = headers.get("Authorization", "").removeprefix("Bearer ").encode()
        if not hmac.compare_digest(given, self.token.encode()):
            return self.json(401, {"error": "bad hook token"})
        try:
            e = json.loads(body or b"{}")
            assert isinstance(e, dict) and isinstance(e.get("event"), str) and e["event"] in self.HOOK_EVENTS
        except (ValueError, AssertionError):
            return self.json(400, {"error": "unknown hook event"})
        self.on_hook({str(k)[:40]: str(v)[:300] for k, v in list(e.items())[:12] if v is not None})
        return self.json(200, {"ok": True})

    def on_hook(self, e):
        self.hook_events.append({**e, "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z")})
        del self.hook_events[:-500]
        name = self.sid_names.get(e.get("session_id"))
        if not name:
            return  # a Claude session that is not on the floor
        if e["event"] == "StopFailure":
            self.notify("failed", name, f"stopped with an error ({e.get('error')}). {e.get('detail', '')}".strip())
        elif e["event"] == "Stop":
            self.notify("finished", name, ("finished: " + e["detail"]) if e.get("detail") else "finished")

    # -- notification inbox --------------------------------------------------
    def notify(self, kind, name, text, key=None):
        with self.lock:
            now = time.time()
            for n in reversed(self.notes):
                if now - n["at"] > 20:
                    break
                if n["kind"] == kind and n["name"] == name and n.get("key") == key:
                    if len(text) > len(n["text"]):
                        n["text"] = text  # keep the richer of the two reports
                        self.save_notes()
                    return
            self.notes.append({"id": (self.notes[-1]["id"] + 1) if self.notes else 1, "at": now, "key": key,
                               "kind": kind, "name": name, "text": text, "read": False})
            del self.notes[:-300]
            self.save_notes()

    def save_notes(self):
        tmp = self.notes_path.with_suffix(f".{os.getpid()}.{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(self.notes))
        os.replace(tmp, self.notes_path)

    def notifications(self):
        with self.lock:
            return list(self.notes)

    def deliver_queue(self):
        """Send each session its oldest queued message once it is idle with an empty box."""
        done = set()
        for item in ctl.queued():
            name = item["name"]
            if name in done:
                continue
            done.add(name)
            drop = lambda: ctl.unqueue(item["id"])

            def failed_try(reason):
                tries = item.get("tries", 0) + 1
                if tries >= 3:
                    drop()
                    self.notify("failed", name, f"a queued message could not be delivered ({reason}): {item['text'][:120]}")
                else:
                    ctl.update_state("queue", lambda q: [dict(x, tries=tries) if x["id"] == item["id"] else x for x in q], [])

            if name not in self.tmux.sessions():
                drop()
                self.notify("failed", name, f"a queued message was dropped because the session is gone: {item['text'][:120]}")
                continue
            sid = ctl.session_id_of(self.tmux, name)
            if item.get("session_id") and sid and sid != item["session_id"]:
                drop()
                self.notify("failed", name, f"a queued message was dropped because {name} is now a different conversation: {item['text'][:120]}")
                continue
            try:
                s = ctl.look(self.tmux, name)
                now = reconcile(s, ctl.official_status().get(sid))
                if now["state"] != "idle":
                    continue
                if now["draft"]:
                    squash = lambda t: "".join(t.split())
                    if squash(now["draft"]) == squash(item["text"]) or "[Pasted text" in now["draft"]:
                        self.tmux.keys(name, "C-u")  # our own earlier attempt is stuck in the box: clear it, try again
                        failed_try("it stayed in the input box")
                    continue  # anything else in the box is the user's; leave it
                ctl.send(self.tmux, name, item["text"])
            except ctl.Refused as e:
                if "another action" not in str(e):  # waiting for a lock is not a failed attempt
                    failed_try(e)
                continue
            drop()
            ctl.mark_busy(name)
            self.log(item.get("actor", "you"), "send", name=name, text=item["text"], queued=True)

    def monitor_tick(self):
        """Every few seconds: turn state changes into notifications (and deliver queued messages)."""
        from screen import Screen
        official, screens = ctl.official_status(), {}
        for name in self.tmux.sessions():
            try:
                s = ctl.look(self.tmux, name)
            except ctl.Refused:
                continue
            sid = ctl.session_id_of(self.tmux, name)
            if sid:
                self.sid_names[sid] = name
            r = reconcile(s, official.get(sid))
            screens[name] = Screen(r["state"], prompt_id=(r.get("prompt") or {}).get("id") or r.get("waiting"))
        with self.lock:
            found, self.memory = ctl.events(self.memory, screens)
        words = {"needs an answer": ("needs_you", "is waiting for your answer"), "finished": ("finished", "finished"),
                 "screen not recognised": ("unrecognised", "shows a screen the controller does not recognise"),
                 "gone": ("gone", "is no longer running")}
        for line in found:
            name, _, what = line.partition(": ")
            for key, (kind, text) in words.items():
                if what.startswith(key):
                    prompt = what.partition("(prompt ")[2].rstrip(")") or None
                    self.notify(kind, name, text, key=prompt)
        self.deliver_queue()

    def signed_in(self, headers):
        for part in headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "ctl" and hmac.compare_digest(v.encode(), self.token.encode()):
                return True
        return False

    @staticmethod
    def json(status, obj):
        return status, {"Content-Type": "application/json"}, json.dumps(obj).encode()

    # -- views --------------------------------------------------------------
    def describe(self, name):
        try:
            s = ctl.look(self.tmux, name)
        except ctl.Refused as e:
            return {"name": name, "state": "unknown", "error": str(e)}
        sid = ctl.session_id_of(self.tmux, name)
        return {"name": name, "session_id": sid, **reconcile(s, ctl.official_status().get(sid))}

    def state(self):
        names = self.tmux.sessions()
        sessions = [self.describe(n) for n in names]
        in_tmux = {s.get("session_id") for s in sessions}
        records = ctl.live_records()
        own = ctl.own_session_id(records) if records else None
        terminal = [{"session_id": sid, "name": r.get("name", sid[:8]), "status": r.get("status"),
                     "title": transcript.title(conversation_file(sid)), "master": sid == own}
                    for sid, r in records.items() if sid not in in_tmux]
        names_given, roles, models, hires = ctl.labels(), ctl.roles(), ctl.models(), set(ctl.hired())
        for s in sessions:
            s["label"] = names_given.get(s["name"])
            s["role"] = roles.get(s["name"])
            s["model"] = models.get(s["name"])
            s["hired"] = s["name"] in hires
            path = conversation_file(s.get("session_id"))
            s["title"] = transcript.title(path)
            s["usage"] = transcript.usage(path)
            s["queued"] = sum(q["name"] == s["name"] for q in ctl.queued())
            if s["state"] == "working" and path:
                recent = transcript.messages(path, limit=1, tail_bytes=200_000)
                s["doing"] = recent[-1]["text"].split("\n")[0][:120] if recent else None
        copies = [{"name": n, "path": wt["path"], "branch": wt["branch"]} for n, wt in ctl.worktrees().items() if n not in names]
        return {"sessions": sessions, "terminal": terminal, "head": HEAD in names, "copies": copies}

    def history(self, q):
        sid = q.get("session_id")
        if q.get("name"):
            ctl.check_name(q["name"])
            sid = ctl.session_id_of(self.tmux, q["name"])
        if sid and not ctl.UUID.fullmatch(sid):
            raise ctl.Refused("bad session id")
        return {"messages": transcript.messages(conversation_file(sid), limit=int(q.get("limit", 150)))}

    def team(self):
        log = []
        if LOG.exists():
            for line in LOG.read_text().splitlines()[-500:]:
                try:
                    log.append(json.loads(line))
                except ValueError:
                    pass
        msgs = {}
        for name in self.tmux.sessions():
            path = conversation_file(ctl.session_id_of(self.tmux, name))
            msgs[name] = transcript.messages(path, limit=40, tail_bytes=600_000)
        return team_feed(log, msgs)

    # -- actions ------------------------------------------------------------
    def act(self, action, d):
        if action == "notifications-read":
            with self.lock:
                ids = set(d.get("ids") or [n["id"] for n in self.notes])
                for n in self.notes:
                    if n["id"] in ids:
                        n["read"] = True
                self.save_notes()
            return {"ok": True, "state": None}
        if action == "task-add":
            tid = ctl.add_task(str(d.get("title", "")), str(d.get("detail", "")), d.get("assignee") or None, by="you")
            self.log("you", "task", text=f"added {d.get('title')}")
            return {"ok": True, "id": tid, "state": None}
        if action in ("task-move", "task-assign", "task-delete"):
            tid = str(d["id"])
            if action == "task-move":
                ctl.move_task(tid, str(d["lane"]))
            elif action == "task-assign":
                ctl.assign_task(tid, str(d.get("assignee") or ""))
            else:
                ctl.delete_task(tid)
            self.log("you", action, text=tid)
            return {"ok": True, "state": None}
        if action in ("commit", "pr"):
            ctl.check_name(d["name"])
            wt = ctl.worktrees().get(d["name"])
            if not wt:
                raise ctl.Refused("only agents with their own copy of the code can be committed or opened as a PR here")
            if action == "commit":
                sha = work.commit(wt["path"], str(d.get("message", "")))
                self.log("you", "commit", name=d["name"], text=f"{sha} {d.get('message')}")
                return {"ok": True, "commit": sha, "state": None}
            url = work.push_and_pr(wt, str(d.get("title", "")))
            self.log("you", "pr", name=d["name"], text=url)
            return {"ok": True, "url": url, "state": None}
        if action == "copy-remove":
            ctl.check_name(d["name"])
            wt = ctl.worktrees().get(d["name"])
            if not wt:
                raise ctl.Refused(f"{d['name']} has no copy to remove")
            if d["name"] in self.tmux.sessions():
                raise ctl.Refused(f"{d['name']} is still running; close it first")
            kept = work.remove_worktree(wt)
            ctl._remember("worktrees", d["name"], None)
            self.log("you", "copy-remove", name=d["name"], text=f"branch {wt['branch']} {'kept' if kept else 'deleted'}")
            return {"ok": True, "branch_kept": kept, "state": None}
        if action == "review":
            return self.act("send", {"name": d["name"], "text": review_message(d.get("comments") or [])})
        if action == "model":
            s = ctl.switch_model(self.tmux, d["name"], str(d.get("model", "")))
            self.log("you", "model", name=d["name"], text=d.get("model"))
            return {"ok": True, "state": s.state}
        if action == "queue-cancel":
            ctl.unqueue(str(d["id"]))
            self.log("you", "unqueue", id=d["id"])
            return {"ok": True, "state": None}
        if action == "send":
            ctl.check_name(d["name"])
            sid = ctl.session_id_of(self.tmux, d["name"])
            if d.get("shell"):  # a "!" command the user confirmed on the page: runs at once, never queued
                now = reconcile(ctl.look(self.tmux, d["name"]), ctl.official_status().get(sid))
                if now["state"] != "idle" or now["draft"] or any(q["name"] == d["name"] for q in ctl.queued()):
                    raise ctl.Refused("a shell command only runs when the session is idle with nothing waiting; nothing sent")
                s = ctl.send(self.tmux, d["name"], str(d["text"]), allow_shell=True)
                ctl.mark_busy(d["name"])
                self.log("you", "shell", name=d["name"], text=d["text"])
                return {"ok": True, "queued": False, "state": s.state}
            if any(q["name"] == d["name"] for q in ctl.queued()):  # never overtake what is already waiting
                ctl.enqueue(d["name"], str(d["text"]), by="you", session_id=sid)
                self.log("you", "queue", name=d["name"], text=d["text"])
                return {"ok": True, "queued": True, "state": None}
            now = reconcile(ctl.look(self.tmux, d["name"]), ctl.official_status().get(ctl.session_id_of(self.tmux, d["name"])))
            if now["state"] in ("working", "dialog") and not now["draft"]:
                ctl.enqueue(d["name"], str(d["text"]), by="you", session_id=sid)
                self.log("you", "queue", name=d["name"], text=d["text"])
                return {"ok": True, "queued": True, "state": now["state"]}
            s = ctl.send(self.tmux, d["name"], str(d["text"]))
            ctl.mark_busy(d["name"])
            self.log("you", "send", name=d["name"], text=d["text"])
        elif action == "answer":
            info = {}
            s = ctl.answer(self.tmux, d["name"], str(d["prompt_id"]), int(d["option"]), bool(d.get("widen")), info)
            ctl.mark_busy(d["name"])
            self.log("you", "answer", name=d["name"], option=d["option"], widen=bool(d.get("widen")),
                     label=info.get("label"), prompt_id=info.get("prompt_id"), prompt=(info.get("prompt") or "")[:2000])
        elif action == "interrupt":
            s = ctl.interrupt(self.tmux, d["name"])
            self.log("you", "interrupt", name=d["name"])
        elif action == "new":
            s = ctl.recruit(self.tmux, d["name"], d.get("cwd") or str(pathlib.Path.home()),
                            str(d.get("role") or ""), str(d.get("label") or ""), str(d.get("model") or ""),
                            bool(d.get("worktree")))
            self.log("you", "new", name=d["name"], cwd=d.get("cwd"), role=d.get("role"), label=d.get("label"))
        elif action == "close":
            s = ctl.close(self.tmux, d["name"])
            self.log("you", "close", name=d["name"])
            kept = ctl.worktrees().get(d["name"])
            if kept:
                self.notify("kept", d["name"], f"was closed, but its copy of the code was kept at {kept['path']} "
                                               "because it has uncommitted work. Review it under Left-over copies.")
                return {"ok": True, "kept": kept["path"], "state": s.state}
        elif action == "move":
            s = ctl.move(self.tmux, self.terminal, d["name"], d["session_id"])
            self.log("you", "move", name=d["name"], session_id=d["session_id"])
        elif action == "role":
            ctl.set_role(d["name"], str(d.get("role", "")))
            self.log("you", "role", name=d["name"], text=d.get("role", ""))
            return {"ok": True, "state": None}
        elif action == "label":
            ctl.set_label(d["name"], str(d.get("label", "")))
            self.log("you", "label", name=d["name"], text=d.get("label", ""))
            return {"ok": True, "state": None}
        elif action == "start-head":
            ctl.write_settings()
            history = any((ctl.PROJECTS / re.sub(r"[^A-Za-z0-9]", "-", str(HERE / "head"))).glob("*.jsonl"))
            s = ctl.start(self.tmux, HEAD, str(HERE / "head"), ctl.head_command(history), allow_head=True, guarded=True)
            self.log("you", "start-head")
        else:
            raise ctl.Refused(f"unknown action {action}")
        return {"ok": True, "queued": False, "state": s.state if s else None}


class Handler(http.server.BaseHTTPRequestHandler):
    app = None

    def _go(self, method):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if 0 < n <= 100_000 else b""
        status, headers, out = self.app.handle(method, self.path, dict(self.headers.items()), body)
        self.send_response(status)
        for k, v in {**headers, "Cache-Control": "no-store", "X-Frame-Options": "DENY",
                     "Content-Security-Policy": CSP}.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        self._go("GET")

    def do_POST(self):
        self._go("POST")

    def log_message(self, *args):
        pass


def main(port=8770):
    if not TOKEN_FILE.exists():
        TOKEN_FILE.write_text(secrets.token_urlsafe(32))
        TOKEN_FILE.chmod(0o600)
    token = TOKEN_FILE.read_text().strip()
    Handler.app = App(ctl.Tmux(), ctl.Terminal(), token, port)
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", port), Handler)

    def monitor():
        while True:
            try:
                Handler.app.monitor_tick()
            except Exception as e:  # keep watching; the reason goes to server.out
                print(f"monitor: {type(e).__name__}: {e}", flush=True)
            time.sleep(3)
    threading.Thread(target=monitor, daemon=True).start()
    print(f"http://127.0.0.1:{port}/?token={token}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 8770)
