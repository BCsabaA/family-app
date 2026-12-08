"""Desktop interface routes (icons, personal bookmarks, theme personalization, and Evening Inbox Review)."""
from datetime import date, datetime, timedelta
from decimal import Decimal
from flask import abort, flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from app.blueprints.desktop import desktop_bp
from app.decorators import get_user_access_level
from app.extensions import db
from app.models.application import Application
from app.models.bookmark import UserBookmark
from app.models.finance import FinanceCategory, Payee, Transaction, TransactionSplit, Wallet
from app.models.note import Note
from app.models.permission import ACCESS_NONE, ACCESS_READ, ACCESS_WRITE, Permission
from app.models.shopping import ShoppingList, OnlineOrder
from app.models.tag import GlobalTag
from app.models.task import TaskItem, TaskProject
from app.models.inventory import InventoryItem
TASK_PRIORITIES = ("LOW", "MEDIUM", "HIGH", "CRITICAL")
from app.models.user import User
from app.services.finance_service import (
    get_budget_performance,
    get_net_worth_by_currency,
    get_or_create_monthly_budget,
)
from app.models.document import DocumentRecord
from app.services.calendar_service import get_unified_calendar_entries
from flask_babel import gettext as _, lazy_gettext as _l


LIGHT_THEMES = {
    "clean-light",
    "nordic-light",
    "blossom-pink",
    "cherry-cream",
}

AVAILABLE_THEMES = {
    # Dark themes
    "default-dark": _l("Midnight Slate (Default)"),
    "ocean-blue": _l("Deep Ocean"),
    "emerald-forest": _l("Emerald Forest"),
    "sunset-amber": _l("Sunset Dusk"),
    "crimson-velvet": _l("Crimson Velvet"),
    "rose-noir": _l("Rose Noir"),
    "warm-espresso": _l("Warm Espresso"),
    # Light themes
    "clean-light": _l("Clean Daylight"),
    "nordic-light": _l("Nordic Frost"),
    "blossom-pink": _l("Blossom Pink"),
    "cherry-cream": _l("Cherry Cream"),
}

POPULAR_ICONS = [
    ("bi-kanban", "Kanban / Project"),
    ("bi-tag-fill", "Tag / Label"),
    ("bi-gift-fill", "Gift / Present"),
    ("bi-house-heart-fill", "Home / Family"),
    ("bi-tools", "Tools / DIY / Repair"),
    ("bi-car-front-fill", "Car / Vehicle"),
    ("bi-lightning-charge-fill", "Urgent / Energy"),
    ("bi-calendar-event", "Calendar / Event"),
    ("bi-heart-pulse-fill", "Health / Medical"),
    ("bi-mortarboard-fill", "Education / Kids"),
    ("bi-tree-fill", "Garden / Outdoor"),
    ("bi-briefcase-fill", "Work / Office"),
    ("bi-globe", "Globe / Web"),
    ("bi-hdd-network", "Server / Homelab"),
    ("bi-newspaper", "News / Article"),
    ("bi-cart4", "Shopping / Store"),
    ("bi-box-seam", "Inventory / Box"),
    ("bi-wallet2", "Finance / Budget"),
    ("bi-check2-square", "Tasks / Checklist"),
    ("bi-play-btn-fill", "Media / Video"),
    ("bi-cloud-fill", "Cloud / Storage"),
    ("bi-camera-video", "Camera / Security"),
    ("bi-book-half", "Docs / Wiki"),
    ("bi-code-slash", "Development / Git"),
]


def _normalize_url(raw_url: str) -> str:
    """Ensure external URLs start with http:// or https:// (or / for internal paths)."""
    url = raw_url.strip()
    if not url:
        return ""
    if url.startswith(("/", "http://", "https://")):
        return url
    return f"https://{url}"


