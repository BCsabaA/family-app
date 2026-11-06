"""Unit and integration tests for v0.5.0 Documentation App."""
from app.cli import ensure_default_apps
from app.extensions import db
from app.models.application import Application
from app.models.permission import ACCESS_READ, Permission
from app.models.user import User


def _seed_users_and_docs():
    ensure_default_apps()
    admin = User(username="doc_admin", display_name="Doc Admin", is_admin=True)
    admin.set_password("pass123")

    reader = User(username="doc_reader", display_name="Doc Reader", is_admin=False)
    reader.set_password("pass123")

    outsider = User(username="doc_outsider", display_name="Doc Outsider", is_admin=False)
    outsider.set_password("pass123")

    db.session.add_all([admin, reader, outsider])
    db.session.commit()

    docs_app = db.session.scalar(db.select(Application).filter_by(slug="docs"))
    db.session.add(Permission(user_id=reader.id, app_id=docs_app.id, access_level=ACCESS_READ))
    db.session.commit()


def test_docs_access_control(client, app):
    """Verify /docs requires at least READ permission on the 'docs' application."""
    _seed_users_and_docs()

    # 1. Unauthenticated -> redirect to /login
    unauth = client.get("/docs", follow_redirects=False)
    assert unauth.status_code in (302, 308)

    # 2. User with NONE permission -> 403 Forbidden
    client.post("/login", data={"username": "doc_outsider", "password": "pass123"})
    assert client.get("/docs").status_code == 403
    client.post("/logout")

    # 3. User with READ permission -> 200 OK
    client.post("/login", data={"username": "doc_reader", "password": "pass123"})
    resp = client.get("/docs")
    assert resp.status_code == 200
    assert b"System Documentation" in resp.data
    client.post("/logout")

    # 4. Admin -> 200 OK
    client.post("/login", data={"username": "doc_admin", "password": "pass123"})
    assert client.get("/docs").status_code == 200


def test_docs_markdown_rendering_and_404(client, app, tmp_path):
    """Verify Markdown files in DOCS_DIR are discovered, rendered to HTML, and unknown slugs return 404."""
    _seed_users_and_docs()

    # Point DOCS_DIR to a temporary directory with test Markdown files
    spec_md = tmp_path / "SPECIFICATION.md"
    spec_md.write_text("# Test Spec Heading\n\nSome **bold** specification text.", encoding="utf-8")

    setup_md = tmp_path / "SETUP.md"
    setup_md.write_text("# Setup Instructions\n\nRun `docker compose up`.", encoding="utf-8")

    app.config["DOCS_DIR"] = str(tmp_path)

    client.post("/login", data={"username": "doc_reader", "password": "pass123"})

    # Default /docs loads the first preferred document (SPECIFICATION.md)
    default_resp = client.get("/docs")
    assert default_resp.status_code == 200
    assert b"Test Spec Heading" in default_resp.data
    assert b"<strong>bold</strong>" in default_resp.data

    # Specific document slug /docs/SETUP
    setup_resp = client.get("/docs/SETUP")
    assert setup_resp.status_code == 200
    assert b"Setup Instructions" in setup_resp.data
    assert b"<code>docker compose up</code>" in setup_resp.data

    # Non-existent document returns 404
    missing_resp = client.get("/docs/NON_EXISTENT_DOC")
    assert missing_resp.status_code == 404
