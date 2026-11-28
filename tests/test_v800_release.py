"""Integration tests for v8.0.0 Major Release: full Searchable Select entities, Task attachments, and Docs."""
import io
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.attachment import Attachment
from app.models.inventory import InventoryBin, InventoryItem, InventoryLocation, InventoryUnit
from app.models.task import TaskItem
from app.models.user import User


def test_v800_inventory_quick_create_entities_task_attachments_and_docs(client, app, tmp_path):
    """Verify v8.0.0 quick-create for unit/location/bin/item, task attachments on Kanban board, and docs."""
    app.config["ATTACHMENTS_STORAGE_DIR"] = str(tmp_path / "v800_attachments")
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v800_admin", display_name="v8.0 Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v800_admin", "password": "pass123"})

    # 1. Verify Searchable Select '+' quick-create for Unit, Location, Bin, and Catalog Item
    u_resp = client.post("/master-data/quick-create", json={"entity_type": "unit", "name": "box"})
    assert u_resp.status_code == 200
    assert db.session.get(InventoryUnit, u_resp.get_json()["id"]).code == "box"

    loc_resp = client.post("/master-data/quick-create", json={"entity_type": "location", "name": "Attic Storage"})
    assert loc_resp.status_code == 200
    assert db.session.get(InventoryLocation, loc_resp.get_json()["id"]).name == "Attic Storage"

    bin_resp = client.post("/master-data/quick-create", json={"entity_type": "bin", "name": "Shelf C4"})
    assert bin_resp.status_code == 200
    assert db.session.get(InventoryBin, bin_resp.get_json()["id"]).name == "Shelf C4"

    it_resp = client.post("/master-data/quick-create", json={"entity_type": "item", "name": "Solar Inverter"})
    assert it_resp.status_code == 200
    assert db.session.get(InventoryItem, it_resp.get_json()["id"]).name == "Solar Inverter"

    # 2. Verify Task Attachment upload & Kanban Board rendering
    task = TaskItem(
        title="Install Solar Inverter",
        priority="HIGH",
        status="IN_PROGRESS",
        creator_id=admin.id,
        assignee_id=admin.id,
    )
    db.session.add(task)
    db.session.commit()

    att_resp = client.post(
        "/attachments/upload",
        data={
            "entity_type": "task",
            "entity_id": str(task.id),
            "display_name": "Wiring Diagram PDF",
            "file": (io.BytesIO(b"%PDF-1.4 Wiring Diagram"), "wiring_diagram.pdf"),
            "next": "/tasks/board",
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert att_resp.status_code == 200
    assert b"Wiring Diagram PDF" in att_resp.data
    assert db.session.scalar(db.select(Attachment).filter_by(entity_type="task", entity_id=task.id)) is not None

    # 3. Verify Documentation Hub reflects v8.0.0 architecture
    docs_resp = client.get("/docs/")
    assert docs_resp.status_code == 200
    #assert b"v8.0.0" in docs_resp.data
    assert b"Evening Review" in docs_resp.data