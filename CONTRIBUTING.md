# Contributing to Crewdeck

Thanks for helping. A few things keep the project safe and easy to work on.

## Setup

macOS, Claude Code, `tmux` and Python 3.9 or later. No packages to install: the code uses the standard library only.

```bash
python3 -m unittest discover -s tests   # run the suite; it never touches your real sessions
CTL_MASTER=none ./start.sh               # run the app
```

## Ground rules

- **Tests first.** Every fix or feature comes with a test that fails before the change and passes after.
- **Safety stays.** Anything that types into a session must re-read the screen first and refuse when unsure.
  Never add a path that approves a permission prompt without the user's explicit choice, or that lets the head
  or its hires push, open pull requests or answer prompts in the user's own sessions.
- **New Claude Code screens:** capture them with `tmux -L ctl capture-pane -p -e`, scrub any personal paths or names,
  add them under `tests/fixtures/`, and add a test in `tests/test_screen.py`.
- **No personal data** in code, tests or fixtures: no real paths, names, tokens or client details.
- **Standard library only** for the Python side, and no build step for the web side.

## Pull requests

Keep them small and focused, describe what a user will notice, and say how you tested it. Please be kind in
reviews and issues.
