#!/usr/bin/env python3
"""See every Claude Code session on this machine in one browser page.

Works on Linux, macOS and Windows with Python 3.7 or newer.

  session-deck                   open the page (starts it if needed)
  session-deck --no-open         start it without opening the browser
  session-deck --stop            stop it
  session-deck --install         copy to ~/.local/bin and add an app menu icon
  session-deck --autostart       start it automatically at every login
  session-deck --no-autostart    undo --autostart
  session-deck --uninstall       stop it and remove everything it added

The page is served on 127.0.0.1 only and re-reads ~/.claude on every refresh
and whenever its browser tab gets focus.
"""
import base64, ctypes, glob, http.client, json, os, plistlib, shlex, shutil, signal
import socketserver, struct, subprocess, sys, time, webbrowser
from http.server import BaseHTTPRequestHandler

NAME = "session-deck"
TITLE = "SessionDeck"
VERSION = "1.2.1"  # shown on the page; keep it the same as the release tag
WINDOWS = os.name == "nt"
MAC = sys.platform == "darwin"
PORT = int(os.environ.get("SESSION_DECK_PORT", "7337"))
URL = f"http://localhost:{PORT}/"
HOME = os.path.expanduser("~")
CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(HOME, ".claude")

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


def resume_command(sid, cwd):
    resume = f"claude --resume {sid}"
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


# Linux terminal apps and the options that make them run a command given as separate arguments.
TERMINALS = (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"), ("ptyxis", "--new-window", "--"),
             ("kgx", "--"), ("konsole", "-e"), ("xfce4-terminal", "-x"), ("mate-terminal", "-x"),
             ("kitty",), ("alacritty", "-e"), ("wezterm", "start", "--"), ("foot",), ("xterm", "-e"))


