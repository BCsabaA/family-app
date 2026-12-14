"""Routes and controllers for the Centralized Master Data Hub and Finance Master Data (v7.1.0)."""
from __future__ import annotations

from datetime import datetime, time, timezone
from decimal import Decimal
from flask import flash, redirect, render_template, request, url_for, jsonify, abort
from flask_babel import gettext as _
from flask_login import current_user, login_required
from sqlalchemy import func
from app.blueprints.desktop.routes import POPULAR_ICONS
from app.blueprints.master_data import master_data_bp
from app.decorators import require_permission
from app.extensions import db
from app.models.finance import FinanceCategory, Payee, Wallet
from app.models.inventory import (
    InventoryBin,
    InventoryCategory,
    InventoryItem,
    InventoryLocation,
    InventoryUnit,
)
from app.models.shopping import Country, Currency, Store, ShoppingList
from app.models.tag import GlobalTag
from app.models.user import User
from app.models.task import TaskProject
PROJECT_STATUSES = ["PLANNED", "ACTIVE", "ON_HOLD", "COMPLETED", "ARCHIVED"]
from app.services.task_service import resolve_tags, slugify_tag
from app.models.document import DocumentType
from app.models.calendar import CalendarCategory


PAYEE_TYPES = ["MERCHANT", "CARRIER", "EMPLOYER", "FINANCIAL", "UTILITY", "OTHER"]
FINANCE_CATEGORY_TYPES = ["EXPENSE", "INCOME", "SAVING"]


def _redirect_back(default_endpoint: str = "master_data.index"):
    """Redirect to the 'next' form/query target if safe, otherwise to default_endpoint."""
    next_url = request.form.get("next") or request.args.get("next")
    if next_url and next_url.startswith("/"):
        return redirect(next_url)
    return redirect(url_for(default_endpoint))


def _apply_common_audit_filters(stmt, model):
    """Apply standard is_active, created_by_id, created_from, and created_to filters."""
    status = request.args.get("status", "all").strip().lower()
    if status == "active":
        stmt = stmt.filter(model.is_active.is_(True))
    elif status == "inactive":
        stmt = stmt.filter(model.is_active.is_(False))
    elif status == "pending" and hasattr(model, "is_pending_review"):
        stmt = stmt.filter(model.is_pending_review.is_(True))

    created_by = request.args.get("created_by_id", "").strip()
    if created_by == "system":
        stmt = stmt.filter(model.created_by_id.is_(None))
    elif created_by.isdigit():
        stmt = stmt.filter(model.created_by_id == int(created_by))

    created_from = request.args.get("created_from", "").strip()
    if created_from:
        try:
            dt_from = datetime.combine(
                datetime.strptime(created_from, "%Y-%m-%d").date(),
                time.min,
                tzinfo=timezone.utc,
            )
            stmt = stmt.filter(model.created_at >= dt_from)
        except ValueError:
            pass

    created_to = request.args.get("created_to", "").strip()
    if created_to:
        try:
            dt_to = datetime.combine(
                datetime.strptime(created_to, "%Y-%m-%d").date(),
                time.max,
                tzinfo=timezone.utc,
            )
            stmt = stmt.filter(model.created_at <= dt_to)
        except ValueError:
            pass

    return stmt


def _entity_counts(model) -> dict[str, int]:
    """Return total and active counts for a master data model."""
    total = db.session.scalar(db.select(func.count()).select_from(model)) or 0
    active = (
        db.session.scalar(
            db.select(func.count()).select_from(model).filter(model.is_active.is_(True))
        )
        or 0
    )
    return {"total": total, "active": active, "inactive": total - active}


@master_data_bp.route("/", methods=["GET"])
@login_required
def index():
    """Render the centralized Master Data Hub overview page."""
    counts = {
        "payees": _entity_counts(Payee),
        "wallets": _entity_counts(Wallet),
        "finance_categories": _entity_counts(FinanceCategory),
        "items": _entity_counts(InventoryItem),
        "inventory_categories": _entity_counts(InventoryCategory),
        "locations": _entity_counts(InventoryLocation),
        "bins": _entity_counts(InventoryBin),
        "units": _entity_counts(InventoryUnit),
        "stores": _entity_counts(Store),
        "countries": _entity_counts(Country),
        "currencies": _entity_counts(Currency),
        "projects": _entity_counts(TaskProject),
        "tags": _entity_counts(GlobalTag),
        "document_types": _entity_counts(DocumentType),
        "calendar_categories": _entity_counts(CalendarCategory),
        
    }

    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()
    currencies = db.session.scalars(
        db.select(Currency).filter_by(is_active=True).order_by(Currency.code.asc())
    ).all()
    stores = db.session.scalars(
        db.select(Store).filter_by(is_active=True).order_by(Store.name.asc())
    ).all()
    fin_categories = db.session.scalars(
        db.select(FinanceCategory).filter_by(is_active=True).order_by(FinanceCategory.name.asc())
    ).all()
    inv_categories = db.session.scalars(
        db.select(InventoryCategory).order_by(InventoryCategory.name.asc())
    ).all()
    locations = db.session.scalars(
        db.select(InventoryLocation).order_by(InventoryLocation.code.asc())
    ).all()
    bins = db.session.scalars(
        db.select(InventoryBin).order_by(InventoryBin.name.asc())
    ).all()
    units = db.session.scalars(
        db.select(InventoryUnit).order_by(InventoryUnit.code.asc())
    ).all()
    document_types = db.session.scalars(
        db.select(DocumentType).order_by(DocumentType.name.asc())
    ).all()
    

    return render_template(
        "master_data/index.html",
        counts=counts,
        users=users,
        currencies=currencies,
        stores=stores,
        fin_categories=fin_categories,
        inv_categories=inv_categories,
        locations=locations,
        bins=bins,
        units=units,
        payee_types=PAYEE_TYPES,
        fin_category_types=FINANCE_CATEGORY_TYPES,
        popular_icons=POPULAR_ICONS,
        document_types=document_types,
    )
	


# =====================================================================
# 1. PAYEES MASTER DATA (/master-data/payees)
# =====================================================================
@master_data_bp.route("/payees", methods=["GET"])
@require_permission("finance", "READ")
def payees_list():
    """List and filter all Payees across all attributes + audit fields."""
    q = request.args.get("q", "").strip()
    category_type = request.args.get("category_type", "").strip().upper()
    store_id = request.args.get("store_id", type=int)
    raw_default_category = request.args.get("default_category_id", "").strip().lower()

    stmt = db.select(Payee)
    if q:
        stmt = stmt.filter(Payee.name.ilike(f"%{q}%"))
    if category_type in PAYEE_TYPES:
        stmt = stmt.filter(Payee.category_type == category_type)
    if store_id:
        stmt = stmt.filter(Payee.store_id == store_id)
    if raw_default_category in ("none", "0"):
        stmt = stmt.filter(Payee.default_category_id.is_(None))
    elif raw_default_category.isdigit():
        stmt = stmt.filter(Payee.default_category_id == int(raw_default_category))

    stmt = _apply_common_audit_filters(stmt, Payee)
    payees = db.session.scalars(stmt.order_by(Payee.is_active.desc(), Payee.name.asc())).all()

    stores = db.session.scalars(db.select(Store).order_by(Store.name.asc())).all()
    fin_categories = db.session.scalars(
        db.select(FinanceCategory).order_by(FinanceCategory.name.asc())
    ).all()
    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()

    return render_template(
        "master_data/payees.html",
        payees=payees,
        stores=stores,
        fin_categories=fin_categories,
        users=users,
        payee_types=PAYEE_TYPES,
    )


