"""Unit and integration tests for v0.3.0 RBAC, Desktop icons, bookmarks, and themes."""
from flask import jsonify
from app.cli import ensure_default_apps
from app.decorators import admin_required, get_user_access_level, require_permission
from app.extensions import db
from app.models.application import Application
from app.models.bookmark import UserBookmark
from app.models.permission import ACCESS_NONE, ACCESS_READ, ACCESS_WRITE, Permission
from app.models.user import User


def _create_user(username: str, password: str = "pass123", is_admin: bool = False) -> User:
    user = User(username=username, display_name=username.capitalize(), is_admin=is_admin)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user

def test_ensure_default_apps(app):
    """Verify default core applications (admin, docs, inventory) are seeded idempotently."""
    created = ensure_default_apps()
    assert len(created) == 10

    slugs = {a.slug for a in db.session.scalars(db.select(Application)).all()}
    assert "admin" in slugs
    assert "docs" in slugs
    assert "inventory" in slugs

    # Second call should not duplicate apps
    second = ensure_default_apps()
    assert len(second) == 0

def test_rbac_access_levels_and_decorators(app, client):
    """Verify @admin_required and @require_permission enforcement for NONE, READ, WRITE, and Admin."""
    ensure_default_apps()
    inv_app = Application(
        slug="inventory-test",
        name="Inventory",
        app_type="internal",
        target_url="/inventory",
        icon_class="bi-box-seam",
    )
    db.session.add(inv_app)
    db.session.commit()

    admin = _create_user("admin_u", is_admin=True)
    reader = _create_user("reader_u", is_admin=False)
    writer = _create_user("writer_u", is_admin=False)
    outsider = _create_user("outsider_u", is_admin=False)

    db.session.add_all(
        [
            Permission(user_id=reader.id, app_id=inv_app.id, access_level=ACCESS_READ),
            Permission(user_id=writer.id, app_id=inv_app.id, access_level=ACCESS_WRITE),
        ]
    )
    db.session.commit()

    assert get_user_access_level(admin, "inventory-test") == ACCESS_WRITE
    assert get_user_access_level(reader, "inventory-test") == ACCESS_READ
    assert get_user_access_level(writer, "inventory-test") == ACCESS_WRITE
    assert get_user_access_level(outsider, "inventory-test") == ACCESS_NONE

    # Register temporary test routes on the app instance
    @app.route("/test-admin-only")
    @admin_required
    def _admin_only_route():
        return jsonify({"ok": True})

    @app.route("/test-inv", methods=["GET", "POST"])
    @require_permission("inventory-test", "READ")
    def _inv_route():
        return jsonify({"ok": True})

    # 1. Outsider (NONE) -> 403 on both GET and POST
    client.post("/login", data={"username": "outsider_u", "password": "pass123"})
    assert client.get("/test-inv").status_code == 403
    assert client.post("/test-inv").status_code == 403
    assert client.get("/test-admin-only").status_code == 403
    client.post("/logout")

    # 2. Reader (READ) -> 200 on GET, 403 on mutating POST
    client.post("/login", data={"username": "reader_u", "password": "pass123"})
    assert client.get("/test-inv").status_code == 200
    assert client.post("/test-inv").status_code == 403
    assert client.get("/test-admin-only").status_code == 403
    client.post("/logout")

    # 3. Writer (WRITE) -> 200 on both GET and POST, 403 on admin-only
    client.post("/login", data={"username": "writer_u", "password": "pass123"})
    assert client.get("/test-inv").status_code == 200
    assert client.post("/test-inv").status_code == 200
    assert client.get("/test-admin-only").status_code == 403
    client.post("/logout")

    # 4. Admin -> 200 everywhere
    client.post("/login", data={"username": "admin_u", "password": "pass123"})
    assert client.get("/test-inv").status_code == 200
    assert client.post("/test-inv").status_code == 200
    assert client.get("/test-admin-only").status_code == 200


def test_desktop_app_visibility_per_user(app, client):
    """Verify Desktop only renders system apps for which the user has >= READ access."""
    ensure_default_apps()
    secret_app = Application(
        slug="secret-finance",
        name="Secret FinanceApp",
        app_type="internal",
        target_url="/finance",
    )
    shared_app = Application(
        slug="family-tasks",
        name="Family TasksApp",
        app_type="internal",
        target_url="/tasks",
    )
    db.session.add_all([secret_app, shared_app])
    db.session.commit()

    member = _create_user("member1", is_admin=False)
    db.session.add(Permission(user_id=member.id, app_id=shared_app.id, access_level=ACCESS_READ))
    db.session.commit()

    client.post("/login", data={"username": "member1", "password": "pass123"})
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"Family TasksApp" in resp.data
    assert b"Secret FinanceApp" not in resp.data
    assert b"Admin &amp; Settings" not in resp.data


