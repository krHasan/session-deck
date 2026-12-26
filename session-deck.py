#!/usr/bin/env python3
"""See every Claude Code and Gemini (Antigravity CLI) session on this machine in one browser page.

Works on Linux, macOS and Windows with Python 3.7 or newer.

  session-deck                   open the page (starts it if needed)
  session-deck --no-open         start it without opening the browser
  session-deck --stop            stop it
  session-deck --install         copy to ~/.local/bin and add an app menu icon
  session-deck --autostart       start it automatically at every login
  session-deck --no-autostart    undo --autostart
  session-deck --uninstall       stop it and remove everything it added

The page is served on 127.0.0.1 only and re-reads ~/.claude on every refresh
and whenever its browser tab gets focus. Gemini sessions are in ~/.gemini/antigravity-cli.
"""
import base64, calendar, contextlib, ctypes, glob, http.client, json, os, pathlib, plistlib, re, shlex
import shutil, signal, socketserver, sqlite3, struct, subprocess, sys, tempfile, threading, time
import webbrowser
from http.server import BaseHTTPRequestHandler
from urllib.parse import urlsplit
from urllib.request import url2pathname

NAME = "session-deck"
TITLE = "SessionDeck"
VERSION = "1.3.0"  # shown on the page; keep it the same as the release tag

# The models in Settings. The update-models skill in .claude/skills keeps these two lists current.
EFFORTS = ("low", "medium", "high", "xhigh")  # what settings.json accepts; "max" is for one session only
# ID, name, effort when none is set, efforts it supports, False = shown under "Older models"
CLAUDE_MODELS = (
    ("claude-fable-5-2", "Fable 5.2", "medium", EFFORTS, True),
    ("claude-opus-5-6", "Opus 5.6", "medium", EFFORTS, True),
    ("claude-sonnet-5-6", "Sonnet 5.6", "medium", EFFORTS, True),
    ("claude-haiku-5-5", "Haiku 5.5", "medium", EFFORTS, True),
    ("claude-opus-5-5", "Opus 5.5", "medium", EFFORTS, False),
    ("claude-sonnet-5-5", "Sonnet 5.5", "medium", EFFORTS, False),
    ("claude-fable-5-1", "Fable 5.1", "high", EFFORTS, False),
    ("claude-fable-5", "Fable 5", "high", EFFORTS, False),
    ("claude-opus-5", "Opus 5", "high", EFFORTS, False),
    ("claude-opus-4-8", "Opus 4.8", "high", EFFORTS, False),
    ("claude-opus-4-7", "Opus 4.7", "xhigh", EFFORTS, False),
    ("claude-opus-4-6", "Opus 4.6", "high", EFFORTS[:3], False),
    ("claude-sonnet-5", "Sonnet 5", "high", EFFORTS, False),
    ("claude-sonnet-4-6", "Sonnet 4.6", "high", EFFORTS[:3], False),
    ("claude-haiku-4-5-20251001", "Haiku 4.5", "", (), False),
)
# Name and efforts. Antigravity saves both as one text: "Gemini Helium (Medium)".
GEMINI_MODELS = (
    ("Gemini Neon", ("Low", "Medium", "High", "XHigh")),
    ("Gemini Helium", ("Low", "Medium", "High", "XHigh")),
    ("Gemini Hydrogen", ("Low", "Medium", "High", "XHigh")),
    ("Gemini Carbon", ("Low", "Medium", "High")),
    ("Claude Opus 5.5", ("Low", "Medium", "High")),
    ("Claude Sonnet 5.5", ("Low", "Medium", "High")),
    ("Orchestrator (Neon)", ()),
    ("Orchestrator (Carbon)", ()),
)

WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"
PORT = int(os.environ.get("SESSION_DECK_PORT", "7337"))
URL = f"http://localhost:{PORT}/"
HOME = os.path.expanduser("~")
CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")
GEMINI_DIR = os.path.join(HOME, ".gemini", "antigravity-cli")

# Everything --install and --autostart add.
BIN = os.path.join(HOME, ".local", "bin")
SCRIPT = os.path.join(BIN, NAME + (".py" if WINDOWS else ""))
if WINDOWS:
    MENU = os.path.join(os.environ.get("APPDATA") or os.path.join(HOME, "AppData", "Roaming"),
                        "Microsoft", "Windows", "Start Menu", "Programs")
    COMMAND = os.path.join(BIN, NAME + ".cmd")
    ICON = os.path.join(BIN, NAME + ".ico")
    LAUNCHER = os.path.join(MENU, TITLE + ".lnk")
    AUTOSTART = os.path.join(MENU, "Startup", TITLE + ".lnk")
    INSTALLED = (AUTOSTART, LAUNCHER, ICON, SCRIPT, COMMAND)
elif MAC:
    BUNDLE_ID = "io.github.krhasan." + NAME
    LAUNCHER = os.path.join(HOME, "Applications", TITLE + ".app")
    AUTOSTART = os.path.join(HOME, "Library", "LaunchAgents", BUNDLE_ID + ".plist")
    INSTALLED = (AUTOSTART, LAUNCHER, SCRIPT)
else:
    ICON = os.path.join(HOME, ".local/share/icons/hicolor/scalable/apps", NAME + ".svg")
    LAUNCHER = os.path.join(HOME, ".local/share/applications", NAME + ".desktop")
    AUTOSTART = os.path.join(HOME, ".config/autostart", NAME + ".desktop")
    INSTALLED = (AUTOSTART, LAUNCHER, ICON, SCRIPT)
CACHE = {}  # path -> ((mtime, size), row); unchanged files are not parsed again


def prompt_text(entry):
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        content = " ".join(b.get("text") or "" for b in content
                           if isinstance(b, dict) and b.get("type") == "text")
    text = " ".join(content.split()) if isinstance(content, str) else ""
    return "" if text.startswith("<") else text[:120]


def resume_command(sid, cwd, command="claude --resume"):
    resume = f"{command} {sid}"
    if not cwd:
        return resume
    if WINDOWS:  # this form works in both PowerShell and Git Bash
        return "cd '" + cwd.replace("'", "''") + "'; " + resume
    return f"cd {shlex.quote(cwd)} && {resume}"


def session_files():
    return glob.glob(os.path.join(glob.escape(CLAUDE_DIR), "projects", "*", "*.jsonl"))


def session_key(path):
    """Project folder and session ID: one ID can exist in two projects."""
    return os.path.basename(os.path.dirname(path)) + "/" + os.path.basename(path)[:-6]