@master_data_bp.route("/payees/save", methods=["POST"])
@require_permission("finance", "WRITE")
def save_payee():
    """Create or update a Payee master data record."""
    payee_id = request.form.get("payee_id", type=int)
    name = request.form.get("name", "").strip()
    category_type = request.form.get("category_type", "MERCHANT").strip().upper()
    store_id = request.form.get("store_id", type=int) or None
    default_category_id = request.form.get("default_category_id", type=int) or None

    if not name:
        flash(_("Payee name is required."), "danger")
        return _redirect_back("master_data.payees_list")

    if category_type not in PAYEE_TYPES:
        category_type = "MERCHANT"

    duplicate = db.session.scalar(
        db.select(Payee).filter(func.lower(Payee.name) == name.lower())
    )
    if duplicate and duplicate.id != payee_id:
        flash(_("Payee '%(name)s' already exists.", name=name), "danger")
        return _redirect_back("master_data.payees_list")

    if payee_id:
        payee = db.session.get(Payee, payee_id)
        if not payee:
            flash(_("Payee not found."), "danger")
            return _redirect_back("master_data.payees_list")
        payee.name = name[:120]
        payee.category_type = category_type
        payee.store_id = store_id
        payee.default_category_id = default_category_id
        payee.is_pending_review = False

        flash(_("Payee '%(name)s' updated.", name=payee.name), "success")
    else:
        payee = Payee(
            name=name[:120],
            category_type=category_type,
            store_id=store_id,
            default_category_id=default_category_id,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(payee)
        flash(_("Payee '%(name)s' created.", name=payee.name), "success")

    db.session.commit()
    return _redirect_back("master_data.payees_list")


@master_data_bp.route("/payees/<int:payee_id>/toggle", methods=["POST"])
@require_permission("finance", "WRITE")
def toggle_payee(payee_id: int):
    """Activate or deactivate a Payee without deleting historical references."""
    payee = db.session.get(Payee, payee_id)
    if not payee:
        flash(_("Payee not found."), "danger")
        return _redirect_back("master_data.payees_list")

    payee.is_active = not payee.is_active
    db.session.commit()
    flash(_("Payee '%(name)s' activated.", name=payee.name) if payee.is_active else _("Payee '%(name)s' deactivated.", name=payee.name), "info")
    return _redirect_back("master_data.payees_list")


# =====================================================================
# 2. WALLETS MASTER DATA (/master-data/wallets)
# =====================================================================
@master_data_bp.route("/wallets", methods=["GET"])
@require_permission("finance", "READ")
def wallets_list():
    """List and filter all Wallets across all attributes + audit fields."""
    q = request.args.get("q", "").strip()
    owner_id = request.args.get("owner_id", type=int)
    currency_code = request.args.get("currency_code", "").strip().upper()
    budget_flag = request.args.get("is_budget_included", "all").strip().lower()

    stmt = db.select(Wallet)
    if q:
        stmt = stmt.filter(Wallet.name.ilike(f"%{q}%"))
    if owner_id:
        stmt = stmt.filter(Wallet.owner_id == owner_id)
    if currency_code:
        stmt = stmt.filter(Wallet.currency_code == currency_code)
    if budget_flag == "yes":
        stmt = stmt.filter(Wallet.is_budget_included.is_(True))
    elif budget_flag == "no":
        stmt = stmt.filter(Wallet.is_budget_included.is_(False))

    stmt = _apply_common_audit_filters(stmt, Wallet)
    wallets = db.session.scalars(stmt.order_by(Wallet.is_active.desc(), Wallet.name.asc())).all()

    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()
    currencies = db.session.scalars(db.select(Currency).order_by(Currency.code.asc())).all()

    return render_template(
        "master_data/wallets.html",
        wallets=wallets,
        users=users,
        currencies=currencies,
        popular_icons=POPULAR_ICONS,
    )


@master_data_bp.route("/wallets/save", methods=["POST"])
@require_permission("finance", "WRITE")
def save_wallet():
    """Create or update a Wallet master data record."""
    wallet_id = request.form.get("wallet_id", type=int)
    name = request.form.get("name", "").strip()
    owner_id = request.form.get("owner_id", type=int) or None
    currency_code = request.form.get("currency_code", "HUF").strip().upper()
    raw_initial = request.form.get("initial_balance", "0").strip()
    color_code = request.form.get("color_code", "#198754").strip()
    icon_class = request.form.get("icon_class", "bi-wallet2").strip()
    is_budget_included = request.form.get("is_budget_included") == "1"

    if not name:
        flash(_("Wallet name is required."), "danger")
        return _redirect_back("master_data.wallets_list")

    try:
        initial_balance = Decimal(raw_initial or "0")
    except Exception:
        initial_balance = Decimal("0.00")

    if wallet_id:
        wallet = db.session.get(Wallet, wallet_id)
        if not wallet:
            flash(_("Wallet not found."), "danger")
            return _redirect_back("master_data.wallets_list")
        wallet.name = name[:100]
        wallet.owner_id = owner_id
        wallet.currency_code = currency_code
        wallet.initial_balance = initial_balance
        wallet.color_code = color_code
        wallet.icon_class = icon_class
        wallet.is_budget_included = is_budget_included
        flash(_("Wallet '%(name)s' updated.", name=wallet.name), "success")
    else:
        wallet = Wallet(
            name=name[:100],
            owner_id=owner_id,
            currency_code=currency_code,
            initial_balance=initial_balance,
            color_code=color_code,
            icon_class=icon_class,
            is_budget_included=is_budget_included,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(wallet)
        flash(_("Wallet '%(name)s' created.", name=wallet.name), "success")

    db.session.commit()
    return _redirect_back("master_data.wallets_list")


@master_data_bp.route("/wallets/<int:wallet_id>/toggle", methods=["POST"])
@require_permission("finance", "WRITE")
def toggle_wallet(wallet_id: int):
    """Activate or deactivate a Wallet."""
    wallet = db.session.get(Wallet, wallet_id)
    if not wallet:
        flash(_("Wallet not found."), "danger")
        return _redirect_back("master_data.wallets_list")

    wallet.is_active = not wallet.is_active
    db.session.commit()
    flash(_("Wallet '%(name)s' activated.", name=wallet.name) if wallet.is_active else _("Wallet '%(name)s' deactivated.", name=wallet.name), "info")
    return _redirect_back("master_data.wallets_list")


# =====================================================================
# 3. FINANCE CATEGORIES MASTER DATA (/master-data/finance-categories)
# =====================================================================
@master_data_bp.route("/finance-categories", methods=["GET"])
@require_permission("finance", "READ")
def finance_categories_list():
    """List and filter all Finance Categories across all attributes + audit fields."""
    q = request.args.get("q", "").strip()
    cat_type = request.args.get("type", "").strip().upper()
    inv_category_id = request.args.get("inv_category_id", type=int)

    stmt = db.select(FinanceCategory)
    if q:
        stmt = stmt.filter(FinanceCategory.name.ilike(f"%{q}%"))
    if cat_type in FINANCE_CATEGORY_TYPES:
        stmt = stmt.filter(FinanceCategory.type == cat_type)
    if inv_category_id:
        stmt = stmt.filter(FinanceCategory.inv_category_id == inv_category_id)

    stmt = _apply_common_audit_filters(stmt, FinanceCategory)
    categories = db.session.scalars(
        stmt.order_by(
            FinanceCategory.is_active.desc(),
            FinanceCategory.sort_order.asc(),
            FinanceCategory.name.asc(),
        )
    ).all()

    inv_categories = db.session.scalars(
        db.select(InventoryCategory).order_by(InventoryCategory.name.asc())
    ).all()
    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()

    return render_template(
        "master_data/finance_categories.html",
        categories=categories,
        inv_categories=inv_categories,
        users=users,
        fin_category_types=FINANCE_CATEGORY_TYPES,
        popular_icons=POPULAR_ICONS,
    )


@master_data_bp.route("/finance-categories/save", methods=["POST"])
@require_permission("finance", "WRITE")
def save_finance_category():
    """Create or update a FinanceCategory master data record."""
    category_id = request.form.get("category_id", type=int)
    name = request.form.get("name", "").strip()
    cat_type = request.form.get("type", "EXPENSE").strip().upper()
    inv_category_id = request.form.get("inv_category_id", type=int) or None
    color_code = request.form.get("color_code", "#0d6efd").strip()
    icon_class = request.form.get("icon_class", "bi-tag-fill").strip()
    sort_order = request.form.get("sort_order", type=int) or 100

    if not name:
        flash(_("Category name is required."), "danger")
        return _redirect_back("master_data.finance_categories_list")

    if cat_type not in FINANCE_CATEGORY_TYPES:
        cat_type = "EXPENSE"

    duplicate = db.session.scalar(
        db.select(FinanceCategory).filter(func.lower(FinanceCategory.name) == name.lower())
    )
    if duplicate and duplicate.id != category_id:
        flash(_("Finance Category '%(name)s' already exists.", name=name), "danger")
        return _redirect_back("master_data.finance_categories_list")

    if category_id:
        cat = db.session.get(FinanceCategory, category_id)
        if not cat:
            flash(_("Finance Category not found."), "danger")
            return _redirect_back("master_data.finance_categories_list")
        cat.name = name[:100]
        cat.type = cat_type
        cat.inv_category_id = inv_category_id
        cat.color_code = color_code
        cat.icon_class = icon_class
        cat.sort_order = sort_order
        cat.is_pending_review = False
        
        flash(_("Finance Category '%(name)s' updated.", name=cat.name), "success")
    else:
        cat = FinanceCategory(
            name=name[:100],
            type=cat_type,
            inv_category_id=inv_category_id,
            color_code=color_code,
            icon_class=icon_class,
            sort_order=sort_order,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(cat)
        flash(_("Finance Category '%(name)s' created.", name=cat.name), "success")

    db.session.commit()
    return _redirect_back("master_data.finance_categories_list")


@master_data_bp.route("/finance-categories/<int:category_id>/toggle", methods=["POST"])
@require_permission("finance", "WRITE")
def toggle_finance_category(category_id: int):
    """Activate or deactivate a FinanceCategory."""
    cat = db.session.get(FinanceCategory, category_id)
    if not cat:
        flash(_("Finance Category not found."), "danger")
        return _redirect_back("master_data.finance_categories_list")

    cat.is_active = not cat.is_active
    db.session.commit()
    flash(_("Finance Category '%(name)s' activated.", name=cat.name) if cat.is_active else _("Finance Category '%(name)s' deactivated.", name=cat.name), "info")
    return _redirect_back("master_data.finance_categories_list")

# =====================================================================
# 4. CATALOG ITEMS MASTER DATA (/master-data/items)
# =====================================================================
@master_data_bp.route("/items", methods=["GET"])
@require_permission("inventory", "READ")
def items_list():
    """List and filter all Catalog Items across all attributes + audit fields."""
    q = request.args.get("q", "").strip()
    raw_category = request.args.get("category_id", "").strip().lower()
    unit_id = request.args.get("unit_id", type=int)
    default_bin_id = request.args.get("default_bin_id", type=int)
    stocked_flag = request.args.get("is_stocked", "all").strip().lower()

    stmt = db.select(InventoryItem)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                InventoryItem.name.ilike(like_q),
                InventoryItem.sku.ilike(like_q),
                InventoryItem.notes.ilike(like_q),
            )
        )
    if raw_category in ("none", "0"):
        stmt = stmt.filter(InventoryItem.category_id.is_(None))
    elif raw_category.isdigit():
        stmt = stmt.filter(InventoryItem.category_id == int(raw_category))
    if unit_id:
        stmt = stmt.filter(InventoryItem.unit_id == unit_id)
    if default_bin_id:
        stmt = stmt.filter(InventoryItem.default_bin_id == default_bin_id)
    if stocked_flag == "yes":
        stmt = stmt.filter(InventoryItem.is_stocked.is_(True))
    elif stocked_flag == "no":
        stmt = stmt.filter(InventoryItem.is_stocked.is_(False))

    stmt = _apply_common_audit_filters(stmt, InventoryItem)
    items = db.session.scalars(
        stmt.order_by(InventoryItem.is_active.desc(), InventoryItem.name.asc())
    ).all()

    inv_categories = db.session.scalars(
        db.select(InventoryCategory).order_by(InventoryCategory.name.asc())
    ).all()
    units = db.session.scalars(
        db.select(InventoryUnit).order_by(InventoryUnit.code.asc())
    ).all()
    bins = db.session.scalars(
        db.select(InventoryBin).order_by(InventoryBin.name.asc())
    ).all()
    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()

    return render_template(
        "master_data/items.html",
        items=items,
        inv_categories=inv_categories,
        units=units,
        bins=bins,
        users=users,
    )


@master_data_bp.route("/items/save", methods=["POST"])
@require_permission("inventory", "WRITE")
def save_item():
    """Create or update an InventoryItem master catalog record."""
    item_id = request.form.get("item_id", type=int)
    name = request.form.get("name", "").strip()
    sku = request.form.get("sku", "").strip().upper() or None
    category_id = request.form.get("category_id", type=int) or None
    unit_id = request.form.get("unit_id", type=int)
    default_bin_id = request.form.get("default_bin_id", type=int) or None
    raw_min_qty = request.form.get("min_quantity", "0").strip()
    notes = request.form.get("notes", "").strip() or None
    is_stocked = request.form.get("is_stocked") == "1"
    track_expiration = (request.form.get("track_expiration") == "1") and is_stocked

    if not name or not unit_id:
        flash(_("Item name and unit of measure are required."), "danger")
        return _redirect_back("master_data.items_list")

    try:
        min_quantity = Decimal(raw_min_qty or "0")
    except Exception:
        min_quantity = Decimal("0.00")

    if sku:
        dup_sku = db.session.scalar(
            db.select(InventoryItem).filter(func.lower(InventoryItem.sku) == sku.lower())
        )
        if dup_sku and dup_sku.id != item_id:
            flash(_("SKU '%(sku)s' is already assigned to another item.", sku=sku), "danger")
            return _redirect_back("master_data.items_list")

    if item_id:
        item = db.session.get(InventoryItem, item_id)
        if not item:
            flash(_("Catalog item not found."), "danger")
            return _redirect_back("master_data.items_list")
        item.name = name[:150]
        item.sku = sku[:64] if sku else None
        item.category_id = category_id
        item.unit_id = unit_id
        item.default_bin_id = default_bin_id
        item.min_quantity = min_quantity
        item.notes = notes[:500] if notes else None
        item.is_stocked = is_stocked
        item.track_expiration = track_expiration
        flash(_("Item '%(name)s' updated.", name=item.name), "success")
    else:
        item = InventoryItem(
            name=name[:150],
            sku=sku[:64] if sku else None,
            category_id=category_id,
            unit_id=unit_id,
            default_bin_id=default_bin_id,
            min_quantity=min_quantity,
            notes=notes[:500] if notes else None,
            is_stocked=is_stocked,
            track_expiration=track_expiration,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(item)
        flash(_("Item '%(name)s' created.", name=item.name), "success")

    db.session.commit()

    photo_file = request.files.get("photo")
    if photo_file and photo_file.filename:
        from app.services.attachment_service import AttachmentServiceError, save_uploaded_attachment
        try:
            save_uploaded_attachment(
                file_storage=photo_file,
                entity_type="inventory_item",
                entity_id=item.id,
                display_name=f"{item.name} Photo",
                uploaded_by_id=current_user.id,
            )
        except AttachmentServiceError as att_exc:
            flash(_("Photo upload failed: %(error)s", error=att_exc), "warning")

    return _redirect_back("master_data.items_list")



@master_data_bp.route("/items/<int:item_id>/toggle", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_item(item_id: int):
    """Activate or deactivate a Catalog Item."""
    item = db.session.get(InventoryItem, item_id)
    if not item:
        flash(_("Catalog item not found."), "danger")
        return _redirect_back("master_data.items_list")

    item.is_active = not item.is_active
    db.session.commit()
    flash(_("Item '%(name)s' activated.", name=item.name) if item.is_active else _("Item '%(name)s' deactivated.", name=item.name), "info")
    return _redirect_back("master_data.items_list")


# =====================================================================
# 5. INVENTORY CATEGORIES MASTER DATA (/master-data/inventory-categories)
# =====================================================================
@master_data_bp.route("/inventory-categories", methods=["GET"])
@require_permission("inventory", "READ")
def inventory_categories_list():
    """List and filter all Inventory Categories across all attributes + audit fields."""
    q = request.args.get("q", "").strip()

    stmt = db.select(InventoryCategory)
    if q:
        stmt = stmt.filter(InventoryCategory.name.ilike(f"%{q}%"))

    stmt = _apply_common_audit_filters(stmt, InventoryCategory)
    categories = db.session.scalars(
        stmt.order_by(
            InventoryCategory.is_active.desc(),
            InventoryCategory.sort_order.asc(),
            InventoryCategory.name.asc(),
        )
    ).all()

    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()
    return render_template(
        "master_data/inventory_categories.html",
        categories=categories,
        users=users,
    )


@master_data_bp.route("/inventory-categories/save", methods=["POST"])
@require_permission("inventory", "WRITE")
def save_inventory_category():
    """Create or update an InventoryCategory master data record."""
    category_id = request.form.get("category_id", type=int)
    name = request.form.get("name", "").strip()
    color_code = request.form.get("color_code", "#0d6efd").strip()
    sort_order = request.form.get("sort_order", type=int) or 100
    sync_finance = request.form.get("sync_finance") == "1"

    if not name:
        flash(_("Inventory category name is required."), "danger")
        return _redirect_back("master_data.inventory_categories_list")

    dup = db.session.scalar(
        db.select(InventoryCategory).filter(func.lower(InventoryCategory.name) == name.lower())
    )
    if dup and dup.id != category_id:
        flash(_("Inventory Category '%(name)s' already exists.", name=name), "danger")
        return _redirect_back("master_data.inventory_categories_list")

    if category_id:
        cat = db.session.get(InventoryCategory, category_id)
        if not cat:
            flash(_("Inventory Category not found."), "danger")
            return _redirect_back("master_data.inventory_categories_list")
        cat.name = name[:100]
        cat.color_code = color_code
        cat.sort_order = sort_order
        flash(_("Inventory Category '%(name)s' updated.", name=cat.name), "success")
    else:
        cat = InventoryCategory(
            name=name[:100],
            color_code=color_code,
            sort_order=sort_order,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(cat)
        db.session.flush()
        if sync_finance:
            existing_fin = db.session.scalar(
                db.select(FinanceCategory).filter(func.lower(FinanceCategory.name) == name.lower())
            )
            if not existing_fin:
                db.session.add(
                    FinanceCategory(
                        name=cat.name,
                        type="EXPENSE",
                        inv_category_id=cat.id,
                        color_code=color_code,
                        sort_order=sort_order,
                        is_active=True,
                        created_by_id=current_user.id,
                    )
                )
        flash(_("Inventory Category '%(name)s' created.", name=cat.name), "success")

    db.session.commit()
    return _redirect_back("master_data.inventory_categories_list")


@master_data_bp.route("/inventory-categories/<int:category_id>/toggle", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_inventory_category(category_id: int):
    """Activate or deactivate an InventoryCategory."""
    cat = db.session.get(InventoryCategory, category_id)
    if not cat:
        flash(_("Inventory Category not found."), "danger")
        return _redirect_back("master_data.inventory_categories_list")

    cat.is_active = not cat.is_active
    db.session.commit()
    flash(_("Inventory Category '%(name)s' activated.", name=cat.name) if cat.is_active else _("Inventory Category '%(name)s' deactivated.", name=cat.name), "info")
    return _redirect_back("master_data.inventory_categories_list")


# =====================================================================
# 6. STORAGE LOCATIONS MASTER DATA (/master-data/locations)
# =====================================================================
@master_data_bp.route("/locations", methods=["GET"])
@require_permission("inventory", "READ")
def locations_list():
    """List and filter all Storage Locations across all attributes + audit fields."""
    q = request.args.get("q", "").strip()

    stmt = db.select(InventoryLocation)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                InventoryLocation.code.ilike(like_q),
                InventoryLocation.name.ilike(like_q),
                InventoryLocation.description.ilike(like_q),
            )
        )

    stmt = _apply_common_audit_filters(stmt, InventoryLocation)
    locations = db.session.scalars(
        stmt.order_by(
            InventoryLocation.is_active.desc(),
            InventoryLocation.sort_order.asc(),
            InventoryLocation.code.asc(),
        )
    ).all()

    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()
    return render_template(
        "master_data/locations.html",
        locations=locations,
        users=users,
        popular_icons=POPULAR_ICONS,
    )


@master_data_bp.route("/locations/save", methods=["POST"])
@require_permission("inventory", "WRITE")
def save_location():
    """Create or update an InventoryLocation master data record."""
    location_id = request.form.get("location_id", type=int)
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip() or None
    icon_class = request.form.get("icon_class", "bi-house-door").strip()
    sort_order = request.form.get("sort_order", type=int) or 100

    if not code or not name:
        flash(_("Location code and name are required."), "danger")
        return _redirect_back("master_data.locations_list")

    dup = db.session.scalar(
        db.select(InventoryLocation).filter(
            db.or_(
                func.lower(InventoryLocation.code) == code.lower(),
                func.lower(InventoryLocation.name) == name.lower(),
            )
        )
    )
    if dup and dup.id != location_id:
        flash(_("Location code '%(code)s' or name '%(name)s' already exists.", code=code, name=name), "danger")
        return _redirect_back("master_data.locations_list")

    if location_id:
        loc = db.session.get(InventoryLocation, location_id)
        if not loc:
            flash(_("Location not found."), "danger")
            return _redirect_back("master_data.locations_list")
        loc.code = code[:32]
        loc.name = name[:100]
        loc.description = description[:255] if description else None
        loc.icon_class = icon_class
        loc.sort_order = sort_order
        flash(_("Location '%(name)s' updated.", name=loc.name), "success")
    else:
        loc = InventoryLocation(
            code=code[:32],
            name=name[:100],
            description=description[:255] if description else None,
            icon_class=icon_class,
            sort_order=sort_order,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(loc)
        flash(_("Location '%(name)s' created.", name=loc.name), "success")

    db.session.commit()
    return _redirect_back("master_data.locations_list")


@master_data_bp.route("/locations/<int:location_id>/toggle", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_location(location_id: int):
    """Activate or deactivate a Storage Location."""
    loc = db.session.get(InventoryLocation, location_id)
    if not loc:
        flash(_("Location not found."), "danger")
        return _redirect_back("master_data.locations_list")

    loc.is_active = not loc.is_active
    db.session.commit()
    flash(_("Location '%(name)s' activated.", name=loc.name) if loc.is_active else _("Location '%(name)s' deactivated.", name=loc.name), "info")
    return _redirect_back("master_data.locations_list")


# =====================================================================
# 7. STORAGE BINS MASTER DATA (/master-data/bins)
# =====================================================================
@master_data_bp.route("/bins", methods=["GET"])
@require_permission("inventory", "READ")
def bins_list():
    """List and filter all Storage Bins across all attributes + audit fields."""
    q = request.args.get("q", "").strip()
    location_id = request.args.get("location_id", type=int)

    stmt = db.select(InventoryBin)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                InventoryBin.name.ilike(like_q),
                InventoryBin.description.ilike(like_q),
            )
        )
    if location_id:
        stmt = stmt.filter(InventoryBin.location_id == location_id)

    stmt = _apply_common_audit_filters(stmt, InventoryBin)
    bins = db.session.scalars(
        stmt.order_by(
            InventoryBin.is_active.desc(),
            InventoryBin.location_id.asc(),
            InventoryBin.sort_order.asc(),
            InventoryBin.name.asc(),
        )
    ).all()

    locations = db.session.scalars(
        db.select(InventoryLocation).order_by(InventoryLocation.code.asc())
    ).all()
    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()

    return render_template(
        "master_data/bins.html",
        bins=bins,
        locations=locations,
        users=users,
    )


@master_data_bp.route("/bins/save", methods=["POST"])
@require_permission("inventory", "WRITE")
def save_bin():
    """Create or update an InventoryBin master data record."""
    bin_id = request.form.get("bin_id", type=int)
    location_id = request.form.get("location_id", type=int)
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip() or None
    sort_order = request.form.get("sort_order", type=int) or 100

    if not location_id or not name:
        flash(_("Storage location and bin name are required."), "danger")
        return _redirect_back("master_data.bins_list")

    dup = db.session.scalar(
        db.select(InventoryBin).filter(
            InventoryBin.location_id == location_id,
            func.lower(InventoryBin.name) == name.lower(),
        )
    )
    if dup and dup.id != bin_id:
        flash(_("Bin '%(name)s' already exists in the selected location.", name=name), "danger")
        return _redirect_back("master_data.bins_list")

    if bin_id:
        b = db.session.get(InventoryBin, bin_id)
        if not b:
            flash(_("Storage bin not found."), "danger")
            return _redirect_back("master_data.bins_list")
        b.location_id = location_id
        b.name = name[:100]
        b.description = description[:255] if description else None
        b.sort_order = sort_order
        flash(_("Bin '%(name)s' updated.", name=b.name), "success")
    else:
        b = InventoryBin(
            location_id=location_id,
            name=name[:100],
            description=description[:255] if description else None,
            sort_order=sort_order,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(b)
        flash(_("Bin '%(name)s' created.", name=b.name), "success")

    db.session.commit()
    return _redirect_back("master_data.bins_list")


@master_data_bp.route("/bins/<int:bin_id>/toggle", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_bin(bin_id: int):
    """Activate or deactivate a Storage Bin."""
    b = db.session.get(InventoryBin, bin_id)
    if not b:
        flash(_("Storage bin not found."), "danger")
        return _redirect_back("master_data.bins_list")

    b.is_active = not b.is_active
    db.session.commit()
    flash(_("Bin '%(name)s' activated.", name=b.name) if b.is_active else _("Bin '%(name)s' deactivated.", name=b.name), "info")
    return _redirect_back("master_data.bins_list")


# =====================================================================
# 8. UNITS OF MEASURE MASTER DATA (/master-data/units)
# =====================================================================
@master_data_bp.route("/units", methods=["GET"])
@require_permission("inventory", "READ")
def units_list():
    """List and filter all Units of Measure across all attributes + audit fields."""
    q = request.args.get("q", "").strip()
    decimals_flag = request.args.get("allow_decimals", "all").strip().lower()

    stmt = db.select(InventoryUnit)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                InventoryUnit.code.ilike(like_q),
                InventoryUnit.name.ilike(like_q),
            )
        )
    if decimals_flag == "yes":
        stmt = stmt.filter(InventoryUnit.allow_decimals.is_(True))
    elif decimals_flag == "no":
        stmt = stmt.filter(InventoryUnit.allow_decimals.is_(False))

    stmt = _apply_common_audit_filters(stmt, InventoryUnit)
    units = db.session.scalars(
        stmt.order_by(InventoryUnit.is_active.desc(), InventoryUnit.code.asc())
    ).all()

    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()
    return render_template(
        "master_data/units.html",
        units=units,
        users=users,
    )


@master_data_bp.route("/units/save", methods=["POST"])
@require_permission("inventory", "WRITE")
def save_unit():
    """Create or update an InventoryUnit master data record."""
    unit_id = request.form.get("unit_id", type=int)
    code = request.form.get("code", "").strip().lower()
    name = request.form.get("name", "").strip()
    allow_decimals = request.form.get("allow_decimals") == "1"

    if not code or not name:
        flash(_("Unit code and name are required."), "danger")
        return _redirect_back("master_data.units_list")

    dup = db.session.scalar(
        db.select(InventoryUnit).filter(func.lower(InventoryUnit.code) == code.lower())
    )
    if dup and dup.id != unit_id:
        flash(_("Unit code '%(code)s' already exists.", code=code), "danger")
        return _redirect_back("master_data.units_list")

    if unit_id:
        unit = db.session.get(InventoryUnit, unit_id)
        if not unit:
            flash(_("Unit of measure not found."), "danger")
            return _redirect_back("master_data.units_list")
        unit.code = code[:16]
        unit.name = name[:64]
        unit.allow_decimals = allow_decimals
        flash(_("Unit '%(code)s' updated.", code=unit.code), "success")
    else:
        unit = InventoryUnit(
            code=code[:16],
            name=name[:64],
            allow_decimals=allow_decimals,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(unit)
        flash(_("Unit '%(code)s' created.", code=unit.code), "success")

    db.session.commit()
    return _redirect_back("master_data.units_list")


@master_data_bp.route("/units/<int:unit_id>/toggle", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_unit(unit_id: int):
    """Activate or deactivate a Unit of Measure."""
    unit = db.session.get(InventoryUnit, unit_id)
    if not unit:
        flash(_("Unit of measure not found."), "danger")
        return _redirect_back("master_data.units_list")

    unit.is_active = not unit.is_active
    db.session.commit()
    flash(_("Unit '%(code)s' activated.", code=unit.code) if unit.is_active else _("Unit '%(code)s' deactivated.", code=unit.code), "info")
    return _redirect_back("master_data.units_list")

# =====================================================================
# 9. STORES MASTER DATA (/master-data/stores)
# =====================================================================
@master_data_bp.route("/stores", methods=["GET"])
@require_permission("shopping", "READ")
def stores_list():
    """List and filter all Stores across all attributes + tags + audit fields."""
    q = request.args.get("q", "").strip()
    country_code = request.args.get("country_code", "").strip().upper()
    currency_code = request.args.get("currency_code", "").strip().upper()
    tag_slug = request.args.get("tag", "").strip().lower()

    stmt = db.select(Store)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                Store.code.ilike(like_q),
                Store.name.ilike(like_q),
                Store.city_or_address.ilike(like_q),
            )
        )
    if country_code:
        stmt = stmt.filter(Store.country_code == country_code)
    if currency_code:
        stmt = stmt.filter(Store.currency_code == currency_code)
    if tag_slug:
        stmt = stmt.join(Store.tags).filter(GlobalTag.slug == tag_slug)

    stmt = _apply_common_audit_filters(stmt, Store)
    stores = db.session.scalars(
        stmt.order_by(Store.is_active.desc(), Store.code.asc())
    ).unique().all()

    countries = db.session.scalars(db.select(Country).order_by(Country.code.asc())).all()
    currencies = db.session.scalars(db.select(Currency).order_by(Currency.code.asc())).all()
    all_tags = db.session.scalars(db.select(GlobalTag).order_by(GlobalTag.name.asc())).all()
    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()

    return render_template(
        "master_data/stores.html",
        stores=stores,
        countries=countries,
        currencies=currencies,
        all_tags=all_tags,
        users=users,
        popular_icons=POPULAR_ICONS,
    )


@master_data_bp.route("/stores/save", methods=["POST"])
@require_permission("shopping", "WRITE")
def save_store():
    """Create or update a Store master data record and sync its linked Payee."""
    store_id = request.form.get("store_id", type=int)
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    country_code = request.form.get("country_code", "HU").strip().upper()
    currency_code = request.form.get("currency_code", "HUF").strip().upper()
    city_or_address = request.form.get("city_or_address", "").strip() or None
    color_code = request.form.get("color_code", "#0d6efd").strip()
    icon_class = request.form.get("icon_class", "bi-shop").strip()
    tag_ids = [int(tid) for tid in request.form.getlist("tag_ids") if tid.isdigit()]
    inline_tags = request.form.get("inline_tags", "").strip()

    if not code or not name:
        flash(_("Store code and name are required."), "danger")
        return _redirect_back("master_data.stores_list")

    dup = db.session.scalar(
        db.select(Store).filter(func.lower(Store.code) == code.lower())
    )
    if dup and dup.id != store_id:
        flash(_("Store code '%(code)s' already exists.", code=code), "danger")
        return _redirect_back("master_data.stores_list")

    if store_id:
        store = db.session.get(Store, store_id)
        if not store:
            flash(_("Store not found."), "danger")
            return _redirect_back("master_data.stores_list")
        store.code = code[:32]
        store.name = name[:120]
        store.country_code = country_code
        store.currency_code = currency_code
        store.city_or_address = city_or_address[:255] if city_or_address else None
        store.color_code = color_code
        store.icon_class = icon_class
        store.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)
        flash(_("Store '%(name)s' updated.", name=store.name), "success")
    else:
        store = Store(
            code=code[:32],
            name=name[:120],
            country_code=country_code,
            currency_code=currency_code,
            city_or_address=city_or_address[:255] if city_or_address else None,
            color_code=color_code,
            icon_class=icon_class,
            is_active=True,
            created_by_id=current_user.id,
        )
        store.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)
        db.session.add(store)
        db.session.flush()
        flash(_("Store '%(name)s' created.", name=store.name), "success")

    # Sync linked Payee record for seamless Finance integration
    linked_payee = db.session.scalar(db.select(Payee).filter_by(store_id=store.id))
    if not linked_payee:
        by_name = db.session.scalar(
            db.select(Payee).filter(func.lower(Payee.name) == store.name.lower())
        )
        if by_name:
            by_name.store_id = store.id
        else:
            db.session.add(
                Payee(
                    name=store.name[:120],
                    category_type="MERCHANT",
                    store_id=store.id,
                    is_active=store.is_active,
                    created_by_id=current_user.id,
                )
            )

    db.session.commit()
    return _redirect_back("master_data.stores_list")


@master_data_bp.route("/stores/<int:store_id>/toggle", methods=["POST"])
@require_permission("shopping", "WRITE")
def toggle_store(store_id: int):
    """Activate or deactivate a Store."""
    store = db.session.get(Store, store_id)
    if not store:
        flash(_("Store not found."), "danger")
        return _redirect_back("master_data.stores_list")

    store.is_active = not store.is_active
    db.session.commit()
    flash(_("Store '%(name)s' activated.", name=store.name) if store.is_active else _("Store '%(name)s' deactivated.", name=store.name), "info")
    return _redirect_back("master_data.stores_list")


# =====================================================================
# 10. COUNTRIES MASTER DATA (/master-data/countries)
# =====================================================================
@master_data_bp.route("/countries", methods=["GET"])
@require_permission("shopping", "READ")
def countries_list():
    """List and filter all Countries across all attributes + audit fields."""
    q = request.args.get("q", "").strip()
    default_currency_code = request.args.get("default_currency_code", "").strip().upper()

    stmt = db.select(Country)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                Country.code.ilike(like_q),
                Country.name.ilike(like_q),
            )
        )
    if default_currency_code:
        stmt = stmt.filter(Country.default_currency_code == default_currency_code)

    stmt = _apply_common_audit_filters(stmt, Country)
    countries = db.session.scalars(
        stmt.order_by(Country.is_active.desc(), Country.code.asc())
    ).all()

    currencies = db.session.scalars(db.select(Currency).order_by(Currency.code.asc())).all()
    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()

    return render_template(
        "master_data/countries.html",
        countries=countries,
        currencies=currencies,
        users=users,
    )


