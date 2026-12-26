# SessionDeck

[![Tests](https://img.shields.io/github/actions/workflow/status/krHasan/session-deck/test.yml?branch=main&label=tests&logo=github)](https://github.com/krHasan/session-deck/actions/workflows/test.yml)
[![Release](https://img.shields.io/github/v/release/krHasan/session-deck?logo=github)](https://github.com/krHasan/session-deck/releases)
[![License: MIT](https://img.shields.io/github/license/krHasan/session-deck)](LICENSE)
![Python 3.7+](https://img.shields.io/badge/python-3.7%2B-blue?logo=python&logoColor=white)
![Linux | macOS | Windows](https://img.shields.io/badge/platform-Linux%20%7C%20macOS%20%7C%20Windows-lightgrey)

All your [Claude Code](https://claude.com/claude-code) and Gemini ([Antigravity CLI](https://antigravity.google/docs/cli/overview)) sessions, from every project, on one page.

Both tools keep sessions separately for each project folder, so an old one is hard to find. SessionDeck lists them all together, grouped by project, newest first. Find any session in seconds, resume it, start a new one or clean up old ones, each with one click.

![SessionDeck: searching, collapsing projects, switching to Gemini and changing settings](demo.gif)

- Search by session name, project or session ID
- Resume any session in a terminal with one click
- Start a new, named session in any project with one click
- Delete sessions you no longer need
- Switch between Claude Code and Gemini; the page remembers the last one
- Choose the default model and effort, turn plugins on and off and set the cleanup days, without editing a settings file
- Updates itself when you come back to its browser tab
- Collapse projects you don't use; the page remembers
- Opens from your app menu, and can start at login
- One Python file, nothing else to install
- Runs only on your computer and sends nothing anywhere

## Requirements

- Linux, macOS or Windows
- Python 3.7 or newer (on Windows, install it from [python.org](https://www.python.org/downloads/), not the Microsoft Store)
- Claude Code or Antigravity CLI

## Install

**Linux and macOS**

```bash
git clone https://github.com/krHasan/session-deck.git
cd session-deck
python3 session-deck.py --install

// optional. Auto start in the background
~/.local/bin/session-deck --autostart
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

**6. Switch to Gemini.** Click **Gemini** at the top to see your Antigravity CLI sessions. Next time the page opens there again. Everything works the same, except that a new session has no name: type `/rename` in it. A button shows only if that tool is installed.

![Gemini sessions](how-to-switch-to-gemini.png)

**7. Change settings.** Click **Settings** and pick the default model and effort for Claude Code or Gemini. New sessions use them; open ones do not change. You can also turn installed plugins on and off.

For Claude Code you can set how many days it keeps old sessions. It deletes older ones for good, so the page warns you before a lower number is saved. Gemini keeps sessions until you delete them.

![Settings page for Claude Code](how-to-change-settings.png)

Your other settings are not touched.

## Commands

After installing, these work from any directory.

**Linux and macOS**

| Command | What it does |
|---|---|
| `~/.local/bin/session-deck` | Open the page |
| `~/.local/bin/session-deck --stop` | Stop it |
| `~/.local/bin/session-deck --autostart` | Start in the background at every login |
| `~/.local/bin/session-deck --no-autostart` | Turn off start at login |
| `~/.local/bin/session-deck --uninstall` | Remove it (your sessions are not touched) |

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

Made by [Rakib Hasan](https://www.linkedin.com/in/kr-hasan/). Unofficial tool, not affiliated with Anthropic or Google.