def _get_pending_review_counts() -> dict[str, int]:
    """Return counts of pending transactions, inbox tasks, unassigned notes, uncategorized items, expiring docs, and stock expiry items."""
    from app.models.inventory import InventoryBatch, InventoryItem

    pending_txns = (
        db.session.scalar(
            db.select(db.func.count(Transaction.id)).filter(
                Transaction.is_pending_review.is_(True)
            )
        )
        or 0
    )
    inbox_tasks = (
        db.session.scalar(
            db.select(db.func.count(TaskItem.id)).filter(
                TaskItem.project_id.is_(None),
                TaskItem.status != "DONE",
                TaskItem.is_reviewed.is_(False),
            )
        )
        or 0
    )
    unassigned_notes = (
        db.session.scalar(
            db.select(db.func.count(Note.id)).filter(
                Note.project_id.is_(None),
            )
        )
        or 0
    )
    uncategorized_items = (
        db.session.scalar(
            db.select(db.func.count(InventoryItem.id)).filter(
                InventoryItem.is_active.is_(True),
                InventoryItem.category_id.is_(None),
            )
        )
        or 0
    )
    active_docs = db.session.scalars(
        db.select(DocumentRecord).filter_by(status="ACTIVE")
    ).all()
    expiring_docs_count = sum(
        1 for d in active_docs if d.expiry_state in ("EXPIRED", "EXPIRING_SOON")
    )
    missing_expiry_count = (
        db.session.scalar(
            db.select(db.func.count(InventoryBatch.id))
            .join(InventoryItem, InventoryBatch.item_id == InventoryItem.id)
            .filter(
                InventoryItem.is_active.is_(True),
                InventoryItem.track_expiration.is_(True),
                InventoryBatch.quantity > 0,
                InventoryBatch.expiration_date.is_(None),
            )
        )
        or 0
    )
    expired_stock_count = (
        db.session.scalar(
            db.select(db.func.count(InventoryBatch.id)).filter(
                InventoryBatch.quantity > 0,
                InventoryBatch.expiration_date.is_not(None),
                InventoryBatch.expiration_date < date.today(),
            )
        )
        or 0
    )

    urgent_orders = [
        o for o in db.session.scalars(
            db.select(OnlineOrder).filter(OnlineOrder.status.notin_(("DELIVERED", "CANCELLED")))
        ).all()
        if o.is_pickup_urgent
    ]
    urgent_orders_count = len(urgent_orders)

    pending_payees_count = db.session.scalar(
        db.select(db.func.count(Payee.id)).filter_by(is_pending_review=True)
    ) or 0
    pending_cats_count = db.session.scalar(
        db.select(db.func.count(FinanceCategory.id)).filter_by(is_pending_review=True)
    ) or 0

    return {
        "transactions": pending_txns,
        "tasks": inbox_tasks,
        "notes": unassigned_notes,
        "items": uncategorized_items,
        "documents": expiring_docs_count,
        "missing_expiry": missing_expiry_count,
        "expired_stock": expired_stock_count,
        "orders": urgent_orders_count,
        "pending_master_data": pending_payees_count + pending_cats_count,
        "total": (
            pending_txns
            + inbox_tasks
            + unassigned_notes
            + uncategorized_items
            + expiring_docs_count
            + missing_expiry_count
            + expired_stock_count
            + urgent_orders_count
            + pending_payees_count
            + pending_cats_count
        ),
    }



