"""Tests for public /ios-ota/* Over-The-Air iOS installer hosting."""
from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import settings
from app.routers import ios_ota
from app.security.auth_middleware import is_public_path


def _make_client() -> TestClient:
    app = FastAPI()
    app.include_router(ios_ota.router)
    return TestClient(app)


def test_ios_ota_public_path_matching():
    assert is_public_path("/ios-ota")
    assert is_public_path("/ios-ota/")
    assert is_public_path("/ios-ota/manifest.plist")
    assert is_public_path("/ios-ota/AlphaLoop-v3.0.0-signed.ipa")
    assert not is_public_path("/ios-ota-admin")


def test_ios_ota_serves_manifest_ipa_and_install_page(tmp_path, monkeypatch):
    ota_dir = tmp_path / "ios-ota"
    ota_dir.mkdir()
    (ota_dir / "install.html").write_text("<html><body>AlphaLoop OTA</body></html>", encoding="utf-8")
    (ota_dir / "manifest.plist").write_text("<plist version=\"1.0\"></plist>", encoding="utf-8")
    (ota_dir / "AlphaLoop-v3.0.0-b1-signed.ipa").write_bytes(b"PK\x03\x04dummy-ipa")
    (ota_dir / "secret.env").write_text("SECRET=nope", encoding="utf-8")

    monkeypatch.setattr(settings, "ios_ota_dir", str(ota_dir))
    client = _make_client()

    r_html = client.get("/ios-ota/")
    assert r_html.status_code == 200
    assert "text/html" in r_html.headers["content-type"]
    assert "no-store" in r_html.headers["cache-control"]
    assert "AlphaLoop OTA" in r_html.text

    r_plist = client.get("/ios-ota/manifest.plist")
    assert r_plist.status_code == 200
    assert "application/xml" in r_plist.headers["content-type"]
    assert "no-store" in r_plist.headers["cache-control"]

    r_ipa = client.get("/ios-ota/AlphaLoop-v3.0.0-b1-signed.ipa")
    assert r_ipa.status_code == 200
    assert "application/octet-stream" in r_ipa.headers["content-type"]
    assert r_ipa.content == b"PK\x03\x04dummy-ipa"

    # Unsupported extension blocked
    r_env = client.get("/ios-ota/secret.env")
    assert r_env.status_code == 404

    # Path traversal blocked
    r_trav = client.get("/ios-ota/..secret.plist")
    assert r_trav.status_code == 400
