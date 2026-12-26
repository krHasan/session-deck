"""Test the functions of the tool one by one, in a throwaway home folder with fake programs."""
import contextlib, importlib.util, json, os, pathlib, shutil, sqlite3, sys, tempfile, threading, time, unittest
from unittest import mock

SOURCE = pathlib.Path(__file__).resolve().parent.parent / "session-deck.py"
WINDOWS = os.name == "nt"


def load(home):
    """The tool as a fresh module that sees this folder as the home folder."""
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_CONFIG_DIR"}
    with mock.patch.dict(os.environ, {**env, "HOME": str(home), "USERPROFILE": str(home)}, clear=True):
        spec = importlib.util.spec_from_file_location("session_deck", str(SOURCE))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return module


def executable(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    path.chmod(0o755)
    return path


def gemini_home(home, rows, columns=None):
    """Fake Antigravity CLI data. Each row is a dict of columns; "file": False leaves out its .db file."""
    columns = columns or ("conversation_id", "title", "preview", "last_modified_time", "workspace_uris",
                          "parent_conversation_id")
    folder = home / ".gemini" / "antigravity-cli"
    (folder / "conversations").mkdir(parents=True, exist_ok=True)
    database = folder / "conversation_summaries.db"
    with contextlib.closing(sqlite3.connect(str(database))) as db:
        db.execute("PRAGMA journal_mode=WAL")  # what Antigravity uses
        db.execute("CREATE TABLE conversation_summaries (%s)" % ", ".join(columns))
        for row in rows:
            db.execute("INSERT INTO conversation_summaries VALUES (%s)" % ", ".join("?" * len(columns)),
                       [row.get(c, "") for c in columns])
            if row.get("file", True):
                (folder / "conversations" / (row["conversation_id"] + ".db")).write_bytes(b"")
        db.commit()
    return database


def fake_agy(home):
    """An agy that logs its arguments and does what the file agy-mode says. Returns its path."""
    script = home / "agy.py"
    script.write_text("""
import json, os, pathlib, sys, time
home, args = pathlib.Path(__file__).parent, sys.argv[1:]
with open(str(home / "agy-calls"), "a", encoding="utf-8") as f:
    f.write(json.dumps(args) + "\\n")
mode = home / "agy-mode"
mode = mode.read_text(encoding="utf-8") if mode.exists() else "ok"
if mode == "hang":
    time.sleep(60)
plugins = home / "agy-plugins"
if args[:1] == ["plugin"]:
    print("a warning", file=sys.stderr)
    found = json.loads(plugins.read_text(encoding="utf-8")) if plugins.exists() else []
    if args[1:] == ["list", "--json"]:
        print("not JSON" if mode == "broken" else json.dumps(found))
    elif mode == "ok":
        for p in found:
            p["enabled"] = args[1] == "enable" if args[2] in (p["name"], p["name"] + "@" + p["source"]) else p["enabled"]
        plugins.write_text(json.dumps(found), encoding="utf-8")
    else:
        print(mode)
elif mode != "ok":
    print(mode)
if args[:2] == ["conversations", "clean"] and mode == "ok":
    os.remove(str(home / ".gemini" / "antigravity-cli" / "conversations" / (args[2] + ".db")))
""", encoding="utf-8")
    if WINDOWS:
        return executable(home / "programs" / "agy.cmd", f'@"{sys.executable}" "{script}" %*\r\n')
    return executable(home / "programs" / "agy", f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n')


class Base(unittest.TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp(prefix="home with space ")
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)  # Windows keeps files that are in use
        self.home = pathlib.Path(folder).resolve()
        (self.home / "empty").mkdir()
        self.deck = load(self.home)
        # The real claude and agy must never be found, and so never run.
        self.set_env(PATH=str(self.home / "empty"), SHELL="/bin/sh")
        if hasattr(self.deck, "PROGRAM_FOLDERS"):
            self.deck.PROGRAM_FOLDERS[:] = []

    def set_env(self, **values):
        patch = mock.patch.dict(os.environ, values)
        patch.start()
        self.addCleanup(patch.stop)

    def fake(self, name, folder="programs"):
        if WINDOWS:
            return executable(self.home / folder / (name + ".cmd"), "@exit /b 0\r\n")
        return executable(self.home / folder / name, "#!/bin/sh\nexit 0\n")


class Programs(Base):
    def same(self, found, expected):
        self.assertEqual(os.path.normcase(found or ""), os.path.normcase(str(expected)))

    def test_missing(self):
        self.assertEqual(self.deck.installed(), [])

    def test_path_first_then_folders(self):
        usual = self.fake("claude", "usual")
        self.deck.PROGRAM_FOLDERS.append(str(usual.parent))
        self.same(self.deck.find_program("claude"), usual)
        self.assertEqual(self.deck.installed(), ["claude"])
        on_path = self.fake("claude", "on path")
        self.set_env(PATH=str(on_path.parent))
        self.deck.FOUND.clear()
        self.same(self.deck.find_program("claude"), on_path)

    def test_gemini_is_agy(self):
        self.set_env(PATH=str(self.fake("agy").parent))
        self.assertEqual(self.deck.installed(), ["gemini"])

    def test_removed_program_is_forgotten(self):
        program = self.fake("claude")
        self.set_env(PATH=str(program.parent))
        self.same(self.deck.find_program("claude"), program)
        program.unlink()
        self.assertIsNone(self.deck.find_program("claude"))

    @unittest.skipIf(WINDOWS, "no login shell on Windows")
    def test_noisy_shell_with_alias(self):
        program = self.fake("claude")
        shell = executable(self.home / "shell", f"""#!/bin/sh
echo "Welcome!"
PATH="{program.parent}:/usr/bin:/bin"; export PATH
alias claude="echo wrong"
eval "$2"
echo "Bye!"
""")
        self.set_env(SHELL=str(shell))
        self.assertIsNone(self.deck.find_program("claude"))
        self.same(self.deck.find_program("claude", ask_shell=True), program)

    @unittest.skipIf(WINDOWS, "no login shell on Windows")
    def test_slow_shell(self):
        # The child would keep the output open if only the shell itself were stopped.
        self.set_env(SHELL=str(executable(self.home / "shell", "#!/bin/sh\n/bin/sleep 60\n")))
        self.deck.SHELL_TIMEOUT = 0.5
        begin = time.time()
        self.assertIsNone(self.deck.find_program("claude", ask_shell=True))
        self.assertLess(time.time() - begin, 5)

    @unittest.skipIf(WINDOWS, "no login shell on Windows")
    def test_shell_that_starts_background_programs(self):
        # They keep the shell's output open after the shell itself has ended.
        program = self.fake("claude")
        for background in ("/bin/sleep 15 &", "setsid /bin/sleep 15 &" if shutil.which("setsid", path="/usr/bin:/bin")
                           else "/bin/sleep 15 &"):
            with self.subTest(background=background):
                self.deck.FOUND.clear()
                self.set_env(SHELL=str(executable(self.home / "shell", f"""#!/bin/sh
PATH="{program.parent}:/usr/bin:/bin"; export PATH
{background}
eval "$2"
""")))
                begin = time.time()
                self.same(self.deck.find_program("claude", ask_shell=True), program)
                self.assertLess(time.time() - begin, 3)

    def test_missing_program_opens_no_terminal(self):
        project = self.home / "project"
        log = self.home / ".claude" / "projects" / "p" / "abc.jsonl"
        project.mkdir()
        log.parent.mkdir(parents=True)
        log.write_text(json.dumps({"cwd": str(project)}) + "\n", encoding="utf-8")
        self.deck.open_terminal = lambda *args: self.fail("a terminal was opened")
        missing = (404, "Claude Code was not found on this computer.")
        self.assertEqual(self.deck.resume_session("p/abc"), missing)
        body = json.dumps({"path": str(project), "name": "x"})
        self.assertEqual(self.deck.new_session(body), missing)


ID = "d6f26986-a1e0-4fd2-ba03-1be393a416c0"
OTHER = "f66ebec7-3a9a-41c3-a15d-48f4a4fa87c5"


class Gemini(Base):
    def rows(self, *rows, **options):
        self.database = gemini_home(self.home, [{"conversation_id": ID, **row} for row in rows], **options)
        return self.deck.gemini_sessions()

    def test_row(self):
        uri, folder = "file:///tmp/my%20project/%E0%A6%95", "/tmp/my project/\u0995"
        if WINDOWS:
            uri, folder = "file:///c:/my%20project/%E0%A6%95", "c:\\my project\\\u0995"
        row, = self.rows({"title": "Fix login", "workspace_uris": json.dumps([uri]),
                          "last_modified_time": "2026-12-09 18:45:51.511162049+00:00"})
        self.assertEqual((row["id"], row["key"]), (ID, ID))
        self.assertEqual((row["name"], row["named"], row["last"]), ("Fix login", True, 1796841951000))
        self.assertEqual(os.path.normcase(row["path"]), os.path.normcase(folder))
        self.assertEqual(row["project"], "\u0995")
        self.assertIn("agy --conversation " + ID, row["resume"])

    def test_time_with_offset(self):
        self.assertEqual(self.rows({"last_modified_time": "2026-12-10 00:45:51+06:00"})[0]["last"], 1796841951000)

    def test_preview_is_the_fallback_name(self):
        row, = self.rows({"preview": "hello"})
        self.assertEqual((row["name"], row["named"]), ("hello", False))

    def test_empty_values(self):
        for uris in ("", "x", "[]", "{}", "[1]", '["https://example.com/a"]', None):
            with self.subTest(uris=uris):
                row, = self.rows({"last_modified_time": "0001-01-01 00:00:00+00:00", "workspace_uris": uris})
                self.database.unlink()
                file = self.database.parent / "conversations" / (ID + ".db")
                self.assertEqual((row["name"], row["path"], row["project"]), ("", "", "Unknown folder"))
                self.assertAlmostEqual(row["last"], file.stat().st_mtime * 1000, delta=5)

    def test_file_without_summary_is_listed(self):
        self.rows({})
        (self.database.parent / "conversations" / (OTHER + ".db")).write_bytes(b"")
        self.assertEqual({r["id"] for r in self.deck.gemini_sessions()}, {ID, OTHER})

    def test_summary_without_file_is_not_listed(self):
        self.assertEqual(self.rows({"file": False}), [])

    def test_subagent_is_not_listed(self):
        self.assertEqual(self.rows({"parent_conversation_id": OTHER}), [])

    def test_bad_file_names_are_ignored(self):
        self.rows({})
        for name in ("--yes.db", "abc.db", ID + "x.db"):
            (self.database.parent / "conversations" / name).write_bytes(b"")
        self.assertEqual(list(self.deck.gemini_files()), [ID])

    def test_reading_leaves_no_files(self):
        self.rows({"title": "x"})
        before = sorted(self.home.rglob("*"))
        self.assertFalse([p for p in before if p.name.endswith(("-wal", "-shm"))])
        self.assertEqual(self.deck.gemini_sessions()[0]["name"], "x")
        self.assertEqual(sorted(self.home.rglob("*")), before)

    def test_unsaved_wal_is_read(self):
        self.rows({"title": "old"})
        with contextlib.closing(sqlite3.connect(str(self.database))) as writer:
            writer.execute("UPDATE conversation_summaries SET title = 'new'")
            writer.commit()
            self.assertEqual(self.deck.gemini_sessions()[0]["name"], "new")

    def test_broken_database(self):
        self.rows({"title": "x"})
        self.database.write_bytes(b"junk" * 1000)
        self.assertEqual(self.deck.gemini_sessions()[0]["name"], "x")

    def test_missing_columns(self):
        row, = self.rows({"title": "x"}, columns=("conversation_id", "title"))
        self.assertEqual((row["name"], row["path"]), ("x", ""))

    def test_no_folder(self):
        self.assertEqual(self.deck.gemini_sessions(), [])


class GeminiActions(Base):
    def setUp(self):
        super().setUp()
        self.project = self.home / "it's my project"
        self.project.mkdir()
        gemini_home(self.home, [{"conversation_id": ID, "workspace_uris": json.dumps([self.project.as_uri()])}])
        self.agy = fake_agy(self.home)
        self.set_env(PATH=str(self.agy.parent))
        self.terminals = []
        self.deck.open_terminal = lambda *args: self.terminals.append(args) or (200, "Opened.")

    def mode(self, text):
        (self.home / "agy-mode").write_text(text, encoding="utf-8")

    def calls(self):
        log = self.home / "agy-calls"
        return [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()] if log.exists() else []

    def opened(self, *args):
        (folder, program, given), = self.terminals
        self.assertEqual([os.path.normcase(folder), os.path.normcase(program), given],
                         [os.path.normcase(str(self.project)), os.path.normcase(str(self.agy)), list(args)])

    def test_delete(self):
        self.assertEqual(self.deck.delete_gemini(ID), (200, "Deleted."))
        self.assertEqual(self.calls(), [["conversations", "clean", ID, "--yes"]])

    def test_delete_refused_when_active(self):
        self.mode(ID + "  704.0 KB  2026-12-10 00:45  active  Fix login")
        self.assertEqual(self.deck.delete_gemini(ID), (
            409, "This session was not deleted. It may be open in Antigravity; close it there first."))

    def test_delete_failed_for_another_reason(self):
        self.mode("Checking...\nError: not signed in\n")
        self.assertEqual(self.deck.delete_gemini(ID), (
            500, "This session was not deleted. Antigravity CLI says: Error: not signed in"))

    def test_only_listed_sessions(self):
        for wrong in ("", "--older-than", ID[:8], ID + " x", "../" + ID, OTHER):
            for action in (self.deck.delete_gemini, self.deck.resume_gemini):
                self.assertEqual(action(wrong)[0], 404, wrong)
        self.assertEqual((self.calls(), self.terminals), ([], []))

    def test_resume(self):
        self.assertEqual(self.deck.resume_gemini(ID)[0], 200)
        self.opened("--conversation", ID)

    def test_resume_active(self):
        line = ID + "  704.0 KB  2026-12-10 00:45  %s  %s"
        self.mode(line % ("active", "Fix login"))
        self.assertEqual(self.deck.resume_gemini(ID)[0], 409)
        self.assertEqual(self.terminals, [])
        self.mode(line % ("idle  ", "active  users"))
        self.assertEqual(self.deck.resume_gemini(ID)[0], 200)

    def test_resume_unreadable_list(self):
        self.mode("???")
        self.assertEqual(self.deck.resume_gemini(ID)[0], 200)

    def test_resume_without_folder(self):
        self.project.rmdir()
        self.assertEqual(self.deck.resume_gemini(ID)[0], 404)

    def test_new(self):
        listed = self.deck.gemini_sessions()[0]["path"]
        self.assertEqual(self.deck.new_gemini(listed)[0], 200)
        self.opened()
        for wrong in ("", str(self.home), listed + "/.."):
            self.assertEqual(self.deck.new_gemini(wrong)[0], 404, wrong)

    def test_hang(self):
        self.mode("hang")
        self.deck.AGY_TIMEOUT = 0.5
        begin = time.time()
        status, message = self.deck.delete_gemini(ID)
        self.assertEqual(status, 500)
        self.assertIn("did not answer", message)
        self.assertLess(time.time() - begin, 10)

    def test_not_installed(self):
        self.agy.unlink()
        missing = (404, "Antigravity CLI was not found on this computer.")
        listed = self.deck.gemini_sessions()[0]["path"]
        for result in (self.deck.delete_gemini(ID), self.deck.resume_gemini(ID), self.deck.new_gemini(listed)):
            self.assertEqual(result, missing)


SAVED = "Saved. New sessions will use it."
BROKEN = "Your settings file could not be read, so nothing was changed."


class Settings(Base):
    def setUp(self):
        super().setUp()
        self.set_env(PATH=os.pathsep.join([str(self.fake("claude").parent), str(self.fake("agy").parent)]))
        self.start = {"cleanupPeriodDays": 3650, "permissions": {"ask": ["Bash(rm:*)"]}, "note": "\u09a8\u09be\u09ae",
                      "modelSettings": {"claude-opus-5-5": {"effortLevel": "high", "maxEffortLevel": "xhigh"}},
                      "hooks": {"Stop": []}}
        self.path = self.home / ".claude" / "settings.json"
        self.path.parent.mkdir()
        self.write(self.start)

    def write(self, value):
        self.path.write_text(json.dumps(value), encoding="utf-8")

    def read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def save(self, tool, setting, value, **more):
        return self.deck.save_setting(json.dumps({"tool": tool, "setting": setting, "value": value, **more}))

    def effort(self, model, value):
        return self.save("claude", "effort", value, model=model)

    def test_lists_are_well_formed(self):
        models = {m[0]: m for m in self.deck.CLAUDE_MODELS}
        self.assertEqual(len(models), len(self.deck.CLAUDE_MODELS))
        for sid, name, default, levels, current in self.deck.CLAUDE_MODELS:
            self.assertRegex(sid, r"^claude-[a-z]+-[0-9-]+$")
            self.assertTrue(name)
            self.assertLessEqual(set(levels), set(self.deck.EFFORTS))
            self.assertIn(default, levels or ("",))
            self.assertIsInstance(current, bool)
        for sid in ("claude-opus-4-6", "claude-sonnet-4-6"):
            self.assertNotIn("xhigh", models[sid][3])
        self.assertEqual(models["claude-haiku-4-5-20251001"][3], ())
        names = [name for name, levels in self.deck.GEMINI_MODELS]
        self.assertEqual(len(set(names)), len(names))
        for name, levels in self.deck.GEMINI_MODELS:
            self.assertLessEqual(set(levels), {"Low", "Medium", "High", "XHigh"})

    def test_model_and_effort(self):
        self.assertEqual(self.save("claude", "model", "claude-opus-5-6"), (200, SAVED))
        self.assertEqual(self.effort("claude-opus-5-6", "xhigh"), (200, SAVED))
        expected = json.loads(json.dumps(self.start))
        expected["modelSettings"]["claude-opus-5-6"] = {"effortLevel": "xhigh"}
        expected["model"] = "claude-opus-5-6"
        self.assertEqual(self.read(), expected)
        self.assertEqual(list(self.read()), [*self.start, "model"])
        self.assertIn("\u09a8\u09be\u09ae", self.path.read_text(encoding="utf-8"))
        shown = self.deck.all_settings()["claude"]
        self.assertEqual(shown["model"], "claude-opus-5-6")
        self.assertEqual(shown["efforts"], {"claude-opus-5-5": "high", "claude-opus-5-6": "xhigh"})

    def test_default_removes_only_its_own_field(self):
        self.effort("claude-opus-5-5", "")
        self.assertEqual(self.read()["modelSettings"], {"claude-opus-5-5": {"maxEffortLevel": "xhigh"}})
        self.write({"model": "opus", "modelSettings": {"claude-opus-5-6": {"effortLevel": "low"}}})
        self.effort("claude-opus-5-6", "")
        self.save("claude", "model", "")
        self.assertEqual(self.read(), {})
        self.assertEqual(self.effort("claude-opus-5-6", "")[0], 200)  # already the default

    def test_refused(self):
        before = self.path.read_bytes()
        refused = [self.save("claude", "model", "claude-nope"), self.save("claude", "model", 5),
                   self.save("claude", "model", None), self.save("claude", "model", ["opus"]),
                   self.effort("claude-opus-5-6", "max"), self.effort("claude-opus-4-6", "xhigh"),
                   self.effort("claude-haiku-4-5-20251001", "low"), self.effort("claude-nope", "low"),
                   self.effort("", "low"), self.effort(["x"], "low"), self.save("claude", "effort", "low"),
                   self.save("claude", "hooks", "x"), self.save("x", "model", "claude-opus-5-6"),
                   self.save("gemini", "effort", "low", model="claude-opus-5-6"),
                   self.save("gemini", "model", "Gemini Carbon (XHigh)"), self.save("gemini", "model", "Gemini Carbon")]
        refused += [self.deck.save_setting(body) for body in ("", "[]", "{", "{}", "null")]
        self.assertEqual({status for status, message in refused}, {400})
        self.assertEqual(self.path.read_bytes(), before)
        self.assertFalse((self.home / ".gemini").exists())

    def test_unlisted_saved_model_is_accepted(self):
        self.write({"model": "opus", "modelSettings": {"my-model": {"effortLevel": "max"}, "odd": 5}})
        shown = self.deck.all_settings()["claude"]
        self.assertEqual((shown["model"], shown["efforts"]), ("opus", {"my-model": "max"}))
        self.assertEqual(self.save("claude", "model", "opus")[0], 200)
        self.assertEqual(self.effort("my-model", "low")[0], 200)
        self.assertEqual(self.read()["modelSettings"]["my-model"], {"effortLevel": "low"})
        self.assertEqual(self.effort("odd", "low"), (409, BROKEN))

    def test_unlisted_model_can_be_chosen_again(self):
        self.write({"model": "opus"})
        self.deck.all_settings()  # the page was opened
        self.assertEqual(self.save("claude", "model", "claude-opus-5-6")[0], 200)
        self.assertEqual(self.save("claude", "model", "opus")[0], 200)
        self.assertEqual(self.read(), {"model": "opus"})
        self.assertEqual(self.save("gemini", "model", "opus")[0], 400)

    def test_saved_model_without_effort_is_shown(self):
        self.write({"modelSettings": {"my-model": {"maxEffortLevel": "high"}, "claude-opus-4-8": {}}})
        self.assertEqual(self.deck.all_settings()["claude"]["efforts"], {"my-model": "", "claude-opus-4-8": ""})

    def test_broken_file(self):
        for text in ("{ // comment\n}", "[]", "", '{"modelSettings": []}'):
            with self.subTest(text=text):
                self.path.write_text(text, encoding="utf-8")
                self.assertEqual(self.effort("claude-opus-5-6", "low"), (409, BROKEN))
                self.assertEqual(self.path.read_text(encoding="utf-8"), text)
                self.assertTrue(self.deck.all_settings()["claude"]["error"])

    def test_byte_order_mark(self):
        self.path.write_bytes(b"\xef\xbb\xbf" + self.path.read_bytes())
        self.assertEqual(self.deck.all_settings()["claude"]["efforts"], {"claude-opus-5-5": "high"})
        self.assertEqual(self.save("claude", "model", "claude-opus-5-6")[0], 200)
        self.assertEqual(self.read()["cleanupPeriodDays"], 3650)

    def test_missing_file(self):
        shutil.rmtree(str(self.path.parent))
        self.assertEqual(self.deck.all_settings()["claude"]["error"], "")
        self.assertEqual(self.save("claude", "model", "claude-opus-5-6")[0], 200)
        self.assertEqual(self.read(), {"model": "claude-opus-5-6"})
        if not WINDOWS:
            self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)

    @unittest.skipIf(WINDOWS, "needs symlinks")
    def test_symlink_and_mode(self):
        target = self.home / "dotfiles.json"
        self.path.rename(target)
        target.chmod(0o640)
        self.path.symlink_to(target)
        self.assertEqual(self.save("claude", "model", "claude-opus-5-6")[0], 200)
        self.assertTrue(self.path.is_symlink())
        self.assertEqual(json.loads(target.read_text(encoding="utf-8"))["model"], "claude-opus-5-6")
        self.assertEqual(target.stat().st_mode & 0o777, 0o640)

    def test_quick_changes(self):
        models = [m[0] for m in self.deck.CLAUDE_MODELS if m[3]][:8]
        threads = [threading.Thread(target=self.effort, args=(m, "low")) for m in models]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual({m: self.read()["modelSettings"].get(m, {}).get("effortLevel") for m in models},
                         {m: "low" for m in models})

    def test_failed_write(self):
        before = self.path.read_bytes()
        with mock.patch.object(self.deck.os, "replace", side_effect=OSError("disk full")):
            status, message = self.save("claude", "model", "claude-opus-5-6")
        self.assertEqual(status, 500)
        self.assertIn("disk full", message)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(os.listdir(str(self.path.parent)), ["settings.json"])

    def test_plugins(self):
        plugins = lambda: self.deck.all_settings()["claude"]["plugins"]
        self.assertEqual(plugins(), [])
        file = self.home / ".claude" / "plugins" / "installed_plugins.json"
        file.parent.mkdir()
        for junk in ("junk", "[]", '{"plugins": []}', '{"plugins": {"a@b": 5, "c@d": [5]}}'):
            file.write_text(junk, encoding="utf-8")
            self.assertEqual(plugins(), [], junk)
        file.write_text(json.dumps({"plugins": {
            "superpowers@official": [{"scope": "user", "version": "7.0.2"}],
            "vercel@official": [{"scope": "user", "version": "0.56.0"}],
            "mine@home": [{"scope": "project"}]}}), encoding="utf-8")
        self.write({"enabledPlugins": {"superpowers@official": True, "vercel@official": False}})
        self.assertEqual(plugins(), [
            {"key": "mine@home", "name": "mine", "version": "", "source": "home", "state": "project only"},
            {"key": "superpowers@official", "name": "superpowers", "version": "7.0.2", "source": "official", "state": "on"},
            {"key": "vercel@official", "name": "vercel", "version": "0.56.0", "source": "official", "state": "off"}])

    def test_turn_plugins_on_and_off(self):
        file = self.home / ".claude" / "plugins" / "installed_plugins.json"
        file.parent.mkdir()
        file.write_text(json.dumps({"plugins": {"a@m": [{"scope": "user"}], "b@m": [{"scope": "user"}],
                                                "mine@m": [{"scope": "project"}]}}), encoding="utf-8")
        self.write({**self.start, "enabledPlugins": {"a@m": True, "gone@m": True}})
        plugin = lambda key, value: self.save("claude", "plugin", value, plugin=key)
        saved = (200, "Saved. New sessions will use it. In an open one, type /reload-plugins.")
        self.assertEqual(plugin("a@m", "off"), saved)
        self.assertEqual(plugin("b@m", "on"), saved)
        self.assertEqual(self.read(), {**self.start, "enabledPlugins": {"a@m": False, "gone@m": True, "b@m": True}})
        before = self.path.read_bytes()
        # Not installed, installed for one project only, or not a plugin or value at all.
        for key, value in (("gone@m", "off"), ("mine@m", "on"), ("x@m", "on"), ("", "on"), (5, "on"),
                           ("a@m", ""), ("a@m", "yes"), ("a@m", True)):
            self.assertEqual(plugin(key, value)[0], 400, (key, value))
        self.assertEqual(self.save("claude", "plugin", "on")[0], 400)
        self.assertEqual(self.path.read_bytes(), before)
        self.write({"enabledPlugins": []})
        self.assertEqual(plugin("a@m", "on"), (409, BROKEN))
        self.write({})
        self.assertEqual(plugin("a@m", "on")[0], 200)
        self.assertEqual(self.read(), {"enabledPlugins": {"a@m": True}})

    def test_cleanup_days(self):
        days = lambda: self.deck.all_settings()["claude"]["days"]
        self.assertEqual(days(), 3650)
        self.assertEqual(self.save("claude", "days", "90"), (200, "Saved. It applies when Claude Code starts next."))
        self.assertEqual(self.read(), {**self.start, "cleanupPeriodDays": 90})
        before = self.path.read_bytes()
        for wrong in ("0", "-1", "1.5", "1e3", " 5", "x", "100000", "\u0665", 90, None):
            self.assertEqual(self.save("claude", "days", wrong)[0], 400, wrong)
        self.assertEqual(self.save("gemini", "days", "90")[0], 400)
        self.assertEqual(self.path.read_bytes(), before)
        self.assertEqual(self.save("claude", "days", "")[0], 200)
        self.assertNotIn("cleanupPeriodDays", self.read())
        self.assertIsNone(days())
        for odd in ("90", True, [], None):
            self.write({"cleanupPeriodDays": odd})
            self.assertIsNone(days(), odd)

    def test_gemini(self):
        path = self.home / ".gemini" / "antigravity-cli" / "settings.json"
        path.parent.mkdir(parents=True)
        path.write_text('{"model": "Old (Low)", "trustedWorkspaces": ["/a"]}', encoding="utf-8")
        shown = self.deck.all_settings()["gemini"]
        self.assertEqual((shown["model"], shown["error"]), ("Old (Low)", ""))
        for label in ("Old (Low)", "Gemini Helium (High)", "Orchestrator (Neon)"):
            self.assertEqual(self.save("gemini", "model", label), (200, SAVED))
            self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                             {"model": label, "trustedWorkspaces": ["/a"]})
        self.assertEqual(self.save("gemini", "model", "")[0], 200)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"trustedWorkspaces": ["/a"]})

    def test_only_installed_tools(self):
        self.assertEqual(set(self.deck.all_settings()), {"claude", "gemini", "claudeModels", "geminiModels"})
        self.set_env(PATH=str(self.home / "empty"))
        self.deck.FOUND.clear()
        self.assertEqual(set(self.deck.all_settings()), {"claudeModels", "geminiModels"})


