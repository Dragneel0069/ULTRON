"""Unified offline verification runner for ULTRON backend, frontends, CLI & Playwright probe."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_step(name: str, cmd: list[str], *, cwd: Path | None = None) -> dict[str, Any]:
    proc = subprocess.run(
        cmd,
        cwd=str(cwd or REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    return {
        "step": name,
        "status": "PASSED" if proc.returncode == 0 else "FAILED",
        "returncode": proc.returncode,
        "stdout_tail": "\n".join(proc.stdout.splitlines()[-15:]),
        "stderr_tail": "\n".join(proc.stderr.splitlines()[-15:]),
    }


def _playwright_binary_available() -> tuple[bool, str]:
    """Detect locally cached Playwright Chromium binaries without attempting network downloads."""
    cache_candidates: list[Path] = []
    if env_path := os.environ.get("PLAYWRIGHT_BROWSERS_PATH"):
        cache_candidates.append(Path(env_path))
    local_app = os.environ.get("LOCALAPPDATA")
    if local_app:
        cache_candidates.append(Path(local_app) / "ms-playwright")
    cache_candidates.append(Path.home() / ".cache" / "ms-playwright")

    for base in cache_candidates:
        if base.is_dir():
            chromium_dirs = list(base.glob("chromium*"))
            if chromium_dirs:
                return True, f"Found cached Playwright Chromium at {chromium_dirs[0]}"
    return False, "Playwright browser binary not installed offline"


def run_verification() -> int:
    results: list[dict[str, Any]] = []
    failed = False

    steps: list[tuple[str, list[str], Path | None]] = [
        ("ruff_lint", [sys.executable, "-m", "ruff", "check", "."], None),
        ("mypy_typecheck", [sys.executable, "-m", "mypy", "packages", "apps"], None),
        ("pytest_boundary", [sys.executable, "-m", "pytest", "tests/boundary"], None),
        ("cli_replay_smoke", [sys.executable, "scripts/ultron_cli.py", "replay", "--steps", "2"], None),
        ("cli_paper_smoke", [sys.executable, "scripts/ultron_cli.py", "paper", "--cycles", "1"], None),
        (
            "cli_lab_smoke",
            [
                sys.executable,
                "scripts/ultron_cli.py",
                "lab",
                "--task",
                "backtest",
                "--strategy",
                "ts_momentum",
                "--symbol",
                "XAUUSD",
            ],
            None,
        ),
    ]

    for name, cmd, cwd in steps:
        res = _run_step(name, cmd, cwd=cwd)
        results.append(res)
        if res["status"] == "FAILED":
            failed = True

    if os.name == "nt":
        npm_exe = shutil.which("npm.cmd") or shutil.which("npm")
    else:
        npm_exe = shutil.which("npm")
    for app_name in ("command-center", "research-dashboard"):
        app_dir = REPO_ROOT / "apps" / app_name
        if not (app_dir / "package.json").is_file():
            results.append(
                {
                    "step": f"frontend_{app_name}",
                    "status": "SKIPPED",
                    "reason": f"{app_name}/package.json not present yet",
                }
            )
            continue
        if npm_exe is None:
            results.append(
                {
                    "step": f"frontend_{app_name}",
                    "status": "SKIPPED",
                    "reason": "npm executable not found on PATH",
                }
            )
            continue
        if not (app_dir / "node_modules").is_dir():
            results.append(
                {
                    "step": f"frontend_{app_name}",
                    "status": "SKIPPED",
                    "reason": f"{app_name}/node_modules not installed yet (run npm ci)",
                }
            )
            continue
        for sub_cmd in ("typecheck", "test", "build"):
            fe_res = _run_step(f"frontend_{app_name}_{sub_cmd}", [npm_exe, "run", sub_cmd], cwd=app_dir)
            results.append(fe_res)
            if fe_res["status"] == "FAILED":
                failed = True

    pw_ok, pw_reason = _playwright_binary_available()
    if not pw_ok:
        results.append(
            {
                "step": "playwright_browser_e2e",
                "status": "SKIPPED",
                "reason": pw_reason,
            }
        )
    else:
        e2e_tests = REPO_ROOT / "tests" / "e2e"
        if e2e_tests.is_dir() and any(e2e_tests.glob("test_*.py")):
            pw_res = _run_step("playwright_browser_e2e", [sys.executable, "-m", "pytest", "tests/e2e"])
            results.append(pw_res)
            if pw_res["status"] == "FAILED":
                failed = True
        else:
            results.append(
                {
                    "step": "playwright_browser_e2e",
                    "status": "SKIPPED",
                    "reason": "No tests/e2e test files present",
                }
            )

    report = {
        "overall_status": "FAILED" if failed else "PASSED",
        "steps": results,
    }
    print(json.dumps(report, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(run_verification())
