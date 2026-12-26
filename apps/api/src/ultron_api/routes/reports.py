"""Research & execution report generation + CSV/JSON/HTML/PDF export (/api/v1/reports)."""

from __future__ import annotations

import csv
import html
import io
import json
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Query, Response
from pydantic import BaseModel

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common import build_pdf_report
from ultron_common.enums import UserRole
from ultron_common.time_utils import format_display_tz, now_utc
from ultron_security import SessionClaims

router = APIRouter(prefix="/api/v1/reports", tags=["reports"])


class GenerateReportRequest(BaseModel):
    title: str = "ULTRON Quantitative Ecosystem Report"
    include_backtests: bool = True
    include_registry: bool = True


def _assemble_report_data(state: AppState, title: str) -> dict[str, Any]:
    acct = state.core.broker.get_account()
    backtests = state.lab.list_backtests(limit=20)
    versions = [v.model_dump(mode="json") for v in state.lab.list_registry_versions()]
    cycles = state.lab.list_self_improvement_cycles(limit=10)
    ts = now_utc()
    return {
        "title": title,
        "generated_at_utc": ts.isoformat(),
        "display_time": format_display_tz(ts, state.display_timezone),
        "display_timezone": state.display_timezone,
        "operating_mode": state.mode_machine.current_mode.value,
        "live_automatic_enabled": state.mode_machine.enable_live_automatic,
        "account": acct.model_dump(mode="json"),
        "backtests_count": len(backtests),
        "backtests": backtests,
        "registry_versions_count": len(versions),
        "registry_versions": versions,
        "self_improvement_cycles_count": len(cycles),
        "self_improvement_cycles": cycles,
    }


@router.post("/generate")
def generate_report(
    payload: GenerateReportRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
) -> dict[str, Any]:
    data = _assemble_report_data(state, payload.title)
    if not payload.include_backtests:
        data["backtests"] = []
    if not payload.include_registry:
        data["registry_versions"] = []
    return data


@router.get("/export")
def export_report(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    fmt: Literal["csv", "json", "html", "pdf"] = Query(default="json", alias="format"),
    title: str = Query(default="ULTRON Quantitative Research & Portfolio Report"),
) -> Response:
    report = _assemble_report_data(state, title)

    if fmt == "json":
        return Response(
            content=json.dumps(report, indent=2),
            media_type="application/json",
            headers={"Content-Disposition": 'attachment; filename="ultron_report.json"'},
        )

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["section", "key", "value"])
        writer.writerow(["system", "operating_mode", report["operating_mode"]])
        writer.writerow(["system", "live_automatic_enabled", report["live_automatic_enabled"]])
        acct = report["account"]
        for k in ("account_id", "balance", "equity", "realized_pnl", "margin_used", "free_margin"):
            writer.writerow(["account", k, acct.get(k)])
        for bt in report["backtests"]:
            net_pnl = bt.get("metrics", {}).get("net_pnl_acct", "")
            writer.writerow(["backtest", bt["backtest_id"], f"{bt['strategy_id']}:{net_pnl}"])
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="ultron_report.csv"'},
        )

    if fmt == "html":
        safe_title = html.escape(title)
        acct = report["account"]
        bt_rows = "".join(
            f"<tr><td>{html.escape(str(b['backtest_id']))}</td>"
            f"<td>{html.escape(str(b['strategy_id']))}</td>"
            f"<td>{html.escape(str(b['timeframe']))}</td>"
            f"<td>{html.escape(str(b.get('metrics', {}).get('net_pnl_acct', '')))}</td></tr>"
            for b in report["backtests"]
        )
        doc = (
            "<!doctype html><html><head><meta charset='utf-8'>"
            f"<title>{safe_title}</title>"
            "<style>body{font-family:sans-serif;background:#0b1020;color:#e2e8f0;padding:24px}"
            "table{border-collapse:collapse;width:100%}th,td{border:1px solid #334155;padding:8px;text-align:left}</style>"
            f"</head><body><h1>{safe_title}</h1>"
            f"<p>Generated: {html.escape(report['generated_at_utc'])} ({html.escape(report['display_time'])})</p>"
            f"<p>Mode: {html.escape(report['operating_mode'])} | Equity: {acct.get('equity')}</p>"
            "<h2>Backtests</h2><table><tr><th>ID</th><th>Strategy</th><th>Timeframe</th><th>Net PnL</th></tr>"
            f"{bt_rows}</table></body></html>"
        )
        return Response(
            content=doc,
            media_type="text/html",
            headers={"Content-Disposition": 'attachment; filename="ultron_report.html"'},
        )

    # Pure-Python PDF 1.4 export (zero native GTK/Cairo dependencies)
    acct = report["account"]
    bt_table_rows = [
        [
            str(b["backtest_id"])[:12],
            str(b["strategy_id"])[:20],
            str(b["timeframe"]),
            str(b.get("metrics", {}).get("total_trades", 0)),
            str(b.get("metrics", {}).get("net_pnl_acct", 0.0)),
        ]
        for b in report["backtests"][:20]
    ]
    pdf_bytes = build_pdf_report(
        title=title,
        metadata={
            "Generated UTC": str(report["generated_at_utc"]),
            "Display Time": f"{report['display_time']} ({report['display_timezone']})",
            "Operating Mode": str(report["operating_mode"]),
            "LIVE_AUTOMATIC Enabled": str(report["live_automatic_enabled"]),
        },
        sections=[
            (
                "Account Summary",
                [
                    f"Account ID: {acct.get('account_id')} | Currency: {acct.get('account_currency')}",
                    f"Balance: {acct.get('balance')} | Equity: {acct.get('equity')} | Realized PnL: {acct.get('realized_pnl')}",
                    f"Margin Used: {acct.get('margin_used')} | Free Margin: {acct.get('free_margin')}",
                ],
            ),
            (
                "Research Summary",
                [
                    f"Recorded Backtests: {report['backtests_count']}",
                    f"Registry Versions: {report['registry_versions_count']}",
                    f"Self-Improvement Cycles: {report['self_improvement_cycles_count']}",
                ],
            ),
        ],
        tables=[
            (
                "Recent Backtests",
                ["ID", "Strategy", "TF", "Trades", "Net PnL"],
                bt_table_rows or [["-", "none", "-", "0", "0.0"]],
            )
        ],
    )
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": 'attachment; filename="ultron_report.pdf"'},
    )
