# SessionDeck

[![Tests](https://img.shields.io/github/actions/workflow/status/krHasan/session-deck/test.yml?branch=main&label=tests&logo=github)](https://github.com/krHasan/session-deck/actions/workflows/test.yml)
[![Release](https://img.shields.io/github/v/release/krHasan/session-deck?logo=github)](https://github.com/krHasan/session-deck/releases)
[![License: MIT](https://img.shields.io/github/license/krHasan/session-deck)](LICENSE)
![Python 3.7+](https://img.shields.io/badge/python-3.7%2B-blue?logo=python&logoColor=white)
![Linux | macOS | Windows](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey)

All your [Claude Code](https://claude.com/claude-code) sessions, from every project, on one page.

Claude Code keeps sessions separately for each project folder, so an old one is hard to find. SessionDeck lists them all together, grouped by project, newest first. Find any session in seconds, resume it, start a new one or clean up old ones, each with one click.

![SessionDeck: searching, collapsing projects and resuming a session](demo.gif)

- Search by session name, project or session ID
- Resume any session in a terminal with one click
- Start a new, named session in any project with one click
- Delete sessions you no longer need
- Collapse projects you don't use; the page remembers
- Opens from your app menu, and can start at login
- One Python file, nothing else to install
- Runs only on your computer and sends nothing anywhere

## Requirements

- Linux, macOS or Windows
- Python 3.7 or newer (on Windows, install it from [python.org](https://www.python.org/downloads/), not the Microsoft Store)
- Claude Code, used at least once

## Install

**Linux and macOS**

```bash
git clone https://github.com/krHasan/session-deck.git
cd session-deck
python3 session-deck.py --install
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/krHasan/session-deck.git
cd session-deck
py session-deck.py --install
```

This adds **SessionDeck** to your app menu (Spotlight on macOS, Start menu on Windows).

## Use

**1. Open it.** Find **SessionDeck** in your app menu and click it.

![SessionDeck in the app menu](how-to-open-from-app-menu.png)

Your browser opens http://localhost:7337.

**2. Find a session.** Type part of its name, project or ID in the search box.

![SessionDeck page filtered by a search](how-to-find-session.png)

**3. Resume it.** Click **Resume** and confirm. A terminal opens in the session's project folder and runs `claude --resume <session ID>`. A session that is already open in Claude Code can't be resumed again.

![Resume buttons](how-to-resume-session.png)

**4. Start a new session.** Click **Start New Session** on a project, type a name and press OK. A terminal opens in that project folder and runs `claude -n "your name"`.

![Start New Session buttons](how-to-start-new-session.png)

On Linux the terminal is your default terminal app; set `TERMINAL` to choose another. On macOS it is Terminal, on Windows a Command Prompt window.

**5. Delete it.** Click **Delete** and confirm. This permanently removes the conversation from your computer. A session that is open in Claude Code can't be deleted.

## Tip: name your sessions

Named sessions are much easier to find.

Start a new session with a name:

```bash
claude -n "fix login bug"
```

Name or rename the current session, inside Claude Code:

```
/rename fix login bug
```

## Commands

After installing, these work from any directory.

**Linux and macOS**

| Command | What it does |
|---|---|
| `~/.local/bin/session-deck` | Open the page |
| `~/.local/bin/session-deck --stop` | Stop it |
| `~/.local/bin/session-deck --autostart` | Start in the background at every login |
| `~/.local/bin/session-deck --no-autostart` | Turn off start at login |
| `~/.local/bin/session-deck --uninstall` | Remove it (your Claude sessions are not touched) |

**Windows (PowerShell):** use the same options with this command:

```powershell
& "$HOME\.local\bin\session-deck.cmd" --stop
```

## Update

Run inside the folder you cloned, then open it from the app menu again. On Windows, use `py` instead of `python3`.

```bash
git pull
python3 session-deck.py --stop
python3 session-deck.py --install
```

## Coming from Search Claude Sessions?

SessionDeck used to be called Search Claude Sessions. Run this once inside the folder you cloned. It removes the old version and installs the new one.

```bash
# Linux and macOS
~/.local/bin/search-claude-sessions --uninstall
git remote set-url origin https://github.com/krHasan/session-deck.git
git pull
python3 session-deck.py --install
```

```powershell
# Windows (PowerShell)
& "$HOME\.local\bin\search-claude-sessions.cmd" --uninstall
git remote set-url origin https://github.com/krHasan/session-deck.git
git pull
py session-deck.py --install
```

## Port already in use?

The page uses port 7337. To use another one:

```bash
# Linux and macOS
SESSION_DECK_PORT=7444 ~/.local/bin/session-deck
```

```powershell
# Windows (PowerShell)
$env:SESSION_DECK_PORT = "7444"
& "$HOME\.local\bin\session-deck.cmd"
```

## License

[MIT](LICENSE): free to use, change and share :smile:

---

Made by [Rakib Hasan](https://www.linkedin.com/in/kr-hasan/). Unofficial tool, not affiliated with Anthropic.
