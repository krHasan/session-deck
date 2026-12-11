# Search Claude Sessions

See all your [Claude Code](https://claude.com/claude-code) sessions, from every project, on one page.

Claude Code keeps sessions separately for each project folder, so an old one is hard to find. This tool lists them all together, grouped by project, with the most recently used project first.

![Search Claude Sessions page filtered by a search](how-to-find-session.png)

- Search by session name, project or session ID
- Resume any session in a terminal with one click
- Start a new, named session in any project with one click
- Delete sessions you no longer need
- Refresh the page to see new sessions
- One Python file, nothing else to install
- Runs only on your computer and sends nothing anywhere

## Requirements

- Linux, macOS or Windows
- Python 3.7 or newer (on Windows, install it from [python.org](https://www.python.org/downloads/), not the Microsoft Store)
- Claude Code, used at least once

## Install

**Linux and macOS**

```bash
git clone https://github.com/krHasan/search-claude-sessions.git
cd search-claude-sessions
python3 search-claude-sessions.py --install
```

**Windows (PowerShell)**

```powershell
git clone https://github.com/krHasan/search-claude-sessions.git
cd search-claude-sessions
py search-claude-sessions.py --install
```

This adds **Search Claude Sessions** to your app menu (Spotlight on macOS, Start menu on Windows).

## Use

**1. Open it.** Type "claude" in your app menu and click **Search Claude Sessions**.

![Search Claude Sessions in the app menu](search-claude-session-by-icon.png)

Your browser opens http://localhost:7337.

**2. Find a session.** Type part of its name, project or ID in the search box.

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
| `~/.local/bin/search-claude-sessions` | Open the page |
| `~/.local/bin/search-claude-sessions --stop` | Stop it |
| `~/.local/bin/search-claude-sessions --autostart` | Start in the background at every login |
| `~/.local/bin/search-claude-sessions --no-autostart` | Turn off start at login |
| `~/.local/bin/search-claude-sessions --uninstall` | Remove it (your Claude sessions are not touched) |

**Windows (PowerShell):** use the same options with this command:

```powershell
& "$HOME\.local\bin\search-claude-sessions.cmd" --stop
```

## Update

Run inside the `search-claude-sessions` folder, then open it from the app menu again. On Windows, use `py` instead of `python3`.

```bash
git pull
python3 search-claude-sessions.py --stop
python3 search-claude-sessions.py --install
```

## Port already in use?

The page uses port 7337. To use another one:

```bash
# Linux and macOS
SEARCH_CLAUDE_SESSIONS_PORT=7444 ~/.local/bin/search-claude-sessions
```

```powershell
# Windows (PowerShell)
$env:SEARCH_CLAUDE_SESSIONS_PORT = "7444"
& "$HOME\.local\bin\search-claude-sessions.cmd"
```

## License

[MIT](LICENSE): free to use, change and share :smile:

---

Made by [Rakib Hasan](https://www.linkedin.com/in/kr-hasan/). Unofficial tool, not affiliated with Anthropic.
