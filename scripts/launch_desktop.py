"""Start one background ULTRON desktop server and open the browser when ready."""

import json
import os
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from urllib.request import ProxyHandler, build_opener

ROOT = Path(__file__).resolve().parents[1]
URL = "http://127.0.0.1:8010"
OPENER = build_opener(ProxyHandler({}))


def ready() -> bool:
    try:
        with OPENER.open(URL + "/desktop-ready", timeout=0.5) as response:
            if json.load(response).get("service") != "ultron-desktop":
                return False
        with OPENER.open(URL + "/api/v1/health/ready", timeout=0.5) as response:
            return json.load(response).get("status") == "ready"
    except (OSError, ValueError):
        return False


def open_when_ready() -> bool:
    deadline = time.monotonic() + 45
    while time.monotonic() < deadline:
        if ready():
            webbrowser.open(URL)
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
                webbrowser.open(URL)
                return
            os.environ.update(
                ULTRON_MODE="PAPER",
                ULTRON_ENABLE_LIVE_AUTOMATIC="false",
                ULTRON_MT5_ENABLE="false",
                ULTRON_AUTH_BYPASS="false",
                ULTRON_CORS_ORIGINS=URL,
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
            import uvicorn

            server = uvicorn.Server(
                uvicorn.Config(
                    "scripts.desktop:app", host="127.0.0.1", port=8010, access_log=False
                )
            )
            if os.getenv("ULTRON_DESKTOP_NO_BROWSER") != "1":
                browser = threading.Thread(target=open_when_ready, daemon=True)
                browser.start()
            server.run()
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
            raise SystemExit(1) from None

