"""Public iOS OTA (Over-The-Air) installer endpoint (/ios-ota/*).

Serves signed .ipa binaries, itms-services manifest.plist, install.html, and
app icon assets uploaded to the bind-mounted deploy-state directory on ECS
(/var/lib/alphaloop/deploy/ios-ota by default). Strictly allowlists filenames
and file extensions to prevent path traversal or arbitrary file reads.
"""
from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, RedirectResponse

from app.config import settings

router = APIRouter(prefix="/ios-ota", tags=["ios-ota"])

_SAFE_NAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")
_ALLOWED_MEDIA_TYPES: dict[str, str] = {
    ".ipa": "application/octet-stream",
    ".plist": "application/xml; charset=utf-8",
    ".html": "text/html; charset=utf-8",
    ".png": "image/png",
    ".json": "application/json; charset=utf-8",
    ".sha256": "text/plain; charset=utf-8",
}


def _resolve_ota_file(filename: str) -> tuple[Path, str]:
    if not _SAFE_NAME_RE.match(filename) or ".." in filename:
        raise HTTPException(status_code=400, detail="Invalid OTA filename")

    suffix = Path(filename).suffix.lower()
    media_type = _ALLOWED_MEDIA_TYPES.get(suffix)
    if media_type is None:
        raise HTTPException(status_code=404, detail="Unsupported OTA file type")

    root = Path(settings.ios_ota_dir).resolve()
    target = (root / filename).resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid OTA path")

    if not target.is_file():
        raise HTTPException(status_code=404, detail="OTA artifact not published yet")

    return target, media_type


@router.get("")
@router.get("/")
@router.get("/install")
def serve_ota_install_page():
    """Serve the 1-tap itms-services:// Safari installation page."""
    target, media_type = _resolve_ota_file("install.html")
    return FileResponse(
        path=target,
        media_type=media_type,
        headers={
            "Cache-Control": "no-store, max-age=0",
            "Content-Security-Policy": (
                "default-src 'self' data:; "
                "style-src 'self' 'unsafe-inline'; "
                "img-src 'self' data: https:; "
                "script-src 'none'"
            ),
        },
    )


@router.get("/{filename}")
def serve_ota_artifact(filename: str):
    """Serve manifest.plist, signed .ipa, icon.png, or latest.json."""
    target, media_type = _resolve_ota_file(filename)
    headers: dict[str, str] = {}
    if target.suffix.lower() in {".plist", ".html", ".json"}:
        headers["Cache-Control"] = "no-store, max-age=0"
    else:
        headers["Cache-Control"] = "public, max-age=3600"
    if target.suffix.lower() == ".html":
        headers["Content-Security-Policy"] = (
            "default-src 'self' data:; "
            "style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data: https:; "
            "script-src 'none'"
        )
    return FileResponse(path=target, media_type=media_type, headers=headers)
