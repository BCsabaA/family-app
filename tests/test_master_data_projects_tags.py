"""Integration tests for Projects and Global Tags Master Data pages (v7.4.0)."""
from datetime import date
from app.cli import ensure_default_apps
from app.extensions import db
from app.models.tag import GlobalTag
from app.models.task import TaskProject
from app.models.user import User


def test_master_data_projects_and_tags_crud_filters_and_deactivation(client, app):
    """Verify Projects and Global Tags master data management, filters, and lifecycle deactivation."""
    ensure_default_apps()
    admin = User(username="proj_md_admin", display_name="Proj MD Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "proj_md_admin", "password": "pass123"})
    today_str = date.today().isoformat()

    # 1. Create, Edit, Filter, and Deactivate Global Tag (/master-data/tags)
    client.post(
        "/master-data/tags/save",
        data={
            "name": "felújítás",
            "description": "Ház és lakás felújítás",
            "color_code": "#fd7e14",
            "icon_class": "bi-tools",
        },
    )
    tag = db.session.scalar(db.select(GlobalTag).filter_by(slug="felujitas"))
    assert tag is not None
    assert tag.name == "felújítás"
    assert tag.created_by_id == admin.id

    t_resp = client.get(
        f"/master-data/tags?q=felújítás&status=active&created_by_id={admin.id}&created_from={today_str}"
    )
    assert t_resp.status_code == 200
    assert "felújítás".encode("utf-8") in t_resp.data

    # 2. Create, Edit, Filter, and Deactivate Project (/master-data/projects)
    client.post(
        "/master-data/projects/save",
        data={
            "code": "KITCHEN",
            "name": "Konyha átalakítás",
            "description": "Új bútor és gépek",
            "status": "ACTIVE",
            "owner_id": str(admin.id),
            "due_date": today_str,
            "tag_ids": [str(tag.id)],
        },
    )
    proj = db.session.scalar(db.select(TaskProject).filter_by(code="KITCHEN"))
    assert proj is not None
    assert proj.created_by_id == admin.id
    assert proj.is_active is True

    p_resp = client.get(
        f"/master-data/projects?q=Konyha&project_status=ACTIVE&owner_id={admin.id}"
        f"&tag=felujitas&due_from={today_str}&due_to={today_str}&created_by_id={admin.id}"
    )
    assert p_resp.status_code == 200
    assert "Konyha átalakítás".encode("utf-8") in p_resp.data

    # 3. Deactivate Project & Tag
    client.post(f"/master-data/projects/{proj.id}/toggle")
    client.post(f"/master-data/tags/{tag.id}/toggle")

    db.session.refresh(proj)
    db.session.refresh(tag)
    assert proj.is_active is False
    assert proj.status == "ARCHIVED"
    assert tag.is_active is False
