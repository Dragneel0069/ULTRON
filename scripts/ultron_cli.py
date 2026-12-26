"""Unified ULTRON CLI (mapped by `ultron` entrypoint in pyproject.toml)."""

from __future__ import annotations

import argparse
import contextlib
import json
import shutil
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from ultron_common.config import get_settings
from ultron_common.enums import DataFeedState, OperatingMode, Timeframe
from ultron_common.time_utils import now_utc
from ultron_storage import create_ultron_snapshot, verify_and_restore_snapshot

REPO_ROOT = Path(__file__).resolve().parent.parent


def _run_cmd(cmd: Sequence[str], *, cwd: Path | None = None) -> int:
    proc = subprocess.run(list(cmd), cwd=str(cwd or REPO_ROOT), check=False)
    return int(proc.returncode)


def _sqlite_path_from_url(url: str, default_rel: str) -> Path:
    if url.startswith("sqlite:///"):
        raw = url[len("sqlite:///") :]
        if raw and raw != ":memory:":
            p = Path(raw)
            return p if p.is_absolute() else (REPO_ROOT / p)
    return REPO_ROOT / default_rel


def cmd_setup(_args: argparse.Namespace) -> int:
    rc = _run_cmd([sys.executable, "-m", "pip", "install", "--no-build-isolation", "--no-deps", "-e", "."])
    if rc != 0:
        return rc
    rc = _run_cmd([sys.executable, "-m", "alembic", "upgrade", "head"])
    if rc != 0:
        return rc
    from scripts.seed_fixtures import seed_all

    with contextlib.redirect_stdout(sys.stderr):
        counts = seed_all(REPO_ROOT)
    print(json.dumps({"command": "setup", "status": "ok", "seeded": counts}, indent=2))
    return 0


def cmd_dev(args: argparse.Namespace) -> int:
    if args.dry_run:
        print(
            json.dumps(
                {
                    "command": "dev",
                    "api": f"uvicorn ultron_api.main:app --host {args.host} --port {args.port}",
                    "command_center": "apps/command-center (npm run dev)",
                    "research_dashboard": "apps/research-dashboard (npm run dev)",
                },
                indent=2,
            )
        )
        return 0
    return _run_cmd(
        [
            sys.executable,
            "-m",
            "uvicorn",
            "ultron_api.main:app",
            "--host",
            args.host,
            "--port",
            str(args.port),
            "--reload",
        ]
    )


def cmd_test(args: argparse.Namespace) -> int:
    cmd = [sys.executable, "-m", "pytest"]
    if args.cov:
        cmd.extend(["--cov=packages", "--cov=apps", "--cov-report=term-missing"])
    cmd.extend(args.pytest_args)
    return _run_cmd(cmd)


def cmd_lint(_args: argparse.Namespace) -> int:
    return _run_cmd([sys.executable, "-m", "ruff", "check", "."])


def cmd_typecheck(_args: argparse.Namespace) -> int:
    return _run_cmd([sys.executable, "-m", "mypy", "packages", "apps"])


def cmd_migrate(args: argparse.Namespace) -> int:
    return _run_cmd([sys.executable, "-m", "alembic", "upgrade", args.revision])


def cmd_seed(_args: argparse.Namespace) -> int:
    from scripts.seed_fixtures import seed_all

    with contextlib.redirect_stdout(sys.stderr):
        counts = seed_all(REPO_ROOT)
    print(json.dumps({"command": "seed", "status": "ok", "seeded": counts}, indent=2))
    return 0


