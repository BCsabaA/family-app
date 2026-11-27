"""Integration tests for v9.8.5: EN/HU localization across Projects & Tasks (index, list, board) and Family Notes (index, editor modal)."""
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.user import User


def test_v985_tasks_and_notes_pages_and_flashes_localized_en_and_hu(client, app):
    """Verify /tasks, /tasks/list, /tasks/board, and /notes render cleanly in EN by default and switch to HU."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v985_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v985_admin", "password": "pass123"})

    # 1. Default English mode
    t_idx_en = client.get("/tasks/").data.decode("utf-8")
    assert "Task Manager — Projects &amp; Global Tags" in t_idx_en
    assert "Global Tags Registry" in t_idx_en

    t_list_en = client.get("/tasks/list").data.decode("utf-8")
    assert "Task Workspace" in t_list_en
    assert "All Projects &amp; Inbox" in t_list_en
    assert "checklistModal-" in t_list_en  # Fixed list checklist modal lookup

    t_board_en = client.get("/tasks/board").data.decode("utf-8")
    assert "Kanban Board" in t_board_en
    assert "To Do" in t_board_en
    assert "In Progress" in t_board_en

    notes_en = client.get("/notes/").data.decode("utf-8")
    assert "Family Notes" in notes_en
    assert "Split View" in notes_en

    # 2. Switch user language to Hungarian ("hu")
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)

    t_idx_hu = client.get("/tasks/").data.decode("utf-8")
    assert "Feladatkezelő — Projektek és globális címkék" in t_idx_hu
    assert "Globális címketár" in t_idx_hu

    t_list_hu = client.get("/tasks/list").data.decode("utf-8")
    assert "Feladatlista" in t_list_hu
    assert "Összes projekt és beérkező" in t_list_hu

    t_board_hu = client.get("/tasks/board").data.decode("utf-8")
    assert "Kanban tábla" in t_board_hu
    assert "Teendő" in t_board_hu
    assert "Folyamatban" in t_board_hu

    notes_hu = client.get("/notes/").data.decode("utf-8")
    assert "Családi Jegyzetek" in notes_hu
    assert "Osztott nézet" in notes_hu

    # Localized flash on creating a task and a note in Hungarian mode
    task_resp = client.post(
        "/tasks/quick-add",
        data={"title": "Teszt feladat", "next": "/tasks/board"},
        follow_redirects=True,
    ).data.decode("utf-8")
    assert "gyors feladat sikeresen rögzítve." in task_resp

    note_resp = client.post(
        "/notes/save",
        data={"title": "Teszt jegyzet", "content": "Tartalom", "next": "/notes/"},
        follow_redirects=True,
    ).data.decode("utf-8")
    assert "jegyzet létrehozva." in note_resp
