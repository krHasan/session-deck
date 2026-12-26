"""Install, run, stop and uninstall the tool for real, in a throwaway home folder."""
import http.client, json, os, pathlib, plistlib, re, shlex, subprocess, sys, tempfile, time, traceback
from unit import ID, fake_agy, gemini_home

PORT = int(os.environ.get("SESSION_DECK_PORT", "7337"))
NAME, TITLE = "session-deck", "SessionDeck"
WINDOWS, MAC = os.name == "nt", sys.platform == "darwin"
SOURCE = pathlib.Path(__file__).resolve().parent.parent / (NAME + ".py")


def report(kind, error, trace):
    """Also show the failure on the GitHub run page, which needs no login."""
    text = "".join(traceback.format_exception(kind, error, trace)) + (getattr(error, "output", None) or "")
    print(text, file=sys.stderr)
    if os.environ.get("GITHUB_ACTIONS"):
        text = text[-3500:].encode("ascii", "backslashreplace").decode()
        print("::error::" + text.replace("%", "%25").replace("\r", "").replace("\n", "%0A"), flush=True)


sys.excepthook = report


def post(path, body, **headers):
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    try:
        connection.request("POST", path, body, {k.replace("_", "-"): v for k, v in headers.items()})
        return connection.getresponse().status
    finally:
        connection.close()


def get(path, host=None):
    connection = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    try:
        connection.request("GET", path, headers={"Host": host} if host else {})
        response = connection.getresponse()
        return response.status, response.read().decode()
    except OSError:
        return 0, ""
    finally:
        connection.close()


def wait(running):
    for _ in range(150):
        if (get("/ping")[0] == 200) == running:
            return
        time.sleep(0.1)
    raise AssertionError(f"server should be {'running' if running else 'stopped'}")


