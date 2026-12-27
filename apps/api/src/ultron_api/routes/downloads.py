"""Artifact download routes (/api/v1/downloads)."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

router = APIRouter(prefix="/api/v1/downloads", tags=["downloads"])

_APK_PATH = Path(__file__).resolve().parents[4] / "android" / "dist" / "ultron-android.apk"


@router.get("/android.apk")
def download_android_apk() -> FileResponse:
    """Serve the built ULTRON Android APK if present, otherwise return HTTP 404."""
    if not _APK_PATH.is_file():
        raise HTTPException(status_code=404, detail="Android APK artifact not found")
    return FileResponse(
        path=_APK_PATH,
        media_type="application/vnd.android.package-archive",
        filename="ultron-android.apk",
    )