@desktop_bp.route("/", methods=["GET"])
@login_required
def index():
    """Render the authenticated user's personalized Web OS desktop."""
    active_apps = db.session.scalars(
        db.select(Application)
        .filter_by(is_active=True)
        .order_by(Application.default_sort_order.asc(), Application.name.asc())
    ).all()

    visible_apps = []
    if current_user.is_admin:
        for app_item in active_apps:
            visible_apps.append({"app": app_item, "access_level": ACCESS_WRITE})
    else:
        user_perms = {
            p.app_id: p.access_level
            for p in db.session.scalars(
                db.select(Permission).filter_by(user_id=current_user.id)
            ).all()
        }
        for app_item in active_apps:
            level = user_perms.get(app_item.id, 0)
            if level >= ACCESS_READ:
                visible_apps.append({"app": app_item, "access_level": level})

    personal_bookmarks = db.session.scalars(
        db.select(UserBookmark)
        .filter_by(user_id=current_user.id)
        .order_by(UserBookmark.sort_order.asc(), UserBookmark.name.asc())
    ).all()

    pending_counts = _get_pending_review_counts()

    # Prepare finance widget summary if user has access
    finance_summary = None
    can_view_finance = (
        current_user.is_admin
        or get_user_access_level(current_user, "finance") != ACCESS_NONE
    )
    if can_view_finance:
        today = date.today()
        current_ym = f"{today.year}-{today.month:02d}"
        net_worth = get_net_worth_by_currency()
        budget = get_or_create_monthly_budget(current_ym)
        perf = get_budget_performance(current_ym, include_unplanned=True)

        total_planned = sum(line.planned_amount for line in budget.lines)
        total_actual = sum(p["actual"] for p in perf)
        budget_pct = int(round((total_actual / total_planned) * 100)) if total_planned > 0 else 0

        finance_summary = {
            "net_worth": net_worth,
            "total_planned": total_planned,
            "total_actual": total_actual,
            "budget_pct": budget_pct,
            "pending_txns": pending_counts["transactions"],
            "current_ym": current_ym,
        }

    from app.models.inventory import InventoryItem

    can_write_notes = (
        current_user.is_admin
        or get_user_access_level(current_user, "notes") >= ACCESS_WRITE
    )
    projects = db.session.scalars(
        db.select(TaskProject).filter_by(is_active=True).order_by(TaskProject.code.asc())
    ).all()
    all_tags = db.session.scalars(
        db.select(GlobalTag).filter_by(is_active=True).order_by(GlobalTag.name.asc())
    ).all()
    wallets = db.session.scalars(
        db.select(Wallet).filter_by(is_active=True).order_by(Wallet.name.asc())
    ).all()
    payees = db.session.scalars(
        db.select(Payee).filter_by(is_active=True).order_by(Payee.name.asc())
    ).all()
    fin_categories = db.session.scalars(
        db.select(FinanceCategory).filter_by(is_active=True).order_by(FinanceCategory.name.asc())
    ).all()
    shopping_lists = db.session.scalars(
        db.select(ShoppingList).filter_by(status="ACTIVE").order_by(ShoppingList.name.asc())
    ).all()
    catalog_items = db.session.scalars(
        db.select(InventoryItem).filter_by(is_active=True).order_by(InventoryItem.name.asc())
    ).all()

    upcoming_calendar_days = None
    if current_user.is_admin or get_user_access_level(current_user, "calendar") >= ACCESS_READ:
        today_d = date.today()
        cal_map = get_unified_calendar_entries(
            range_start=today_d,
            range_end=today_d + timedelta(days=7),
            layers={"events", "tasks", "documents", "finance", "holidays", "orders"},
        )
        upcoming_calendar_days = sorted(cal_map.items(), key=lambda kv: kv[0])

    return render_template(
        "desktop/index.html",
        visible_apps=visible_apps,
        personal_bookmarks=personal_bookmarks,
        available_themes=AVAILABLE_THEMES,
        popular_icons=POPULAR_ICONS,
        finance_summary=finance_summary,
        pending_counts=pending_counts,
        can_write_notes=can_write_notes,
        projects=projects,
        all_tags=all_tags,
        wallets=wallets,
        payees=payees,
        fin_categories=fin_categories,
        shopping_lists=shopping_lists,
        catalog_items=catalog_items,
        upcoming_calendar_days=upcoming_calendar_days, today_date=date.today()
    )