@master_data_bp.route("/countries/save", methods=["POST"])
@require_permission("shopping", "WRITE")
def save_country():
    """Create or update a Country master data record."""
    original_code = request.form.get("original_code", "").strip().upper()
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    default_currency_code = request.form.get("default_currency_code", "").strip().upper() or None
    flag_emoji = request.form.get("flag_emoji", "").strip() or None

    if not code or len(code) != 2 or not name:
        flash(_("2-letter ISO country code and country name are required."), "danger")
        return _redirect_back("master_data.countries_list")

    if original_code:
        country = db.session.get(Country, original_code)
        if not country:
            flash(_("Country not found."), "danger")
            return _redirect_back("master_data.countries_list")
        country.name = name[:100]
        country.default_currency_code = default_currency_code
        country.flag_emoji = flag_emoji[:16] if flag_emoji else None
        flash(_("Country '%(name)s' (%(code)s) updated.", name=country.name, code=country.code), "success")
    else:
        if db.session.get(Country, code):
            flash(_("Country code '%(code)s' already exists.", code=code), "danger")
            return _redirect_back("master_data.countries_list")
        country = Country(
            code=code,
            name=name[:100],
            default_currency_code=default_currency_code,
            flag_emoji=flag_emoji[:16] if flag_emoji else None,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(country)
        flash(_("Country '%(name)s' (%(code)s) created.", name=country.name, code=country.code), "success")

    db.session.commit()
    return _redirect_back("master_data.countries_list")


@master_data_bp.route("/countries/<string:country_code>/toggle", methods=["POST"])
@require_permission("shopping", "WRITE")
def toggle_country(country_code: str):
    """Activate or deactivate a Country."""
    country = db.session.get(Country, country_code.upper())
    if not country:
        flash(_("Country not found."), "danger")
        return _redirect_back("master_data.countries_list")

    country.is_active = not country.is_active
    db.session.commit()
    flash(_("Country '%(code)s' activated.", code=country.code) if country.is_active else _("Country '%(code)s' deactivated.", code=country.code), "info")
    return _redirect_back("master_data.countries_list")


# =====================================================================
# 11. CURRENCIES MASTER DATA (/master-data/currencies)
# =====================================================================
@master_data_bp.route("/currencies", methods=["GET"])
@require_permission("shopping", "READ")
def currencies_list():
    """List and filter all Currencies across all attributes + audit fields."""
    q = request.args.get("q", "").strip()

    stmt = db.select(Currency)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                Currency.code.ilike(like_q),
                Currency.name.ilike(like_q),
                Currency.symbol.ilike(like_q),
            )
        )

    stmt = _apply_common_audit_filters(stmt, Currency)
    currencies = db.session.scalars(
        stmt.order_by(Currency.is_active.desc(), Currency.code.asc())
    ).all()

    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()
    return render_template(
        "master_data/currencies.html",
        currencies=currencies,
        users=users,
    )


