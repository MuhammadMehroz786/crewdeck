"""Turn a captured Claude Code pane (tmux capture-pane -p -e) into a state."""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field

ANSI = re.compile(r"\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b\[[0-9;?]*[A-Za-z]")
# Dim text in the input box is a placeholder or suggestion, not something typed.
DIM = re.compile(r"\x1b\[2m.*?(?=\x1b\[(?:0|22)?m|$)")
STATUS_HINTS = ("mode on", "accept edits on", "bypass permissions on", "(shift+tab to cycle)",
                "? for shortcuts", "esc to interrupt", "paste again to expand")
NUMBERED = re.compile(r"^\s*(?:❯\s*)?(\d+)\.\s+(.*)$")


@dataclass
class Screen:
    state: str  # "dialog" | "working" | "idle" | "unknown"
    prompt_id: str | None = None
    dialog: str | None = None
    options: list = field(default_factory=list)
    selected: int | None = None  # 1-based
    draft: str = ""


def strip(text):
    return ANSI.sub("", text)


RULE_CHARS = ("─", "▔")  # dialogs use ─; the exit dialog ("Background work is running") uses ▔


def _is_rule(line):
    s = line.strip()
    return len(s) >= 20 and len(set(s)) == 1 and s[0] in RULE_CHARS


def _dialog(lines, footer):
    """lines are plain text; footer is the index of the 'Esc to cancel' line."""
    end = footer - 1
    while end >= 0 and not lines[end].strip():
        end -= 1
    start = end
    while start >= 0 and lines[start].strip() and not _is_rule(lines[start]):
        start -= 1
    block = lines[start + 1:end + 1]

    options, marked, numbers = [], [], []
    firsts = [i for i, l in enumerate(block) if (m := NUMBERED.match(l)) and m.group(1) == "1"]
    if any(NUMBERED.match(l) for l in block):
        if not firsts:
            return Screen("unknown")
        # A command may contain its own numbered list; the options are the last one.
        for line in block[firsts[-1]:]:
            m = NUMBERED.match(line)
            if m:
                numbers.append(int(m.group(1)))
                options.append(m.group(2).strip())
                if line.lstrip().startswith("❯"):
                    marked.append(len(options))
            elif options:
                options[-1] += " " + line.strip()
        if numbers != list(range(1, len(numbers) + 1)):
            return Screen("unknown")
    else:
        for line in block:
            s = line.strip()
            if s.startswith("❯"):
                marked.append(len(options) + 1)
                s = s[1:].strip()
            options.append(s)

    # The dialog's own rule starts at column 0 and content is indented. Take the
    # topmost one: showing and hashing too much is safe, too little hides a command.
    top = next((i for i in range(footer) if _is_rule(lines[i]) and lines[i][0] in RULE_CHARS), None)
    if top is None or len(marked) != 1 or len(options) < 2:
        return Screen("unknown")
    # The footer is left out: its key hints change with the highlighted option.
    body = "\n".join(l.replace("❯", " ").rstrip() for l in lines[top + 1:footer])
    shown = "\n".join(l.rstrip() for l in lines[top + 1:footer + 1])
    return Screen("dialog", hashlib.sha256(body.encode()).hexdigest()[:8],
                  shown, options, marked[0])


def parse(text):
    raw = text.split("\n")
    lines = [strip(l).replace("\xa0", " ") for l in raw]
    filled = [i for i, l in enumerate(lines) if l.strip()]
    if not filled:
        return Screen("unknown")

    for i in reversed(filled[-3:]):
        if "Esc to cancel" in lines[i]:
            return _dialog(lines, i)

    rules = [i for i, l in enumerate(lines) if _is_rule(l) and l.strip()[0] == "─"]
    if len(rules) < 2:
        return Screen("unknown")
    top, bottom = rules[-2], rules[-1]
    status = " ".join(lines[bottom + 1:])
    shell = "for shell mode" in status and top + 1 < bottom and lines[top + 1].startswith("!")
    if not shell and not any(k in status for k in STATUS_HINTS):
        return Screen("unknown")
    if top + 1 >= bottom or not (shell or lines[top + 1].startswith("❯")):
        return Screen("unknown")
    typed = [strip(DIM.sub("", raw[i])).replace("\xa0", " ") for i in range(top + 1, bottom)]
    typed[0] = typed[0].lstrip().removeprefix("!" if shell else "❯")
    draft = " ".join(t.strip() for t in typed if t.strip())
    if shell:
        draft = "! " + draft  # shell mode: the box holds a command that runs with no approval
    return Screen("working" if "esc to interrupt" in status else "idle", draft=draft)