# =====================================================================
# EVENING SUMMARY & APPROVAL WORKSPACE (/inbox — v7.7.0)
# =====================================================================
@desktop_bp.route("/inbox", methods=["GET"])
@login_required
def inbox_review():
    """Render the Evening Summary & Pending Review workspace across all modules (v9.6.0)."""
    from app.models.inventory import InventoryBatch, InventoryCategory, InventoryItem

    pending_txns = db.session.scalars(
        db.select(Transaction)
        .filter(Transaction.is_pending_review.is_(True))
        .order_by(Transaction.transaction_date.desc(), Transaction.id.desc())
    ).all()

    inbox_tasks = db.session.scalars(
        db.select(TaskItem)
        .filter(
            TaskItem.project_id.is_(None),
            TaskItem.status != "DONE",
            TaskItem.is_reviewed.is_(False),
        )
        .order_by(TaskItem.created_at.desc(), TaskItem.id.desc())
    ).all()

    unassigned_notes = db.session.scalars(
        db.select(Note)
        .filter(Note.project_id.is_(None))
        .order_by(Note.updated_at.desc(), Note.id.desc())
    ).all()

    uncategorized_items = db.session.scalars(
        db.select(InventoryItem)
        .filter(InventoryItem.is_active.is_(True), InventoryItem.category_id.is_(None))
        .order_by(InventoryItem.name.asc())
    ).all()

    expiring_docs = [
        d for d in db.session.scalars(
            db.select(DocumentRecord)
            .filter_by(status="ACTIVE")
            .order_by(DocumentRecord.valid_until.asc().nullslast())
        ).all()
        if d.expiry_state in ("EXPIRED", "EXPIRING_SOON")
    ]

    urgent_orders = [
        o for o in db.session.scalars(
            db.select(OnlineOrder)
            .filter(OnlineOrder.status.notin_(("DELIVERED", "CANCELLED")))
            .order_by(OnlineOrder.pickup_deadline.asc().nullslast(), OnlineOrder.id.desc())
        ).all()
        if o.is_pickup_urgent
    ]    
    missing_expiry_batches = db.session.scalars(
        db.select(InventoryBatch)
        .join(InventoryItem, InventoryBatch.item_id == InventoryItem.id)
        .filter(
            InventoryItem.is_active.is_(True),
            InventoryItem.track_expiration.is_(True),
            InventoryBatch.quantity > 0,
            InventoryBatch.expiration_date.is_(None),
        )
        .order_by(InventoryItem.name.asc(), InventoryBatch.id.asc())
    ).all()

    expired_batches = db.session.scalars(
        db.select(InventoryBatch)
        .filter(
            InventoryBatch.quantity > 0,
            InventoryBatch.expiration_date.is_not(None),
            InventoryBatch.expiration_date < date.today(),
        )
        .order_by(InventoryBatch.expiration_date.asc(), InventoryBatch.id.asc())
    ).all()

    wallets = db.session.scalars(
        db.select(Wallet).filter_by(is_active=True).order_by(Wallet.name.asc())
    ).all()
    payees = db.session.scalars(
        db.select(Payee).filter_by(is_active=True).order_by(Payee.name.asc())
    ).all()
    fin_categories = db.session.scalars(
        db.select(FinanceCategory).filter_by(is_active=True).order_by(FinanceCategory.name.asc())
    ).all()
    inv_categories = db.session.scalars(
        db.select(InventoryCategory).filter_by(is_active=True).order_by(InventoryCategory.name.asc())
    ).all()
    projects = db.session.scalars(
        db.select(TaskProject).filter_by(is_active=True).order_by(TaskProject.code.asc())
    ).all()
    all_tags = db.session.scalars(
        db.select(GlobalTag).filter_by(is_active=True).order_by(GlobalTag.name.asc())
    ).all()
    users = db.session.scalars(
        db.select(User).order_by(User.display_name.asc())
    ).all()

    pending_payees = db.session.scalars(
        db.select(Payee).filter_by(is_pending_review=True).order_by(Payee.name.asc())
    ).all()
    pending_categories = db.session.scalars(
        db.select(FinanceCategory).filter_by(is_pending_review=True).order_by(FinanceCategory.name.asc())
    ).all()

    return render_template(
        "desktop/inbox.html",
        pending_txns=pending_txns,
        inbox_tasks=inbox_tasks,
        unassigned_notes=unassigned_notes,
        uncategorized_items=uncategorized_items,
        expiring_docs=expiring_docs,
        missing_expiry_batches=missing_expiry_batches,
        expired_batches=expired_batches,
        wallets=wallets,
        payees=payees,
        fin_categories=fin_categories,
        inv_categories=inv_categories,
        projects=projects,
        all_tags=all_tags,
        users=users,
        priorities=TASK_PRIORITIES,
        can_write_notes=True,
        urgent_orders=urgent_orders,
        pending_payees=pending_payees,
        pending_categories=pending_categories,        
    )


