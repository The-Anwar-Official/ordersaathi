"""Vercel deployment preparation tests (no deploy, no secrets)."""
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_vercel_entrypoint_serves_app(client):
    # client fixture already uses the same FastAPI app api/index.py exposes
    assert client.get("/api/health").json()["status"] == "ok"
    assert client.get("/").status_code == 200


def test_api_index_imports_and_inits():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "vercel_index", ROOT / "api" / "index.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    from fastapi.testclient import TestClient
    with TestClient(module.app) as c:
        assert c.get("/api/health").status_code == 200


def test_vercel_json_routing_and_bundling():
    config = json.loads((ROOT / "vercel.json").read_text())
    assert config["rewrites"] == [
        {"source": "/(.*)", "destination": "/api/index"}]
    assert config["functions"]["api/index.py"]["includeFiles"] == "web/**"
    ignore = (ROOT / ".vercelignore").read_text()
    for entry in (".venv", "*.db", ".env"):
        assert entry in ignore


def test_database_url_normalization_and_tmp_fallback(monkeypatch):
    from app.db import default_database_url, normalize_database_url
    assert normalize_database_url(
        "postgres://u:p@host/db") == "postgresql://u:p@host/db"
    assert normalize_database_url(
        "postgresql://u:p@host/db") == "postgresql://u:p@host/db"
    monkeypatch.setenv("VERCEL", "1")
    assert default_database_url() == "sqlite:////tmp/ordersaathi.db"
    monkeypatch.delenv("VERCEL")
    assert default_database_url() == "sqlite:///./ordersaathi.db"


def test_cookie_secure_accepts_1():
    # main.py parses COOKIE_SECURE=1 (Vercel convention) as true
    source = (ROOT / "app" / "main.py").read_text()
    assert '"1", "true", "yes"' in source
    assert os.environ.get("DATABASE_URL")  # conftest sets a test DB
