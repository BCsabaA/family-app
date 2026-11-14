"""Integration tests for the Family Notes blueprint and routes (v6.2.0)."""
from app.cli import ensure_default_apps
from app.extensions import db
from app.models.note import Note
from app.models.task import TaskProject
from app.models.user import User


def test_notes_blueprint_crud_pin_download_and_json_routes(client, app, tmp_path):
    """Verify /notes index, save, update, pin, download (.md), JSON endpoint, and delete."""
    app.config["NOTES_STORAGE_DIR"] = str(tmp_path / "notes_http")
    ensure_default_apps()

    admin = User(username="notes_admin", display_name="Notes Admin", is_admin=True)
    admin.set_password("pass123")
    proj = TaskProject(code="DIY", name="DIY Craft")
    db.session.add_all([admin, proj])
    db.session.commit()

    admin.default_project_id = proj.id
    db.session.commit()

    client.post("/login", data={"username": "notes_admin", "password": "pass123"})

    # 1. Create a new note via POST /notes/save
    create_resp = client.post(
        "/notes/save",
        data={
            "title": "Autó szerviz cikkszámok",
            "content": "Olajszűrő: **MANN W712/52**\n- [ ] Olajcsere",
            "project_id": "",  # falls back to default_project_id
            "is_pinned": "1",
            "inline_tags": "autó, szerviz",
        },
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    assert "Autó szerviz cikkszámok".encode("utf-8") in create_resp.data
    assert "#autó".encode("utf-8") in create_resp.data

    note = db.session.scalar(db.select(Note).filter_by(title="Autó szerviz cikkszámok"))
    assert note is not None
    assert note.project_id == proj.id
    assert note.is_pinned is True

    # 2. Fetch JSON for fullscreen editor modal
    json_resp = client.get(f"/notes/{note.id}/json")
    assert json_resp.status_code == 200
    payload = json_resp.get_json()
    assert payload["title"] == "Autó szerviz cikkszámok"
    assert "MANN W712/52" in payload["content"]
    assert "<strong>MANN W712/52</strong>" in payload["rendered_html"]

    # 3. Download raw .md file
    dl_resp = client.get(f"/notes/{note.id}/download")
    assert dl_resp.status_code == 200
    assert "attachment;" in dl_resp.headers["Content-Disposition"]
    assert b"title: Aut" in dl_resp.data
    assert b"MANN W712/52" in dl_resp.data

    # 4. Update existing note via POST /notes/save
    upd_resp = client.post(
        "/notes/save",
        data={
            "note_id": str(note.id),
            "title": "Škoda Roomster szerviz",
            "content": "Frissített leírás",
            "project_id": str(proj.id),
            "is_pinned": "1",
            "inline_tags": "autó",
        },
        follow_redirects=True,
    )
    assert upd_resp.status_code == 200
    assert "Škoda Roomster szerviz".encode("utf-8") in upd_resp.data

    # 5. Toggle pin and filter on /notes/
    pin_resp = client.post(f"/notes/{note.id}/pin", follow_redirects=True)
    assert pin_resp.status_code == 200
    db.session.refresh(note)
    assert note.is_pinned is False

    filter_resp = client.get(f"/notes/?project_id={proj.id}&tag=auto&q=Friss")
    assert filter_resp.status_code == 200
    assert "Škoda Roomster szerviz".encode("utf-8") in filter_resp.data

    # 6. Delete note
    del_resp = client.post(f"/notes/{note.id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    assert db.session.get(Note, note.id) is None

def test_notes_fullscreen_markdown_toolbar_and_live_preview(client, app):
    """Verify v6.3.0 fullscreen Markdown toolbar helpers and live preview endpoint."""
    ensure_default_apps()
    admin = User(username="md_editor_admin", display_name="MD Editor Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "md_editor_admin", "password": "pass123"})

    # 1. Verify toolbar buttons and split/preview mode controls render on /notes/
    page_resp = client.get("/notes/")
    assert page_resp.status_code == 200
    assert b"noteMarkdownToolbar" in page_resp.data
    assert b"insertMdWrap(" in page_resp.data
    assert b"insertMdTable()" in page_resp.data
    assert b"setNoteEditorMode('split')" in page_resp.data

    # 2. Verify POST /notes/preview renders Markdown tables and code blocks to HTML
    prev_resp = client.post(
        "/notes/preview",
        json={"content": "## Cím\n\n| A | B |\n|---|---|\n| 1 | 2 |"},
    )
    assert prev_resp.status_code == 200
    html = prev_resp.get_json()["html"]
    assert "<h2>Cím</h2>" in html
    assert "<table>" in html

def test_desktop_quick_note_launcher_and_shared_fullscreen_modal(client, app, tmp_path):
    """Verify v7.0.0 Desktop Quick Command Center renders Quick Note card, shared fullscreen modal, and next=/ save."""
    app.config["NOTES_STORAGE_DIR"] = str(tmp_path / "desktop_notes")
    ensure_default_apps()

    admin = User(username="desk_note_admin", display_name="Desk Note Admin", is_admin=True)
    admin.set_password("pass123")
    proj = TaskProject(code="DESK", name="Desktop Project")
    db.session.add_all([admin, proj])
    db.session.commit()

    admin.default_project_id = proj.id
    db.session.commit()

    client.post("/login", data={"username": "desk_note_admin", "password": "pass123"})

    # 1. Verify Desktop page renders Quick Note card and shared fullscreen editor modal
    desk_resp = client.get("/")
    assert desk_resp.status_code == 200
    assert b"Quick Note" in desk_resp.data
    assert b"openNewNoteModal()" in desk_resp.data
    assert b'id="noteEditorModal"' in desk_resp.data

    # 2. Save a note directly from the Desktop modal/card with next=/
    save_resp = client.post(
        "/notes/save",
        data={
            "title": "Desktop Quick Idea",
            "content": "Captured straight from Web OS Desktop",
            "project_id": "",  # falls back to default_project_id (DESK)
            "next": "/",
        },
        follow_redirects=False,
    )
    assert save_resp.status_code == 302
    assert save_resp.headers["Location"].endswith("/")

    note = db.session.scalar(db.select(Note).filter_by(title="Desktop Quick Idea"))
    assert note is not None
    assert note.project_id == proj.id