@desktop_bp.route("/inbox/transactions/<int:txn_id>/approve", methods=["POST"])
@login_required
def approve_inbox_transaction(txn_id: int):
    """Finalize and approve a pending transaction (assigning wallet, payee, category, amount, description)."""
    txn = db.session.get(Transaction, txn_id)
    if txn is None:
        abort(404)

    wallet_id = request.form.get("source_wallet_id", type=int)
    payee_id = request.form.get("payee_id", type=int) or None
    category_id = request.form.get("category_id", type=int) or None
    raw_amount = request.form.get("total_amount", "").strip()
    description = request.form.get("description", request.form.get("notes", "")).strip() or None

    if wallet_id:
        txn.source_wallet_id = wallet_id
    txn.payee_id = payee_id
    if description is not None:
        txn.description = description[:255]

    if raw_amount:
        try:
            new_total = Decimal(raw_amount)
            if new_total > Decimal("0.00"):
                txn.total_amount = new_total
                if len(txn.splits) == 1:
                    txn.splits[0].amount = new_total
        except Exception:
            pass

    if category_id:
        if txn.splits:
            for sp in txn.splits:
                if sp.category_id is None or len(txn.splits) == 1:
                    sp.category_id = category_id
        else:
            db.session.add(
                TransactionSplit(
                    transaction_id=txn.id,
                    category_id=category_id,
                    amount=txn.total_amount,
                    description=txn.description,
                )
            )

    txn.is_pending_review = False
    db.session.commit()
    flash(_("Transaction #%(id)s (%(amount)s) finalized and approved.", id=txn.id, amount=txn.total_amount), "success")
    return redirect(url_for("desktop.inbox_review"))



@desktop_bp.route("/inbox/transactions/approve-all", methods=["POST"])
@login_required
def approve_all_inbox_transactions():
    """Bulk-approve all currently pending transactions."""
    pending_list = db.session.scalars(
        db.select(Transaction).filter(Transaction.is_pending_review.is_(True))
    ).all()
    count = len(pending_list)
    for txn in pending_list:
        txn.is_pending_review = False
    db.session.commit()
    flash(_("Approved %(count)d pending transaction(s).", count=count), "success")
    return redirect(url_for("desktop.inbox_review"))


@desktop_bp.route("/inbox/tasks/<int:task_id>/assign", methods=["POST"])
@login_required
def assign_inbox_task(task_id: int):
    """Assign an Inbox task to a project, priority, assignee, or due date from the Evening Review."""
    task = db.session.get(TaskItem, task_id)
    if task is None:
        abort(404)

    project_id = request.form.get("project_id", type=int) or None
    priority = request.form.get("priority", "").strip().upper()
    assignee_id = request.form.get("assignee_id", type=int) or None
    raw_due = request.form.get("due_date", "").strip()

    task.project_id = project_id
    if priority in TASK_PRIORITIES:
        task.priority = priority
    task.assignee_id = assignee_id
    if raw_due:
        try:
            task.due_date = datetime.strptime(raw_due, "%Y-%m-%d").date()
        except ValueError:
            pass
    task.is_reviewed = True
    db.session.commit()
    flash(_("Task '%(title)s' organized.", title=task.title), "success")
    return redirect(url_for("desktop.inbox_review"))


@desktop_bp.route("/inbox/notes/<int:note_id>/assign", methods=["POST"])
@login_required
def assign_inbox_note(note_id: int):
    """Assign an unassigned note to a project and sync its Markdown frontmatter."""
    from app.services.note_service import read_note_body, update_note

    note = db.session.get(Note, note_id)
    if note is None:
        abort(404)

    project_id = request.form.get("project_id", type=int) or None
    if project_id:
        tag_ids = [t.id for t in note.tags]
        update_note(
            note_id=note.id,
            title=note.title,
            content=read_note_body(note),
            project_id=project_id,
            is_pinned=note.is_pinned,
            tag_ids=tag_ids,
        )
        flash(_("Note '%(title)s' assigned to project.", title=note.title), "success")
    return redirect(url_for("desktop.inbox_review"))

