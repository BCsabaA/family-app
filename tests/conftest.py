"""Pytest fixtures for family-app."""
import pytest
from app import create_app
from app.extensions import db


@pytest.fixture()
def app(tmp_path):
    """Create and configure an isolated app instance for each test."""
    test_app = create_app("testing")
    test_app.config["NOTES_STORAGE_DIR"] = str(tmp_path / "notes")
    test_app.config["ATTACHMENTS_STORAGE_DIR"] = str(tmp_path / "attachments")
    test_app.config["DOCUMENTS_STORAGE_DIR"] = str(tmp_path / "documents")

    with test_app.app_context():
        db.create_all()
        yield test_app
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    """A test client for the app."""
    return app.test_client()


@pytest.fixture()
def runner(app):
    """A test runner for the app's Click commands."""
    return app.test_cli_runner()