@master_data_bp.route("/currencies/save", methods=["POST"])
@require_permission("shopping", "WRITE")
def save_currency():
    """Create or update a Currency master data record."""
    original_code = request.form.get("original_code", "").strip().upper()
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    symbol = request.form.get("symbol", "").strip()

    if not code or len(code) != 3 or not name or not symbol:
        flash(_("3-letter ISO currency code, name, and symbol are required."), "danger")
        return _redirect_back("master_data.currencies_list")

    if original_code:
        currency = db.session.get(Currency, original_code)
        if not currency:
            flash(_("Currency not found."), "danger")
            return _redirect_back("master_data.currencies_list")
        currency.name = name[:64]
        currency.symbol = symbol[:8]
        flash(_("Currency '%(code)s' updated.", code=currency.code), "success")
    else:
        if db.session.get(Currency, code):
            flash(_("Currency code '%(code)s' already exists.", code=code), "danger")
            return _redirect_back("master_data.currencies_list")
        currency = Currency(
            code=code,
            name=name[:64],
            symbol=symbol[:8],
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(currency)
        flash(_("Currency '%(code)s' created.", code=currency.code), "success")

    db.session.commit()
    return _redirect_back("master_data.currencies_list")


@master_data_bp.route("/currencies/<string:currency_code>/toggle", methods=["POST"])
@require_permission("shopping", "WRITE")
def toggle_currency(currency_code: str):
    """Activate or deactivate a Currency."""
    currency = db.session.get(Currency, currency_code.upper())
    if not currency:
        flash(_("Currency not found."), "danger")
        return _redirect_back("master_data.currencies_list")

    currency.is_active = not currency.is_active
    db.session.commit()
    flash(_("Currency '%(code)s' activated.", code=currency.code) if currency.is_active else _("Currency '%(code)s' deactivated.", code=currency.code), "info")
    return _redirect_back("master_data.currencies_list")
    
# =====================================================================
# 12. PROJECTS MASTER DATA (/master-data/projects)
# =====================================================================
@master_data_bp.route("/projects", methods=["GET"])
@require_permission("tasks", "READ")
def projects_list():
    """List and filter all Projects across all attributes + due_date + tags + audit fields."""
    q = request.args.get("q", "").strip()
    project_status = request.args.get("project_status", "").strip().upper()
    owner_id = request.args.get("owner_id", type=int)
    tag_slug = request.args.get("tag", "").strip().lower()
    due_from = request.args.get("due_from", "").strip()
    due_to = request.args.get("due_to", "").strip()

    stmt = db.select(TaskProject)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                TaskProject.code.ilike(like_q),
                TaskProject.name.ilike(like_q),
                TaskProject.description.ilike(like_q),
            )
        )
    if project_status in PROJECT_STATUSES:
        stmt = stmt.filter(TaskProject.status == project_status)
    if owner_id:
        stmt = stmt.filter(TaskProject.owner_id == owner_id)
    if tag_slug:
        stmt = stmt.join(TaskProject.tags).filter(GlobalTag.slug == tag_slug)
    if due_from:
        try:
            stmt = stmt.filter(
                TaskProject.due_date >= datetime.strptime(due_from, "%Y-%m-%d").date()
            )
        except ValueError:
            pass
    if due_to:
        try:
            stmt = stmt.filter(
                TaskProject.due_date <= datetime.strptime(due_to, "%Y-%m-%d").date()
            )
        except ValueError:
            pass

    stmt = _apply_common_audit_filters(stmt, TaskProject)
    projects = db.session.scalars(
        stmt.order_by(TaskProject.is_active.desc(), TaskProject.code.asc())
    ).unique().all()

    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()
    all_tags = db.session.scalars(db.select(GlobalTag).order_by(GlobalTag.name.asc())).all()

    return render_template(
        "master_data/projects.html",
        projects=projects,
        users=users,
        all_tags=all_tags,
        project_statuses=PROJECT_STATUSES,
        popular_icons=POPULAR_ICONS,
    )