class GeminiPlugins(Base):
    def setUp(self):
        super().setUp()
        self.set_env(PATH=str(fake_agy(self.home).parent))
        self.file = self.home / "agy-plugins"
        self.write([{"name": "firebase", "enabled": True, "version": "1.0.3", "source": "official", "path": "/x"},
                    {"name": "local", "enabled": False, "source": "antigravity"}])

    def write(self, plugins):
        self.file.write_text(json.dumps(plugins), encoding="utf-8")

    def mode(self, text):
        (self.home / "agy-mode").write_text(text, encoding="utf-8")

    def shown(self):
        return self.deck.all_settings()["gemini"]["plugins"]

    def turn(self, key, value):
        return self.deck.save_setting(json.dumps(
            {"tool": "gemini", "setting": "plugin", "plugin": key, "value": value}))

    def changes(self):
        lines = (self.home / "agy-calls").read_text(encoding="utf-8").splitlines()
        return [c for c in map(json.loads, lines) if c != ["plugin", "list", "--json"]]

    def test_list(self):
        self.assertEqual(self.shown(), [
            {"key": "firebase", "name": "firebase", "version": "1.0.3", "source": "official", "state": "on"},
            {"key": "local", "name": "local", "version": "", "source": "antigravity", "state": "off"}])
        self.write([])
        self.assertEqual(self.shown(), [])

    def test_same_name_from_two_sources(self):
        self.write([{"name": "a", "enabled": True, "source": s} for s in ("one", "two")])
        self.assertEqual([p["key"] for p in self.shown()], ["a@one", "a@two"])
        self.assertEqual(self.turn("a@two", "off")[0], 200)
        self.assertEqual([p["state"] for p in self.shown()], ["on", "off"])

    def test_unexpected_output(self):
        self.mode("broken")
        self.assertIsNone(self.shown())
        self.assertEqual(self.turn("firebase", "off")[0], 500)
        self.mode("ok")
        self.write({"a": 1})
        self.assertIsNone(self.shown())
        self.write([5, {"version": "1"}, {"name": "--all", "enabled": True, "source": "x"}])
        plugin, = self.shown()
        self.assertEqual((plugin["name"], plugin["state"]), ("--all", "on, view only"))
        self.assertEqual(self.turn("--all", "off")[0], 400)
        self.assertEqual(self.changes(), [])

    def test_slow_agy_does_not_hold_up_the_page(self):
        self.mode("hang")
        self.deck.PLUGINS_TIMEOUT = 0.5
        begin = time.time()
        self.assertIsNone(self.shown())
        self.assertLess(time.time() - begin, 5)

    def test_turn_on_and_off(self):
        self.assertEqual(self.turn("firebase", "off"), (200, SAVED))
        self.assertEqual(self.turn("local", "on"), (200, SAVED))
        self.assertEqual([p["state"] for p in self.shown()], ["off", "on"])
        self.assertEqual(self.changes(), [["plugin", "disable", "firebase"], ["plugin", "enable", "local"]])

    def test_refused(self):
        for key, value in (("nope", "on"), ("", "on"), ("--help", "on"), ("firebase ", "off"), (5, "on"),
                           ("firebase", ""), ("firebase", "yes"), ("firebase", True)):
            self.assertEqual(self.turn(key, value)[0], 400, (key, value))
        self.assertEqual(self.changes(), [])

    def test_agy_refuses(self):
        self.mode("Error: FIREBASE_KEY is not set")
        self.assertEqual(self.turn("local", "on"), (
            500, "This plugin was not changed. Antigravity CLI says: Error: FIREBASE_KEY is not set"))


if __name__ == "__main__":
    unittest.main()