def parse(path, mtime):
    names, cwd, prompt, last = {}, None, "", ""
    with open(path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                e = json.loads(line)
            except ValueError:
                continue
            if not isinstance(e, dict):
                continue
            for key in ("customTitle", "aiTitle", "agentName", "summary"):
                if isinstance(e.get(key), str) and e[key]:
                    names[key] = e[key]  # the latest rename wins
            cwd = cwd or e.get("cwd")
            if isinstance(e.get("timestamp"), str):
                last = max(last, e["timestamp"])
            if not prompt and e.get("type") == "user" and not e.get("isMeta"):
                prompt = prompt_text(e)
    sid = os.path.basename(path)[:-6]
    name = next((names[k] for k in ("customTitle", "aiTitle", "agentName", "summary") if k in names), "")
    folder = cwd or os.path.basename(os.path.dirname(path))
    return {"id": sid, "key": session_key(path), "name": name or prompt, "named": bool(name), "path": folder,
            "project": os.path.basename(folder.rstrip("/")) or folder,
            "last": last or mtime * 1000,
            "resume": resume_command(sid, cwd)}


def sessions():
    rows = []
    for path in session_files():
        try:
            st = os.stat(path)
            key = (st.st_mtime, st.st_size)
            if CACHE.get(path, (None,))[0] != key:
                CACHE[path] = (key, parse(path, st.st_mtime))
            rows.append(CACHE[path][1])
        except OSError:
            continue  # removed or unreadable while listing
    return rows


def gemini_files():
    """Session ID -> database file of every Antigravity CLI session."""
    files = {}
    for path in glob.glob(os.path.join(glob.escape(GEMINI_DIR), "conversations", "*.db")):
        sid = os.path.basename(path)[:-3]
        if re.fullmatch("[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}", sid):  # it is passed to agy later
            files[sid] = path
    return files


SUMMARIES = {}  # the last ones that could be read


def gemini_summaries():
    """Session ID -> what Antigravity noted about that session."""
    global SUMMARIES
    path = os.path.join(GEMINI_DIR, "conversation_summaries.db")
    try:
        # Reading normally would create -wal and -shm files. "immutable" does not, but it misses
        # what is still only in a -wal file.
        waiting = os.path.exists(path + "-wal") and os.path.getsize(path + "-wal")
        uri = pathlib.Path(path).as_uri() + ("?mode=ro" if waiting else "?immutable=1")
        with contextlib.closing(sqlite3.connect(uri, uri=True, timeout=1)) as db:
            db.row_factory = sqlite3.Row
            rows = [dict(row) for row in db.execute("SELECT * FROM conversation_summaries")]
        SUMMARIES = {row.get("conversation_id"): row for row in rows}
    except (OSError, sqlite3.Error):
        pass  # missing, or Antigravity is just writing it
    return SUMMARIES


def gemini_folder(uris):
    """The first folder in a JSON list of file:// addresses, or ""."""
    try:
        uri = urlsplit(json.loads(uris)[0])
        return url2pathname(uri.path) if uri.scheme == "file" else ""
    except (ValueError, LookupError, TypeError, AttributeError, OSError):
        return ""


def gemini_time(text):
    """Milliseconds since 1970 of a time like 2026-12-09 18:45:51.511162049+00:00, or None."""
    try:
        seconds = calendar.timegm(time.strptime(text[:19].replace("T", " "), "%Y-%m-%d %H:%M:%S"))
    except (ValueError, TypeError):
        return None
    offset = re.search(r"([+-])(\d\d):?(\d\d)$", text[19:])
    if offset:
        seconds -= int(offset.group(1) + "1") * (int(offset.group(2)) * 60 + int(offset.group(3))) * 60
    return seconds * 1000 if seconds > 0 else None


def gemini_sessions():
    rows, summaries = [], gemini_summaries()
    for sid, path in gemini_files().items():
        note = summaries.get(sid, {})
        if note.get("parent_conversation_id"):
            continue  # a subagent
        folder = gemini_folder(note.get("workspace_uris"))
        title, preview = (" ".join(str(note.get(key) or "").split()) for key in ("title", "preview"))
        try:
            last = gemini_time(note.get("last_modified_time")) or os.path.getmtime(path) * 1000
        except OSError:
            continue  # removed while listing
        rows.append({"id": sid, "key": sid, "name": title or preview[:120], "named": bool(title), "path": folder,
                     "project": os.path.basename(folder.rstrip("/\\")) or folder or "Unknown folder",
                     "last": last, "resume": resume_command(sid, folder, "agy --conversation")})
    return rows


def all_sessions(ask_shell=False):
    """The sessions of each installed tool."""
    read = {"claude": sessions, "gemini": gemini_sessions}
    return {tool: read[tool]() for tool in installed(ask_shell)}


def is_alive(pid):
    if WINDOWS:  # os.kill(pid, 0) would send Ctrl+C there
        kernel = ctypes.WinDLL("kernel32")
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x100000, False, pid)  # SYNCHRONIZE
        if not handle:
            return False
        running = kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0) == 0x102  # WAIT_TIMEOUT
        kernel.CloseHandle(ctypes.c_void_p(handle))
        return running
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        pass
    return True


def is_open(sid):
    """Whether a running Claude Code has this session open."""
    for path in glob.glob(os.path.join(glob.escape(CLAUDE_DIR), "sessions", "*.json")):
        try:
            with open(path, encoding="utf-8") as f:
                info = json.load(f)
            if info["sessionId"] == sid and is_alive(int(info["pid"])):
                return True
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return False