def cmd_replay(args: argparse.Namespace) -> int:
    from ultron_core import CoreRuntime

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    tf = Timeframe(args.timeframe)
    steps_done = 0
    total_signals = 0
    total_orders = 0
    with contextlib.redirect_stdout(sys.stderr):
        runtime = CoreRuntime(initial_mode=OperatingMode.HISTORICAL_REPLAY)
        runtime.startup()
        runtime.ensure_replay_engine(symbols=symbols, timeframes=[tf])
        try:
            for _ in range(args.steps):
                res = runtime.step_replay(symbols=symbols, timeframe=tf, run_ai=args.run_ai)
                if res is None:
                    break
                steps_done += 1
                total_signals += len(res.signals)
                total_orders += len(res.executions)
            acct = runtime.broker.get_account()
        finally:
            runtime.shutdown(reason="cli_replay_complete")

    print(
        json.dumps(
            {
                "command": "replay",
                "mode": runtime.mode_machine.current_mode.value,
                "steps_executed": steps_done,
                "total_signals": total_signals,
                "total_orders": total_orders,
                "account_equity": acct.equity,
                "account_balance": acct.balance,
            },
            indent=2,
        )
    )
    return 0


def cmd_paper(args: argparse.Namespace) -> int:
    from ultron_core import CoreRuntime

    symbols = [s.strip().upper() for s in args.symbols.split(",") if s.strip()]
    tf = Timeframe(args.timeframe)
    cycles_done = 0
    total_signals = 0
    total_orders = 0
    with contextlib.redirect_stdout(sys.stderr):
        runtime = CoreRuntime(initial_mode=OperatingMode.PAPER)
        runtime.startup()
        try:
            bars_by_sym = {}
            for sym in symbols:
                loaded = runtime.load_bars(sym, tf, limit=200)
                if loaded:
                    bars_by_sym[sym] = loaded
            if not bars_by_sym:
                sys.stdout.write("")
                return_err = True
            else:
                return_err = False
                for idx in range(args.cycles):
                    sliced = {
                        sym: bars[: max(40, len(bars) - (args.cycles - 1 - idx))]
                        for sym, bars in bars_by_sym.items()
                    }
                    res = runtime.process_bars(
                        sliced,
                        timeframe=tf,
                        feed_state=DataFeedState.PAPER,
                        run_ai=args.run_ai,
                    )
                    cycles_done += 1
                    total_signals += len(res.signals)
                    total_orders += len(res.executions)
                acct = runtime.broker.get_account()
        finally:
            runtime.shutdown(reason="cli_paper_complete")

    if return_err:
        print(json.dumps({"command": "paper", "status": "error", "detail": "No fixture bars found"}))
        return 1

    print(
        json.dumps(
            {
                "command": "paper",
                "mode": runtime.mode_machine.current_mode.value,
                "live_automatic_enabled": runtime.mode_machine.enable_live_automatic,
                "cycles_executed": cycles_done,
                "total_signals": total_signals,
                "total_orders": total_orders,
                "account_equity": acct.equity,
                "account_balance": acct.balance,
            },
            indent=2,
        )
    )
    return 0


