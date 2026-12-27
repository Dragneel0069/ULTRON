"""Discover running MT5 terminal instances without opening accounts or enabling trading."""

from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from threading import Lock
from typing import Any

from fastapi import HTTPException

_LOCK = Lock()


@dataclass(frozen=True)
class TerminalCandidate:
    path: Path
    count: int

    @property
    def terminal_id(self) -> str:
        return sha256(str(self.path).casefold().encode()).hexdigest()[:20]

    @property
    def label(self) -> str:
        return self.path.parent.name


def running_terminals() -> list[TerminalCandidate]:
    try:
        import psutil
    except ImportError as exc:
        raise HTTPException(503, "Install the ULTRON desktop dependencies") from exc
    paths: dict[Path, int] = {}
    for process in psutil.process_iter(["name", "exe"]):
        try:
            if (process.info["name"] or "").casefold() not in {"terminal64.exe", "terminal.exe"}:
                continue
            executable = process.info["exe"]
            if not executable:
                continue
            path = Path(executable).resolve()
            paths[path] = paths.get(path, 0) + 1
        except (psutil.Error, OSError):
            continue
    return [TerminalCandidate(path, count) for path, count in sorted(paths.items())]


def terminal_choices() -> list[dict[str, Any]]:
    return [
        {"id": item.terminal_id, "label": item.label, "ambiguous": item.count != 1}
        for item in running_terminals()
    ]


def demo_login(terminal: Any) -> tuple[str, int]:
    account = terminal.account_info()
    if account is None or account.trade_mode != terminal.ACCOUNT_TRADE_MODE_DEMO:
        raise HTTPException(403, "A connected MT5 demo account is required")
    return str(account.server), int(account.login)


def _connect(terminal: Any, candidate: TerminalCandidate) -> tuple[str, int]:
    if candidate.count != 1:
        raise HTTPException(409, "Multiple instances share this MT5 executable; close the duplicate instance")
    if not terminal.initialize(str(candidate.path), timeout=2500):
        raise HTTPException(503, "MT5 terminal connection unavailable")
    info = terminal.terminal_info()
    if info is None or not info.connected:
        raise HTTPException(503, "MT5 terminal is disconnected; connect the demo account")
    if Path(info.path).resolve() != candidate.path.parent:
        raise HTTPException(503, "MT5 connected to a different terminal instance")
    return demo_login(terminal)


@contextmanager
def demo_terminal(terminal_id: str | None = None) -> Iterator[tuple[Any, TerminalCandidate]]:
    """Select a unique connected demo terminal, or an explicit running instance."""
    with _LOCK:
        try:
            import MetaTrader5 as mt5
        except ImportError as exc:
            raise HTTPException(503, "Install the MT5 desktop dependency") from exc
        candidates = running_terminals()
        if not candidates:
            raise HTTPException(503, "Open MT5 and connect your demo account")
        if terminal_id is not None:
            selected = next((item for item in candidates if item.terminal_id == terminal_id), None)
            if selected is None:
                raise HTTPException(503, "Selected MT5 terminal is no longer running")
        elif len(candidates) == 1:
            selected = candidates[0]
        else:
            demos = []
            for candidate in candidates:
                try:
                    _connect(mt5, candidate)
                    demos.append(candidate)
                except HTTPException:
                    pass
                finally:
                    mt5.shutdown()
            if len(demos) != 1:
                raise HTTPException(409, "Select the connected demo terminal from the MT5 list")
            selected = demos[0]
        try:
            identity = _connect(mt5, selected)
            yield mt5, selected
            info = mt5.terminal_info()
            if info is None or not info.connected or demo_login(mt5) != identity:
                raise HTTPException(503, "MT5 demo connection changed during the read")
        finally:
            mt5.shutdown()
