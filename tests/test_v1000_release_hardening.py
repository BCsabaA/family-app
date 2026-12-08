"""Tests for v10.5.0 production hardening: SECRET_KEY guard, ProxyFix, MAX_CONTENT_LENGTH, and /health environment."""
import pytest
from werkzeug.middleware.proxy_fix import ProxyFix
from app import create_app
from app.config import DEFAULT_INSECURE_SECRET_KEY


def test_v1000_production_rejects_default_insecure_secret_key(monkeypatch):
    """Production startup must refuse the default insecure SECRET_KEY."""
    monkeypatch.delenv("SECRET_KEY", raising=False)
    import app.config as cfg

    monkeypatch.setattr(cfg.ProductionConfig, "SECRET_KEY", DEFAULT_INSECURE_SECRET_KEY)
    with pytest.raises(RuntimeError, match="default insecure SECRET_KEY"):
        create_app("production")


def test_v1000_production_accepts_strong_secret_key_and_proxy_fix(monkeypatch):
    """Production startup succeeds with a strong SECRET_KEY, loads MAX_CONTENT_LENGTH, and wraps ProxyFix when TRUST_PROXY is enabled."""
    import app.config as cfg

    monkeypatch.setattr(cfg.ProductionConfig, "SECRET_KEY", "a-very-strong-random-production-secret-key-2026")
    monkeypatch.setattr(cfg.ProductionConfig, "TRUST_PROXY", True)
    monkeypatch.setattr(cfg.ProductionConfig, "SQLALCHEMY_DATABASE_URI", "sqlite:///:memory:")

    prod_app = create_app("production")
    assert prod_app.config["APP_ENV"] == "production"
    assert prod_app.config["MAX_CONTENT_LENGTH"] >= 20 * 1024 * 1024
    assert isinstance(prod_app.wsgi_app, ProxyFix)

    resp = prod_app.test_client().get("/health")
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["environment"] == "production"
    assert data["version"] == "10.5.0"

def test_v1001_init_db_respects_foreign_key_seed_order(app, runner):
    """Fresh init-db must seed currencies and countries before inserting the initial admin user."""
    from sqlalchemy import text
    from app.extensions import db

    db.session.execute(text("PRAGMA foreign_keys=ON"))
    res = runner.invoke(args=["admin", "init-db"])
    assert res.exit_code == 0, res.output
    assert "created initial admin" in res.output
