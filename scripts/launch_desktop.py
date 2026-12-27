"""Start one background ULTRON desktop server and open the browser when ready."""

import hashlib
import json
import os
import socket
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_PORT = 8010
PORT_FILE = ROOT / ".ultron-runtime" / "desktop-port.txt"
INSTALLATION_ID = hashlib.sha256(os.path.normcase(str(ROOT.resolve())).encode()).hexdigest()[:20]
OPENER = build_opener(ProxyHandler({}))


def desktop_url() -> str:
    try:
        port = int(PORT_FILE.read_text(encoding="utf-8"))
        if not 1 <= port <= 65535:
            raise ValueError("Invalid desktop port")
    except (OSError, ValueError):
        port = DEFAULT_PORT
    return f"http://127.0.0.1:{port}"


def reserve_socket() -> socket.socket:
    listener = socket.socket()
    try:
        listener.bind(("127.0.0.1", DEFAULT_PORT))
    except OSError:
        listener.bind(("127.0.0.1", 0))
    return listener


def ready() -> bool:
    url = desktop_url()
    try:
        with OPENER.open(url + "/desktop-ready", timeout=0.5) as response:
            identity = json.load(response)
            if identity.get("service") != "ultron-desktop" or identity.get("installation_id") != INSTALLATION_ID:
                return False
        with OPENER.open(url + "/api/v1/health/ready", timeout=0.5) as response:
            return json.load(response).get("status") == "ready"
    except (OSError, ValueError):
        return False


def open_when_ready() -> bool:
    deadline = time.monotonic() + 120
    while time.monotonic() < deadline:
        if ready():
            webbrowser.open(desktop_url())
            return True
        time.sleep(0.15)
    return False


def run() -> None:
    import msvcrt

    os.chdir(ROOT)
    logs = ROOT / "logs"
    logs.mkdir(exist_ok=True)
    with (logs / "desktop.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            if not open_when_ready():
                raise RuntimeError(
                    "Existing desktop did not become ready; see logs/desktop.log"
                ) from None
            return
        try:
            if ready():
                webbrowser.open(desktop_url())
                return
            os.environ.update(
                ULTRON_MODE="PAPER",
                ULTRON_ENABLE_LIVE_AUTOMATIC="false",
                ULTRON_MT5_ENABLE="false",
                ULTRON_AUTH_BYPASS="false",
            )
            if not (ROOT / "apps/command-center/dist/index.html").exists():
                env = dict(os.environ)
                env.pop("VITE_API_BASE_URL", None)
                subprocess.run(
                    ["npm.cmd", "run", "build"],
                    cwd=ROOT / "apps/command-center",
                    env=env,
                    check=True,
                    creationflags=subprocess.CREATE_NO_WINDOW,
                )
            from scripts.prepare_desktop import prepare_storage

            prepare_storage()
            import uvicorn

            with reserve_socket() as listener:
                port = listener.getsockname()[1]
                PORT_FILE.parent.mkdir(exist_ok=True)
                PORT_FILE.write_text(str(port), encoding="utf-8")
                os.environ["ULTRON_CORS_ORIGINS"] = desktop_url()
                server = uvicorn.Server(
                    uvicorn.Config(
                        "scripts.desktop:app", host="127.0.0.1", port=port, access_log=False
                    )
                )
                if os.getenv("ULTRON_DESKTOP_NO_BROWSER") != "1":
                    browser = threading.Thread(target=open_when_ready, daemon=True)
                    browser.start()
                server.run(sockets=[listener])
                if not server.started:
                    raise RuntimeError("ULTRON server did not finish startup")
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


if __name__ == "__main__":
    (ROOT / "logs").mkdir(exist_ok=True)
    with (ROOT / "logs/desktop.log").open("a", encoding="utf-8", buffering=1) as log:
        sys.stdout = sys.stderr = log
        try:
            run()
        except Exception:
            traceback.print_exc(file=log)
            if os.getenv("ULTRON_DESKTOP_NO_BROWSER") != "1":
                import ctypes

                ctypes.windll.user32.MessageBoxW(0, f"ULTRON startup failed. See {ROOT / 'logs/desktop.log'}", "ULTRON", 16)
            raise SystemExit(1) from None

