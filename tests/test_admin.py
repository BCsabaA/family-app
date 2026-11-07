"""Unit and integration tests for Admin & Settings application."""
from app.cli import ensure_default_apps
from app.decorators import get_user_access_level
from app.extensions import db
from app.models.application import Application
from app.models.permission import ACCESS_NONE, ACCESS_READ, ACCESS_WRITE
from app.models.user import User


def _seed_admin_and_member():
    ensure_default_apps()
    admin = User(username="admin_boss", display_name="Admin Boss", is_admin=True)
    admin.set_password("adminpass")

    member = User(username="family_user", display_name="Family User", is_admin=False)
    member.set_password("userpass")

    db.session.add_all([admin, member])
    db.session.commit()
    return admin, member


def test_admin_panel_access_control(client, app):
    """Verify /admin is restricted strictly to authenticated administrators."""
    _seed_admin_and_member()

    # 1. Unauthenticated -> redirect to /login
    unauth_resp = client.get("/admin", follow_redirects=False)
    assert unauth_resp.status_code in (302, 308)

    # 2. Standard user -> 403 Forbidden
    client.post("/login", data={"username": "family_user", "password": "userpass"})
    forbidden_resp = client.get("/admin", follow_redirects=True)
    assert forbidden_resp.status_code == 403
    client.post("/logout")

    # 3. Admin user -> 200 OK
    client.post("/login", data={"username": "admin_boss", "password": "adminpass"})
    ok_resp = client.get("/admin", follow_redirects=True)
    assert ok_resp.status_code == 200
    assert b"Admin &amp; Settings" in ok_resp.data
    assert b"Permission Matrix" in ok_resp.data