def cmd_lab(args: argparse.Namespace) -> int:
    from ultron_lab import LabRunner
    from ultron_lab_engine import SubprocessRunnerConfig

    cfg = SubprocessRunnerConfig(
        timeout_seconds=args.timeout_seconds,
        max_memory_mb=args.max_memory_mb,
        use_subprocess=args.use_subprocess,
    )
    tf = Timeframe(args.timeframe)

    with contextlib.redirect_stdout(sys.stderr):
        runner = LabRunner()
        if args.task == "backtest":
            out: dict[str, Any] = runner.run_isolated(
                "backtest",
                {
                    "strategy_ids": [args.strategy],
                    "symbols": [args.symbol],
                    "timeframe": tf.value,
                    "bars_limit": args.bars_limit,
                    "persist": True,
                },
                runner_config=cfg,
            )
            summary = {
                "command": "lab",
                "task": "backtest",
                "backtest_id": out["backtest_id"],
                "strategy": args.strategy,
                "symbol": args.symbol,
                "total_trades": out["metrics"]["total_trades"],
                "net_pnl_acct": out["metrics"]["net_pnl_acct"],
                "isolated_subprocess": cfg.use_subprocess,
            }
        elif args.task == "sweep":
            out = runner.run_isolated(
                "sweep",
                {
                    "name": f"cli_{args.strategy}_{args.symbol}",
                    "strategy_id": args.strategy,
                    "symbol": args.symbol,
                    "timeframe": tf.value,
                    "n_trials": args.trials,
                    "bars_limit": args.bars_limit,
                },
                runner_config=cfg,
            )
            summary = {
                "command": "lab",
                "task": "sweep",
                "experiment_id": out["experiment_id"],
                "status": out["status"],
                "total_trials": out["total_trials"],
                "completed_trials": out["completed_trials"],
                "failed_trials": out["failed_trials"],
            }
        elif args.task == "validate":
            out = runner.run_isolated(
                "validate",
                {
                    "strategy_id": args.strategy,
                    "symbol": args.symbol,
                    "timeframe": tf.value,
                    "bars_limit": max(120, args.bars_limit),
                },
                runner_config=cfg,
            )
            summary = {
                "command": "lab",
                "task": "validate",
                "strategy": args.strategy,
                "symbol": args.symbol,
                "wf_positive_folds": out["walk_forward"]["positive_folds"],
                "wf_total_folds": out["walk_forward"]["total_folds"],
                "dsr": out["dsr"],
                "pbo": out["pbo"],
            }
        elif args.task == "self-improvement":
            out = runner.run_isolated(
                "self_improvement",
                {
                    "strategy_id": args.strategy,
                    "symbol": args.symbol,
                    "timeframe": tf.value,
                    "bars_limit": max(120, args.bars_limit),
                },
                runner_config=cfg,
            )
            summary = {
                "command": "lab",
                "task": "self-improvement",
                "cycle_id": out["cycle_id"],
                "outcome": out["outcome"],
                "recommended_version_id": out["recommended_version_id"],
            }
        else:
            print(f"Unsupported lab task: {args.task}", file=sys.stderr)
            return 2

    print(json.dumps(summary, indent=2))
    return 0


def cmd_build(_args: argparse.Namespace) -> int:
    npm_exe = shutil.which("npm")
    results: dict[str, str] = {}
    for app_name in ("command-center", "research-dashboard"):
        app_dir = REPO_ROOT / "apps" / app_name
        pkg_json = app_dir / "package.json"
        if not pkg_json.is_file():
            results[app_name] = "SKIPPED (package.json not created yet)"
            continue
        if npm_exe is None:
            results[app_name] = "SKIPPED (npm not found)"
            continue
        if not (app_dir / "node_modules").is_dir():
            results[app_name] = "SKIPPED (node_modules not installed)"
            continue
        rc = _run_cmd([npm_exe, "run", "build"], cwd=app_dir)
        if rc != 0:
            return rc
        results[app_name] = "BUILT"

    print(json.dumps({"command": "build", "python": "OK", "frontends": results}, indent=2))
    return 0


def cmd_verify(_args: argparse.Namespace) -> int:
    from scripts.verify import run_verification

    return run_verification()


def cmd_backup(args: argparse.Namespace) -> int:
    settings = get_settings()
    core_db = _sqlite_path_from_url(settings.core_database_url, "data/ultron_core.db")
    lab_db = _sqlite_path_from_url(settings.lab_database_url, "data/ultron_lab.db")
    with contextlib.redirect_stdout(sys.stderr):
        manifest = create_ultron_snapshot(
            core_db=core_db,
            lab_db=lab_db,
            registry_dir=REPO_ROOT / "data" / "registry",
            output_dir=Path(args.output_dir),
            snapshot_name=args.name,
        )
    print(
        json.dumps(
            {
                "command": "backup",
                "created_at_utc": manifest.created_at_utc,
                "archive_path": manifest.archive_path,
                "archive_sha256": manifest.archive_sha256,
                "entries": manifest.entries,
            },
            indent=2,
        )
    )
    return 0


