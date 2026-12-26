# SessionDeck

A local web page that lists, finds, resumes and deletes the Claude Code and Gemini (Antigravity CLI) sessions on this computer, and changes a few of their settings: model, effort and which plugins are on, and for Claude Code the cleanup days. `README.md` is the user guide.

## Files

- `session-deck.py`: the whole tool (data, web page, server, installer)
- `tests/smoke.py`: installs, runs, deletes a test session and uninstalls, all in a temporary home folder
- `tests/unit.py`: tests the functions one by one, with fake programs and data in a temporary home folder
- `.claude/skills/update-models`: the skill that updates the models in Settings
- `docs/superpowers`: designs and plans of past features
- `.github/workflows/test.yml`: runs both tests on Linux, macOS and Windows after every push
- `demo.gif`: the animation at the top of the README
- `how-to-*.png`: README screenshots

## Rules

- The name is SessionDeck (`TITLE`); files, commands and the header value use `session-deck` (`NAME`). It used to be called Search Claude Sessions (`search-claude-sessions`).
- `VERSION` is shown on the page. Set it to the new version before tagging a release.
- Keep it one file, using only the Python standard library. It must run on Python 3.7.
- It must work on Linux, macOS and Windows. Platform differences go behind `WINDOWS` and `MAC`.
- Open text files with `encoding="utf-8"`; Windows uses another default.
- Keep the README short: plain words, commands that can be pasted.
- Models and efforts come from `CLAUDE_MODELS` and `GEMINI_MODELS`. Update them with the `update-models` skill, never from memory.
- Tests must never run the real `claude` or `agy`.
- Screenshots and `demo.gif` must not show real session names, project names or paths. Take them from made-up sessions: run `--serve` with `HOME` set to a folder with fake `.claude` and `.gemini` data, `CLAUDE_CONFIG_DIR` unset, and `SESSION_DECK_PORT` set to a free port.

## How it works

- Sessions are `~/.claude/projects/<project folder>/<session ID>.jsonl`, one JSON object per line. This format is internal to Claude Code and can change, so skip anything unexpected.
- Session name: `customTitle`, then `aiTitle`, `agentName`, `summary`, then the first prompt. The last value in the file wins.
- Every page load re-reads the folder. `CACHE` skips files whose time and size have not changed.
- Opening the tool starts `--serve` in the background, then opens the browser. `/ping` returns the process ID, which `--stop` uses.
- Resume and Start New Session open a terminal in the project folder that runs `claude --resume <id>` or `claude -n <name>`: `cmd` on Windows, Terminal (via `osascript`) on macOS, the first terminal app found on Linux (`$TERMINAL`, then `TERMINALS`).
- Delete removes the transcript, its folder, and that session's `file-history`, `session-env` and `tasks`. It leaves `~/.claude/history.jsonl` (prompt history) alone.

### Gemini

- Data is in `~/.gemini/antigravity-cli`, also internal: one `conversations/<session ID>.db` per session, and names, folders and times in the table `conversation_summaries` of `conversation_summaries.db`.
- Open that database with `immutable=1`, or `mode=ro` if its `-wal` file has data. Anything else leaves `-wal` and `-shm` files behind.
- `agy --conversation <id>` resumes, `agy` starts (it takes no name), `agy conversations clean <id> --yes` deletes. `agy` skips open sessions, so success means the `.db` file is gone.

### Installed tools and Settings

- A tool is shown only if its program is found: on `PATH`, in `PROGRAM_FOLDERS`, then by asking the login shell. The shell is slow, so `/` asks it only if nothing was found; otherwise the page asks through `/sessions/all`.
- The tool used last is `tool` in `localStorage`. Settings is never remembered.
- Claude Code: `model`, `modelSettings.<model ID>.effortLevel`, `cleanupPeriodDays` and `enabledPlugins.<name@source>` in `~/.claude/settings.json`; installed plugins are listed in `plugins/installed_plugins.json`. Gemini: `model` in `~/.gemini/antigravity-cli/settings.json`, model and effort in one text such as `Gemini Helium (Medium)`.
- Gemini plugins: `agy plugin list --json`, `agy plugin enable <name>` and `agy plugin disable <name>` (`<name>@<source>` only if two have the same name). Success means the list shows the new state. Antigravity has no setting for automatic session cleanup.

## Security: do not weaken

- Listen on `127.0.0.1` only and check the `Host` header, so websites cannot read the page.
- `POST` needs the `X-Requested-With` header, so websites cannot delete sessions.
- Delete only paths found by listing, never a path built from the request.
- Refuse to delete a session that a running Claude Code has open.
- Resume and Start New Session use only a session or project folder found by listing. Resume refuses a session that is already open. Pass the folder and name as separate arguments, never inside shell text; where a shell string can't be avoided (macOS), quote with `shlex.quote`. On Windows `cmd` parses the name, so `"`, `%` and `!` are refused.
- `save_setting` changes only the settings above, and turns on or off only plugins found by listing (for Claude Code, those installed for all projects). Never add hooks, permissions, environment variables, auto mode, MCP servers or trusted folders: they could let commands run without asking.
- Lowering the cleanup days makes Claude Code delete old sessions for good, so the page asks first.
- Saving keeps every other setting, never writes to a file it could not read, and swaps the new file in at once.
- Pass `agy conversations clean` only a full session ID found by listing, never one of its filter options: they delete many sessions.
- Known limit: other user accounts on the same computer can reach the port.

## Test

```bash
python3 tests/unit.py
python3 tests/smoke.py
```

The second one needs the port free. If the tool is already running, use another one:

```bash
SESSION_DECK_PORT=7339 python3 tests/smoke.py
```