def delete_path(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


def delete_session(key):
    """Delete one session for good. Returns an HTTP status and a message."""
    # Only a path found by listing is ever deleted, never one built from the request.
    path = next((p for p in session_files() if session_key(p) == key), None)
    if not path:
        return 404, "This session no longer exists. Refresh the page."
    sid = os.path.basename(path)[:-6]
    if is_open(sid):
        return 409, "This session is open in Claude Code. Close it there first."
    try:
        delete_path(path[:-6])  # subagent transcripts and saved tool results
        delete_path(path)
        if not any(os.path.basename(p)[:-6] == sid for p in session_files()):
            for folder in ("file-history", "session-env", "tasks"):
                delete_path(os.path.join(CLAUDE_DIR, folder, sid))
    except OSError as e:
        return 500, f"Could not delete everything: {e}"
    CACHE.pop(path, None)
    return 200, "Deleted."


# The program of each tool, and the folders they are usually installed into. Started from
# the app menu, PATH may miss these.
PROGRAMS = {"claude": "claude", "gemini": "agy"}
PROGRAM_FOLDERS = [os.path.join(HOME, ".local", "bin"), os.path.join(CLAUDE_DIR, "local"),
                   "/opt/homebrew/bin", "/usr/local/bin"]
NOT_FOUND = {"claude": "Claude Code was not found on this computer.",
             "gemini": "Antigravity CLI was not found on this computer."}
SHELL_TIMEOUT = 5  # seconds
FOUND = {}  # tool -> path of its program


def shell_lookup(command):
    """Ask the login shell where a program is: it knows folders that nvm and others add."""
    if WINDOWS:
        return None
    # Its output goes to a file: a pipe would stay open as long as anything the startup files have started.
    with tempfile.TemporaryFile() as out:
        # The inner shell gets the same PATH but no aliases.
        shell = subprocess.Popen([os.environ.get("SHELL") or "/bin/sh", "-lic", f'/bin/sh -c "command -v {command}"'],
                                 stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.DEVNULL,
                                 start_new_session=True)
        try:
            shell.wait(timeout=SHELL_TIMEOUT)
        except subprocess.TimeoutExpired:
            os.killpg(shell.pid, signal.SIGKILL)  # also what the shell is waiting for
            shell.wait()
        out.seek(0)
        output = out.read().decode(errors="replace")
    # The shell's startup files may print lines of their own.
    return next((line for line in reversed(output.splitlines())
                 if os.path.isabs(line) and os.path.basename(line) == command and os.access(line, os.X_OK)), None)


def find_program(tool, ask_shell=False):
    """The full path of the claude or agy program, or None if it is not installed."""
    if tool in FOUND and os.path.isfile(FOUND[tool]):
        return FOUND[tool]
    FOUND.pop(tool, None)
    command = PROGRAMS[tool]
    path = shutil.which(command) or shutil.which(command, path=os.pathsep.join(PROGRAM_FOLDERS))
    if not path and ask_shell:
        try:
            path = shell_lookup(command)
        except OSError:
            pass  # no such shell
    if path:
        FOUND[tool] = path
    return path


def installed(ask_shell=False):
    return [tool for tool in PROGRAMS if find_program(tool, ask_shell)]


# Linux terminal apps and the options that make them run a command given as separate arguments.
TERMINALS = (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("ptyxis", "--new-window", "--"),
             ("kgx", "--"), ("konsole", "-e"), ("xfce4-terminal", "-x"), ("mate-terminal", "-x"),
             ("kitty",), ("alacritty", "-e"), ("wezterm", "start", "--"), ("foot",), ("xterm", "-e"))


def open_terminal(folder, program, args):
    """Open a terminal window in folder that runs this program with these arguments."""
    if WINDOWS:
        # cmd would expand % and end a quoted argument at ", so refuse them.
        if any(c in a for a in args for c in '"%!'):
            return 400, 'On Windows a session name cannot contain " % or !'
        if any(c in program for c in '"%!'):
            return 500, f'Cannot run {program}: its path contains " % or !'
        # cmd removes the first and the last quote of the whole command.
        subprocess.Popen('cmd /k "' + " ".join(f'"{a}"' for a in [program, *args]) + '"', cwd=folder,
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
        return 200, "Opened."
    if MAC:
        command = f"cd {shlex.quote(folder)} && " + " ".join(shlex.quote(a) for a in [program, *args])
        subprocess.Popen(["osascript", "-e", "on run argv", "-e", 'tell application "Terminal"',
                          "-e", "do script (item 1 of argv)", "-e", "activate", "-e", "end tell",
                          "-e", "end run", command], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return 200, "Opened."
    # The folder and arguments go in as arguments, never into the shell text. A shell stays open after.
    # The program's own folder joins PATH, because an nvm install keeps node there.
    run = ["sh", "-c", 'cd "$1" || exit; PATH="$PATH:$2"; export PATH; shift 2; "$@"; exec "${SHELL:-sh}"', "sh",
           folder, os.path.dirname(program), program, *args]
    terminals = ([(os.environ["TERMINAL"], "-e")] if os.environ.get("TERMINAL") else []) + list(TERMINALS)
    for terminal in terminals:
        if shutil.which(terminal[0]):
            subprocess.Popen([*terminal, *run], cwd=folder, start_new_session=True, stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return 200, "Opened."
    return 500, "No terminal app found. Set the TERMINAL environment variable to one."


def new_session(body):
    """Start a named Claude Code session in a project folder. Returns an HTTP status and a message."""
    try:
        request = json.loads(body)
        folder, name = request["path"], " ".join(str(request["name"]).split())
    except (ValueError, KeyError, TypeError):
        return 400, "Bad request."
    name = "".join(c for c in name if c.isprintable())
    if not name or len(name) > 200:
        return 400, "Enter a session name, at most 200 characters."
    # Only a folder found by listing is ever used, never one taken from the request alone.
    if not isinstance(folder, str) or folder not in {r["path"] for r in sessions()}:
        return 404, "This project is not in the list. Refresh the page."
    if not os.path.isabs(folder) or not os.path.isdir(folder):
        return 404, "This project folder no longer exists."
    program = find_program("claude")
    if not program:
        return 404, NOT_FOUND["claude"]
    try:
        return open_terminal(folder, program, ["-n", name])
    except OSError as e:
        return 500, f"Could not open a terminal: {e}"


def resume_session(key):
    """Open a session again in a terminal. Returns an HTTP status and a message."""
    # Only a session found by listing is ever resumed, never one built from the request.
    row = next((r for r in sessions() if r["key"] == key), None)
    if not row:
        return 404, "This session no longer exists. Refresh the page."
    if is_open(row["id"]):
        return 409, "This session is already open in Claude Code."
    if not os.path.isabs(row["path"]) or not os.path.isdir(row["path"]):
        return 404, "This session's project folder no longer exists."
    program = find_program("claude")
    if not program:
        return 404, NOT_FOUND["claude"]
    try:
        return open_terminal(row["path"], program, ["--resume", row["id"]])
    except OSError as e:
        return 500, f"Could not open a terminal: {e}"


AGY_TIMEOUT = 30  # seconds
PLUGINS_TIMEOUT = 10  # the Settings page waits for this one


def run_agy(args, timeout=None, errors=True):
    """Run agy without a window and return what it prints, with or without its error output."""
    # Its output goes to a file: a pipe would stay open as long as anything agy has started.
    with tempfile.TemporaryFile() as out:
        subprocess.run([find_program("gemini"), *args], cwd=HOME, stdin=subprocess.DEVNULL, stdout=out,
                       stderr=subprocess.STDOUT if errors else subprocess.DEVNULL, timeout=timeout or AGY_TIMEOUT,
                       creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
        out.seek(0)
        return out.read().decode("utf-8", "replace")


def last_line(output):
    return next((line.strip()[:300] for line in reversed(output.splitlines()) if line.strip()), "")


def gemini_active(sid):
    """Whether a running Antigravity has this session open, as far as agy tells."""
    try:
        lines = run_agy(["conversations", "list", "--limit", "0"]).splitlines()
    except (OSError, subprocess.TimeoutExpired):
        return False
    # The columns are ID, size, time, status and title.
    columns = [re.split(r"\s{2,}", line.strip()) for line in lines]
    return any(c[0] == sid and len(c) > 3 and c[3] == "active" for c in columns)


def delete_gemini(key):
    """Delete one Antigravity CLI session for good. Returns an HTTP status and a message."""
    # Only a full ID found by listing is ever passed on: agy also takes filters that match many.
    path = gemini_files().get(key)
    if not path:
        return 404, "This session no longer exists. Refresh the page."
    if not find_program("gemini"):
        return 404, NOT_FOUND["gemini"]
    try:
        output = run_agy(["conversations", "clean", key, "--yes"])
    except subprocess.TimeoutExpired:
        return 500, "Antigravity CLI did not answer. Refresh the page to see if the session is gone."
    except OSError as e:
        return 500, f"Could not run Antigravity CLI: {e}"
    if os.path.exists(path):
        reason = last_line(output)
        if reason and not gemini_active(key):
            return 500, f"This session was not deleted. Antigravity CLI says: {reason}"
        return 409, "This session was not deleted. It may be open in Antigravity; close it there first."
    return 200, "Deleted."


def open_gemini(folder, args):
    if not os.path.isabs(folder) or not os.path.isdir(folder):
        return 404, "This project folder no longer exists."
    program = find_program("gemini")
    if not program:
        return 404, NOT_FOUND["gemini"]
    try:
        return open_terminal(folder, program, args)
    except OSError as e:
        return 500, f"Could not open a terminal: {e}"


def resume_gemini(key):
    """Open an Antigravity CLI session again in a terminal. Returns an HTTP status and a message."""
    # Only a session found by listing is ever resumed, never one built from the request.
    row = next((r for r in gemini_sessions() if r["key"] == key), None)
    if not row:
        return 404, "This session no longer exists. Refresh the page."
    if find_program("gemini") and gemini_active(row["id"]):
        return 409, "This session is already open in Antigravity."
    return open_gemini(row["path"], ["--conversation", row["id"]])


def new_gemini(folder):
    """Start an Antigravity CLI session in a project folder. Returns an HTTP status and a message."""
    # Only a folder found by listing is ever used, never one taken from the request alone.
    if folder not in {r["path"] for r in gemini_sessions() if r["path"]}:
        return 404, "This project is not in the list. Refresh the page."
    return open_gemini(folder, [])


SETTINGS_LOCK = threading.Lock()
SEEN_MODELS = set()  # (tool, model) found in the settings files, so one we do not list can be chosen again
BROKEN_SETTINGS = "Your settings file could not be read, so nothing was changed."


def settings_path(tool):
    return os.path.join({"claude": CLAUDE_DIR, "gemini": GEMINI_DIR}[tool], "settings.json")


def read_settings(path):
    """The settings in this file, {} if there is none. Raises ValueError if it is damaged."""
    try:
        with open(path, encoding="utf-8-sig") as f:  # Windows Notepad may add a byte order mark
            settings = json.load(f)
    except FileNotFoundError:
        return {}
    if not isinstance(settings, dict):
        raise ValueError("not a JSON object")
    return settings


def change_settings(path, change):
    """Let change() edit the settings in this file. Everything it does not touch stays as it is."""
    path = os.path.realpath(path)  # a symlink stays one
    with SETTINGS_LOCK:
        settings = read_settings(path)
        change(settings)
        data = (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode()
        os.makedirs(os.path.dirname(path), exist_ok=True)
        # Written beside it and then swapped in, so a crash cannot leave half a file.
        handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".settings-")
        try:
            with open(handle, "wb") as f:
                f.write(data)
            if os.path.exists(path):
                shutil.copymode(path, temporary)
            os.replace(temporary, path)
        except BaseException:
            os.remove(temporary)
            raise


def model_settings(settings):
    """The settings per model in Claude Code's settings. Raises ValueError if they are damaged."""
    models = settings.get("modelSettings", {})
    if not isinstance(models, dict):
        raise ValueError("modelSettings is not a JSON object")
    return models


def plugins(settings):
    """The installed Claude Code plugins, by name."""
    try:
        found = read_settings(os.path.join(CLAUDE_DIR, "plugins", "installed_plugins.json")).get("plugins")
    except (OSError, ValueError):
        return []
    enabled = settings.get("enabledPlugins")
    enabled = enabled if isinstance(enabled, dict) else {}
    rows = []
    for key, installs in sorted(found.items()) if isinstance(found, dict) else ():
        for install in installs if isinstance(installs, list) else ():
            if isinstance(install, dict):
                name, _, source = key.rpartition("@") if "@" in key else (key, "", "")
                scope = install.get("scope", "user")
                state = f"{scope} only" if scope != "user" else "on" if enabled.get(key) else "off"
                rows.append({"key": key, "name": name, "version": str(install.get("version") or ""), "source": source,
                             "state": state})
    return rows


def gemini_plugins():
    """The installed Antigravity CLI plugins, by name, or None if agy does not tell."""
    try:
        found = json.loads(run_agy(["plugin", "list", "--json"], PLUGINS_TIMEOUT, errors=False))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None
    if not isinstance(found, list):
        return None
    found = [p for p in found if isinstance(p, dict) and isinstance(p.get("name"), str)]
    names, rows = [p["name"] for p in found], []
    for p in sorted(found, key=lambda p: (p["name"], str(p.get("source")))):
        name, source, state = p["name"], str(p.get("source") or ""), "on" if p.get("enabled") is True else "off"
        # agy takes the name alone, or name@source if two plugins have the same name.
        key = name if names.count(name) == 1 else f"{name}@{source}"
        if not re.fullmatch(r"\w[\w.@/-]*", key):  # it could be taken for an option
            state += ", view only"
        rows.append({"key": key, "name": name, "version": str(p.get("version") or ""), "source": source,
                     "state": state})
    return rows


def turn_gemini_plugin(plugin, value):
    """Turn an installed Antigravity CLI plugin on or off. Returns an HTTP status and a message."""
    found = gemini_plugins()
    if found is None:
        return 500, "Antigravity CLI did not list its plugins, so nothing was changed."
    # Only a plugin found by listing is ever passed on. This never installs one.
    if value not in ("on", "off") or plugin not in {p["key"] for p in found if p["state"] in ("on", "off")}:
        return 400, "This plugin cannot be changed here."
    try:
        output = run_agy(["plugin", "enable" if value == "on" else "disable", plugin])
    except (OSError, subprocess.TimeoutExpired) as e:
        return 500, f"Could not run Antigravity CLI: {e}"
    if {"key": plugin, "state": value} not in [{"key": p["key"], "state": p["state"]} for p in gemini_plugins() or []]:
        return 500, f"This plugin was not changed. Antigravity CLI says: {last_line(output) or 'nothing'}"
    return 200, "Saved. New sessions will use it."


def all_settings():
    """What the Settings page shows."""
    result = {"claudeModels": CLAUDE_MODELS, "geminiModels": GEMINI_MODELS}
    for tool in installed():
        shown = result[tool] = {"model": "", "error": ""}
        settings, models = {}, {}
        try:
            settings = read_settings(settings_path(tool))
            models = model_settings(settings) if tool == "claude" else {}
        except (OSError, ValueError) as e:
            shown["error"] = f"{settings_path(tool)} could not be read: {e}"
        if isinstance(settings.get("model"), str):
            shown["model"] = settings["model"]
            SEEN_MODELS.add((tool, settings["model"]))
        if tool == "claude":
            shown["efforts"] = {k: v["effortLevel"] if isinstance(v.get("effortLevel"), str) else ""
                                for k, v in models.items() if isinstance(v, dict)}
            shown["plugins"] = plugins(settings)
            days = settings.get("cleanupPeriodDays")
            shown["days"] = days if type(days) is int else None
        else:
            shown["plugins"] = gemini_plugins()
    return result


class Refused(Exception):
    pass


def save_setting(body):
    """Change one setting. "" means the default. Returns an HTTP status and a message."""
    try:
        request = json.loads(body)
        tool, setting, value = request["tool"], request["setting"], request["value"]
        model = request["model"] if setting == "effort" else ""
        plugin = request["plugin"] if setting == "plugin" else ""
    except (ValueError, KeyError, TypeError):
        return 400, "Bad request."
    if not all(isinstance(text, str) for text in (tool, setting, value, model, plugin)):
        return 400, "Bad request."
    if (tool, setting) == ("gemini", "plugin"):
        return turn_gemini_plugin(plugin, value)  # agy keeps these itself

    def change_model(settings):
        known = ({m[0] for m in CLAUDE_MODELS} if tool == "claude" else
                 {f"{name} ({level})" for name, levels in GEMINI_MODELS for level in levels}
                 | {name for name, levels in GEMINI_MODELS if not levels})
        if not value:
            settings.pop("model", None)
        elif value in known or value == settings.get("model") or (tool, value) in SEEN_MODELS:
            settings["model"] = value
        else:
            raise Refused("Unknown model.")

    def change_effort(settings):
        models = model_settings(settings)
        levels = next((m[3] for m in CLAUDE_MODELS if m[0] == model), EFFORTS if model in models else None)
        if levels is None:
            raise Refused("Unknown model.")
        if value and value not in levels:
            raise Refused("This model does not support this effort.")
        entry = models.get(model, {})
        if not isinstance(entry, dict):
            raise ValueError("not a JSON object")
        if value:
            settings.setdefault("modelSettings", models).setdefault(model, entry)["effortLevel"] = value
            return
        entry.pop("effortLevel", None)
        if not entry:
            models.pop(model, None)
        if not models:
            settings.pop("modelSettings", None)

    def change_plugin(settings):
        # Only plugins the user has installed for all projects. This never installs one.
        if value not in ("on", "off") or plugin not in {p["key"] for p in plugins({}) if p["state"] in ("on", "off")}:
            raise Refused("This plugin cannot be changed here.")
        enabled = settings.setdefault("enabledPlugins", {})
        if not isinstance(enabled, dict):
            raise ValueError("enabledPlugins is not a JSON object")
        enabled[plugin] = value == "on"

    def change_days(settings):
        if not value:
            settings.pop("cleanupPeriodDays", None)
        elif re.fullmatch("[1-9][0-9]{0,4}", value):
            settings["cleanupPeriodDays"] = int(value)
        else:
            raise Refused("Enter a whole number of days from 1 to 99999.")

    # These settings and nothing else: others could let commands run without asking.
    saved = "Saved. New sessions will use it."
    change, message = {("claude", "model"): (change_model, saved), ("gemini", "model"): (change_model, saved),
                       ("claude", "effort"): (change_effort, saved),
                       ("claude", "plugin"): (change_plugin, saved + " In an open one, type /reload-plugins."),
                       ("claude", "days"): (change_days, "Saved. It applies when Claude Code starts next."),
                       }.get((tool, setting), (None, ""))
    if not change:
        return 400, "This setting cannot be changed here."
    try:
        change_settings(settings_path(tool), change)
    except Refused as e:
        return 400, str(e)
    except ValueError:
        return 409, BROKEN_SETTINGS
    except OSError as e:
        return 500, f"Could not save: {e}"
    return 200, message


ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
<rect x="26" y="12" width="76" height="40" rx="10" fill="#7fb5ae"/>
<rect x="18" y="24" width="92" height="50" rx="12" fill="#3f8f86"/>
<rect x="8" y="38" width="112" height="78" rx="14" fill="#16363a"/>
<path d="M28 62l17 15-17 15" fill="none" stroke="#ffc857" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M58 92h38" stroke="#fff" stroke-width="9" stroke-linecap="round"/>
</svg>
"""

# The same icon as a 256x256 PNG, for macOS and Windows.
ICON_PNG = base64.b64decode("""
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
QmCC
""")

PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>SessionDeck</title>
<meta name="viewport" content="width=device-width">
<link rel="icon" type="image/svg+xml" href="/icon.svg">
<style>
:root {
    color-scheme:light dark;
    --line:light-dark(#e2e2de,#383836);
    --dim:light-dark(#666,#a0a09a);
    --card:light-dark(#fff,#222220);
    --bg:light-dark(#f3f3ef,#161615)
}
body {
    font:14px/1.45 system-ui,sans-serif;
    margin:0;
    background:var(--bg);
    color:light-dark(#1a1a19,#eee)
}
header {
    position:sticky;
    top:0;
    z-index:1;
    display:flex;
    flex-wrap:wrap;
    gap:10px;
    align-items:center;
    padding:12px 20px;
    background:var(--card);
    border-bottom:1px solid var(--line)
}
header img {
    width:26px;
    height:26px
}
h1 {
    position:relative;
    font-size:16px;
    margin:0
}
h1 small {  /* under the name, at its right end, without moving the name */
    position:absolute;
    top:100%;
    left:0;
    margin-top:-4px;
    font-size:12px;
    line-height:1;
    font-weight:400;
    color:var(--dim)
}
#count {
    color:var(--dim);
    margin-left:auto
}
input,button {
    font:inherit;
    padding:5px 9px;
    border:1px solid var(--line);
    border-radius:6px;
    background:transparent;
    color:inherit
}
#q {
    flex:1;
    min-width:180px;
    max-width:420px
}
button {cursor:pointer}
:disabled {opacity:.5; cursor:not-allowed}
main {
    -- max-width:1400px;
    margin:0 auto;
    padding:16px 20px 30px;
    display: flex;
    flex-direction: row;
    flex-wrap: wrap;
    justify-content: center;
    gap: 10px;
}

details {
    background:var(--card);
    border:1px solid var(--line);
    border-radius:10px;
    margin-bottom:14px;
    overflow-x:auto;
    width:100%;  /* the same width open or collapsed, not the width of the content */
    max-width:1200px;
}
summary {
    display:flex;
    flex-wrap:wrap;
    gap:4px 12px;
    align-items:baseline;
    padding:10px 16px;
    cursor:pointer;
    background: light-dark(#d1dff6,#26344d);
}
summary::before{content:"▸";color:var(--dim)}details[open]>summary::before{content:"▾"}
h2{font-size:15px;margin:0}.path{font-size:12px;overflow-wrap:anywhere}.when{margin-left:auto}
table{border-collapse:collapse;table-layout:fixed;width:100%;min-width:800px}
th,td{text-align:left;padding:4px 16px 4px 0;border-top:1px solid var(--line);overflow-wrap:anywhere}
th:first-child,td:first-child{padding-left:16px}th{font-size:12px;color:var(--dim);font-weight:500}
th:nth-child(2){width:165px}th:nth-child(3){width:262px}th:nth-child(4){width:158px}
td button,summary button{font-size:12px;padding:1px 8px;white-space:nowrap}
summary button{align-self:center;background:var(--card)}
td button+button{margin-left:6px;color:light-dark(#b3261e,#f2928c)}
.dim{color:var(--dim)}.id{font:12px ui-monospace,monospace}.none{font-style:italic;color:var(--dim)}
button[aria-pressed=true]{background:light-dark(#d1dff6,#26344d);border-color:light-dark(#9db8e8,#45608f)}
.settings {
    box-sizing:border-box;
    width:100%;
    max-width:760px;
    padding:16px 20px;
    background:var(--card);
    border:1px solid var(--line);
    border-radius:10px
}
.settings nav{display:flex;gap:10px;margin-bottom:18px}
.settings h2{margin:22px 0 6px}
.settings details{margin:10px 0 0}.settings details .set{padding:5px 16px}
.set{display:flex;flex-wrap:wrap;gap:4px 14px;align-items:center;padding:5px 0}
.set>:first-child{width:170px;overflow-wrap:anywhere}
.settings p{margin:10px 0 0}
.set input{width:80px}
select{min-width:155px;font:inherit;padding:4px 6px;border:1px solid var(--line);border-radius:6px;background:var(--card);color:inherit}
</style></head><body>
<header><img src="/icon.svg" alt=""><h1>SessionDeck<small>v__VERSION__</small></h1>
<input id="q" type="search" placeholder="Search name, project or ID" aria-label="Search" autofocus>
<button id="all"></button><button id="claude">Claude Code</button><button id="gemini">Gemini</button>
<button id="settings">Settings</button><span id="count"></span></header>
<main></main>
<script>
const TOOLS = {claude: "Claude Code", gemini: "Gemini"};
// The tool used last is remembered in this browser. Settings is not: the next visit shows sessions.
let last = localStorage.getItem("tool") === "gemini" ? "gemini" : "claude";
let data = {}, rows = [], view = "", settings = null;
const $ = s => document.querySelector(s);
const when = t => new Date(t).toLocaleString([], {dateStyle: "medium", timeStyle: "short"});
function el(tag, text = "", cls = "") {
  const e = document.createElement(tag); e.textContent = text; if (cls) e.className = cls; return e;
}
const projects = new Map();
function group() {
  projects.clear();
  for (const r of rows) projects.has(r.path) ? projects.get(r.path).push(r) : projects.set(r.path, [r]);
}
// Show the sessions of the tool used last, or of the other one if that is not installed.
function pick() {
  if (view !== "settings" || !Object.keys(data).length) view = last in data ? last : Object.keys(data)[0] || "";
  rows = data[view] || [];
  group();
}
// Take the lists from the server. Returns false if nothing changed since the last time.
let loaded = "";
function load(lists) {
  const text = JSON.stringify(lists);
  if (text === loaded) return false;
  loaded = text;
  for (const list of Object.values(lists)) {
    // Newest session first, so each project's first row is its latest
    // and the projects come out ordered by their latest session.
    list.forEach(r => r.last = new Date(r.last).getTime());
    list.sort((a, b) => b.last - a.last);
  }
  data = lists;
  pick();
  return true;
}
load(__DATA__);

// Collapsed cards are remembered in this browser, so a refresh keeps them.
const closedKey = {claude: "closed", gemini: "closed-gemini"}, closedCards = {};
for (const tool in TOOLS) {
  try { closedCards[tool] = new Set(JSON.parse(localStorage.getItem(closedKey[tool])) || []); }
  catch { closedCards[tool] = new Set(); }
}
const closed = () => closedCards[view];
const save = () => localStorage.setItem(closedKey[view], JSON.stringify([...closed()]));
const allClosed = () => [...projects.keys()].every(p => closed().has(p));
const label = () => $("#all").textContent = rows.length && allClosed() ? "Expand all" : "Collapse all";

// Ask the server to do something. Returns its message, or shows it and returns false if it could not.
let sending = 0, sent = 0;
async function send(path, body) {
  sending++; sent++;
  try {
    const reply = await fetch(path, {method: "POST", body, headers: {"X-Requested-With": "session-deck"}});
    const text = await reply.text();
    if (reply.ok) return text;
    alert(text);
  } catch { alert("Could not reach SessionDeck. Is it still running?"); }
  finally { sending--; }
  return false;
}
const opened = (b, text) => { b.textContent = "Opened"; setTimeout(() => b.textContent = text, 1500); };
const address = action => (view === "gemini" ? "/gemini/" : "/") + action;
async function resume(r, b) {
  if (!confirm(`Resume this session in a new terminal?\n\n${r.name || "(unnamed)"}\n${r.project}`)) return;
  if (await send(address("resume"), r.key)) opened(b, "Resume");
}
async function remove(r) {
  if (!confirm(`Delete this session permanently?\n\n${r.name || "(unnamed)"}\n${r.project}\n\nThis cannot be undone.`)) return;
  const list = rows; // another view may be open when the answer comes
  if (!await send(address("delete"), r.key)) return;
  if (list.includes(r)) list.splice(list.indexOf(r), 1);
  group(); draw();
}
async function start(path, project, b) {
  if (view === "gemini") {
    if (confirm(`Start a new Gemini session in ${project}?\n\nIt opens without a name. Type /rename in it to give it one.`)
        && await send("/gemini/new", path)) opened(b, "Start New Session");
    return;
  }
  const name = (prompt(`Name for the new Claude Code session in ${project}:`) || "").trim();
  if (name && await send("/new", JSON.stringify({path, name}))) opened(b, "Start New Session");
}
function row(r) {
  const tr = document.createElement("tr"), b = el("button", "Resume"), x = el("button", "Delete"), td = el("td");
  const name = el("td", r.name || "(unnamed)", r.named ? "" : "none");
  if (!r.named) name.title = "No session name; showing the first prompt if there is one";
  b.title = "Opens a terminal and runs: " + r.resume;
  b.onclick = () => resume(r, b);
  x.onclick = () => remove(r);
  b.hidden = !r.path;
  td.append(b, x);
  tr.append(name, el("td", when(r.last), "dim"), el("td", r.id, "id"), td);
  return tr;
}
function card(path, list, total, searching) {
  const d = el("details"), s = el("summary"), t = el("table"), head = el("tr"), n = el("button", "Start New Session");
  d.open = searching || !closed().has(path);
  s.append(el("h2", list[0].project),
    el("span", list.length === total ? `${total} session${total > 1 ? "s" : ""}` : `${list.length} of ${total} sessions`, "dim"),
    el("span", path, "dim path"), el("span", "Last active " + when(projects.get(path)[0].last), "dim when"), n);
  n.title = `Open a terminal in this folder with a new ${view === "gemini" ? "Gemini" : "named Claude Code"} session`;
  n.hidden = !path;
  // A click on a button inside the summary would also open or close the card.
  n.onclick = e => { e.preventDefault(); e.stopPropagation(); start(path, list[0].project, n); };
  // The click arrives before the card toggles, so d.open is still the old state.
  s.onclick = () => { if (searching) return;
    d.open ? closed().add(path) : closed().delete(path); save(); label(); };
  for (const h of ["Session name", "Last active", "Session ID", ""]) head.append(el("th", h));
  t.append(head, ...list.map(row)); d.append(s, t);
  return d;
}
const nothing = () => view ? `No ${TOOLS[view]} sessions found on this computer.`
  : "Neither Claude Code nor Antigravity CLI was found on this computer.";
function draw() {
  for (const tool in TOOLS) $("#" + tool).hidden = !(tool in data);
  $("#settings").hidden = !view;
  for (const id of [...Object.keys(TOOLS), "settings"]) $("#" + id).setAttribute("aria-pressed", id === view);
  for (const id of ["#q", "#all"]) {
    $(id).hidden = !view;
    $(id).disabled = view === "settings"; // still shown, so the buttons beside them stay in place
  }
  $("#count").hidden = !view;
  $("#count").style.visibility = view === "settings" ? "hidden" : ""; // keeps its place too
  if (view === "settings") drawSettings(); else drawSessions();
}
function drawSessions() {
  const words = $("#q").value.toLowerCase().split(/\s+/).filter(Boolean), cards = [];
  let shown = 0;
  for (const [path, list] of projects) {
    const hits = list.filter(r => words.every(w => `${r.name} ${r.path} ${r.id}`.toLowerCase().includes(w)));
    if (hits.length) cards.push(card(path, hits, list.length, words.length > 0));
    shown += hits.length;
  }
  $("main").replaceChildren(...(cards.length ? cards : [el("p", rows.length ? "No session matches." : nothing(), "dim")]));
  $("#count").textContent = `${shown} of ${rows.length} sessions, ${cards.length} project${cards.length === 1 ? "" : "s"}`;
  $("#all").disabled = words.length > 0;
  if (view) label();
}
$("#all").onclick = () => { closedCards[view] = new Set(allClosed() ? [] : projects.keys()); save(); draw(); };
$("#q").oninput = draw;
for (const tool in TOOLS) $("#" + tool).onclick = () => {
  last = view = tool;
  localStorage.setItem("tool", tool);
  pick(); draw();
};

// Settings. tab is the tool whose settings are shown.
let tab = "", settingsText = "", olderOpen = false;
$("#settings").onclick = async () => {
  if (view === "settings") return;
  tab = view; view = "settings";
  pick(); draw();
  if (await loadSettings() && view === "settings") draw();
};
// Returns false if nothing changed since the last time.
async function loadSettings() {
  try {
    const reply = await fetch("/settings"), text = await reply.text();
    if (!reply.ok || text === settingsText) return false;
    settingsText = text;
    settings = JSON.parse(text);
    return true;
  } catch { return false; }
}
const capital = effort => ({low: "Low", medium: "Medium", high: "High", xhigh: "XHigh"})[effort] || effort;
// One line: a name, its selects and a note. Each select is [name, options, value, function that saves a choice].
// An option is [value, text], or [group name, options].
function setting(name, selects, note = "", title = "") {
  const line = el("div", "", "set"), said = el("span", note, "dim");
  said.setAttribute("role", "status");
  line.title = title;
  line.append(el("span", name));
  for (const [about, options, value, change] of selects) {
    const s = el("select");
    s.setAttribute("aria-label", about);
    const option = ([value, text]) => { const o = el("option", text); o.value = value; return o; };
    for (const o of options) {
      if (!Array.isArray(o[1])) { s.append(option(o)); continue; }
      const group = el("optgroup"); group.label = o[0]; group.append(...o[1].map(option)); s.append(group);
    }
    // A saved value we do not know is shown as it is written.
    if (![...s.options].some(o => o.value === value)) s.append(option([value, value]));
    s.value = value;
    s.onchange = async () => {
      s.blur();
      const text = await send("/settings", JSON.stringify(change(s.value)));
      await loadSettings();
      if (!text || tab === "gemini") draw(); // the old value again, or the efforts of another model
      const same = [...document.querySelectorAll(".set select")].find(x => x.getAttribute("aria-label") === about);
      const place = said.isConnected ? said : same && same.parentElement.querySelector("[role=status]");
      if (text && place) place.textContent = text;
    };
    line.append(s);
  }
  line.append(said);
  return line;
}
function claudeSettings(s) {
  const models = settings.claudeModels.map(([id, name, normal, efforts, current]) => ({id, name, normal, efforts, current}));
  const choices = wanted => models.filter(m => m.current === wanted).map(m => [m.id, m.name]);
  const effort = m => {
    const saved = s.efforts[m.id] || "", options = [["", m.normal ? `Default (${capital(m.normal)})` : "Default"]];
    if (!m.efforts.length && !saved) return setting(m.name, [], "No effort setting", m.id);
    return setting(m.name, [["Effort for " + m.name, [...options, ...m.efforts.map(e => [e, capital(e)])], saved,
      value => ({tool: "claude", setting: "effort", model: m.id, value})]], saved && "Saved in your settings", m.id);
  };
  const saved = m => m.id in s.efforts;
  const unlisted = Object.keys(s.efforts).filter(id => !models.some(m => m.id === id))
    .map(id => ({id, name: id, normal: "", efforts: ["low", "medium", "high", "xhigh"]}));
  const older = el("details");
  older.open = olderOpen;
  older.ontoggle = () => olderOpen = older.open;
  older.append(el("summary", "Older models"), ...models.filter(m => !m.current && !saved(m)).map(effort));
  return [
    setting("Default model", [["Default model", [["", "Account default"], ...choices(true), ["Older models", choices(false)]],
      s.model, value => ({tool: "claude", setting: "model", value})]]),
    el("h2", "Effort for each model"),
    ...[...models.filter(m => m.current), ...models.filter(m => !m.current && saved(m)), ...unlisted].map(effort), older,
    el("p", "Project settings, company settings and environment variables can override these.", "dim")];
}
function geminiSettings(s) {
  const models = new Map(settings.geminiModels), parts = s.model.match(/^(.*) \((Low|Medium|High|XHigh)\)$/);
  let name = s.model, level = "";
  if (!models.has(name) && parts && (models.get(parts[1]) || []).includes(parts[2])) [, name, level] = parts;
  const levels = models.get(name) || [];
  const request = (name, level) => ({tool: "gemini", setting: "model", value: level ? `${name} (${level})` : name});
  const selects = [["Default model", [["", "Antigravity default"], ...[...models.keys()].map(m => [m, m])], name, chosen => {
    const can = models.get(chosen) || [];
    return request(chosen, can.includes(level) ? level : can.includes("Medium") ? "Medium" : can[0]);
  }]];
  if (levels.length) selects.push(["Effort", levels.map(l => [l, l]), level, chosen => request(name, chosen)]);
  return [setting("Default model" + (levels.length ? " and effort" : ""), selects)];
}
function pluginList(plugins) {
  if (!plugins) return [el("h2", "Plugins"), el("p", "Antigravity CLI did not list its plugins.", "dim")];
  return [el("h2", "Plugins"), ...(plugins.length ? plugins.map(p => {
    const name = `${p.name} ${p.version}`;
    if (p.state !== "on" && p.state !== "off") return setting(name, [], `${p.source}, ${p.state}`, p.key);
    return setting(name, [["Plugin " + p.name, [["on", "On"], ["off", "Off"]], p.state,
      value => ({tool: tab, setting: "plugin", plugin: p.key, value})]], p.source, p.key);
  }) : [el("p", "No plugins installed.", "dim")])];
}
// How many days Claude Code keeps sessions. Saved with a button: a number typed halfway must not count.
let typedDays = null;
function cleanup(s) {
  const form = el("form", "", "set"), input = el("input"), said = el("span", "", "dim"), b = el("button", "Save");
  const saved = s.days === null ? "" : String(s.days);
  Object.assign(input, {type: "number", min: 1, max: 99999, placeholder: "30", value: typedDays ?? saved});
  input.setAttribute("aria-label", "Days to keep sessions");
  input.oninput = () => typedDays = input.value;
  said.setAttribute("role", "status");
  form.onsubmit = async e => {
    e.preventDefault();
    const days = Number(input.value || 30), all = data.claude || [];
    const old = all.filter(r => r.last < Date.now() - days * 864e5).length;
    if (days < (s.days ?? 30) && !confirm(`Keep sessions for only ${days} day${days === 1 ? "" : "s"}?\n\n`
      + "The next time Claude Code starts, it permanently deletes sessions that were not used for that long. "
      + `Now that is about ${old} of your ${all.length} sessions.\n\nThis cannot be undone.`)) return;
    const text = await send("/settings", JSON.stringify({tool: "claude", setting: "days", value: input.value}));
    if (!text) return;
    typedDays = null;
    s.days = input.value ? days : null;
    await loadSettings();
    said.textContent = text;
  };
  form.append(el("span", "Keep sessions for"), input, el("span", "days"), b, said);
  return [el("h2", "Cleanup"), form,
    el("p", "Claude Code deletes sessions that were not used for this long. Empty means 30 days.", "dim")];
}
function drawSettings() {
  const box = el("section", "", "settings"), tabs = el("nav");
  if (!(tab in data)) tab = last in data ? last : Object.keys(data)[0];
  for (const tool in data) {
    const b = el("button", TOOLS[tool]);
    b.setAttribute("aria-pressed", tool === tab);
    b.onclick = () => { tab = tool; draw(); };
    tabs.append(b);
  }
  box.append(tabs);
  const s = settings && settings[tab];
  if (!s) box.append(el("p", "Loading…", "dim"));
  else {
    if (s.error) box.append(el("p", s.error));
    else box.append(...(tab === "claude" ? claudeSettings(s) : geminiSettings(s)));
    if (tab === "claude" && !s.error) box.append(...cleanup(s));
    // Claude Code keeps which plugins are on in the settings file, Antigravity does not.
    if (tab === "gemini" || !s.error) box.append(...pluginList(s.plugins));
  }
  $("main").replaceChildren(box);
}
draw();

// Coming back to this tab or window gets the latest sessions. The search,
// collapsed cards and scroll position stay as they are.
let pressed = false, refreshing = false;
// Some programs only the login shell can find. That is too slow to wait for when the page opens,
// so the first refresh that succeeds asks for it.
let search = Object.keys(data).length === 1;
addEventListener("pointerdown", () => pressed = true, true);
for (const e of ["pointerup", "pointercancel"]) addEventListener(e, () => pressed = false, true);
addEventListener("blur", () => pressed = false); // the window's own blur, not that of the search box
// Redrawing in the middle of a click would lose the click.
const idle = async () => { while (pressed || sending) await new Promise(done => setTimeout(done, 50)); };
async function refresh() {
  if (refreshing || document.hidden) return;
  refreshing = true;
  try {
    let list, before;
    do { // Ask again if a session was deleted meanwhile, or it would come back.
      await idle();
      before = sent;
      const reply = await fetch(search ? "/sessions/all" : "/sessions");
      if (!reply.ok) return;
      list = await reply.json();
      await idle();
    } while (before !== sent);
    search = false;
    const tools = Object.keys(data).join(), newSessions = load(list), newTools = tools !== Object.keys(data).join();
    const newSettings = view === "settings" && await loadSettings();
    await idle();
    if (view === "settings" ? newSettings || newTools : newSessions) {
      const focused = document.activeElement.ariaLabel;
      draw();
      if (view === "settings" && focused) [...document.querySelectorAll("main select, main input")].find(s => s.ariaLabel === focused)?.focus();
    }
  } catch {} // SessionDeck was stopped: keep showing what we have.
  finally { refreshing = false; }
}
addEventListener("focus", refresh);
document.addEventListener("visibilitychange", refresh);
if (search) refresh();
</script></body></html>"""


ACTIONS = {"/delete": delete_session, "/resume": resume_session, "/new": new_session,
           "/gemini/delete": delete_gemini, "/gemini/resume": resume_gemini, "/gemini/new": new_gemini,
           "/settings": save_setting}


class Handler(BaseHTTPRequestHandler):
    server_version = NAME

    def allowed_host(self):
        # Refuse other host names so a website cannot read this page via DNS rebinding.
        return self.headers.get("Host") in (f"localhost:{PORT}", f"127.0.0.1:{PORT}")

    def reply(self, status, body, kind="text/plain; charset=utf-8"):
        body = body.encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed_host():
            self.send_error(403)
        elif self.path == "/ping":
            self.reply(200, f"{NAME} {os.getpid()}")
        elif self.path == "/":
            # Asking the shell takes a moment. If one tool is found, the page asks for the other later.
            data = json.dumps(all_sessions(ask_shell=not installed())).replace("<", "\\u003c")
            self.reply(200, PAGE.replace("__VERSION__", VERSION).replace("__DATA__", data), "text/html; charset=utf-8")
        elif self.path == "/sessions":
            self.reply(200, json.dumps(all_sessions()), "application/json")
        elif self.path == "/sessions/all":
            self.reply(200, json.dumps(all_sessions(ask_shell=True)), "application/json")
        elif self.path == "/settings":
            self.reply(200, json.dumps(all_settings()), "application/json")
        elif self.path == "/icon.svg":
            self.reply(200, ICON_SVG, "image/svg+xml")
        else:
            self.send_error(404)

    def do_POST(self):
        # Another website can make a browser post here, but it cannot add this header.
        if not self.allowed_host() or self.headers.get("X-Requested-With") != NAME:
            self.send_error(403)
        elif self.path in ACTIONS:
            length = min(int(self.headers.get("Content-Length") or 0), 4096)
            self.reply(*ACTIONS[self.path](self.rfile.read(length).decode(errors="replace")))
        else:
            self.send_error(404)

    def log_message(self, *args):
        pass


class Server(socketserver.ThreadingTCPServer):
    daemon_threads = True
    # On Windows this option would let a second copy share the port.
    allow_reuse_address = not WINDOWS


def server_pid():
    """The process ID of the running server, or None."""
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=2)
    try:
        connection.request("GET", "/ping")
        name, pid = connection.getresponse().read(100).decode().split()
        return int(pid) if name == NAME else None
    except (OSError, ValueError, http.client.HTTPException):
        return None  # not running, or the port belongs to another program
    finally:
        connection.close()


def serve():
    """Run the server in this process. The other commands start this one."""
    if server_pid():
        return
    try:
        server = Server(("127.0.0.1", PORT), Handler)
    except OSError as e:
        sys.exit(f"Cannot use port {PORT}: {e}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def start():
    """Run the server in the background, so it outlives this terminal."""
    if not server_pid():
        detach = ({"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
                  if WINDOWS else {"start_new_session": True})
        child = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--serve"], cwd=HOME,
                                 stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, **detach)
        while not server_pid():
            if child.poll():
                sys.exit(f"Could not start on port {PORT}. If another program uses it, "
                         "set SESSION_DECK_PORT to another port.")
            time.sleep(0.1)
    print(f"{TITLE}: {URL}")


def open_page():
    start()
    webbrowser.open(URL)


def stop():
    pid = server_pid()
    if not pid:
        print("It was not running.")
        return
    os.kill(pid, signal.SIGTERM)
    for _ in range(50):
        if not server_pid():
            break
        time.sleep(0.1)
    print("Stopped.")


def write(path, data, executable=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data if isinstance(data, bytes) else data.encode())
    if executable:
        os.chmod(path, 0o755)


def remove(path):
    if os.path.isdir(path):
        shutil.rmtree(path)
    elif os.path.exists(path):
        os.remove(path)
    else:
        return
    print(f"Removed {path}")


def desktop_entry(option=""):
    return (f"[Desktop Entry]\nType=Application\nName={TITLE}\n"
            "Comment=See every Claude Code session on this machine\n"
            "Keywords=Claude;Sessions;Search;\n"
            f'Exec=python3 "{SCRIPT}"{option}\nIcon={ICON}\n'
            "Terminal=false\nStartupNotify=false\nCategories=Development;\n")


def mac_app():
    """A minimal app bundle, so Spotlight and Launchpad can find it."""
    contents = os.path.join(LAUNCHER, "Contents")
    write(os.path.join(contents, "Info.plist"), plistlib.dumps({
        "CFBundleName": TITLE, "CFBundleIdentifier": BUNDLE_ID, "CFBundleVersion": "1",
        "CFBundlePackageType": "APPL", "CFBundleExecutable": "launch", "CFBundleIconFile": "icon",
        "LSUIElement": True,  # no Dock icon: it only opens the browser
        "LSArchitecturePriority": ["arm64", "x86_64"]}))  # a script needs no Rosetta
    write(os.path.join(contents, "MacOS", "launch"),
          f"#!/bin/sh\nexec {shlex.quote(sys.executable)} {shlex.quote(SCRIPT)}\n", executable=True)
    write(os.path.join(contents, "Resources", "icon.icns"),
          struct.pack(">4sI4sI", b"icns", len(ICON_PNG) + 16, b"ic08", len(ICON_PNG) + 8) + ICON_PNG)


def windows_shortcut(path, option=""):
    # PowerShell 5 cannot load its own modules with the module path of PowerShell 7.
    env = {k: v for k, v in os.environ.items() if k.upper() != "PSMODULEPATH"}
    windowless = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    os.makedirs(os.path.dirname(path), exist_ok=True)
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:SCS_PATH);"
                    "$s.TargetPath = $env:SCS_TARGET; $s.Arguments = $env:SCS_ARGS;"
                    "$s.IconLocation = $env:SCS_ICON; $s.Save()"],
                   check=True, env={**env, "SCS_PATH": path, "SCS_ICON": ICON,
                                    "SCS_TARGET": windowless if os.path.exists(windowless) else sys.executable,
                                    "SCS_ARGS": f'"{SCRIPT}"{option}'})


def install():
    if os.path.realpath(__file__) != os.path.realpath(SCRIPT):
        with open(__file__, "rb") as f:
            write(SCRIPT, f.read(), executable=True)
    if WINDOWS:
        # "(goto)" ends the batch file but still runs the rest of the line. Without it, cmd
        # looks for this file again after --uninstall has deleted it, and reports an error.
        write(COMMAND, f'@(goto) 2>nul & "{sys.executable}" "%~dp0{NAME}.py" %*\r\n'.encode("oem"))
        write(ICON, struct.pack("<3H4B2H2I", 0, 1, 1, 0, 0, 0, 0, 1, 32, len(ICON_PNG), 22) + ICON_PNG)
        windows_shortcut(LAUNCHER)
    elif MAC:
        mac_app()
    else:
        write(ICON, ICON_SVG)
        write(LAUNCHER, desktop_entry())
    print(f'Installed. Open "{TITLE}" from your app menu.')


def autostart():
    install()
    if WINDOWS:
        windows_shortcut(AUTOSTART, " --serve")
    elif MAC:
        write(AUTOSTART, plistlib.dumps({"Label": BUNDLE_ID, "RunAtLoad": True,
                                         "ProgramArguments": [sys.executable, SCRIPT, "--serve"]}))
    else:
        write(AUTOSTART, desktop_entry(" --serve"))
    print("It will start by itself every time you log in.")


def uninstall():
    stop()
    for path in INSTALLED:
        remove(path)


def main():
    commands = {"": open_page, "--no-open": start, "--stop": stop, "--install": install,
                "--autostart": autostart, "--no-autostart": lambda: remove(AUTOSTART),
                "--uninstall": uninstall, "--serve": serve}
    option = " ".join(sys.argv[1:])
    if option not in commands:
        sys.exit(__doc__.strip())
    commands[option]()


if __name__ == "__main__":
    main()
