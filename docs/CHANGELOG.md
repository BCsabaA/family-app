# Changelog

All notable changes to `family-app` are documented in this file.
Versioning follows the project's `X.Y.Z` scheme:
- **X:** New application module added to the suite
- **Y:** New feature or enhancement added
- **Z:** Bug fixes, patches, or minor maintenance

## [0.3.0] - 2026-11-05
### Added
- `Application` (`core_applications`), `Permission` (`core_permissions`), and `UserBookmark` (`core_user_bookmarks`) database models.
- Role-Based Access Control (RBAC) decorators (`@admin_required`, `@require_permission`) with automatic `WRITE` enforcement on mutating HTTP requests.
- Automatic seeding of built-in core applications (`admin`, `docs`) during `flask admin init-db`.
- Customizable "Web OS" Desktop interface with permission-filtered system app icons, private user bookmarks CRUD (`add`, `edit`, `delete`), new-tab launching (`target="_blank"`), and 5 selectable desktop themes.
- Comprehensive RBAC and Desktop test suite (`tests/test_desktop_rbac.py`).

## [0.2.0] - 2026-11-04
### Added
- `User` database model (`core_users` table) with salted password hashing (`Werkzeug`).
- Automatic initial Admin bootstrap (`ensure_initial_admin`) from `.env` variables and `flask admin` CLI commands (`init-db`, `create-user`).
- Authentication blueprint (`/login`, `/logout`, `/change-password`) and protected Desktop landing route (`/`).
- Bootstrap 5 dark-mode Web OS login screen, bottom taskbar, and password change modal.
- Automated authentication and CLI test suite (`tests/test_auth.py`).

## [0.1.1] - 2026-11-04
### Fixed
- Resolved `ModuleNotFoundError: No module named 'app'` when invoking `pytest` directly by adding `pythonpath = ["."]` to `pyproject.toml`.

## [0.1.0] - 2026-11-04
### Added
- Initial project structure using Flask Application Factory pattern (`app/__init__.py`, `app/config.py`, `app/extensions.py`).
- Healthcheck endpoint (`GET /health`) returning service status and version metadata.
- Production-ready `Dockerfile` with Gunicorn and non-root user execution.
- `docker-compose.yml` supporting connection to an existing host PostgreSQL server by default, plus an optional `standalone` profile for self-contained deployments.
- `pytest` test suite and fixtures (`tests/conftest.py`, `tests/test_factory.py`).
