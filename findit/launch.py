"""Launch one loopback worker with a one-use browser session ticket."""

import os
import sys
from threading import Event, Thread

from findit.config import Settings, load_settings
from findit.security.session import Sessions


OPEN_REQUEST = "open.request"
IN_USE = "Another program is using port 8765, which Findit needs. Close that program and start Findit again."


def _read_key():
    """Wait briefly for a key without holding a stdin lock that could stall shutdown."""
    if os.name == "nt":
        import msvcrt
        from time import sleep
        if msvcrt.kbhit():
            return msvcrt.getwch()
        sleep(.2)
        return None
    import select
    ready, _, _ = select.select([0], [], [], .2)
    return os.read(0, 1).decode("ascii", "ignore") if ready else None


def offer_links(sessions: Sessions, origin: str, stop: Event, *, read_key=_read_key,
                show=print, open_link=lambda link: None) -> None:
    """Open a fresh one-use link each time Enter is pressed in the terminal."""
    while not stop.is_set():
        try:
            key = read_key()
        except OSError:
            return
        if key == "":
            return
        if key in {"\r", "\n"}:
            link = f"{origin}/#ticket={sessions.issue_ticket()}"
            show(f"Open {link} within two minutes.")
            open_link(link)


def open_when_ready(link: str, address: tuple[str, int], stop: Event, open_link) -> None:
    """Open Findit once the server accepts connections."""
    import socket
    while not stop.is_set():
        try:
            with socket.create_connection(address, timeout=.5):
                break
        except OSError:
            stop.wait(.1)
    else:
        return
    try:
        open_link(link)
    except Exception:
        print("The browser could not be opened. Start Findit again to retry.", flush=True)


def answers(settings: Settings) -> bool:
    import socket
    try:
        with socket.create_connection((settings.host, settings.port), timeout=.5):
            return True
    except OSError:
        return False


def hand_over(settings: Settings, seconds: float = 30) -> bool:
    """Ask the Findit that is already running to open its window. Only this user can write the request."""
    from time import monotonic, sleep
    request = settings.runtime / OPEN_REQUEST
    request.touch()
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        if not request.exists():
            return True
        sleep(.1)
    request.unlink(missing_ok=True)
    return False


def watch_requests(settings: Settings, stop: Event, open_now) -> None:
    request = settings.runtime / OPEN_REQUEST
    while not stop.wait(.3):
        try:
            request.unlink()
        except OSError:
            continue
        open_now()


def serve(settings: Settings, open_link, *, terminal: bool = True) -> None:
    """Run the service until it is closed. The caller holds the lease on the data folder."""
    from contextlib import nullcontext
    import uvicorn
    from findit.api.models import ReadyHealth
    from findit.app import create_app
    from findit.files.contents import LocalContents
    from findit.index.generations import Generations
    from findit.ingest.coordinator import Coordinator
    from findit.ingest.jobs import Jobs
    from findit.store.catalog import Catalog

    sessions = Sessions()
    catalog = Catalog(settings.runtime / "catalog.sqlite3")
    generations = Generations(catalog, settings)
    jobs = Jobs(catalog, settings.queue)
    coordinator = Coordinator(generations, jobs)
    stop = Event()

    def health():
        try:
            with catalog.read() as connection:
                active = connection.execute("SELECT 1 FROM generation WHERE state='active' LIMIT 1").fetchone()
        except (OSError, RuntimeError):
            return None
        return ReadyHealth(state="ready", schema_version=1, keyword=active is not None, vector=False)

    def close():
        server.should_exit = True

    def new_link():
        return f"{settings.origin}/#ticket={sessions.issue_ticket()}"

    def background(name, target, *args, **kwargs):
        Thread(target=target, args=args, kwargs=kwargs, name=name, daemon=True).start()

    def open_ready(link):
        open_when_ready(link, (settings.host, settings.port), stop, open_link)

    app = create_app(settings, sessions=sessions, catalog=catalog, jobs=jobs, generations=generations,
                     coordinator=coordinator, catalog_health=health, lease=lambda _: nullcontext(),
                     files=LocalContents(settings.runtime / "files.sqlite3"), stop=close)
    server = uvicorn.Server(uvicorn.Config(
        app, host=settings.host, port=settings.port, workers=1, loop="asyncio", http="h11", ws="none",
        access_log=False, proxy_headers=False, timeout_keep_alive=3, use_colors=False))
    interactive = terminal and sys.stdin is not None and sys.stdin.isatty()
    if terminal:
        link = new_link()
        print(f"Open {link} within two minutes.", flush=True)
    if interactive:
        print("Findit opens in your browser. Press Enter here to open it again. Press Ctrl+C to stop." if open_link else
              "Press Enter here for a new link. Press Ctrl+C to stop.", flush=True)
        background("findit-links", offer_links, sessions, settings.origin, stop,
                   open_link=open_ready if open_link else lambda target: None)
    if open_link and (interactive or not terminal):
        background("findit-browser", open_ready, link if terminal else new_link())
    if open_link:
        (settings.runtime / OPEN_REQUEST).unlink(missing_ok=True)
        background("findit-requests", watch_requests, settings, stop, lambda: open_ready(new_link()))
    try:
        server.run()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
    if not server.started:
        raise RuntimeError("Findit could not start")


def limit_threads() -> None:
    for name in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "NUMEXPR_NUM_THREADS"):
        os.environ[name] = "1"


def main():
    import webbrowser
    from findit.runtime import process_lease
    limit_threads()
    settings = load_settings()
    browse = None if "--no-browser" in sys.argv[1:] else webbrowser.open
    lease = process_lease(settings.runtime)
    try:
        lease.__enter__()
    except OSError:
        print("Findit is already running. Opening it now." if browse else "Findit is already running.", flush=True)
        if browse and not hand_over(settings):
            sys.exit("The running Findit did not answer. Close it and try again.")
        return
    try:
        if answers(settings):
            sys.exit(IN_USE)
        serve(settings, browse)
    finally:
        lease.__exit__(None, None, None)


if __name__ == "__main__":
    main()