def cmd_restore(args: argparse.Namespace) -> int:
    settings = get_settings()
    core_db = _sqlite_path_from_url(settings.core_database_url, "data/ultron_core.db")
    lab_db = _sqlite_path_from_url(settings.lab_database_url, "data/ultron_lab.db")
    with contextlib.redirect_stdout(sys.stderr):
        entries = verify_and_restore_snapshot(
            archive_path=Path(args.archive_path),
            expected_sha256=args.sha256,
            core_db_target=core_db,
            lab_db_target=lab_db,
            registry_dir_target=REPO_ROOT / "data" / "registry",
        )
    print(
        json.dumps(
            {
                "command": "restore",
                "restored_at_utc": now_utc().isoformat(),
                "entries": entries,
            },
            indent=2,
        )
    )
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ultron",
        description="ULTRON Quantitative Trading & Research Ecosystem CLI",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("setup", help="Install editable package, migrate DBs, and seed fixtures")

    p_dev = sub.add_parser("dev", help="Run ULTRON local development API server")
    p_dev.add_argument("--host", default="127.0.0.1")
    p_dev.add_argument("--port", type=int, default=8000)
    p_dev.add_argument("--dry-run", action="store_true")

    p_test = sub.add_parser("test", help="Run pytest suite")
    p_test.add_argument("--cov", action="store_true")
    p_test.add_argument("pytest_args", nargs="*")

    sub.add_parser("lint", help="Run Ruff linter")
    sub.add_parser("typecheck", help="Run Mypy type checker")

    p_mig = sub.add_parser("migrate", help="Run Alembic database migrations")
    p_mig.add_argument("--revision", default="head")

    sub.add_parser("seed", help="Seed deterministic Forex & Gold fixtures and databases")

    p_rep = sub.add_parser("replay", help="Run deterministic historical replay in CoreRuntime")
    p_rep.add_argument("--steps", type=int, default=5)
    p_rep.add_argument("--symbols", default="XAUUSD,EURUSD,GBPUSD,USDJPY")
    p_rep.add_argument("--timeframe", default="1h")
    p_rep.add_argument("--run-ai", action="store_true")

    p_pap = sub.add_parser("paper", help="Run conservative PAPER CoreRuntime simulation cycles")
    p_pap.add_argument("--cycles", type=int, default=2)
    p_pap.add_argument("--symbols", default="XAUUSD,EURUSD")
    p_pap.add_argument("--timeframe", default="1h")
    p_pap.add_argument("--run-ai", action="store_true")

    p_lab = sub.add_parser("lab", help="Run isolated ULTRON Lab research workload")
    p_lab.add_argument(
        "--task",
        choices=("backtest", "sweep", "validate", "self-improvement"),
        default="backtest",
    )
    p_lab.add_argument("--strategy", default="ts_momentum")
    p_lab.add_argument("--symbol", default="XAUUSD")
    p_lab.add_argument("--timeframe", default="1h")
    p_lab.add_argument("--bars-limit", type=int, default=240)
    p_lab.add_argument("--trials", type=int, default=4)
    p_lab.add_argument("--timeout-seconds", type=int, default=300)
    p_lab.add_argument("--max-memory-mb", type=int, default=2048)
    p_lab.add_argument("--use-subprocess", action="store_true", default=False)

    sub.add_parser("build", help="Build frontend bundles and verify package artifacts")
    sub.add_parser("verify", help="Run full offline verification suite")

    p_bkp = sub.add_parser("backup", help="Create SHA-256 verified Core/Lab/Registry snapshot")
    p_bkp.add_argument("--output-dir", default="data/backups")
    p_bkp.add_argument("--name", default=None)

    p_rst = sub.add_parser("restore", help="Verify and restore snapshot archive")
    p_rst.add_argument("archive_path")
    p_rst.add_argument("--sha256", default=None)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    dispatch = {
        "setup": cmd_setup,
        "dev": cmd_dev,
        "test": cmd_test,
        "lint": cmd_lint,
        "typecheck": cmd_typecheck,
        "migrate": cmd_migrate,
        "seed": cmd_seed,
        "replay": cmd_replay,
        "paper": cmd_paper,
        "lab": cmd_lab,
        "build": cmd_build,
        "verify": cmd_verify,
        "backup": cmd_backup,
        "restore": cmd_restore,
    }
    handler = dispatch[args.command]
    return int(handler(args))


if __name__ == "__main__":
    raise SystemExit(main())
