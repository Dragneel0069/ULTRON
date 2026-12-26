"""Trade journal CRUD and CSV/JSON export routes (/api/v1/journal)."""

from __future__ import annotations

import csv
import io
import json
from typing import Annotated, Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field

from ultron_api.dependencies import AppState, get_app_state, require_min_role
from ultron_common.enums import UserRole
from ultron_common.time_utils import now_utc
from ultron_security import SessionClaims
from ultron_storage import JournalEntryORM

router = APIRouter(prefix="/api/v1/journal", tags=["journal"])


class CreateJournalRequest(BaseModel):
    position_id: str | None = None
    symbol: str = ""
    category: str = "TRADE_NOTE"
    title: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1)
    tags: list[str] = Field(default_factory=list)
    realized_pnl_acct: float | None = None


class UpdateJournalRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    body: str | None = Field(default=None, min_length=1)
    tags: list[str] | None = None
    category: str | None = None
    realized_pnl_acct: float | None = None


def _row_to_dict(r: JournalEntryORM) -> dict[str, Any]:
    return {
        "entry_id": r.entry_id,
        "position_id": r.position_id,
        "symbol": r.symbol,
        "category": r.category,
        "title": r.title,
        "body": r.body,
        "tags": r.tags_json,
        "realized_pnl_acct": r.realized_pnl_acct,
        "author": r.author,
        "created_at_utc": r.created_at_utc.isoformat(),
    }


@router.post("")
def create_entry(
    payload: CreateJournalRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    entry_id = f"jrn-{uuid4().hex[:12]}"
    with state.storage.core_session() as session:
        row = JournalEntryORM(
            entry_id=entry_id,
            position_id=payload.position_id,
            symbol=payload.symbol.strip().upper(),
            category=payload.category.strip().upper(),
            title=payload.title.strip(),
            body=payload.body,
            tags_json=list(payload.tags),
            realized_pnl_acct=payload.realized_pnl_acct,
            author=claims.username,
            created_at_utc=now_utc(),
        )
        session.add(row)
        session.flush()
        return _row_to_dict(row)


@router.get("")
def list_entries(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    symbol: str | None = Query(default=None),
    category: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        q = session.query(JournalEntryORM)
        if symbol:
            q = q.filter(JournalEntryORM.symbol == symbol.strip().upper())
        if category:
            q = q.filter(JournalEntryORM.category == category.strip().upper())
        rows = q.order_by(JournalEntryORM.created_at_utc.desc()).limit(limit).all()
        items = [_row_to_dict(r) for r in rows]
    return {"entries": items, "count": len(items)}


@router.patch("/{entry_id}")
def update_entry(
    entry_id: str,
    payload: UpdateJournalRequest,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        row = session.get(JournalEntryORM, entry_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"Journal entry '{entry_id}' not found")
        if payload.title is not None:
            row.title = payload.title.strip()
        if payload.body is not None:
            row.body = payload.body
        if payload.tags is not None:
            row.tags_json = list(payload.tags)
        if payload.category is not None:
            row.category = payload.category.strip().upper()
        if payload.realized_pnl_acct is not None:
            row.realized_pnl_acct = payload.realized_pnl_acct
        session.flush()
        return _row_to_dict(row)


@router.delete("/{entry_id}")
def delete_entry(
    entry_id: str,
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.OPERATOR))],
) -> dict[str, Any]:
    with state.storage.core_session() as session:
        row = session.get(JournalEntryORM, entry_id)
        if row is None:
            raise HTTPException(status_code=404, detail=f"Journal entry '{entry_id}' not found")
        session.delete(row)
    return {"deleted": True, "entry_id": entry_id}


@router.get("/export")
def export_journal(
    state: Annotated[AppState, Depends(get_app_state)],
    _claims: Annotated[SessionClaims, Depends(require_min_role(UserRole.VIEWER))],
    fmt: Literal["csv", "json"] = Query(default="json", alias="format"),
) -> Response:
    with state.storage.core_session() as session:
        rows = session.query(JournalEntryORM).order_by(JournalEntryORM.created_at_utc.desc()).all()
        items = [_row_to_dict(r) for r in rows]

    if fmt == "csv":
        buf = io.StringIO()
        writer = csv.DictWriter(
            buf,
            fieldnames=[
                "entry_id",
                "position_id",
                "symbol",
                "category",
                "title",
                "body",
                "tags",
                "realized_pnl_acct",
                "author",
                "created_at_utc",
            ],
        )
        writer.writeheader()
        for item in items:
            row_copy = dict(item)
            row_copy["tags"] = ",".join(item["tags"])
            writer.writerow(row_copy)
        return Response(
            content=buf.getvalue(),
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="ultron_journal.csv"'},
        )

    return Response(
        content=json.dumps({"entries": items, "count": len(items)}, indent=2),
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="ultron_journal.json"'},
    )