@master_data_bp.route("/projects/save", methods=["POST"])
@require_permission("tasks", "WRITE")
def save_project():
    """Create or update a TaskProject master data record."""
    project_id = request.form.get("project_id", type=int)
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip() or None
    status = request.form.get("status", "ACTIVE").strip().upper()
    owner_id = request.form.get("owner_id", type=int) or None
    raw_due = request.form.get("due_date", "").strip()
    color_code = request.form.get("color_code", "#0d6efd").strip()
    icon_class = request.form.get("icon_class", "bi-kanban").strip()
    tag_ids = [int(tid) for tid in request.form.getlist("tag_ids") if tid.isdigit()]
    inline_tags = request.form.get("inline_tags", "").strip()

    if not code or not name:
        flash(_("Project code and name are required."), "danger")
        return _redirect_back("master_data.projects_list")

    if status not in PROJECT_STATUSES:
        status = "ACTIVE"

    due_date = None
    if raw_due:
        try:
            due_date = datetime.strptime(raw_due, "%Y-%m-%d").date()
        except ValueError:
            pass

    dup = db.session.scalar(
        db.select(TaskProject).filter(
            db.or_(
                func.lower(TaskProject.code) == code.lower(),
                func.lower(TaskProject.name) == name.lower(),
            )
        )
    )
    if dup and dup.id != project_id:
        flash(_("Project code '%(code)s' or name '%(name)s' already exists.", code=code, name=name), "danger")
        return _redirect_back("master_data.projects_list")

    if project_id:
        proj = db.session.get(TaskProject, project_id)
        if not proj:
            flash(_("Project not found."), "danger")
            return _redirect_back("master_data.projects_list")
        proj.code = code[:16]
        proj.name = name[:120]
        proj.description = description[:500] if description else None
        proj.status = status
        proj.owner_id = owner_id
        proj.due_date = due_date
        proj.color_code = color_code
        proj.icon_class = icon_class
        proj.is_active = status != "ARCHIVED"
        proj.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)
        flash(_("Project '%(code)s' updated.", code=proj.code), "success")
    else:
        proj = TaskProject(
            code=code[:16],
            name=name[:120],
            description=description[:500] if description else None,
            status=status,
            owner_id=owner_id,
            due_date=due_date,
            color_code=color_code,
            icon_class=icon_class,
            is_active=(status != "ARCHIVED"),
            created_by_id=current_user.id,
        )
        proj.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tags)
        db.session.add(proj)
        flash(_("Project '%(code)s' created.", code=proj.code), "success")

    db.session.commit()
    return _redirect_back("master_data.projects_list")


