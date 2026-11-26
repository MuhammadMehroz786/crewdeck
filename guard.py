#!/usr/bin/env python3
"""PreToolUse hook for the head and the agents it hires: publishing (push, pull requests) is the user's, on the page.

Runs in every permission mode, including auto. Exit 2 blocks the command and tells Claude why."""
import json
import re
import sys

GIT_PUBLISH = re.compile(r"\bgit(\s+(-c\s+\S+|-C\s+\S+|--[\w-]+(=\S+)?|-\w))*\s+(push|send-pack)\b")
GH_PUBLISH = re.compile(r"\bgh\s+(pr\s+(create|merge|ready|edit|close|reopen)\b|api\b|release\s+create\b)")


def blocked(command):
    return bool(GIT_PUBLISH.search(command) or GH_PUBLISH.search(command))


def main():
    try:
        p = json.loads(sys.stdin.read())
    except ValueError:
        return 0
    command = str((p.get("tool_input") or {}).get("command", "")) if p.get("tool_name") == "Bash" else ""
    if command and blocked(command):
        print("Pushing, pull requests and GitHub API calls are done by the user from the Crewdeck page. "
              "Commit locally and report that the work is ready.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
