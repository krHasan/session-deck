#!/usr/bin/env python3
"""See every Claude Code session on this machine in one browser page.

  claude-sessions                  open the page (starts it if needed)
  claude-sessions --no-open        start it without opening the browser
  claude-sessions --stop           stop it
  claude-sessions --install        copy to ~/.local/bin and add an app menu icon
  claude-sessions --autostart      start it automatically at every login
  claude-sessions --no-autostart   undo --autostart
  claude-sessions --uninstall      stop it and remove everything it added

The page is served on 127.0.0.1 only and re-reads ~/.claude on every refresh.
"""
import glob, json, os, shlex, shutil, signal, sys, time, urllib.request, webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PORT = int(os.environ.get("CLAUDE_SESSIONS_PORT", "7337"))
URL = f"http://localhost:{PORT}/"
CLAUDE_DIR = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.expanduser("~/.claude")
HOME = os.path.expanduser("~")
SCRIPT = os.path.join(HOME, ".local/bin/claude-sessions")
ICON = os.path.join(HOME, ".local/share/icons/hicolor/scalable/apps/claude-sessions.svg")
LAUNCHER = os.path.join(HOME, ".local/share/applications/claude-sessions.desktop")
AUTOSTART = os.path.join(HOME, ".config/autostart/claude-sessions.desktop")
CACHE = {}  # path -> ((mtime, size), row); unchanged files are not parsed again


def prompt_text(entry):
    content = (entry.get("message") or {}).get("content")
    if isinstance(content, list):
        content = " ".join(b.get("text") or "" for b in content
                           if isinstance(b, dict) and b.get("type") == "text")
    text = " ".join(content.split()) if isinstance(content, str) else ""
    return "" if text.startswith("<") else text[:120]


def parse(path, mtime):
    names, cwd, prompt, last = {}, None, "", ""
    with open(path, errors="replace") as f:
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
    resume = f"claude --resume {sid}"
    return {"id": sid, "name": name or prompt, "named": bool(name), "path": folder,
            "project": os.path.basename(folder.rstrip("/")) or folder,
            "last": last or mtime * 1000,
            "resume": f"cd {shlex.quote(cwd)} && {resume}" if cwd else resume}


def sessions():
    rows = []
    for path in glob.glob(os.path.join(glob.escape(CLAUDE_DIR), "projects", "*", "*.jsonl")):
        try:
            st = os.stat(path)
            key = (st.st_mtime, st.st_size)
            if CACHE.get(path, (None,))[0] != key:
                CACHE[path] = (key, parse(path, st.st_mtime))
            rows.append(CACHE[path][1])
        except OSError:
            continue  # removed or unreadable while listing
    return rows


ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128">
<rect x="26" y="12" width="76" height="40" rx="10" fill="#7fb5ae"/>
<rect x="18" y="24" width="92" height="50" rx="12" fill="#3f8f86"/>
<rect x="8" y="38" width="112" height="78" rx="14" fill="#16363a"/>
<path d="M28 62l17 15-17 15" fill="none" stroke="#ffc857" stroke-width="9" stroke-linecap="round" stroke-linejoin="round"/>
<path d="M58 92h38" stroke="#fff" stroke-width="9" stroke-linecap="round"/>
</svg>
"""

PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>Claude Sessions</title>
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
    font-size:16px;
    margin:0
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
th:nth-child(2){width:165px}th:nth-child(3){width:262px}th:nth-child(4){width:96px}
td button{font-size:12px;padding:1px 8px;white-space:nowrap}
.dim{color:var(--dim)}.id{font:12px ui-monospace,monospace}.none{font-style:italic;color:var(--dim)}
</style></head><body>
<header><img src="/icon.svg" alt=""><h1>Claude Sessions</h1>
<input id="q" type="search" placeholder="Search name, project or ID" aria-label="Search" autofocus>
<button id="all"></button><span id="count"></span></header>
<main></main>
<script>
const rows = __DATA__;
const $ = s => document.querySelector(s);
const when = t => new Date(t).toLocaleString([], {dateStyle: "medium", timeStyle: "short"});
function el(tag, text = "", cls = "") {
  const e = document.createElement(tag); e.textContent = text; if (cls) e.className = cls; return e;
}
// Newest session first, so each project's first row is its latest
// and the projects come out ordered by their latest session.
rows.forEach(r => r.last = new Date(r.last).getTime());
rows.sort((a, b) => b.last - a.last);
const projects = new Map();
for (const r of rows) projects.has(r.path) ? projects.get(r.path).push(r) : projects.set(r.path, [r]);

// Collapsed cards are remembered in this browser, so a refresh keeps them.
let closed = new Set();
try { closed = new Set(JSON.parse(localStorage.getItem("closed")) || []); } catch {}
const save = () => localStorage.setItem("closed", JSON.stringify([...closed]));
const allClosed = () => [...projects.keys()].every(p => closed.has(p));
const label = () => $("#all").textContent = allClosed() ? "Expand all" : "Collapse all";

function row(r) {
  const tr = document.createElement("tr"), b = el("button", "Copy Resume"), td = el("td");
  const name = el("td", r.name || "(unnamed)", r.named ? "" : "none");
  if (!r.named) name.title = "No session name; showing the first prompt if there is one";
  b.title = r.resume;
  b.onclick = async () => { await navigator.clipboard.writeText(r.resume);
    b.textContent = "Copied"; setTimeout(() => b.textContent = "Copy Resume", 1200); };
  td.append(b);
  tr.append(name, el("td", when(r.last), "dim"), el("td", r.id, "id"), td);
  return tr;
}
function card(path, list, total, searching) {
  const d = el("details"), s = el("summary"), t = el("table"), head = el("tr");
  d.open = searching || !closed.has(path);
  s.append(el("h2", list[0].project),
    el("span", list.length === total ? `${total} session${total > 1 ? "s" : ""}` : `${list.length} of ${total} sessions`, "dim"),
    el("span", path, "dim path"), el("span", "Last active " + when(projects.get(path)[0].last), "dim when"));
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
</script></body></html>"""


