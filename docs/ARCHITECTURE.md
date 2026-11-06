# Architecture Overview

## 1. Modular Monolith Design (Flask Blueprints)
`family-app` uses the Flask **Application Factory** pattern (`create_app()` in `app/__init__.py`) combined with modular **Blueprints**:

| Blueprint | URL Prefix | Purpose |
| :--- | :--- | :--- |
| `auth` | `/` | Login, logout, and self-service password updates |
| `desktop` | `/` | Personalized Web OS desktop, private bookmarks, and theme switching |
| `admin` | `/admin` | User administration, app registry, and RBAC permission matrix |
| `docs` | `/docs` | Dynamic Markdown documentation reader |

When adding a new application module in future major releases (e.g., `v2.0.0` Inventory):
1. Create a new blueprint package under `app/blueprints/<module_name>/`.
2. Define module tables under `app/models/` using a dedicated table prefix (e.g., `inv_`).
3. Protect routes using `@require_permission('<module_slug>', 'READ')` or `'WRITE'`.
4. Register the blueprint in `app/__init__.py` and add its metadata entry to `core_applications`.

---

## 2. Shared Database & Naming Conventions
All modules share a single PostgreSQL database to allow cross-application queries and foreign key relationships (for example, linking a Shopping List item to an Inventory product or an Expense record).

Core platform tables use the `core_` prefix:
- `core_users`: User accounts, password hashes, admin flags, and desktop themes.
- `core_applications`: Internal Flask modules and admin-shared external shortcuts.
- `core_permissions`: Many-to-many RBAC mapping between users and applications (`0 = NONE`, `1 = READ`, `2 = WRITE`).
- `core_user_bookmarks`: Private external web links belonging to individual users.

---

## 3. Role-Based Access Control (RBAC) Flow
Route protection is enforced on the backend via decorators in `app/decorators.py`:
- `@admin_required`: Restricts access strictly to users with `is_admin = True`.
- `@require_permission(app_slug, min_level)`: Checks `get_user_access_level(current_user, app_slug)`. Any mutating HTTP method (`POST`, `PUT`, `PATCH`, `DELETE`) automatically requires `WRITE` (`2`) permission.
