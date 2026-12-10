"""Install, run, stop and uninstall the tool for real, in a throwaway home folder."""
import http.client, json, os, pathlib, plistlib, re, shlex, subprocess, sys, tempfile, time

PORT = int(os.environ.get("SEARCH_CLAUDE_SESSIONS_PORT", "7337"))
NAME, TITLE = "search-claude-sessions", "Search Claude Sessions"
WINDOWS, MAC = os.name == "nt", sys.platform == "darwin"
SOURCE = pathlib.Path(__file__).resolve().parent.parent / (NAME + ".py")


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
    env.pop("CLAUDE_CONFIG_DIR", None)
    if not WINDOWS:
        env["BROWSER"] = "true"  # do not open a real browser
    project = home / "it's my project"
    log = home / ".claude" / "projects" / "p" / "abc-123.jsonl"
    project.mkdir()
    log.parent.mkdir(parents=True)
    log.write_text(json.dumps({"type": "user", "cwd": str(project), "timestamp": "2026-01-01T00:00:00Z",
                               "message": {"content": "hello"}}) + "\n", encoding="utf-8")

    def run(*command):
        print(">", *command, flush=True)
        subprocess.run([str(c) for c in command], env=env, check=True, timeout=120)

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
                           env={**env, "LNK": str(path)}, check=True, timeout=120)
        elif path.suffix == ".app":
            subprocess.run(["open", str(path)], check=True, timeout=120)
        elif MAC:
            subprocess.Popen(plistlib.loads(path.read_bytes())["ProgramArguments"], env=env)
        else:
            line = re.search(r"^Exec=(.*)$", path.read_text(), re.M).group(1)
            (subprocess.Popen if path == login else subprocess.run)(shlex.split(line), env=env)

    run(sys.executable, SOURCE, "--install")
    assert launcher.exists()

    run(command, "--no-open")
    wait(True)
    rows = lambda: json.loads(re.search(r"^const rows = (.*);$", get("/")[1], re.M).group(1))
    assert [r["name"] for r in rows()] == ["hello"], rows()
    with log.open("a", encoding="utf-8") as f:
        f.write(json.dumps({"type": "custom-title", "customTitle": "নতুন নাম"}, ensure_ascii=False) + "\n")
    row = rows()[0]
    assert row["name"] == "নতুন নাম" and row["project"] == project.name, row
    assert get("/", host="evil.example")[0] == 403

    # The copied command must really change to the project folder.
    where = "(Get-Location).Path" if WINDOWS else "pwd -P"
    copied = row["resume"].replace("claude --resume abc-123", where)
    assert copied != row["resume"], row
    shell = ["powershell", "-NoProfile", "-Command"] if WINDOWS else ["sh", "-c"]
    result = subprocess.run(shell + [copied], stdout=subprocess.PIPE, check=True, timeout=120)
    assert os.path.samefile(result.stdout.decode(errors="replace").strip(), project), result.stdout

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