@master_data_bp.route("/projects/<int:project_id>/toggle", methods=["POST"])
@require_permission("tasks", "WRITE")
def toggle_project(project_id: int):
    """Activate or deactivate (archive) a Project."""
    proj = db.session.get(TaskProject, project_id)
    if not proj:
        flash(_("Project not found."), "danger")
        return _redirect_back("master_data.projects_list")

    proj.is_active = not proj.is_active
    if not proj.is_active:
        proj.status = "ARCHIVED"
    elif proj.status == "ARCHIVED":
        proj.status = "ACTIVE"

    db.session.commit()
    flash(_("Project '%(code)s' activated.", code=proj.code) if proj.is_active else _("Project '%(code)s' deactivated.", code=proj.code), "info")
    return _redirect_back("master_data.projects_list")


# =====================================================================
# 13. GLOBAL TAGS MASTER DATA (/master-data/tags)
# =====================================================================
@master_data_bp.route("/tags", methods=["GET"])
@require_permission("tasks", "READ")
def tags_list():
    """List and filter all Global Tags across all attributes + audit fields."""
    q = request.args.get("q", "").strip()

    stmt = db.select(GlobalTag)
    if q:
        like_q = f"%{q}%"
        stmt = stmt.filter(
            db.or_(
                GlobalTag.name.ilike(like_q),
                GlobalTag.slug.ilike(like_q),
                GlobalTag.description.ilike(like_q),
            )
        )

    stmt = _apply_common_audit_filters(stmt, GlobalTag)
    tags = db.session.scalars(
        stmt.order_by(GlobalTag.is_active.desc(), GlobalTag.name.asc())
    ).all()

    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()
    return render_template(
        "master_data/tags.html",
        tags=tags,
        users=users,
        popular_icons=POPULAR_ICONS,
    )


