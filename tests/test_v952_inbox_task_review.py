"""Integration test for v9.5.2: dismissing/approving Inbox tasks (e.g. document reminders) without assigning a project."""
from datetime import date, timedelta
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.document import DocumentRecord, DocumentType
from app.models.task import TaskItem
from app.models.user import User


def test_v952_inbox_document_reminder_task_can_be_reviewed_without_project(client, app):
    """Verify clicking approve (checkmark) on an unassigned document reminder task removes it from /inbox while keeping it TODO."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v952_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    doc_type = db.session.scalar(db.select(DocumentType))
    doc = DocumentRecord(
        title="Forgalmi Engedély",
        doc_type_id=doc_type.id,
        owner_id=admin.id,
        project_id=None,
        valid_until=date.today() + timedelta(days=90),
        status="ACTIVE",
        created_by_id=admin.id,
    )
    db.session.add(doc)
    db.session.commit()

    client.post("/login", data={"username": "v952_admin", "password": "pass123"})

    # 1. Create a reminder task from Documents (project_id is None)
    client.post(
        f"/documents/{doc.id}/reminders/add",
        data={
            "title": "Megújítás: Forgalmi Engedély",
            "due_date": (date.today() + timedelta(days=60)).isoformat(),
            "priority": "HIGH",
        },
        follow_redirects=True,
    )
    task = db.session.scalar(db.select(TaskItem).filter_by(document_id=doc.id))
    assert task is not None
    assert task.project_id is None
    assert task.is_reviewed is False

    # 2. Task initially appears in /inbox
    inbox_before = client.get("/inbox")
    assert b"Meg\xc3\xbaj\xc3\xadt\xc3\xa1s: Forgalmi Enged\xc3\xa9ly" in inbox_before.data

    # 3. Click checkmark (assign_inbox_task) WITHOUT selecting a project
    resp = client.post(
        f"/inbox/tasks/{task.id}/assign",
        data={
            "project_id": "",
            "priority": "HIGH",
            "assignee_id": str(admin.id),
            "due_date": task.due_date.isoformat(),
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(task)
    assert task.is_reviewed is True
    assert task.status == "TODO"
    assert task.project_id is None

    # 4. Task is no longer listed in /inbox
    inbox_after = client.get("/inbox")
    assert b"Meg\xc3\xbaj\xc3\xadt\xc3\xa1s: Forgalmi Enged\xc3\xa9ly" not in inbox_after.data
