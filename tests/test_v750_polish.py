"""Integration tests for v7.5.0 UI polish, navbar cleanup, and note editor background save."""
from app.cli import ensure_default_apps
from app.extensions import db
from app.models.user import User


def test_v750_navbar_cleanup_and_note_background_save(client, app):
    """Verify navbar cleanup, Start menu version badge, and note background save endpoint."""
    ensure_default_apps()
    admin = User(username="v75_admin", display_name="v7.5 Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v75_admin", "password": "pass123"})

    # 1. Verify desktop page loads and contains Start Menu with v7.5.0 and Theme/Bookmark shortcuts
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"v7.5.0" in resp.data
    assert b"Theme Settings" in resp.data
    assert b"Manage Bookmarks" in resp.data

    # 2. Verify note save via AJAX header works without redirection / closing
    save_resp = client.post(
        "/notes/save",
        data={
            "title": "AJAX Background Note",
            "content": "Saved in background",
            "next": "/",
        },
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert save_resp.status_code == 200
