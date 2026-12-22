"""FORGE desktop launcher: runs inside the app's own bundled Python (see desktop/build.py).

It starts the FORGE backend on a free localhost port, serving the API and the static frontend
from one origin, opens the user's browser at it, and shows a small window with "Open FORGE" and
"Quit". Closing that window stops the server. Projects are stored in the user's app-data folder,
never inside the app. No API key is set or needed; a user may paste their own in Settings.

Every way of stopping it stops the server cleanly, so its CAD worker processes end with it: the
Quit button, closing the window, Quit from the macOS menu or Dock (Cmd-Q), and SIGTERM/SIGHUP
(logout, `kill`, the smoke test). A SIGTERM used to end the process at once, without the
server's shutdown, and left the workers running (found 2026-11-30: ten left by smoke tests).

It always uses the same address (port 47800) when it can: the browser keeps per-address
settings, and a stable address can be bookmarked. If FORGE is already running there, it just
opens the browser. The desktop app has one user, so every browser sees the same projects
(FORGE_SINGLE_WORKSPACE).

Environment (all optional): FORGE_PORT (another port), FORGE_NO_GUI=1 (no window, no browser:
for the smoke test and headless use), FORGE_DATA_DIR (where projects are kept).
"""
from __future__ import annotations

import os
import signal
import socket
import sys
import threading
import time
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_PORT = 47800
APP_GROUP_FILE = os.path.join(HERE, "app_group")  # written only by an App Store build (build.py --app-store)


def sandbox_setup(group: str | None = None, environ=os.environ) -> bool:
    """Make the bundled Python work inside the macOS App Sandbox; does nothing outside it.

    Runs when this file is imported, so also in every worker process that multiprocessing
    "spawn" starts (it re-imports this file as __mp_main__). Three things the sandbox refuses,
    each found by running a sandboxed build (2026-12-06):
      - POSIX semaphores (every multiprocessing Lock/Queue) unless the name starts with the
        app's application-group identifier and a slash, no leading slash: "TEAMID.forge/mp-…".
      - reading /etc/apache2/mime.types, which `mimetypes` opens when the static pages are served.
      - the multiprocessing Manager's Unix socket: under the container's long temp folder its path
        is longer than the 104 bytes a socket address may have. It listens on 127.0.0.1 instead
        (TCP, with multiprocessing's usual authentication key), as the API itself does.
    """
    if not environ.get("APP_SANDBOX_CONTAINER_ID"):
        return False
    if group is None:
        try:
            with open(APP_GROUP_FILE) as fh:
                group = fh.read().strip()
        except OSError:
            group = ""
    import mimetypes
    import multiprocessing.connection as mp_connection
    import multiprocessing.process as mp_process

    config = mp_process.current_process()._config
    if group:
        config["semprefix"] = f"{group}/mp"
    mimetypes.knownfiles[:] = []
    mp_connection.default_family = "AF_INET"  # an address of ('localhost', 0): a free port on 127.0.0.1
    return True


sandbox_setup()


def data_dir() -> str:
    if os.environ.get("FORGE_DATA_DIR"):
        d = os.environ["FORGE_DATA_DIR"]
    elif sys.platform == "darwin":
        d = os.path.expanduser("~/Library/Application Support/FORGE")
    elif sys.platform == "win32":
        d = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), "FORGE")
    else:
        d = os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "forge")
    os.makedirs(d, exist_ok=True)
    return d


