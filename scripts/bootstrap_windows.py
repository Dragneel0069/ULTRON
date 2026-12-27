"""One-click Windows desktop dependency and frontend bootstrap, using local runtimes."""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
import traceback
import venv
import zipfile
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / ".ultron-runtime"
LOGS = ROOT / "logs"
NODE_INDEX = "https://nodejs.org/dist/index.json"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def run_command(args: list[str], *, cwd: Path = ROOT, env: dict[str, str] | None = None) -> None:
    subprocess.run(
        args,
        cwd=cwd,
        env=env,
        check=True,
        creationflags=CREATE_NO_WINDOW,
        stdout=sys.stdout,
        stderr=sys.stderr,
    )


def fingerprint(files: list[Path]) -> str:
    digest = hashlib.sha256()
    for path in sorted(files):
        digest.update(str(path.relative_to(ROOT)).encode())
        digest.update(path.read_bytes())
    return digest.hexdigest()


def stamp_matches(path: Path, expected: str) -> bool:
    return path.is_file() and path.read_text(encoding="utf-8").strip() == expected


def _valid_python(path: Path) -> bool:
    if not path.is_file():
        return False
    result = subprocess.run(
        [str(path), "-c", "import struct,sys; sys.exit(not(sys.version_info[:2]==(3,12) and struct.calcsize('P')==8))"],
        creationflags=CREATE_NO_WINDOW,
        capture_output=True,
    )
    return result.returncode == 0


def ensure_python() -> Path:
    location = ROOT / ".venv"
    python = location / "Scripts" / "python.exe"
    if _valid_python(python):
        return python
    if location.exists():
        if location.resolve().parent != ROOT.resolve():
            raise RuntimeError("Invalid environment points outside ULTRON")
        backup = RUNTIME / f"venv-backup-{time.time_ns()}"
        if backup.resolve().parent != RUNTIME.resolve():
            raise RuntimeError("Invalid environment backup destination")
        location.rename(backup)
    if sys.version_info[:2] != (3, 12) or sys.maxsize < 2**32:
        raise RuntimeError("ULTRON requires 64-bit Python 3.12")
    venv.EnvBuilder(with_pip=True).create(location)
    if not _valid_python(python):
        raise RuntimeError("Could not initialize Python environment")
    return python


def ensure_dependencies(python: Path) -> None:
    expected = fingerprint([ROOT / "pyproject.toml", ROOT / "packages/common/pep660_backend.py"])
    stamp = RUNTIME / "dependencies.txt"
    probe = [
        str(python), "-c",
        "import importlib.util, MetaTrader5, psutil, uvicorn, httpx; "
        "from pathlib import Path; spec=importlib.util.find_spec('ultron_api'); "
        "assert spec and Path(spec.origin).resolve().is_relative_to(Path.cwd().resolve())",
    ]
    if stamp_matches(stamp, expected) and subprocess.run(
        probe, creationflags=CREATE_NO_WINDOW, capture_output=True
    ).returncode == 0:
        return
    if subprocess.run(
        [str(python), "-m", "pip", "--version"],
        creationflags=CREATE_NO_WINDOW,
        capture_output=True,
    ).returncode:
        run_command([str(python), "-m", "ensurepip", "--upgrade"])
    run_command([
        str(python), "-m", "pip", "install", "--disable-pip-version-check",
        "--no-compile", "--no-build-isolation", "-e", ".[desktop]",
    ])
    run_command(probe)
    run_command([str(python), '-m', 'pip', 'check'])
    stamp.write_text(expected, encoding="utf-8")