def open_terminal(folder, args):
    """Open a terminal window in folder that runs claude with these arguments."""
    if WINDOWS:
        # cmd would expand % and end a quoted argument at ", so refuse them.
        if any(c in a for a in args for c in '"%!'):
            return 400, 'On Windows a session name cannot contain " % or !'
        subprocess.Popen("cmd /k claude " + " ".join(f'"{a}"' for a in args), cwd=folder,
                         creationflags=subprocess.CREATE_NEW_CONSOLE)
        return 200, "Opened."
    if MAC:  # Terminal runs the command in the login shell, which knows where claude is
        command = f"cd {shlex.quote(folder)} && claude " + " ".join(shlex.quote(a) for a in args)
        subprocess.Popen(["osascript", "-e", "on run argv", "-e", 'tell application "Terminal"',
                          "-e", "do script (item 1 of argv)", "-e", "activate", "-e", "end tell",
                          "-e", "end run", command], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return 200, "Opened."
    # Started from the app menu, PATH may miss the folders Claude Code installs into.
    extra = os.pathsep.join([os.environ.get("PATH", ""), os.path.join(HOME, ".local", "bin"),
                             os.path.join(CLAUDE_DIR, "local")])
    claude = shutil.which("claude", path=extra) or "claude"
    # The folder and arguments go in as arguments, never into the shell text. A shell stays open after.
    run = ["sh", "-c", 'cd "$1" || exit; shift; "$@"; exec "${SHELL:-sh}"', "sh", folder, claude, *args]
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
    try:
        return open_terminal(folder, ["-n", name])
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
    try:
        return open_terminal(row["path"], ["--resume", row["id"]])
    except OSError as e:
        return 500, f"Could not open a terminal: {e}"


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
    right:0;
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
</style></head><body>
<header><img src="/icon.svg" alt=""><h1>SessionDeck<small>v__VERSION__</small></h1>
<input id="q" type="search" placeholder="Search name, project or ID" aria-label="Search" autofocus>
<button id="all"></button><span id="count"></span></header>
<main></main>
<script>
const rows = [];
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
// Take a list from the server. Returns false if nothing changed since the last one.
let loaded = "";
function load(list) {
  const text = JSON.stringify(list);
  if (text === loaded) return false;
  loaded = text;
  // Newest session first, so each project's first row is its latest
  // and the projects come out ordered by their latest session.
  list.forEach(r => r.last = new Date(r.last).getTime());
  list.sort((a, b) => b.last - a.last);
  rows.splice(0, rows.length, ...list);
  group();
  return true;
}
load(__DATA__);

// Collapsed cards are remembered in this browser, so a refresh keeps them.
let closed = new Set();
try { closed = new Set(JSON.parse(localStorage.getItem("closed")) || []); } catch {}
const save = () => localStorage.setItem("closed", JSON.stringify([...closed]));
const allClosed = () => [...projects.keys()].every(p => closed.has(p));
const label = () => $("#all").textContent = allClosed() ? "Expand all" : "Collapse all";

// Ask the server to do something. Shows its message and returns false if it could not.
let sending = 0, sent = 0;
async function send(path, body) {
  sending++; sent++;
  try {
    const reply = await fetch(path, {method: "POST", body, headers: {"X-Requested-With": "session-deck"}});
    if (reply.ok) return true;
    alert(await reply.text());
  } catch { alert("Could not reach SessionDeck. Is it still running?"); }
  finally { sending--; }
  return false;
}
const opened = (b, text) => { b.textContent = "Opened"; setTimeout(() => b.textContent = text, 1500); };
async function resume(r, b) {
  if (!confirm(`Resume this session in a new terminal?\n\n${r.name || "(unnamed)"}\n${r.project}`)) return;
  if (await send("/resume", r.key)) opened(b, "Resume");
}
async function remove(r) {
  if (!confirm(`Delete this session permanently?\n\n${r.name || "(unnamed)"}\n${r.project}\n\nThis cannot be undone.`)) return;
  if (!await send("/delete", r.key)) return;
  rows.splice(rows.indexOf(r), 1);
  group(); draw();
}
async function start(path, project, b) {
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
  td.append(b, x);
  tr.append(name, el("td", when(r.last), "dim"), el("td", r.id, "id"), td);
  return tr;
}
function card(path, list, total, searching) {
  const d = el("details"), s = el("summary"), t = el("table"), head = el("tr"), n = el("button", "Start New Session");
  d.open = searching || !closed.has(path);
  s.append(el("h2", list[0].project),
    el("span", list.length === total ? `${total} session${total > 1 ? "s" : ""}` : `${list.length} of ${total} sessions`, "dim"),
    el("span", path, "dim path"), el("span", "Last active " + when(projects.get(path)[0].last), "dim when"), n);
  n.title = "Open a terminal in this folder with a new, named Claude Code session";
  // A click on a button inside the summary would also open or close the card.
  n.onclick = e => { e.preventDefault(); e.stopPropagation(); start(path, list[0].project, n); };
  // The click arrives before the card toggles, so d.open is still the old state.
  s.onclick = () => { if (searching) return;
    d.open ? closed.add(path) : closed.delete(path); save(); label(); };
  for (const h of ["Session name", "Last active", "Session ID", ""]) head.append(el("th", h));
  t.append(head, ...list.map(row)); d.append(s, t);
  return d;
}
function draw() {
  const words = $("#q").value.toLowerCase().split(/\s+/).filter(Boolean), cards = [];
  let shown = 0;
  for (const [path, list] of projects) {
    const hits = list.filter(r => words.every(w => `${r.name} ${r.path} ${r.id}`.toLowerCase().includes(w)));
    if (hits.length) cards.push(card(path, hits, list.length, words.length > 0));
    shown += hits.length;
  }
  $("main").replaceChildren(...(cards.length ? cards : [el("p", rows.length ? "No session matches." : "No sessions found on this machine.", "dim")]));
  $("#count").textContent = `${shown} of ${rows.length} sessions, ${cards.length} project${cards.length === 1 ? "" : "s"}`;
  $("#all").disabled = words.length > 0;
  label();
}
$("#all").onclick = () => { closed = new Set(allClosed() ? [] : projects.keys()); save(); draw(); };
$("#q").oninput = draw;
draw();

// Coming back to this tab or window gets the latest sessions. The search,
// collapsed cards and scroll position stay as they are.
let pressed = false, refreshing = false;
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
      const reply = await fetch("/sessions");
      if (!reply.ok) return;
      list = await reply.json();
      await idle();
    } while (before !== sent);
    if (load(list)) draw();
  } catch {} // SessionDeck was stopped: keep showing what we have.
  finally { refreshing = false; }
}
addEventListener("focus", refresh);
document.addEventListener("visibilitychange", refresh);
</script></body></html>"""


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
            data = json.dumps(sessions()).replace("<", "\\u003c")
            self.reply(200, PAGE.replace("__VERSION__", VERSION).replace("__DATA__", data), "text/html; charset=utf-8")
        elif self.path == "/sessions":
            self.reply(200, json.dumps(sessions()), "application/json")
        elif self.path == "/icon.svg":
            self.reply(200, ICON_SVG, "image/svg+xml")
        else:
            self.send_error(404)

    def do_POST(self):
        # Another website can make a browser post here, but it cannot add this header.
        if not self.allowed_host() or self.headers.get("X-Requested-With") != NAME:
            self.send_error(403)
        elif self.path == "/delete":
            length = min(int(self.headers.get("Content-Length") or 0), 4096)
            self.reply(*delete_session(self.rfile.read(length).decode(errors="replace")))
        elif self.path == "/resume":
            length = min(int(self.headers.get("Content-Length") or 0), 4096)
            self.reply(*resume_session(self.rfile.read(length).decode(errors="replace")))
        elif self.path == "/new":
            length = min(int(self.headers.get("Content-Length") or 0), 4096)
            self.reply(*new_session(self.rfile.read(length).decode(errors="replace")))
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
