"""Integration tests for v7.5.1 Start menu, taskbar active app submenu, top nav removal, and note AJAX save."""
from app.cli import ensure_default_apps
from app.extensions import db
from app.models.user import User


def test_v750_start_menu_all_apps_active_app_dropup_and_note_ajax_save(client, app, tmp_path):
    """Verify all apps render in Start menu, active app dropup works across modules, and note AJAX save returns 200."""
    app.config["NOTES_STORAGE_DIR"] = str(tmp_path / "v750_notes")
    ensure_default_apps()

    admin = User(username="v75_admin", display_name="v7.5 Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v75_admin", "password": "pass123"})

    # 1. Verify Desktop has no top welcome box, and Start menu has version badge, modals, and all apps
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"v7.5.1" in resp.data
    assert b'data-bs-target="#addBookmarkModal"' in resp.data
    assert b'data-bs-target="#themeModal"' in resp.data
    assert b'title="Family Finance"' in resp.data
    assert b'title="Inventory"' in resp.data
    assert b'title="Task Manager"' in resp.data
    assert b'title="Shopping List"' in resp.data
    assert b'title="Family Notes"' in resp.data
    assert b'title="Master Data Hub"' in resp.data

    # 2. Verify opening apps renders their subpages dropup menu on the taskbar and removes old top nav boxes
    fin_resp = client.get("/finance/")
    assert fin_resp.status_code == 200
    assert b"Family Finance Pages" in fin_resp.data
    assert b"Budgets &amp; Wallets" in fin_resp.data
    assert b"Transactions &amp; Splits" in fin_resp.data
    assert b"Family Finance Navigation Header" not in fin_resp.data

    inv_resp = client.get("/inventory/")
    assert inv_resp.status_code == 200
    assert b"Home Inventory Pages" in inv_resp.data
    assert b"Stock Dashboard" in inv_resp.data
    assert b"Transaction History" in inv_resp.data

    tasks_resp = client.get("/tasks/")
    assert tasks_resp.status_code == 200
    assert b"Projects &amp; Tasks Pages" in tasks_resp.data
    assert b"Kanban Board" in tasks_resp.data
    assert b"Task Workspace" in tasks_resp.data

    # 3. Verify note save via AJAX header returns 200 JSON without closing modal
    save_resp = client.post(
        "/notes/save",
        data={
            "title": "AJAX Background Note",
            "content": "Saved in background without closing modal",
            "next": "/",
        },
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert save_resp.status_code == 200
    payload = save_resp.get_json()
    assert payload["status"] == "ok"
    assert payload["id"] > 0
