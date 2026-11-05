"""RBAC permission helpers and route protection decorators."""
from functools import wraps
from flask import abort, request
from flask_login import current_user, login_required
from app.extensions import db
from app.models.application import Application
from app.models.permission import ACCESS_LEVEL_MAP, ACCESS_NONE, ACCESS_READ, ACCESS_WRITE, Permission

MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def resolve_access_level(level: int | str) -> int:
    """Convert string or integer access level to canonical integer value."""
    if isinstance(level, int):
        return level
    return ACCESS_LEVEL_MAP.get(str(level).upper(), ACCESS_READ)


def get_user_access_level(user, app_slug: str) -> int:
    """Return the effective access level (0=NONE, 1=READ, 2=WRITE) for a user and app."""
    if not user or not getattr(user, "is_authenticated", False) or not getattr(user, "is_active", False):
        return ACCESS_NONE

    if getattr(user, "is_admin", False):
        return ACCESS_WRITE

    app_record = db.session.scalar(db.select(Application).filter_by(slug=app_slug))
    if app_record is None or not app_record.is_active:
        return ACCESS_NONE

    perm = db.session.scalar(
        db.select(Permission).filter_by(user_id=user.id, app_id=app_record.id)
    )
    if perm is None:
        return ACCESS_NONE

    return perm.access_level


def admin_required(view_func):
    """Restrict route access strictly to global administrators."""

    @wraps(view_func)
    @login_required
    def wrapped(*args, **kwargs):
        if not current_user.is_admin:
            abort(403)
        return view_func(*args, **kwargs)

    return wrapped


def require_permission(app_slug: str, min_level: int | str = ACCESS_READ):
    """Enforce per-app RBAC permissions on a Flask route.

    Mutating HTTP methods (POST, PUT, PATCH, DELETE) automatically require WRITE access.
    """
    required_int = resolve_access_level(min_level)

    def decorator(view_func):
        @wraps(view_func)
        @login_required
        def wrapped(*args, **kwargs):
            effective_required = required_int
            if request.method in MUTATING_METHODS and effective_required < ACCESS_WRITE:
                effective_required = ACCESS_WRITE

            user_level = get_user_access_level(current_user, app_slug)
            if user_level < effective_required:
                abort(403)
            return view_func(*args, **kwargs)

        return wrapped

    return decorator