def free_port(preferred: int = 0) -> int:
    """`preferred` if nothing is listening on it, else any free port."""
    for port in ((preferred, 0) if preferred else (0,)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
            except OSError:
                continue
            return s.getsockname()[1]
    raise OSError("no free port")


def forge_running_at(url: str) -> bool:
    try:
        with urllib.request.urlopen(url + "api/health", timeout=3) as r:
            return r.status == 200 and b'"cad"' in r.read()
    except (OSError, ValueError):
        return False


def wait_healthy(url: str, server_thread: threading.Thread, timeout: float = 180) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end and server_thread.is_alive():
        try:
            with urllib.request.urlopen(url + "api/health", timeout=5) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(0.5)
    return False


def main() -> int:
    # never write .pyc files into the app (a signed app must not change; it may also be read-only);
    # the build precompiles everything. Covers this process and the gmsh helper it starts.
    sys.dont_write_bytecode = True
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    wanted = int(os.environ.get("FORGE_PORT") or DEFAULT_PORT)
    if forge_running_at(f"http://127.0.0.1:{wanted}/"):  # opened twice: use the one that's running
        print(f"FORGE is already running at http://127.0.0.1:{wanted}/", flush=True)
        if os.environ.get("FORGE_NO_GUI") != "1":
            import webbrowser
            webbrowser.open(f"http://127.0.0.1:{wanted}/")
        return 0
    port = free_port(wanted)
    url = f"http://127.0.0.1:{port}/"
    data = data_dir()
    # Settings for the backend, read when `forge` is imported (and inherited by its worker processes).
    os.environ.setdefault("FORGE_DB", os.path.join(data, "forge.db"))
    os.environ["FORGE_STATIC_DIR"] = os.path.join(HERE, "web")
    os.environ["FORGE_CORS_ORIGINS"] = url.rstrip("/")
    os.environ["FORGE_TRUSTED_PROXIES"] = "0"  # no proxy in front: the socket peer is the client
    os.environ["FORGE_SINGLE_WORKSPACE"] = "1"  # one local user: same projects in any browser
    # only these host names: a web page can't reach this API through a DNS-rebinding name
    os.environ["FORGE_ALLOWED_HOSTS"] = "127.0.0.1,localhost,::1"
    os.environ.setdefault("FORGE_RATE_AI", "0")  # and no per-minute limits
    os.environ.setdefault("FORGE_RATE_CAD", "0")
    sys.path.insert(0, HERE)

    import uvicorn  # noqa: E402  (after the environment is set)

    log_path = os.path.join(data, "forge.log")
    headless = os.environ.get("FORGE_NO_GUI") == "1"
    log_config = None if headless else {
        "version": 1, "disable_existing_loggers": False,
        "handlers": {"file": {"class": "logging.FileHandler", "filename": log_path, "mode": "w"}},
        "root": {"handlers": ["file"], "level": "INFO"},
    }
    server = uvicorn.Server(uvicorn.Config("forge.api:app", host="127.0.0.1", port=port,
                                           log_config=log_config, log_level="info"))
    thread = threading.Thread(target=server.run, name="forge-server", daemon=True)
    thread.start()

    def stop(*_: object) -> None:  # SIGTERM/SIGHUP: the clean stop, as Quit does (see the docstring)
        server.should_exit = True

    for sig in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), stop)

    if headless:
        ok = wait_healthy(url, thread)
        print(f"FORGE {'running at ' + url if ok else 'failed to start'}", flush=True)
        if not ok:
            return 1
        try:
            while thread.is_alive():
                thread.join(0.5)
        except KeyboardInterrupt:
            server.should_exit = True
            thread.join(30)
        return 0

    return run_window(url, server, thread, log_path)


def run_window(url: str, server, thread: threading.Thread, log_path: str) -> int:
    import tkinter as tk
    import webbrowser

    root = tk.Tk()
    root.title("FORGE")
    root.geometry("360x150")
    root.resizable(False, False)
    status = tk.StringVar(value="Starting FORGE… (the first start takes up to a minute)")
    tk.Label(root, textvariable=status, wraplength=330, justify="center").pack(pady=(18, 10))
    buttons = tk.Frame(root)
    buttons.pack()
    open_btn = tk.Button(buttons, text="Open FORGE", state="disabled", width=12,
                         command=lambda: webbrowser.open(url))
    open_btn.pack(side="left", padx=6)

    def quit_app() -> None:
        status.set("Stopping…")
        root.update_idletasks()
        server.should_exit = True
        thread.join(30)
        root.destroy()

    tk.Button(buttons, text="Quit", width=12, command=quit_app).pack(side="left", padx=6)
    root.protocol("WM_DELETE_WINDOW", quit_app)
    root.createcommand("::tk::mac::Quit", quit_app)  # Cmd-Q, Quit in the Dock or menu, logout (macOS)

    def on_signal(*_: object) -> None:  # SIGTERM/SIGHUP: close the window the same way
        root.after(0, quit_app)

    for sig in ("SIGTERM", "SIGHUP"):
        if hasattr(signal, sig):
            signal.signal(getattr(signal, sig), on_signal)

    def tick() -> None:  # Python runs signal handlers only between its own steps, not inside Tk's loop
        root.after(250, tick)

    tick()

    result: list[bool] = []  # filled by the waiting thread; read only on Tk's own thread
    threading.Thread(target=lambda: result.append(wait_healthy(url, thread)), daemon=True).start()

    def poll() -> None:
        if not result:
            root.after(300, poll)
        elif result[0]:
            status.set(f"FORGE is running at {url}\nIt opened in your browser. Closing this window stops it.")
            open_btn.config(state="normal")
            webbrowser.open(url)
        else:
            status.set(f"FORGE could not start. Details are in:\n{log_path}")

    poll()
    root.mainloop()
    return 0


if __name__ == "__main__":
    sys.exit(main())