def test_admin_user_create_edit_and_self_lockout_protection(client, app):
    """Verify user creation (standard & admin), editing, password reset, and self-lockout prevention."""
    admin, _ = _seed_admin_and_member()
    client.post("/login", data={"username": "admin_boss", "password": "adminpass"})

    # 1. Create a standard user
    create_resp = client.post(
        "/admin/users/create",
        data={
            "username": "new_kid",
            "display_name": "Kid Account",
            "password": "initial123",
            "is_active": "1",
        },
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    created_user = db.session.scalar(db.select(User).filter_by(username="new_kid"))
    assert created_user is not None
    assert created_user.display_name == "Kid Account"
    assert created_user.is_admin is False
    assert created_user.is_active is True
    assert created_user.check_password("initial123")

    # 2. Create a new Admin user (with is_admin checkbox checked)
    create_admin_resp = client.post(
        "/admin/users/create",
        data={
            "username": "co_admin",
            "display_name": "Co Administrator",
            "password": "adminpass123",
            "is_admin": "1",
            "is_active": "1",
        },
        follow_redirects=True,
    )
    assert create_admin_resp.status_code == 200
    assert b"Admin user &#39;co_admin&#39; created successfully." in create_admin_resp.data or b"created successfully" in create_admin_resp.data
    co_admin = db.session.scalar(db.select(User).filter_by(username="co_admin"))
    assert co_admin is not None
    assert co_admin.is_admin is True
    assert co_admin.is_active is True

    # 3. Case-insensitive duplicate username check
    dup_resp = client.post(
        "/admin/users/create",
        data={
            "username": "CO_ADMIN",
            "display_name": "Duplicate Admin",
            "password": "adminpass123",
            "is_admin": "1",
            "is_active": "1",
        },
        follow_redirects=True,
    )
    assert dup_resp.status_code == 200
    assert b"already taken" in dup_resp.data

    # 4. Edit the standard user and reset password
    edit_resp = client.post(
        f"/admin/users/{created_user.id}/edit",
        data={
            "display_name": "Updated Kid",
            "new_password": "updated456",
            "is_admin": "",
            "is_active": "",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    db.session.refresh(created_user)
    assert created_user.display_name == "Updated Kid"
    assert created_user.is_active is False
    assert created_user.check_password("updated456")

    # 5. Verify admin cannot deactivate or demote themselves
    self_edit = client.post(
        f"/admin/users/{admin.id}/edit",
        data={
            "display_name": "Still Admin",
            "is_admin": "",
            "is_active": "",
        },
        follow_redirects=True,
    )
    assert self_edit.status_code == 200
    assert b"cannot remove admin privileges or deactivate your own account" in self_edit.data
    db.session.refresh(admin)
    assert admin.is_admin is True
    assert admin.is_active is True


def test_admin_application_registry_crud(client, app):
    """Verify registering, editing, and deleting applications, plus core slug protection."""
    _seed_admin_and_member()
    client.post("/login", data={"username": "admin_boss", "password": "adminpass"})

    # Register a new shared external link
    create_resp = client.post(
        "/admin/apps/create",
        data={
            "name": "Homelab Dashboard",
            "slug": "Homelab_Dashboard",
            "description": "Main server status panel",
            "app_type": "external",
            "target_url": "sv-pop-os.tailaf69a8.ts.net",
            "icon_class": "bi-hdd-network",
            "icon_color": "#20c997",
            "default_sort_order": "50",
            "is_active": "1",
        },
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    homelab_app = db.session.scalar(db.select(Application).filter_by(slug="homelab-dashboard"))
    assert homelab_app is not None
    assert homelab_app.target_url == "https://sv-pop-os.tailaf69a8.ts.net"

    # Edit the registered application
    edit_resp = client.post(
        f"/admin/apps/{homelab_app.id}/edit",
        data={
            "name": "Server Dashboard Updated",
            "description": "Updated description",
            "app_type": "external",
            "target_url": "https://sv-pop-os.tailaf69a8.ts.net:8443",
            "icon_class": "bi-hdd-network",
            "icon_color": "#0dcaf0",
            "default_sort_order": "40",
            "is_active": "1",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    db.session.refresh(homelab_app)
    assert homelab_app.name == "Server Dashboard Updated"
    assert homelab_app.default_sort_order == 40

    # Core 'admin' app cannot be deleted
    core_admin_app = db.session.scalar(db.select(Application).filter_by(slug="admin"))
    protected_del = client.post(f"/admin/apps/{core_admin_app.id}/delete")
    assert protected_del.status_code == 400
    assert db.session.get(Application, core_admin_app.id) is not None

    # Custom app can be deleted
    del_resp = client.post(f"/admin/apps/{homelab_app.id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    assert db.session.get(Application, homelab_app.id) is None


def test_admin_permission_matrix_bulk_update(client, app):
    """Verify interactive Permission Matrix updates per-user RBAC levels."""
    _, member = _seed_admin_and_member()
    docs_app = db.session.scalar(db.select(Application).filter_by(slug="docs"))
    inv_app = Application(
        slug="inventory-test",
        name="Inventory",
        app_type="internal",
        target_url="/inventory",
    )
    db.session.add(inv_app)
    db.session.commit()

    client.post("/login", data={"username": "admin_boss", "password": "adminpass"})

    # Grant READ (1) to docs and WRITE (2) to inventory for 'family_user'
    matrix_resp = client.post(
        "/admin/permissions/update",
        data={
            f"perm_{member.id}_{docs_app.id}": "1",
            f"perm_{member.id}_{inv_app.id}": "2",
        },
        follow_redirects=True,
    )
    assert matrix_resp.status_code == 200
    assert b"Permission matrix updated successfully." in matrix_resp.data

    assert get_user_access_level(member, "docs") == ACCESS_READ
    assert get_user_access_level(member, "inventory-test") == ACCESS_WRITE

    # Revoke inventory access back to NONE (0)
    client.post(
        "/admin/permissions/update",
        data={
            f"perm_{member.id}_{docs_app.id}": "1",
            f"perm_{member.id}_{inv_app.id}": "0",
        },
        follow_redirects=True,
    )
    assert get_user_access_level(member, "inventory") == ACCESS_NONE
