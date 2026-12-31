"""The packaged app: Findit in its own window, without a terminal."""

import json
import os
from pathlib import Path
import subprocess
import sys
import traceback

from findit.config import Settings, load_settings
from findit.launch import IN_USE, answers, hand_over, limit_threads, serve
from findit.runtime import prepare_private_directory, process_lease


TITLE = "Findit"
BROWSERS = ("Google/Chrome/Application/chrome.exe", "Microsoft/Edge/Application/msedge.exe")


def tell(text: str) -> None:
    if os.name == "nt":
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, text, TITLE, 0x10 | 0x10000)
    elif sys.__stderr__ is not None:
        print(text, file=sys.__stderr__, flush=True)


def find_browser() -> str | None:
    """Chrome comes first because it can recognise speech on the laptop itself."""
    roots = [os.environ.get(name) for name in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA")]
    return next((str(path) for browser in BROWSERS for root in roots if root
                 and (path := Path(root) / browser).is_file()), None)


def open_window(link: str) -> None:
    browser = find_browser()
    if browser is None:
        import webbrowser
        webbrowser.open(link)
        return
    subprocess.Popen([browser, f"--app={link}", "--window-size=1360,860"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True)


def check(settings: Settings) -> dict:
    """Try the parts that behave differently once packaged, without touching the lists of files."""
    import sqlite3
    from findit.config import PACKAGED, PROJECT_ROOT
    from findit.files.meaning import LocalModel, NotReady, available_memory
    from findit.files.places import detect
    from findit.files.reader import Reader
    from findit.ingest.sandbox import SandboxedParser

    def attempt(action):
        try:
            return action()
        except Exception as error:
            return f"{type(error).__name__}: {error}"

    def read():
        reader = Reader()
        try:
            reply = reader.read("txt", b"Findit reads this line.")
            return {"text": reply["parts"][0][0], "limited": reader.limited}
        finally:
            reader.close()

    def names():
        with sqlite3.connect(":memory:") as db:
            db.execute("CREATE VIRTUAL TABLE t USING fts5(k, tokenize='trigram')")
        return sqlite3.sqlite_version

    def model():
        try:
            LocalModel()._request("/api/tags")
        except NotReady as error:
            return str(error)
        return "answers"

    report = {
        "packaged": PACKAGED, "pages": (PROJECT_ROOT / "web/dist/index.html").is_file(),
        "reader": attempt(read), "sqlite": attempt(names), "drawers": attempt(lambda: len(detect())),
        "browser": find_browser(), "imports": attempt(lambda: SandboxedParser().probe()),
        "ollama": attempt(model), "free_memory": available_memory(),
    }
    report["works"] = (report["pages"] and report["reader"] == {"text": "Findit reads this line.", "limited": True}
                       and "Error" not in str(report["sqlite"]))
    return report


def main() -> None:
    limit_threads()
    if os.name == "nt":
        import ctypes
        # Programs that Findit starts must not look for their libraries in its folder.
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    log = None
    try:
        settings = load_settings()
        prepare_private_directory(settings.runtime)
        if "--check" in sys.argv[1:]:
            report = check(settings)
            target = settings.runtime / "runs" / "app-check.json"
            target.parent.mkdir(exist_ok=True)
            target.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            sys.exit(0 if report["works"] else 1)
        lease = process_lease(settings.runtime)
        try:
            lease.__enter__()
        except OSError:
            if not hand_over(settings):
                tell("Findit is already running but did not answer. End it in Task Manager and start it again.")
                sys.exit(1)
            return
        try:
            # Never holds a launch link, a search or a file name.
            log = open(settings.runtime / "findit.log", "w", encoding="utf-8", buffering=1)
            sys.stdout = sys.stderr = log
            if answers(settings):
                tell(IN_USE)
                sys.exit(1)
            serve(settings, open_window, terminal=False)
        finally:
            lease.__exit__(None, None, None)
    except Exception as error:
        if log is not None:
            traceback.print_exc(file=log)
        reason = {
            "Runtime path contains a redirecting component":
                "Its folder is inside OneDrive or behind a link. Move the Findit folder to a normal folder, such as "
                "D:\\Findit.",
        }.get(str(error), str(error))
        tell(f"Findit could not start.\n\n{reason}")
        sys.exit(1)


if __name__ == "__main__":
    main()