def ensure_node() -> Path:
    node = shutil.which("node.exe")
    if node:
        candidate = Path(node)
        result = subprocess.run(
            [node, "--version"], creationflags=CREATE_NO_WINDOW, capture_output=True, text=True
        )
        if result.returncode == 0 and result.stdout.startswith("v24.") and candidate.with_name("npm.cmd").is_file():
            return candidate.with_name("npm.cmd")
    for directory in sorted(RUNTIME.glob("node-v24*-win-x64")):
        if (directory / "node.exe").is_file() and (directory / "npm.cmd").is_file():
            return directory / "npm.cmd"

    with urlopen(NODE_INDEX, timeout=30) as response:
        releases = json.load(response)
    release = next(
        (item for item in releases if item["version"].startswith("v24.") and "win-x64-zip" in item["files"]),
        None,
    )
    if not release:
        raise RuntimeError("Node 24 Windows x64 distribution unavailable")
    version = release["version"]
    if not all(part.isdigit() for part in version[1:].split(".")):
        raise RuntimeError("Unexpected Node release version")
    filename = f"node-{version}-win-x64.zip"
    base = f"https://nodejs.org/dist/{version}"
    with urlopen(f"{base}/SHASUMS256.txt", timeout=30) as response:
        expected = next(
            (line.split()[0] for line in response.read().decode().splitlines()
             if line.split()[-1:] == [filename]),
            None,
        )
    archive = RUNTIME / filename
    with urlopen(f"{base}/{filename}", timeout=120) as response, archive.open("wb") as out:
        shutil.copyfileobj(response, out)
    if not expected or hashlib.sha256(archive.read_bytes()).hexdigest() != expected:
        raise RuntimeError("Node distribution checksum verification failed")
    with zipfile.ZipFile(archive) as bundle:
        directory = RUNTIME.resolve()
        if any(not (directory / member.filename).resolve().is_relative_to(directory) for member in bundle.infolist()):
            raise RuntimeError("Invalid Node distribution archive")
        bundle.extractall(RUNTIME)
    archive.unlink()
    npm = RUNTIME / f"node-{version}-win-x64" / "npm.cmd"
    if not npm.is_file():
        raise RuntimeError("Node distribution extraction failed")
    return npm


def ensure_frontend(npm: Path) -> None:
    env = dict(os.environ)
    env["PATH"] = str(npm.parent) + os.pathsep + env.get("PATH", "")
    env.pop("VITE_API_BASE_URL", None)
    env.pop("VITE_WS_BASE_URL", None)
    applications = [ROOT / "apps/research-dashboard", ROOT / "apps/command-center"]
    for app in applications:
        expected = fingerprint([app / "package-lock.json"])
        stamp = app / "node_modules/.ultron-lock"
        if not stamp_matches(stamp, expected) or not (app / "node_modules/react/package.json").exists():
            run_command([str(npm), "ci", "--no-audit", "--no-fund"], cwd=app, env=env)
            stamp.write_text(expected, encoding="utf-8")

    sources = [p for app in applications for p in (app / "src").rglob("*") if p.is_file()]
    core = applications[-1]
    sources.extend(
        app / name for app in applications
        for name in ("package-lock.json", "package.json", "tsconfig.json", "vite.config.ts", "tailwind.config.js", "index.html")
    )
    sources.extend(core.glob("postcss.config.*"))
    expected = fingerprint(sources)
    stamp = RUNTIME / "frontend.txt"
    if not stamp_matches(stamp, expected) or not (core / "dist/index.html").is_file():
        run_command([str(npm), "run", "build"], cwd=core, env=env)
        stamp.write_text(expected, encoding="utf-8")


def bootstrap(prepare_only: bool = False, no_browser: bool = False) -> None:
    import msvcrt

    os.chdir(ROOT)
    if not prepare_only:
        from scripts.launch_desktop import desktop_url, ready

        if ready():
            if not no_browser:
                import webbrowser

                webbrowser.open(desktop_url())
            return
    RUNTIME.mkdir(exist_ok=True)
    with (RUNTIME / "setup.lock").open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            # The existing setup owns the lock; do not run concurrent installs.
            return
        try:
            python = ensure_python()
            ensure_dependencies(python)
            ensure_frontend(ensure_node())
            os.environ.update(
                ULTRON_MODE="PAPER",
                ULTRON_ENABLE_LIVE_AUTOMATIC="false",
                ULTRON_MT5_ENABLE="false",
            )
            if prepare_only:
                run_command([str(python), "-m", "scripts.prepare_desktop"])
                return
            if no_browser:
                os.environ["ULTRON_DESKTOP_NO_BROWSER"] = "1"
            subprocess.Popen(
                [str(python.with_name("pythonw.exe")), "-m", "scripts.launch_desktop"],
                cwd=ROOT,
                creationflags=CREATE_NO_WINDOW,
            )
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    LOGS.mkdir(exist_ok=True)
    with (LOGS / "bootstrap.log").open("a", encoding="utf-8", buffering=1) as log:
        sys.stdout = sys.stderr = log
        try:
            bootstrap(args.prepare_only, args.no_browser)
        except Exception:
            traceback.print_exc(file=log)
            if not args.prepare_only:
                import ctypes

                ctypes.windll.user32.MessageBoxW(0, f"ULTRON setup failed. See {LOGS / 'bootstrap.log'}", "ULTRON", 16)
            raise SystemExit(1) from None


if __name__ == "__main__":
    main()
