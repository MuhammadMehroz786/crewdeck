#!/usr/bin/env python3
"""Claude Code hook: tell Crewdeck what just happened. Never blocks, never answers, never prints."""
import json
import os
import pathlib
import sys
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
def make_opener():
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never send the token through a proxy


OPENER = make_opener()


def event(p):
    e = {"event": p.get("hook_event_name"), "session_id": p.get("session_id")}
    short = lambda v: str(v or "")[:300]
    if e["event"] == "StopFailure":
        e.update(error=p.get("error"), detail=short(p.get("error_details")))
    elif e["event"] == "Stop":
        e["detail"] = short(p.get("last_assistant_message"))
    elif e["event"] == "Notification":
        e.update(kind=p.get("notification_type"), detail=short(p.get("message")))
    elif e["event"] == "PermissionRequest":
        e["tool"] = p.get("tool_name")
    return e


def main():
    try:
        e = event(json.loads(sys.stdin.read()))
        token = (HERE / "token.txt").read_text().strip()
        port = os.environ.get("CTL_PORT", "8770")
        req = urllib.request.Request(f"http://127.0.0.1:{port}/hook", data=json.dumps(e).encode(), method="POST",
                                     headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"})
        OPENER.open(req, timeout=1.5).read()
    except Exception:
        pass  # the page is optional; Claude must never wait on it
    return 0


if __name__ == "__main__":
    sys.exit(main())