def test_personal_bookmarks_crud_and_isolation(app, client):
    """Verify users can add, edit, and delete private bookmarks and cannot see/modify others'."""
    user1 = _create_user("user1")
    user2 = _create_user("user2")

    # User 1 logs in and adds a personal bookmark (without https:// prefix to test normalization)
    client.post("/login", data={"username": "user1", "password": "pass123"})
    add_resp = client.post(
        "/bookmarks/add",
        data={
            "name": "Index News",
            "target_url": "index.hu",
            "icon_class": "bi-newspaper",
            "icon_color": "#fd7e14",
        },
        follow_redirects=True,
    )
    assert add_resp.status_code == 200
    assert b"Index News" in add_resp.data

    bm = db.session.scalar(db.select(UserBookmark).filter_by(user_id=user1.id))
    assert bm is not None
    assert bm.target_url == "https://index.hu"

    # Edit bookmark
    edit_resp = client.post(
        f"/bookmarks/{bm.id}/edit",
        data={
            "name": "Home Dashboard",
            "target_url": "https://sv-pop-os.local",
            "icon_class": "bi-hdd-network",
            "icon_color": "#20c997",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    assert b"Home Dashboard" in edit_resp.data
    client.post("/logout")

    # User 2 logs in: should NOT see User 1's bookmark and cannot delete it
    client.post("/login", data={"username": "user2", "password": "pass123"})
    u2_desktop = client.get("/")
    assert b"Home Dashboard" not in u2_desktop.data

    forbidden_del = client.post(f"/bookmarks/{bm.id}/delete")
    assert forbidden_del.status_code == 403
    assert db.session.get(UserBookmark, bm.id) is not None
    client.post("/logout")

    # User 1 deletes their own bookmark
    client.post("/login", data={"username": "user1", "password": "pass123"})
    del_resp = client.post(f"/bookmarks/{bm.id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    assert db.session.get(UserBookmark, bm.id) is None


def test_desktop_theme_update(app, client):
    """Verify users can switch their personal desktop theme."""
    user = _create_user("theme_user")
    client.post("/login", data={"username": "theme_user", "password": "pass123"})

    resp = client.post(
        "/theme",
        data={"desktop_theme": "ocean-blue"},
        follow_redirects=True,
    )
    assert resp.status_code == 200
    db.session.refresh(user)
    assert user.desktop_theme == "ocean-blue"
    assert b"theme-ocean-blue" in resp.data

def test_persistent_global_taskbar_on_all_pages(client, app):
    """Verify persistent bottom taskbar and compact 2-column icon-grid Start menu."""
    from app.cli import ensure_default_apps
    ensure_default_apps()

    user = User(username="taskbar_user", display_name="Taskbar Tester", is_admin=True)
    user.set_password("pass123")
    db.session.add(user)
    db.session.commit()

    client.post("/login", data={"username": "taskbar_user", "password": "pass123"})

    # Check on desktop
    resp_desk = client.get("/")
    assert resp_desk.status_code == 200
    assert b"fixed-bottom" in resp_desk.data
    assert b"vr bg-secondary" in resp_desk.data
    assert b"taskbarClock" in resp_desk.data

    # Check on docs
    resp_docs = client.get("/docs")
    assert resp_docs.status_code == 200
    assert b"fixed-bottom" in resp_docs.data
    assert b"vr bg-secondary" in resp_docs.data

def test_desktop_finance_widget_rendered_for_authorized_users(client, app):
    """Verify desktop renders the finance pulse widget for users with finance access."""
    from app.cli import ensure_default_apps
    ensure_default_apps()

    user = User(username="widget_user", display_name="Widget User", is_admin=True)
    user.set_password("pass123")
    db.session.add(user)
    db.session.commit()

    client.post("/login", data={"username": "widget_user", "password": "pass123"})

    resp = client.get("/")
    assert resp.status_code == 200
    assert b"Liquid Cash Balance" in resp.data
    assert b"Monthly Budget" in resp.data

def test_flash_messages_auto_dismiss_after_5_seconds(client, app):
    """Verify flash notifications include the 5-second (5000ms) auto-dismiss markup and script (v5.14.0)."""
    user = User(username="flash_user", display_name="Flash Tester", is_admin=False)
    user.set_password("pass123")
    db.session.add(user)
    db.session.commit()

    # Login triggers a flash message or we can trigger theme update which flashes
    client.post("/login", data={"username": "flash_user", "password": "pass123"})
    resp = client.post("/theme", data={"theme": "ocean-blue"}, follow_redirects=True)
    assert resp.status_code == 200
    assert b"flash-auto-dismiss" in resp.data
    assert b'data-auto-dismiss="5000"' in resp.data
    assert b"bootstrap.Alert.getOrCreateInstance" in resp.data