@master_data_bp.route("/tags/save", methods=["POST"])
@require_permission("tasks", "WRITE")
def save_tag():
    """Create or update a GlobalTag master data record."""
    tag_id = request.form.get("tag_id", type=int)
    name = request.form.get("name", "").strip().lstrip("#").strip()
    description = request.form.get("description", "").strip() or None
    color_code = request.form.get("color_code", "#0dcaf0").strip()
    icon_class = request.form.get("icon_class", "bi-tag-fill").strip()

    if not name:
        flash(_("Tag name is required."), "danger")
        return _redirect_back("master_data.tags_list")

    slug = slugify_tag(name)
    if not slug:
        flash(_("Tag name must contain alphanumeric characters."), "danger")
        return _redirect_back("master_data.tags_list")

    dup = db.session.scalar(
        db.select(GlobalTag).filter(
            db.or_(
                func.lower(GlobalTag.name) == name.lower(),
                GlobalTag.slug == slug,
            )
        )
    )
    if dup and dup.id != tag_id:
        flash(_("Tag '#%(name)s' (slug '%(slug)s') already exists.", name=name, slug=slug), "danger")
        return _redirect_back("master_data.tags_list")

    if tag_id:
        tag = db.session.get(GlobalTag, tag_id)
        if not tag:
            flash(_("Tag not found."), "danger")
            return _redirect_back("master_data.tags_list")
        tag.name = name[:64]
        tag.slug = slug[:64]
        tag.description = description[:255] if description else None
        tag.color_code = color_code
        tag.icon_class = icon_class
        flash(_("Tag '#%(name)s' updated.", name=tag.name), "success")
    else:
        tag = GlobalTag(
            name=name[:64],
            slug=slug[:64],
            description=description[:255] if description else None,
            color_code=color_code,
            icon_class=icon_class,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(tag)
        flash(_("Tag '#%(name)s' created.", name=tag.name), "success")

    db.session.commit()
    return _redirect_back("master_data.tags_list")


@master_data_bp.route("/tags/<int:tag_id>/toggle", methods=["POST"])
@require_permission("tasks", "WRITE")
def toggle_tag(tag_id: int):
    """Activate or deactivate a GlobalTag."""
    tag = db.session.get(GlobalTag, tag_id)
    if not tag:
        flash(_("Tag not found."), "danger")
        return _redirect_back("master_data.tags_list")

    tag.is_active = not tag.is_active
    db.session.commit()
    flash(_("Tag '#%(name)s' activated.", name=tag.name) if tag.is_active else _("Tag '#%(name)s' deactivated.", name=tag.name), "info")
    return _redirect_back("master_data.tags_list")


# =====================================================================
# 13B. DOCUMENT TYPES MASTER DATA (/master-data/document-types)
# =====================================================================
@master_data_bp.route("/document-types", methods=["GET"])
@require_permission("documents", "READ")
def document_types_list():
    """List and filter Document Types in the Master Data Hub (v9.3.0)."""
    from app.models.document import DocumentType

    q = request.args.get("q", "").strip()
    stmt = db.select(DocumentType)
    if q:
        stmt = stmt.filter(DocumentType.name.ilike(f"%{q}%"))
    stmt = _apply_common_audit_filters(stmt, DocumentType)
    doc_types = db.session.scalars(
        stmt.order_by(DocumentType.is_active.desc(), DocumentType.name.asc())
    ).all()
    users = db.session.scalars(db.select(User).order_by(User.display_name.asc())).all()
    return render_template("master_data/document_types.html", doc_types=doc_types, users=users)


@master_data_bp.route("/document-types/save", methods=["POST"])
@require_permission("documents", "WRITE")
def save_document_type():
    """Create or update a DocumentType master data record."""
    from app.models.document import DocumentType

    doc_type_id = request.form.get("doc_type_id", type=int)
    name = request.form.get("name", "").strip()
    icon_class = request.form.get("icon_class", "bi-file-earmark-text").strip() or "bi-file-earmark-text"
    color_code = request.form.get("color_code", "#6f42c1").strip() or "#6f42c1"
    default_alert_days = request.form.get("default_alert_days", 30, type=int)
    if default_alert_days is None or default_alert_days < 0:
        default_alert_days = 0

    if not name:
        flash(_("Document type name is required."), "danger")
        return _redirect_back("master_data.document_types_list")

    if doc_type_id:
        dt = db.session.get(DocumentType, doc_type_id)
        if not dt:
            flash(_("Document type not found."), "danger")
            return _redirect_back("master_data.document_types_list")
        dt.name = name[:100]
        dt.icon_class = icon_class[:64]
        dt.color_code = color_code[:32]
        dt.default_alert_days = default_alert_days
        flash(_("Document type '%(name)s' updated.", name=dt.name), "success")
    else:
        dt = DocumentType(
            name=name[:100],
            icon_class=icon_class[:64],
            color_code=color_code[:32],
            default_alert_days=default_alert_days,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(dt)
        flash(_("Document type '%(name)s' created.", name=dt.name), "success")

    db.session.commit()
    return _redirect_back("master_data.document_types_list")


@master_data_bp.route("/document-types/<int:doc_type_id>/toggle", methods=["POST"])
@require_permission("documents", "WRITE")
def toggle_document_type(doc_type_id: int):
    """Activate or deactivate a DocumentType."""
    from app.models.document import DocumentType

    dt = db.session.get(DocumentType, doc_type_id)
    if not dt:
        flash(_("Document type not found."), "danger")
        return _redirect_back("master_data.document_types_list")
    dt.is_active = not dt.is_active
    db.session.commit()
    flash(_("Document type '%(name)s' activated.", name=dt.name) if dt.is_active else _("Document type '%(name)s' deactivated.", name=dt.name), "info")
    return _redirect_back("master_data.document_types_list")


# =====================================================================
# 13C. CALENDAR CATEGORIES MASTER DATA (/master-data/calendar-categories)
# =====================================================================
@master_data_bp.route("/calendar-categories", methods=["GET"])
@require_permission("calendar", "READ")
def calendar_categories_list():
    """List and filter Calendar Categories in the Master Data Hub (v9.4.0)."""
    q = request.args.get("q", "").strip()
    stmt = db.select(CalendarCategory)
    if q:
        stmt = stmt.filter(CalendarCategory.name.ilike(f"%{q}%"))
    stmt = _apply_common_audit_filters(stmt, CalendarCategory)
    categories = db.session.scalars(
        stmt.order_by(CalendarCategory.is_active.desc(), CalendarCategory.name.asc())
    ).all()
    return render_template("master_data/calendar_categories.html", categories=categories)


@master_data_bp.route("/calendar-categories/save", methods=["POST"])
@require_permission("calendar", "WRITE")
def save_calendar_category():
    """Create or update a CalendarCategory."""
    cat_id = request.form.get("cat_id", type=int)
    name = request.form.get("name", "").strip()
    icon_class = request.form.get("icon_class", "bi-calendar-event").strip() or "bi-calendar-event"
    color_code = request.form.get("color_code", "#0ea5e9").strip() or "#0ea5e9"
    if not name:
        flash(_("Category name is required."), "danger")
        return _redirect_back("master_data.calendar_categories_list")

    if cat_id:
        cat = db.session.get(CalendarCategory, cat_id)
        if not cat:
            flash(_("Calendar category not found."), "danger")
            return _redirect_back("master_data.calendar_categories_list")
        cat.name = name[:100]
        cat.icon_class = icon_class[:64]
        cat.color_code = color_code[:32]
        flash(_("Calendar category '%(name)s' updated.", name=cat.name), "success")
    else:
        cat = CalendarCategory(
            name=name[:100],
            icon_class=icon_class[:64],
            color_code=color_code[:32],
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(cat)
        flash(_("Calendar category '%(name)s' created.", name=cat.name), "success")

    db.session.commit()
    return _redirect_back("master_data.calendar_categories_list")


@master_data_bp.route("/calendar-categories/<int:cat_id>/toggle", methods=["POST"])
@require_permission("calendar", "WRITE")
def toggle_calendar_category(cat_id: int):
    """Activate or deactivate a CalendarCategory."""
    cat = db.session.get(CalendarCategory, cat_id)
    if not cat:
        flash(_("Calendar category not found."), "danger")
        return _redirect_back("master_data.calendar_categories_list")
    cat.is_active = not cat.is_active
    db.session.commit()
    flash(_("Calendar category '%(name)s' activated.", name=cat.name) if cat.is_active else _("Calendar category '%(name)s' deactivated.", name=cat.name), "info")
    return _redirect_back("master_data.calendar_categories_list")


# =====================================================================
# 14. INLINE SEARCHABLE SELECT QUICK-CREATE API (/master-data/quick-create)
# =====================================================================
@master_data_bp.route("/quick-create", methods=["POST"])
@login_required
def quick_create_entity():
    """Inline JSON quick-creation endpoint for the reusable Searchable Select '+' button (v8.0.0)."""
    import re
    data = request.get_json(silent=True) or request.form
    entity_type = (data.get("entity_type") or "").strip().lower()
    raw_name = (data.get("name") or "").strip()

    if not entity_type or not raw_name:
        return jsonify({"status": "error", "error": "Entity type and name are required."}), 400

    try:
        if entity_type == "project":
            existing = db.session.scalar(
                db.select(TaskProject).filter(func.lower(TaskProject.name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": f"[{existing.code}] {existing.name}"}), 200

            alnum = re.sub(r"[^A-Za-z0-9]", "", raw_name).upper()
            base_code = (alnum[:6] or "PROJ")
            code = base_code
            suffix = 1
            while db.session.scalar(db.select(TaskProject).filter(func.lower(TaskProject.code) == code.lower())):
                code = f"{base_code[:4]}{suffix}"
                suffix += 1

            proj = TaskProject(
                code=code[:16],
                name=raw_name[:120],
                status="ACTIVE",
                owner_id=current_user.id,
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(proj)
            db.session.commit()
            return jsonify({"status": "ok", "id": proj.id, "label": f"[{proj.code}] {proj.name}"}), 200

        elif entity_type == "wallet":
            existing = db.session.scalar(
                db.select(Wallet).filter(func.lower(Wallet.name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": f"{existing.name} ({existing.currency_code})"}), 200

            pref_curr = getattr(current_user, "default_currency_code", None) or "HUF"
            default_curr = db.session.get(Currency, pref_curr) or db.session.get(Currency, "HUF") or db.session.scalar(db.select(Currency))
            curr_code = default_curr.code if default_curr else pref_curr
            if not default_curr:
                db.session.add(Currency(code=curr_code, name=curr_code, symbol=curr_code, is_active=True))
                db.session.flush()

            wallet = Wallet(
                name=raw_name[:100],
                owner_id=current_user.id,
                currency_code=curr_code,
                initial_balance=Decimal("0.00"),
                is_budget_included=True,
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(wallet)
            db.session.commit()
            return jsonify({"status": "ok", "id": wallet.id, "label": f"{wallet.name} ({wallet.currency_code})"}), 200


        elif entity_type == "shopping_list":
            existing = db.session.scalar(
                db.select(ShoppingList).filter(func.lower(ShoppingList.name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": existing.name}), 200

            slist = ShoppingList(
                name=raw_name[:120],
                status="ACTIVE",
            )
            db.session.add(slist)
            db.session.commit()
            return jsonify({"status": "ok", "id": slist.id, "label": slist.name}), 200

        elif entity_type == "payee":
            existing = db.session.scalar(
                db.select(Payee).filter(func.lower(Payee.name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": existing.name}), 200

            payee = Payee(
                name=raw_name[:120],
                category_type="MERCHANT",
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(payee)
            db.session.commit()
            return jsonify({"status": "ok", "id": payee.id, "label": payee.name}), 200

        elif entity_type == "finance_category":
            existing = db.session.scalar(
                db.select(FinanceCategory).filter(func.lower(FinanceCategory.name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": f"{existing.name} ({existing.type})"}), 200

            fcat = FinanceCategory(
                name=raw_name[:100],
                type="EXPENSE",
                color_code="#0dcaf0",
                sort_order=100,
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(fcat)
            db.session.commit()
            return jsonify({"status": "ok", "id": fcat.id, "label": f"{fcat.name} ({fcat.type})"}), 200

        elif entity_type == "inventory_category":
            existing = db.session.scalar(
                db.select(InventoryCategory).filter(func.lower(InventoryCategory.name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": existing.name}), 200

            icat = InventoryCategory(
                name=raw_name[:100],
                color_code="#fd7e14",
                sort_order=100,
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(icat)
            db.session.commit()
            return jsonify({"status": "ok", "id": icat.id, "label": icat.name}), 200

        elif entity_type == "store":
            existing = db.session.scalar(
                db.select(Store).filter(func.lower(Store.name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": f"[{existing.code}] {existing.name}"}), 200

            alnum = re.sub(r"[^A-Za-z0-9]", "", raw_name).upper()
            base_code = (alnum[:8] or "STORE")
            code = base_code
            suffix = 1
            while db.session.scalar(db.select(Store).filter(func.lower(Store.code) == code.lower())):
                code = f"{base_code[:6]}{suffix}"
                suffix += 1

            curr_code = getattr(current_user, "default_currency_code", None) or "HUF"
            cn_code = getattr(current_user, "default_country_code", None) or "HU"

            if not db.session.get(Currency, curr_code):
                db.session.add(Currency(code=curr_code, name=curr_code, symbol=curr_code, is_active=True))
                db.session.flush()
            if not db.session.get(Country, cn_code):
                db.session.add(Country(code=cn_code, name=cn_code, default_currency_code=curr_code, is_active=True))
                db.session.flush()

            store = Store(
                code=code[:32],
                name=raw_name[:120],
                country_code=cn_code,
                currency_code=curr_code,
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(store)
            db.session.flush()
            db.session.add(
                Payee(
                    name=store.name,
                    category_type="MERCHANT",
                    store_id=store.id,
                    is_active=True,
                    created_by_id=current_user.id,
                )
            )
            db.session.commit()
            return jsonify({"status": "ok", "id": store.id, "label": f"[{store.code}] {store.name}"}), 200


        elif entity_type == "tag":
            slug = slugify_tag(raw_name)
            existing = db.session.scalar(
                db.select(GlobalTag).filter(
                    db.or_(func.lower(GlobalTag.name) == raw_name.lower(), GlobalTag.slug == slug)
                )
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": f"#{existing.name}"}), 200

            tag = GlobalTag(
                name=raw_name[:64],
                slug=(slug or "tag")[:64],
                color_code="#0dcaf0",
                icon_class="bi-tag-fill",
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(tag)
            db.session.commit()
            return jsonify({"status": "ok", "id": tag.id, "label": f"#{tag.name}"}), 200

        elif entity_type == "unit":
            clean_code = raw_name[:16].lower()
            existing = db.session.scalar(
                db.select(InventoryUnit).filter(func.lower(InventoryUnit.code) == clean_code)
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": f"{existing.code} ({existing.name})"}), 200

            unit = InventoryUnit(
                code=clean_code,
                name=raw_name[:64],
                allow_decimals=True,
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(unit)
            db.session.commit()
            return jsonify({"status": "ok", "id": unit.id, "label": f"{unit.code} ({unit.name})"}), 200

        elif entity_type == "location":
            alnum = re.sub(r"[^A-Za-z0-9]", "", raw_name).upper()
            code = (alnum[:8] or "LOC")
            existing = db.session.scalar(
                db.select(InventoryLocation).filter(
                    db.or_(
                        func.lower(InventoryLocation.name) == raw_name.lower(),
                        func.lower(InventoryLocation.code) == code.lower(),
                    )
                )
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": f"[{existing.code}] {existing.name}"}), 200

            loc = InventoryLocation(
                code=code[:32],
                name=raw_name[:100],
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(loc)
            db.session.commit()
            return jsonify({"status": "ok", "id": loc.id, "label": f"[{loc.code}] {loc.name}"}), 200

        elif entity_type == "bin":
            default_loc = db.session.scalar(db.select(InventoryLocation).filter_by(is_active=True))
            if not default_loc:
                default_loc = InventoryLocation(
                    code="HOME",
                    name="Home Storage",
                    is_active=True,
                    created_by_id=current_user.id,
                )
                db.session.add(default_loc)
                db.session.flush()

            existing = db.session.scalar(
                db.select(InventoryBin).filter(
                    InventoryBin.location_id == default_loc.id,
                    func.lower(InventoryBin.name) == raw_name.lower(),
                )
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": f"{default_loc.code} / {existing.name}"}), 200

            bin_obj = InventoryBin(
                location_id=default_loc.id,
                name=raw_name[:100],
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(bin_obj)
            db.session.commit()
            return jsonify({"status": "ok", "id": bin_obj.id, "label": f"{default_loc.code} / {bin_obj.name}"}), 200

        elif entity_type == "item":
            existing = db.session.scalar(
                db.select(InventoryItem).filter(func.lower(InventoryItem.name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": existing.name}), 200

            default_unit = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs")) or db.session.scalar(
                db.select(InventoryUnit)
            )
            if not default_unit:
                default_unit = InventoryUnit(code="pcs", name="Pieces", allow_decimals=False, is_active=True)
                db.session.add(default_unit)
                db.session.flush()

            item = InventoryItem(
                name=raw_name[:150],
                unit_id=default_unit.id,
                is_stocked=True,
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(item)
            db.session.commit()
            return jsonify({"status": "ok", "id": item.id, "label": item.name}), 200
        
        elif entity_type == "doc_type":
            from app.models.document import DocumentType

            existing = db.session.scalar(
                db.select(DocumentType).filter(func.lower(DocumentType.name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": existing.name}), 200

            dt = DocumentType(
                name=raw_name[:100],
                icon_class="bi-file-earmark-text",
                color_code="#6f42c1",
                default_alert_days=30,
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(dt)
            db.session.commit()
            return jsonify({"status": "ok", "id": dt.id, "label": dt.name}), 200

        elif entity_type == "family_member":
            import uuid

            existing = db.session.scalar(
                db.select(User).filter(func.lower(User.display_name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": existing.display_name}), 200

            slug = re.sub(r"[^a-z0-9]+", "_", raw_name.lower()).strip("_") or "member"
            username = f"{slug[:24]}_{uuid.uuid4().hex[:4]}"
            member = User(
                username=username,
                display_name=raw_name[:100],
                is_admin=False,
                is_active=False,  # Non-login family member profile (e.g. child)
            )
            member.set_password(uuid.uuid4().hex)
            db.session.add(member)
            db.session.commit()
            return jsonify({"status": "ok", "id": member.id, "label": member.display_name}), 200

        elif entity_type == "calendar_category":
            existing = db.session.scalar(
                db.select(CalendarCategory).filter(func.lower(CalendarCategory.name) == raw_name.lower())
            )
            if existing:
                return jsonify({"status": "ok", "id": existing.id, "label": existing.name}), 200

            cat = CalendarCategory(
                name=raw_name[:100],
                icon_class="bi-calendar-event",
                color_code="#0ea5e9",
                is_active=True,
                created_by_id=current_user.id,
            )
            db.session.add(cat)
            db.session.commit()
            return jsonify({"status": "ok", "id": cat.id, "label": cat.name}), 200

        return jsonify({"status": "error", "error": f"Unsupported entity_type: {entity_type}"}), 400
    except Exception as exc:
        db.session.rollback()
        return jsonify({"status": "error", "error": str(exc)}), 400

# =====================================================================
# 15. BANK IMPORT PENDING APPROVAL & MERGE ROUTES (v10.5.0)
# =====================================================================
@master_data_bp.route("/payees/<int:payee_id>/approve", methods=["POST"])
@require_permission("finance", "WRITE")
def approve_payee(payee_id: int):
    """Approve a bank-imported pending payee (clears is_pending_review)."""
    payee = db.session.get(Payee, payee_id)
    if payee is None:
        abort(404)
    payee.is_pending_review = False
    db.session.commit()
    flash(_("Payee '%(name)s' approved.", name=payee.name), "success")
    return _redirect_back("master_data.payees_list")


@master_data_bp.route("/payees/<int:payee_id>/merge", methods=["POST"])
@require_permission("finance", "WRITE")
def merge_payee(payee_id: int):
    """Merge a pending/duplicate payee into an existing target payee, preserving aliases and learning the merged bank name as a PayeeAlias (v10.6.0)."""
    from app.models.finance import PayeeAlias, RecurringTransaction, Transaction
    from app.models.shopping import OnlineOrder
    from app.services.bank_import_service import upsert_payee_alias

    source = db.session.get(Payee, payee_id)
    target_id = request.form.get("target_payee_id", type=int)
    target = db.session.get(Payee, target_id) if target_id else None
    if source is None or target is None or source.id == target.id:
        flash(_("Please select a valid target payee to merge into."), "warning")
        return _redirect_back("master_data.payees_list")

    for txn in db.session.scalars(db.select(Transaction).filter_by(payee_id=source.id)).all():
        txn.payee_id = target.id
    for rec in db.session.scalars(db.select(RecurringTransaction).filter_by(payee_id=source.id)).all():
        rec.payee_id = target.id
    for o in db.session.scalars(db.select(OnlineOrder).filter_by(vendor_payee_id=source.id)).all():
        o.vendor_payee_id = target.id
    for o in db.session.scalars(db.select(OnlineOrder).filter_by(carrier_payee_id=source.id)).all():
        o.carrier_payee_id = target.id
    for u in db.session.scalars(db.select(User).filter_by(default_payee_id=source.id)).all():
        u.default_payee_id = target.id

    # Reassign existing aliases before deleting source so delete-orphan does not drop them
    db.session.execute(
        db.update(PayeeAlias).where(PayeeAlias.payee_id == source.id).values(payee_id=target.id)
    )
    db.session.expire(source, ["aliases"])

    src_name = source.name
    db.session.delete(source)
    db.session.flush()

    # Automatically learn the merged name (e.g. 'LIDL 1042 BUDAPEST') as a PayeeAlias for future bank imports
    upsert_payee_alias(src_name, target.id, commit=False)
    db.session.commit()
    flash(_("Merged payee '%(src)s' into '%(dst)s' (saved as bank alias).", src=src_name, dst=target.name), "success")
    return _redirect_back("master_data.payees_list")


@master_data_bp.route("/finance-categories/<int:cat_id>/approve", methods=["POST"])
@require_permission("finance", "WRITE")
def approve_finance_category(cat_id: int):
    """Approve a bank-imported pending finance category."""
    cat = db.session.get(FinanceCategory, cat_id)
    if cat is None:
        abort(404)
    cat.is_pending_review = False
    db.session.commit()
    flash(_("Finance category '%(name)s' approved.", name=cat.name), "success")
    return _redirect_back("master_data.finance_categories_list")


@master_data_bp.route("/finance-categories/<int:cat_id>/merge", methods=["POST"])
@require_permission("finance", "WRITE")
def merge_finance_category(cat_id: int):
    """Merge a pending/duplicate finance category into an existing target category."""
    from app.models.finance import BudgetLine, RecurringTransaction, TransactionSplit

    source = db.session.get(FinanceCategory, cat_id)
    target_id = request.form.get("target_category_id", type=int)
    target = db.session.get(FinanceCategory, target_id) if target_id else None
    if source is None or target is None or source.id == target.id:
        flash(_("Please select a valid target category to merge into."), "warning")
        return _redirect_back("master_data.finance_categories_list")

    for sp in db.session.scalars(db.select(TransactionSplit).filter_by(category_id=source.id)).all():
        sp.category_id = target.id
    for p in db.session.scalars(db.select(Payee).filter_by(default_category_id=source.id)).all():
        p.default_category_id = target.id
    for rec in db.session.scalars(db.select(RecurringTransaction).filter_by(category_id=source.id)).all():
        rec.category_id = target.id
    for u in db.session.scalars(db.select(User).filter_by(default_category_id=source.id)).all():
        u.default_category_id = target.id
    for bl in db.session.scalars(db.select(BudgetLine).filter_by(category_id=source.id)).all():
        existing_bl = db.session.scalar(
            db.select(BudgetLine).filter_by(budget_id=bl.budget_id, category_id=target.id)
        )
        if existing_bl:
            existing_bl.planned_amount = existing_bl.planned_amount + bl.planned_amount
            db.session.delete(bl)
        else:
            bl.category_id = target.id

    src_name = source.name
    db.session.delete(source)
    db.session.commit()
    flash(_("Merged category '%(src)s' into '%(dst)s'.", src=src_name, dst=target.name), "success")
    return _redirect_back("master_data.finance_categories_list")
