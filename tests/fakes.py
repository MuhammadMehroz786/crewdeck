import pathlib
import tempfile
import screen
import server

# Tests never share the live server's notification file.
server.NOTES = pathlib.Path(tempfile.mkdtemp()) / "notifications.json"

FIX = pathlib.Path(__file__).parent / "fixtures"
def load(n): return (FIX / f"{n}.txt").read_text()

IDLE, WORKING, UNKNOWN = load("idle"), load("working"), load("unknown")
PERM = screen.strip(load("permission"))
def perm_at(n):
    labels = {1: "1. Yes", 2: "2. Yes, and", 3: "3. Yes, and", 4: "4. No"}
    out = PERM.replace("❯ 1. Yes", "  1. Yes")
    return out.replace("  " + labels[n], "❯ " + labels[n], 1)
def typed(text):
    """The real idle screen with `text` in the input box."""
    return load("draft").replace("unsent draft text", text)


class FakeTmux:
    """Replays screens; the last one repeats. Records everything sent."""
    def __init__(self, *screens, commands=("zsh",), names=("s1",)):
        self.screens, self.sent = list(screens), []
        self.commands, self.names, self.killed, self.made = list(commands), list(names), [], []
    def capture(self, name):
        return self.screens.pop(0) if len(self.screens) > 1 else self.screens[0]
    def keys(self, name, *keys): self.sent.extend(keys)
    def literal(self, name, text): self.sent.append(("text", text))
    def paste(self, name, text): self.sent.append(("paste", text))
    def sessions(self): return list(self.names)
    def new(self, name, cwd): self.made.append((name, cwd)); self.names.append(name)
    def kill(self, name): self.killed.append(name)
    def command(self, name):
        return self.commands.pop(0) if len(self.commands) > 1 else self.commands[0]
    def pause(self, seconds): pass
    def pane_pid(self, name): return -1  # no real process behind a fake pane
