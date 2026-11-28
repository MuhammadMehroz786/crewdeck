# Crewdeck

**Run a team of Claude Code agents from one window.**

You already have five Claude Code sessions open in five terminals. Crewdeck gives them a home: one Mac-style app where
you chat with every session, answer their permission prompts, and hand the whole crew to a **head agent** that
hires helpers, picks each one's model, reviews their work and reports back to you in plain words.

The Crewdeck app runs locally on your Mac, against your real interactive sessions. Your Claude Code sessions still
connect to Anthropic as usual.

![Demo: an agent asks for permission, you open its chat, click Yes, and it finishes the job](docs/screenshots/demo.gif)

<sub>Scripted demo of the real interface. The GIF and screenshots use sample data.</sub>

**Give the head one task and follow the whole team**

![The Team view: you give the head one task, it hires agents and reports back](docs/screenshots/team.png)

**Answer permission prompts without hunting for the right terminal**

![A permission prompt in the app, with the broad option flagged](docs/screenshots/permission.png)

**Review each agent's changes, then commit or open a draft pull request**

![Diff view of an agent's changes](docs/screenshots/changes.png)

**Follow the work on a task board**

![Task board with To do, Doing, Review and Done lanes](docs/screenshots/board.png)

## What it does

- **One inbox for every session.** Each Claude Code session is a chat with a face, a live status
  (working, idle, waiting for you) and its cost and context use.
- **Answer permission prompts from the app.** The exact prompt is shown; broad options like "always allow" need a
  second click. If the prompt changes before you click, nothing is sent.
- **A head agent that manages the crew.** Give it a task in plain words. It splits the work, hires agents with a role
  and the right model (Haiku for quick jobs, up to Fable for the hardest), answers its own hires' prompts, puts work on
  a task board, reviews diffs and commits finished work.
- **Its own copy of the code per agent.** Hires can get a git worktree on their own branch, so agents never edit the
  same files. See every change in a diff view, comment on lines, commit, or open a draft pull request.
- **Bring in sessions you already have.** Sessions open in Terminal show up read only; one click moves them in,
  conversation and all.
- **Switch an agent's model at any time** without touching your default model.
- **Messages queue** while an agent is busy and go in order when it is free. Alerts for questions, finished work and
  failures (rate limits, billing).

## Safety, plainly

- The app listens on `127.0.0.1` only and needs a sign-in token. Requests from other sites are refused.
- Your own sessions' permission prompts always come to you. The head can answer prompts only for agents it hired,
  and never chooses "always allow" or a mode switch.
- The head and its hires cannot push, open pull requests or call the GitHub API: a `PreToolUse` hook blocks those
  commands in every permission mode. It matches command text, so it stops ordinary pushes, not a determined attempt
  to hide one. Publishing is yours, from the app.
- The head and its hires run in Claude Code's **auto** permission mode, where Claude's safety check approves routine
  actions. Use it on work you are comfortable delegating.
- Every message, answer, commit and model change is written to an activity log.

## Requirements

- macOS (it drives Terminal.app and reads Claude Code's local files)
- [Claude Code](https://claude.com/claude-code) 2.1.3 or later, signed in
- `tmux` (`brew install tmux`), Python 3.9 or later (the one that ships with macOS is fine), `git`
- Optional: the GitHub CLI `gh`, for draft pull requests

## Quick start

```bash
git clone https://github.com/MuhammadMehroz786/crewdeck.git
cd crewdeck
CTL_MASTER=none ./start.sh
open "$(head -1 server.out)"   # the sign-in link
```

`CTL_MASTER` names a Claude session the app must never move (the one you might run it from). Use `none` if you are
not running it from inside Claude Code.

Click **Start the head**, approve its folder once, and give it a task. Or click **Recruit an agent** to add one
yourself.

## How it works

Crewdeck keeps your sessions as real, interactive Claude Code processes inside a private `tmux` server, so you can
still open any of them in a terminal. It reads state from Claude Code's own signals (`claude agents --json` and
hooks), reads the screen only for the text of prompts, and types through bracketed paste with checks before every
Return. Conversations, costs and titles come from Claude Code's local conversation files.

| File | What it is |
|---|---|
| `ctl.py` | The controller: sessions, safe sending and answering, the queue, hiring, models |
| `screen.py` | Reads a session's screen: idle, working, a prompt and its options |
| `server.py` | The local web app and its API |
| `web/` | The interface |
| `work.py` | Git worktrees, diffs, commits and draft pull requests |
| `hook.py`, `guard.py` | Claude Code hooks: status events, and the publishing guard |
| `head/CLAUDE.template.md` | The head agent's instructions |

## Status

Early and moving fast. It is used daily on one Mac with a dozen sessions, has a test suite (`python3 -m unittest
discover -s tests`), and has had several independent code reviews. Expect rough edges:

- macOS only for now.
- Claude Code's screen layout changes between versions; the screen reader is tested against captured screens and
  will say "not recognised" rather than guess.
- Light mode has had less testing than dark mode.

## Contributing

Ideas, bug reports and pull requests are very welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). Good first areas:
Linux support, a demo mode with sample data, more captured screens for new Claude Code versions, and themes.

## License

MIT. Crewdeck is an independent project and is not made by or affiliated with Anthropic.