class Handler(BaseHTTPRequestHandler):
    server_version = "claude-sessions"

    def do_GET(self):
        # Refuse other host names so a website cannot read this page via DNS rebinding.
        if self.headers.get("Host") not in (f"localhost:{PORT}", f"127.0.0.1:{PORT}"):
            return self.send_error(403)
        kind = "text/html; charset=utf-8"
        if self.path == "/ping":
            body = b"claude-sessions"
        elif self.path == "/":
            body = PAGE.replace("__DATA__", json.dumps(sessions()).replace("<", "\\u003c")).encode()
        elif self.path == "/icon.svg":
            body, kind = ICON_SVG.encode(), "image/svg+xml"
        else:
            return self.send_error(404)
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def already_running():
    try:
        return urllib.request.urlopen(URL + "ping", timeout=2).read() == b"claude-sessions"
    except OSError:
        return False


def server_pids():
    """This user's running claude-sessions servers on PORT."""
    found = []
    for pid in filter(str.isdigit, os.listdir("/proc")):
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                args = f.read().decode(errors="replace").split("\0")
            with open(f"/proc/{pid}/environ", "rb") as f:
                env = dict(v.split("=", 1) for v in f.read().decode(errors="replace").split("\0") if "=" in v)
        except OSError:
            continue  # gone, or another user's process
        if (int(pid) != os.getpid() and len(args) > 1
                and os.path.basename(args[0]).startswith("python")
                and os.path.basename(args[1]) in ("claude-sessions", "claude-sessions.py")
                and env.get("CLAUDE_SESSIONS_PORT", "7337") == str(PORT)):
            found.append(int(pid))
    return found


def stop():
    pids = server_pids()
    for pid in pids:
        os.kill(pid, signal.SIGTERM)
    for _ in range(30):
        if not already_running():
            break
        time.sleep(0.1)
    print("Stopped." if pids else "It was not running.")


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as f:
        f.write(text)
    print(f"Added {path}")


def remove(path):
    if os.path.exists(path):
        os.remove(path)
        print(f"Removed {path}")


def desktop_entry(option=""):
    return ("[Desktop Entry]\nType=Application\nName=Claude Sessions\n"
            "Comment=See every Claude Code session on this machine\n"
            f'Exec=python3 "{SCRIPT}"{option}\nIcon={ICON}\n'
            "Terminal=false\nStartupNotify=false\nCategories=Development;\n")


def install():
    if os.path.realpath(__file__) != os.path.realpath(SCRIPT):
        os.makedirs(os.path.dirname(SCRIPT), exist_ok=True)
        shutil.copyfile(__file__, SCRIPT)
        print(f"Added {SCRIPT}")
    os.chmod(SCRIPT, 0o755)
    write(ICON, ICON_SVG)
    write(LAUNCHER, desktop_entry())


def autostart():
    install()
    write(AUTOSTART, desktop_entry(" --no-open"))


def uninstall():
    stop()
    for path in (AUTOSTART, LAUNCHER, ICON, SCRIPT):
        remove(path)


def serve(open_browser):
    if already_running():
        if open_browser:
            webbrowser.open(URL)
        return
    try:
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError as e:
        sys.exit(f"Cannot use port {PORT} ({e}). Set CLAUDE_SESSIONS_PORT to another port.")
    print(f"Claude Sessions: {URL} (Ctrl+C to stop)", flush=True)
    if open_browser:
        webbrowser.open(URL)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


def main():
    commands = {"": lambda: serve(True), "--no-open": lambda: serve(False), "--stop": stop,
                "--install": install, "--autostart": autostart,
                "--no-autostart": lambda: remove(AUTOSTART), "--uninstall": uninstall}
    option = " ".join(sys.argv[1:])
    if option not in commands:
        sys.exit(__doc__.strip())
    commands[option]()


if __name__ == "__main__":
    main()