@desktop_bp.route("/inbox/items/<int:item_id>/categorize", methods=["POST"])
@login_required
def categorize_inbox_item(item_id: int):
    """Assign an InventoryCategory (and optional stocked flag) to an uncategorized active catalog item."""
    from app.models.inventory import InventoryItem

    item = db.session.get(InventoryItem, item_id)
    if item is None:
        abort(404)

    category_id = request.form.get("category_id", type=int) or None
    if "is_stocked" in request.form:
        item.is_stocked = request.form.get("is_stocked") == "1"

    if category_id:
        item.category_id = category_id
        db.session.commit()
        flash(_("Catalog item '%(name)s' assigned to category.", name=item.name), "success")
    else:
        flash(_("Please select a product category."), "warning")

    return redirect(url_for("desktop.inbox_review"))

@desktop_bp.route("/inbox/batches/<int:batch_id>/set-expiry", methods=["POST"])
@login_required
def set_inbox_batch_expiry(batch_id: int):
    """Set or update the expiration date of a stock batch directly from Evening Review (v9.6.0)."""
    from app.models.inventory import InventoryBatch
    from app.services.inventory_service import InventoryServiceError, edit_batch

    batch = db.session.get(InventoryBatch, batch_id)
    if batch is None:
        abort(404)

    exp_str = request.form.get("expiration_date", "").strip()
    if not exp_str:
        flash(_("Please select an expiration date."), "warning")
        return redirect(url_for("desktop.inbox_review"))

    try:
        exp_date = date.fromisoformat(exp_str)
        edit_batch(batch_id=batch.id, expiration_date=exp_date, batch_code=batch.batch_code)
        flash(_("Expiration date set to %(date)s for '%(name)s'.", date=exp_date.isoformat(), name=batch.item.name), "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(_("Could not set expiration date: %(error)s", error=exc), "danger")

    return redirect(url_for("desktop.inbox_review"))


@desktop_bp.route("/inbox/batches/<int:batch_id>/split-expiry", methods=["POST"])
@login_required
def split_inbox_batch_expiry(batch_id: int):
    """Split part of a missing-expiry batch into a new batch with an expiration date from Evening Review (v9.6.0)."""
    from app.models.inventory import InventoryBatch
    from app.services.inventory_service import InventoryServiceError, split_batch

    batch = db.session.get(InventoryBatch, batch_id)
    if batch is None:
        abort(404)

    split_qty = request.form.get("split_quantity", "").strip()
    exp_str = request.form.get("expiration_date", "").strip()
    if not split_qty or not exp_str:
        flash(_("Split quantity and expiration date are required."), "warning")
        return redirect(url_for("desktop.inbox_review"))

    try:
        exp_date = date.fromisoformat(exp_str)
        split_batch(
            batch_id=batch.id,
            split_quantity=split_qty,
            new_expiration_date=exp_date,
        )
        flash(_("Split %(qty)s %(unit)s of '%(name)s' with expiry %(date)s.", qty=split_qty, unit=batch.item.unit.code, name=batch.item.name, date=exp_date.isoformat()), "success")
    except (InventoryServiceError, ValueError) as exc:
        flash(_("Could not split batch: %(error)s", error=exc), "danger")

    return redirect(url_for("desktop.inbox_review"))


@desktop_bp.route("/inbox/batches/<int:batch_id>/scrap", methods=["POST"])
@login_required
def scrap_inbox_batch(batch_id: int):
    """Scrap an entire expired stock batch directly from Evening Review (v9.6.0)."""
    from app.models.inventory import InventoryBatch
    from app.services.inventory_service import InventoryServiceError, issue_stock

    batch = db.session.get(InventoryBatch, batch_id)
    if batch is None:
        abort(404)

    try:
        item_name = batch.item.name
        qty = batch.quantity
        unit_code = batch.item.unit.code
        issue_stock(
            batch_id=batch.id,
            quantity=qty,
            movement_type="SCRAP",
            note="Scrapped expired batch during Evening Review",
        )
        flash(_("Scrapped expired batch: %(qty)s %(unit)s of '%(name)s'.", qty=qty, unit=unit_code, name=item_name), "info")
    except (InventoryServiceError, ValueError) as exc:
        flash(_("Could not scrap batch: %(error)s", error=exc), "danger")

    return redirect(url_for("desktop.inbox_review"))


@desktop_bp.route("/bookmarks/add", methods=["POST"])
@login_required
def add_bookmark():
    """Add a new personal external bookmark to the current user's desktop."""
    name = request.form.get("name", "").strip()
    target_url = _normalize_url(request.form.get("target_url", ""))
    icon_class = request.form.get("icon_class", "bi-globe").strip() or "bi-globe"
    icon_color = request.form.get("icon_color", "#0d6efd").strip() or "#0d6efd"
    sort_order = request.form.get("sort_order", "100", type=int) or 100

    if not name or not target_url:
        flash(_("Bookmark title and URL are required."), "warning")
        return redirect(url_for("desktop.index"))

    bookmark = UserBookmark(
        user_id=current_user.id,
        name=name[:120],
        target_url=target_url[:512],
        icon_class=icon_class[:64],
        icon_color=icon_color[:32],
        sort_order=sort_order,
    )
    db.session.add(bookmark)
    db.session.commit()
    flash(_("Added shortcut '%(name)s' to your desktop.", name=bookmark.name), "success")
    return redirect(url_for("desktop.index"))


@desktop_bp.route("/bookmarks/<int:bookmark_id>/edit", methods=["POST"])
@login_required
def edit_bookmark(bookmark_id: int):
    """Update an existing personal bookmark owned by the current user."""
    bookmark = db.session.get(UserBookmark, bookmark_id)
    if bookmark is None:
        abort(404)
    if bookmark.user_id != current_user.id:
        abort(403)

    name = request.form.get("name", "").strip()
    target_url = _normalize_url(request.form.get("target_url", ""))
    icon_class = request.form.get("icon_class", "bi-globe").strip() or "bi-globe"
    icon_color = request.form.get("icon_color", "#0d6efd").strip() or "#0d6efd"
    sort_order = request.form.get("sort_order", bookmark.sort_order, type=int)

    if not name or not target_url:
        flash(_("Bookmark title and URL cannot be empty."), "warning")
        return redirect(url_for("desktop.index"))

    bookmark.name = name[:120]
    bookmark.target_url = target_url[:512]
    bookmark.icon_class = icon_class[:64]
    bookmark.icon_color = icon_color[:32]
    bookmark.sort_order = sort_order if sort_order is not None else 100
    db.session.commit()
    flash(_("Updated shortcut '%(name)s'.", name=bookmark.name), "success")
    return redirect(url_for("desktop.index"))


@desktop_bp.route("/bookmarks/<int:bookmark_id>/delete", methods=["POST"])
@login_required
def delete_bookmark(bookmark_id: int):
    """Delete a personal bookmark owned by the current user."""
    bookmark = db.session.get(UserBookmark, bookmark_id)
    if bookmark is None:
        abort(404)
    if bookmark.user_id != current_user.id:
        abort(403)

    name = bookmark.name
    db.session.delete(bookmark)
    db.session.commit()
    flash(_("Removed shortcut '%(name)s'.", name=name), "info")
    return redirect(url_for("desktop.index"))


@desktop_bp.route("/theme", methods=["POST"])
@login_required
def update_theme():
    """Update the current user's desktop wallpaper/theme preference."""
    selected_theme = request.form.get("desktop_theme", "default-dark").strip()
    if selected_theme not in AVAILABLE_THEMES:
        flash(_("Invalid desktop theme selected."), "warning")
        return redirect(url_for("desktop.index"))

    current_user.desktop_theme = selected_theme
    db.session.commit()
    flash(_("Desktop theme changed to '%(theme)s'.", theme=AVAILABLE_THEMES[selected_theme]), "success")
    return redirect(url_for("desktop.index"))
