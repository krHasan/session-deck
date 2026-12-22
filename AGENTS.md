# SessionDeck

A local web page that lists, finds, resumes and deletes the Claude Code sessions on this computer. `README.md` is the user guide.

## Files

- `session-deck.py`: the whole tool (data, web page, server, installer)
- `tests/smoke.py`: installs, runs, deletes a test session and uninstalls, all in a temporary home folder
- `.github/workflows/test.yml`: runs that test on Linux, macOS and Windows after every push
- `demo.gif`: the animation at the top of the README
- `how-to-*.png`: README screenshots

## Rules

- The name is SessionDeck (`TITLE`); files, commands and the header value use `session-deck` (`NAME`). It used to be called Search Claude Sessions (`search-claude-sessions`).
- `VERSION` is shown on the page. Set it to the new version before tagging a release.
- Keep it one file, using only the Python standard library. It must run on Python 3.7.
- It must work on Linux, macOS and Windows. Platform differences go behind `WINDOWS` and `MAC`.
- Open text files with `encoding="utf-8"`; Windows uses another default.
- Keep the README short: plain words, commands that can be pasted.
- Screenshots and `demo.gif` must not show real session names, project names or paths. Take them from made-up sessions: run `--serve` with `CLAUDE_CONFIG_DIR` set to a folder of fake sessions and `SESSION_DECK_PORT` set to a free port.

## How it works

- Sessions are `~/.claude/projects/<project folder>/<session ID>.jsonl`, one JSON object per line. This format is internal to Claude Code and can change, so skip anything unexpected.
- Session name: `customTitle`, then `aiTitle`, `agentName`, `summary`, then the first prompt. The last value in the file wins.
- Every page load re-reads the folder. `CACHE` skips files whose time and size have not changed.
- Opening the tool starts `--serve` in the background, then opens the browser. `/ping` returns the process ID, which `--stop` uses.
- Resume and Start New Session open a terminal in the project folder that runs `claude --resume <id>` or `claude -n <name>`: `cmd` on Windows, Terminal (via `osascript`) on macOS, the first terminal app found on Linux (`$TERMINAL`, then `TERMINALS`).
- Delete removes the transcript, its folder, and that session's `file-history`, `session-env` and `tasks`. It leaves `~/.claude/history.jsonl` (prompt history) alone.

## Security: do not weaken

- Listen on `127.0.0.1` only and check the `Host` header, so websites cannot read the page.
- `POST` needs the `X-Requested-With` header, so websites cannot delete sessions.
- Delete only paths found by listing, never a path built from the request.
- Refuse to delete a session that a running Claude Code has open.
- Resume and Start New Session use only a session or project folder found by listing. Resume refuses a session that is already open. Pass the folder and name as separate arguments, never inside shell text; where a shell string can't be avoided (macOS), quote with `shlex.quote`. On Windows `cmd` parses the name, so `"`, `%` and `!` are refused.
- Known limit: other user accounts on the same computer can reach the port.

## Test

```bash
python3 tests/smoke.py
```

It needs the port free. If the tool is already running, use another one:

```bash
SESSION_DECK_PORT=7339 python3 tests/smoke.py
```
