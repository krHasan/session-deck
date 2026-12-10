# Search Claude Sessions

See all your [Claude Code](https://claude.com/claude-code) sessions, from every project, on one page.

Claude Code keeps sessions separately for each project folder, so an old one is hard to find. This tool lists them all together, grouped by project, with the most recently used project first.

![Claude Sessions page filtered by a search](how-to-find-session.png)

- Search by session name, project or session ID
- Copy a ready-to-paste command to resume any session
- Refresh the page to see new sessions
- One Python file, nothing else to install
- Runs only on your computer and sends nothing anywhere

## Requirements

- Linux desktop (tested on Ubuntu)
- Python 3.7 or newer
- Claude Code, used at least once

## Install

```bash
git clone https://github.com/krHasan/search-claude-sessions.git
cd search-claude-sessions
python3 claude-sessions.py --install
```

This adds **Claude Sessions** to your app menu.

To also start it in the background each time you log in to your computer:

```bash
~/.local/bin/claude-sessions --autostart
```

## Use

**1. Open it.** Search for "Claude Sessions" in your app menu and click the icon.

![Claude Sessions in the app menu](search-claude-session-by-icon.png)

Your browser opens http://localhost:7337.

**2. Find a session.** Type part of its name, project or ID in the search box.

**3. Resume it.** Click **Copy Resume**, paste into a terminal and press Enter.

![Copy Resume buttons](how-to-resume-session.png)

The copied command looks like this:

```bash
cd /path/to/project && claude --resume <session-id>
```

## Commands

These work from any directory.

| Command | What it does |
|---|---|
| `~/.local/bin/claude-sessions` | Open the page |
| `~/.local/bin/claude-sessions --stop` | Stop it |
| `~/.local/bin/claude-sessions --autostart` | Start at every login |
| `~/.local/bin/claude-sessions --no-autostart` | Turn off start at login |
| `~/.local/bin/claude-sessions --uninstall` | Remove it (your Claude sessions are not touched) |

## Update

Run inside the `search-claude-sessions` folder, then click the icon again:

```bash
git pull
python3 claude-sessions.py --install
~/.local/bin/claude-sessions --stop
```

## Port already in use?

The page uses port 7337. To use another one:

```bash
CLAUDE_SESSIONS_PORT=7444 ~/.local/bin/claude-sessions
```

## License

[MIT](LICENSE): free to use, change and share :smile:

---

Made by [Rakib Hasan](https://www.linkedin.com/in/kr-hasan/). Unofficial tool, not affiliated with Anthropic.