assert get("/ping")[0] == 0, f"port {PORT} is already in use"
with tempfile.TemporaryDirectory(prefix="home with space ", ignore_cleanup_errors=True) as folder:
    home = pathlib.Path(folder).resolve()
    roaming = home / "AppData" / "Roaming"
    env = {**os.environ, "HOME": str(home), "USERPROFILE": str(home), "APPDATA": str(roaming)}
    env = {k: v for k, v in env.items() if k != "CLAUDE_CONFIG_DIR"}
    # Fake programs first, and the real ones out of reach: they must never run here.
    programs = fake_agy(home).parent
    fake_claude = programs / ("claude.cmd" if WINDOWS else "claude")
    fake_claude.write_text("@exit /b 0\r\n" if WINDOWS else "#!/bin/sh\nexit 0\n")
    fake_claude.chmod(0o755)
    real = lambda p: any((pathlib.Path(p) / (n + e)).exists() for n in ("claude", "agy") for e in ("", ".exe", ".cmd"))
    env["PATH"] = os.pathsep.join([str(programs)] + [p for p in env["PATH"].split(os.pathsep) if p and not real(p)])
    env["SHELL"] = "/bin/sh"
    # What Windows sets when PowerShell is opened normally, not from PowerShell 7.
    powershell_env = {k: v for k, v in env.items() if k.upper() != "PSMODULEPATH"}
    if not WINDOWS:
        env["BROWSER"] = "true"  # do not open a real browser
    project = home / "it's my project"
    log = home / ".claude" / "projects" / "p" / "abc-123.jsonl"
    project.mkdir()
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"type": "user", "cwd": str(project), "timestamp": "2026-01-01T00:00:00Z",
                               "message": {"content": "hello"}}) + "\n", encoding="utf-8")

    gemini_home(home, [{"conversation_id": ID, "title": "Fix login", "workspace_uris": json.dumps([project.as_uri()])}])

    def run(*command):
        print(">", *command, flush=True)
        # A file, not a pipe: the background server would keep a pipe open.
        with open(home / "output.txt", "w+", encoding="utf-8", errors="replace") as out:
            code = subprocess.run([str(c) for c in command], env=env, stdout=out,
                                  stderr=subprocess.STDOUT, timeout=120).returncode
            out.seek(0)
            text = out.read()
        print(text, flush=True)
        if code:
            raise subprocess.CalledProcessError(code, command, text)

    command = home / ".local" / "bin" / (NAME + (".cmd" if WINDOWS else ""))
    menu = roaming / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    if WINDOWS:
        launcher, login = menu / (TITLE + ".lnk"), menu / "Startup" / (TITLE + ".lnk")
    elif MAC:
        launcher = home / "Applications" / (TITLE + ".app")
        login = home / "Library" / "LaunchAgents" / f"io.github.krhasan.{NAME}.plist"
    else:
        launcher = home / ".local/share/applications" / (NAME + ".desktop")
        login = home / ".config/autostart" / (NAME + ".desktop")

    def click(path):
        """Do what the system does when the user opens this launcher."""
        print("click", path, flush=True)
        if WINDOWS:
            subprocess.run(["powershell", "-NoProfile", "-Command", "Start-Process -FilePath $env:LNK"],
                           env={**powershell_env, "LNK": str(path)}, check=True, timeout=120)
        elif path.suffix == ".app":
            subprocess.run(["open", str(path)], check=True, timeout=120)
        elif MAC:
            subprocess.Popen(plistlib.loads(path.read_bytes())["ProgramArguments"], env=env)
        else:
            line = re.search(r"^Exec=(.*)$", path.read_text(), re.M).group(1)
            (subprocess.Popen if path == login else subprocess.run)(shlex.split(line), env=env)

    run(sys.executable, SOURCE, "--install")
    assert launcher.exists()
    # A failure must reach the caller, also through the Windows .cmd file.
    assert subprocess.run([str(command), "--wrong"], env=env, stderr=subprocess.DEVNULL, timeout=120).returncode == 1

    run(command, "--no-open")
    wait(True)
    page = lambda: json.loads(re.search(r"^load\((.*)\);$", get("/")[1], re.M).group(1))
    rows = lambda: page()["claude"]
    assert [r["name"] for r in rows()] == ["hello"], rows()
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "custom-title", "customTitle": "নতুন নাম"}, ensure_ascii=False) + "\n")
    row = rows()[0]
    assert row["name"] == "নতুন নাম" and row["project"] == project.name, row
    # What the page asks for when its tab gets focus.
    assert json.loads(get("/sessions")[1]) == page()
    assert [(r["id"], r["name"]) for r in page()["gemini"]] == [(ID, "Fix login")], page()
    for path in ("/", "/sessions", "/settings"):
        assert get(path, host="evil.example")[0] == 403, path

    # The copied command must really change to the project folder.
    where = "if ((Get-Location).Path -ne $env:EXPECTED) { exit 1 }" if WINDOWS else 'test "$(pwd -P)" = "$EXPECTED"'
    copied = row["resume"].replace("claude --resume abc-123", where)
    assert copied != row["resume"], row
    shell = ["powershell", "-NoProfile", "-Command"] if WINDOWS else ["sh", "-c"]
    subprocess.run(shell + [copied], env={**powershell_env, "EXPECTED": str(project)}, check=True, timeout=120)

    # New session: refused from other websites, for folders not in the list and without a name.
    # It is not started here: that would open a real terminal window.
    new = lambda path, name: json.dumps({"path": str(path), "name": name})
    assert post("/new", new(project, "x")) == 403
    assert post("/new", new(project, "x"), X_Requested_With=NAME, Host="evil.example") == 403
    for path in (home, project / "..", "p", ""):
        assert post("/new", new(path, "x"), X_Requested_With=NAME) == 404, path
    for body in ("", "{", "[]", new(project, ""), new(project, " \n\t ")):
        assert post("/new", body, X_Requested_With=NAME) == 400, body

    # Resuming and deleting: refused from other websites, for unknown sessions and for open ones.
    # A successful resume is not tried: that would open a real terminal window.
    claude = home / ".claude"
    extra = [log.with_suffix(""), claude / "file-history" / "abc-123", claude / "session-env" / "abc-123"]
    for folder in extra:
        folder.mkdir(parents=True)
        (folder / "file").write_text("x")
    other = log.with_name("keep-me.jsonl")
    other.write_text(log.read_text(encoding="utf-8"), encoding="utf-8")
    opened = claude / "sessions" / "1.json"
    opened.parent.mkdir()
    opened.write_text(json.dumps({"pid": os.getpid(), "sessionId": "abc-123"}))
    for action in ("/resume", "/delete"):
        assert post(action, "p/abc-123") == 403
        assert post(action, "p/abc-123", X_Requested_With=NAME, Host="evil.example") == 403
        for wrong in ("", "p/", "p/nope", "../p/abc-123", "p/../../projects/p/abc-123"):
            assert post(action, wrong, X_Requested_With=NAME) == 404, (action, wrong)
        assert post(action, "p/abc-123", X_Requested_With=NAME) == 409, action
    assert log.exists() and all(f.exists() for f in extra)
    finished = subprocess.Popen([sys.executable, "-c", ""])
    finished.wait()
    opened.write_text(json.dumps({"pid": finished.pid, "sessionId": "abc-123"}))  # closed session
    assert post("/delete", "p/abc-123", X_Requested_With=NAME) == 200
    assert not log.exists() and not any(f.exists() for f in extra)
    assert [r["id"] for r in rows()] == ["keep-me"]

    # Gemini and settings: refused from other websites, and one tool never touches the other's sessions.
    conversation = home / ".gemini" / "antigravity-cli" / "conversations" / (ID + ".db")
    setting = json.dumps({"tool": "claude", "setting": "model", "value": "claude-opus-5-6"})
    for path, body in (("/gemini/delete", ID), ("/gemini/resume", ID), ("/gemini/new", str(project)),
                       ("/settings", setting)):
        assert post(path, body) == 403, path
        assert post(path, body, X_Requested_With=NAME, Host="evil.example") == 403, path
        assert post(path, "", X_Requested_With=NAME) in (400, 404), path
    assert not (claude / "settings.json").exists()
    assert post("/gemini/delete", "p/keep-me", X_Requested_With=NAME) == 404
    assert post("/delete", ID, X_Requested_With=NAME) == 404
    assert conversation.exists() and other.exists()
    assert post("/gemini/delete", ID, X_Requested_With=NAME) == 200
    assert not conversation.exists() and page()["gemini"] == []
    assert post("/settings", setting, X_Requested_With=NAME) == 200
    assert json.loads((claude / "settings.json").read_text(encoding="utf-8")) == {"model": "claude-opus-5-6"}
    assert json.loads(get("/settings")[1])["claude"]["model"] == "claude-opus-5-6"
    # A tool that is no longer installed is left out.
    for program in programs.glob("agy*"):
        program.unlink()
    assert list(page()) == list(json.loads(get("/sessions")[1])) == ["claude"]

    run(command, "--stop")
    wait(False)
    click(launcher)
    wait(True)
    run(command, "--stop")
    wait(False)

    run(command, "--autostart")
    click(login)
    wait(True)
    run(command, "--no-autostart")
    assert not login.exists()

    run(command, "--uninstall")
    wait(False)
    left = [p for p in home.rglob("*") if NAME in p.name or TITLE in p.name]
    assert not left, left
print("All checks passed on", sys.platform)
