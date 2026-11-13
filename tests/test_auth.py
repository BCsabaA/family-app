"""Unit and integration tests for authentication and user management."""
from app.cli import ensure_initial_admin
from app.extensions import db
from app.models.user import User


def test_user_password_hashing(app):
    """Verify password hashing and verification on the User model."""
    user = User(username="alice", display_name="Alice")
    user.set_password("StrongPass123")

    assert user.password_hash != "StrongPass123"
    assert user.check_password("StrongPass123") is True
    assert user.check_password("WrongPass") is False


def test_initial_admin_bootstrap(app):
    """Verify ensure_initial_admin creates the default admin only when table is empty."""
    assert db.session.scalar(db.select(db.func.count(User.id))) == 0

    created = ensure_initial_admin()
    assert created is not None
    assert created.username == app.config["INITIAL_ADMIN_USER"]
    assert created.is_admin is True
    assert created.check_password(app.config["INITIAL_ADMIN_PASSWORD"])

    # Second call should be a no-op because core_users is no longer empty
    second_call = ensure_initial_admin()
    assert second_call is None
    assert db.session.scalar(db.select(db.func.count(User.id))) == 1


def test_cli_create_user_command(runner, app):
    """Verify the `flask admin create-user` CLI command."""
    result = runner.invoke(
        args=[
            "admin",
            "create-user",
            "--username",
            "bob",
            "--password",
            "secret123",
            "--display-name",
            "Bob Smith",
            "--admin",
        ]
    )
    assert result.exit_code == 0
    assert "Created Admin user 'bob'" in result.output

    user = db.session.scalar(db.select(User).filter_by(username="bob"))
    assert user is not None
    assert user.display_name == "Bob Smith"
    assert user.is_admin is True
    assert user.check_password("secret123")


def test_unauthenticated_redirect_to_login(client):
    """Verify unauthenticated access to '/' redirects to '/login'."""
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


def test_login_and_logout_flow(client, app):
    """Verify valid login, invalid login, and logout behavior."""
    user = User(username="csabi", display_name="Csabi", is_admin=True)
    user.set_password("mypassword")
    db.session.add(user)
    db.session.commit()

    # Invalid password
    bad_resp = client.post(
        "/login",
        data={"username": "csabi", "password": "wrongpassword"},
        follow_redirects=True,
    )
    assert bad_resp.status_code == 401
    assert b"Invalid username or password." in bad_resp.data

    # Valid login
    ok_resp = client.post(
        "/login",
        data={"username": "csabi", "password": "mypassword"},
        follow_redirects=True,
    )
    assert ok_resp.status_code == 200
    assert b"Welcome back, Csabi!" in ok_resp.data
    assert b"Csabi's Desktop" in ok_resp.data

    # Logout via POST
    logout_resp = client.post("/logout", follow_redirects=True)
    assert logout_resp.status_code == 200
    assert b"You have been signed out." in logout_resp.data

    # Log back in and verify Logout via GET also succeeds (no 405 Method Not Allowed)
    client.post("/login", data={"username": "csabi", "password": "mypassword"}, follow_redirects=True)
    logout_get_resp = client.get("/logout", follow_redirects=True)
    assert logout_get_resp.status_code == 200
    assert b"You have been signed out." in logout_get_resp.data

def test_inactive_user_cannot_login(client, app):
    """Verify deactivated users are blocked from logging in."""
    inactive = User(username="inactive_user", display_name="Inactive", is_active=False)
    inactive.set_password("validpass")
    db.session.add(inactive)
    db.session.commit()

    resp = client.post(
        "/login",
        data={"username": "inactive_user", "password": "validpass"},
        follow_redirects=True,
    )
    assert resp.status_code == 403
    assert b"Your account has been deactivated." in resp.data


def test_change_password(client, app):
    """Verify authenticated user can change their own password."""
    user = User(username="member", display_name="Family Member")
    user.set_password("oldpass123")
    db.session.add(user)
    db.session.commit()

    client.post("/login", data={"username": "member", "password": "oldpass123"})

    resp = client.post(
        "/change-password",
        data={
            "current_password": "oldpass123",
            "new_password": "newpass456",
            "confirm_password": "newpass456",
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200
    assert b"Your password has been updated successfully." in resp.data

    updated_user = db.session.scalar(db.select(User).filter_by(username="member"))
    assert updated_user.check_password("newpass456") is True
