"""Routes and controllers for the Centralized Master Data Hub and Finance Master Data (v7.1.0)."""
from __future__ import annotations

from datetime import datetime, time, timezone
from decimal import Decimal
from flask import flash, redirect, render_template, request, url_for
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
from app.models.shopping import Country, Currency, Store
from app.models.tag import GlobalTag
from app.models.task import TaskProject
from app.models.user import User

PAYEE_TYPES = ["MERCHANT", "EMPLOYER", "FINANCIAL", "UTILITY", "OTHER"]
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
    default_category_id = request.args.get("default_category_id", type=int)

    stmt = db.select(Payee)
    if q:
        stmt = stmt.filter(Payee.name.ilike(f"%{q}%"))
    if category_type in PAYEE_TYPES:
        stmt = stmt.filter(Payee.category_type == category_type)
    if store_id:
        stmt = stmt.filter(Payee.store_id == store_id)
    if default_category_id:
        stmt = stmt.filter(Payee.default_category_id == default_category_id)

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
        flash("Payee name is required.", "danger")
        return _redirect_back("master_data.payees_list")

    if category_type not in PAYEE_TYPES:
        category_type = "MERCHANT"

    duplicate = db.session.scalar(
        db.select(Payee).filter(func.lower(Payee.name) == name.lower())
    )
    if duplicate and duplicate.id != payee_id:
        flash(f"Payee '{name}' already exists.", "danger")
        return _redirect_back("master_data.payees_list")

    if payee_id:
        payee = db.session.get(Payee, payee_id)
        if not payee:
            flash("Payee not found.", "danger")
            return _redirect_back("master_data.payees_list")
        payee.name = name[:120]
        payee.category_type = category_type
        payee.store_id = store_id
        payee.default_category_id = default_category_id
        flash(f"Payee '{payee.name}' updated.", "success")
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
        flash(f"Payee '{payee.name}' created.", "success")

    db.session.commit()
    return _redirect_back("master_data.payees_list")


@master_data_bp.route("/payees/<int:payee_id>/toggle", methods=["POST"])
@require_permission("finance", "WRITE")
def toggle_payee(payee_id: int):
    """Activate or deactivate a Payee without deleting historical references."""
    payee = db.session.get(Payee, payee_id)
    if not payee:
        flash("Payee not found.", "danger")
        return _redirect_back("master_data.payees_list")

    payee.is_active = not payee.is_active
    db.session.commit()
    state = "activated" if payee.is_active else "deactivated"
    flash(f"Payee '{payee.name}' {state}.", "info")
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
        flash("Wallet name is required.", "danger")
        return _redirect_back("master_data.wallets_list")

    try:
        initial_balance = Decimal(raw_initial or "0")
    except Exception:
        initial_balance = Decimal("0.00")

    if wallet_id:
        wallet = db.session.get(Wallet, wallet_id)
        if not wallet:
            flash("Wallet not found.", "danger")
            return _redirect_back("master_data.wallets_list")
        wallet.name = name[:100]
        wallet.owner_id = owner_id
        wallet.currency_code = currency_code
        wallet.initial_balance = initial_balance
        wallet.color_code = color_code
        wallet.icon_class = icon_class
        wallet.is_budget_included = is_budget_included
        flash(f"Wallet '{wallet.name}' updated.", "success")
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
        flash(f"Wallet '{wallet.name}' created.", "success")

    db.session.commit()
    return _redirect_back("master_data.wallets_list")


@master_data_bp.route("/wallets/<int:wallet_id>/toggle", methods=["POST"])
@require_permission("finance", "WRITE")
def toggle_wallet(wallet_id: int):
    """Activate or deactivate a Wallet."""
    wallet = db.session.get(Wallet, wallet_id)
    if not wallet:
        flash("Wallet not found.", "danger")
        return _redirect_back("master_data.wallets_list")

    wallet.is_active = not wallet.is_active
    db.session.commit()
    state = "activated" if wallet.is_active else "deactivated"
    flash(f"Wallet '{wallet.name}' {state}.", "info")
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
        flash("Category name is required.", "danger")
        return _redirect_back("master_data.finance_categories_list")

    if cat_type not in FINANCE_CATEGORY_TYPES:
        cat_type = "EXPENSE"

    duplicate = db.session.scalar(
        db.select(FinanceCategory).filter(func.lower(FinanceCategory.name) == name.lower())
    )
    if duplicate and duplicate.id != category_id:
        flash(f"Finance Category '{name}' already exists.", "danger")
        return _redirect_back("master_data.finance_categories_list")

    if category_id:
        cat = db.session.get(FinanceCategory, category_id)
        if not cat:
            flash("Finance Category not found.", "danger")
            return _redirect_back("master_data.finance_categories_list")
        cat.name = name[:100]
        cat.type = cat_type
        cat.inv_category_id = inv_category_id
        cat.color_code = color_code
        cat.icon_class = icon_class
        cat.sort_order = sort_order
        flash(f"Finance Category '{cat.name}' updated.", "success")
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
        flash(f"Finance Category '{cat.name}' created.", "success")

    db.session.commit()
    return _redirect_back("master_data.finance_categories_list")


@master_data_bp.route("/finance-categories/<int:category_id>/toggle", methods=["POST"])
@require_permission("finance", "WRITE")
def toggle_finance_category(category_id: int):
    """Activate or deactivate a FinanceCategory."""
    cat = db.session.get(FinanceCategory, category_id)
    if not cat:
        flash("Finance Category not found.", "danger")
        return _redirect_back("master_data.finance_categories_list")

    cat.is_active = not cat.is_active
    db.session.commit()
    state = "activated" if cat.is_active else "deactivated"
    flash(f"Finance Category '{cat.name}' {state}.", "info")
    return _redirect_back("master_data.finance_categories_list")

# =====================================================================
# 4. CATALOG ITEMS MASTER DATA (/master-data/items)
# =====================================================================
@master_data_bp.route("/items", methods=["GET"])
@require_permission("inventory", "READ")
def items_list():
    """List and filter all Catalog Items across all attributes + audit fields."""
    q = request.args.get("q", "").strip()
    category_id = request.args.get("category_id", type=int)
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
    if category_id:
        stmt = stmt.filter(InventoryItem.category_id == category_id)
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

    if not name or not unit_id:
        flash("Item name and unit of measure are required.", "danger")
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
            flash(f"SKU '{sku}' is already assigned to another item.", "danger")
            return _redirect_back("master_data.items_list")

    if item_id:
        item = db.session.get(InventoryItem, item_id)
        if not item:
            flash("Catalog item not found.", "danger")
            return _redirect_back("master_data.items_list")
        item.name = name[:150]
        item.sku = sku[:64] if sku else None
        item.category_id = category_id
        item.unit_id = unit_id
        item.default_bin_id = default_bin_id
        item.min_quantity = min_quantity
        item.notes = notes[:500] if notes else None
        item.is_stocked = is_stocked
        flash(f"Item '{item.name}' updated.", "success")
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
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(item)
        flash(f"Item '{item.name}' created.", "success")

    db.session.commit()
    return _redirect_back("master_data.items_list")


@master_data_bp.route("/items/<int:item_id>/toggle", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_item(item_id: int):
    """Activate or deactivate a Catalog Item."""
    item = db.session.get(InventoryItem, item_id)
    if not item:
        flash("Catalog item not found.", "danger")
        return _redirect_back("master_data.items_list")

    item.is_active = not item.is_active
    db.session.commit()
    state = "activated" if item.is_active else "deactivated"
    flash(f"Item '{item.name}' {state}.", "info")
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
        flash("Inventory category name is required.", "danger")
        return _redirect_back("master_data.inventory_categories_list")

    dup = db.session.scalar(
        db.select(InventoryCategory).filter(func.lower(InventoryCategory.name) == name.lower())
    )
    if dup and dup.id != category_id:
        flash(f"Inventory Category '{name}' already exists.", "danger")
        return _redirect_back("master_data.inventory_categories_list")

    if category_id:
        cat = db.session.get(InventoryCategory, category_id)
        if not cat:
            flash("Inventory Category not found.", "danger")
            return _redirect_back("master_data.inventory_categories_list")
        cat.name = name[:100]
        cat.color_code = color_code
        cat.sort_order = sort_order
        flash(f"Inventory Category '{cat.name}' updated.", "success")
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
        flash(f"Inventory Category '{cat.name}' created.", "success")

    db.session.commit()
    return _redirect_back("master_data.inventory_categories_list")


@master_data_bp.route("/inventory-categories/<int:category_id>/toggle", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_inventory_category(category_id: int):
    """Activate or deactivate an InventoryCategory."""
    cat = db.session.get(InventoryCategory, category_id)
    if not cat:
        flash("Inventory Category not found.", "danger")
        return _redirect_back("master_data.inventory_categories_list")

    cat.is_active = not cat.is_active
    db.session.commit()
    state = "activated" if cat.is_active else "deactivated"
    flash(f"Inventory Category '{cat.name}' {state}.", "info")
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
        flash("Location code and name are required.", "danger")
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
        flash(f"Location code '{code}' or name '{name}' already exists.", "danger")
        return _redirect_back("master_data.locations_list")

    if location_id:
        loc = db.session.get(InventoryLocation, location_id)
        if not loc:
            flash("Location not found.", "danger")
            return _redirect_back("master_data.locations_list")
        loc.code = code[:32]
        loc.name = name[:100]
        loc.description = description[:255] if description else None
        loc.icon_class = icon_class
        loc.sort_order = sort_order
        flash(f"Location '{loc.name}' updated.", "success")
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
        flash(f"Location '{loc.name}' created.", "success")

    db.session.commit()
    return _redirect_back("master_data.locations_list")


@master_data_bp.route("/locations/<int:location_id>/toggle", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_location(location_id: int):
    """Activate or deactivate a Storage Location."""
    loc = db.session.get(InventoryLocation, location_id)
    if not loc:
        flash("Location not found.", "danger")
        return _redirect_back("master_data.locations_list")

    loc.is_active = not loc.is_active
    db.session.commit()
    state = "activated" if loc.is_active else "deactivated"
    flash(f"Location '{loc.name}' {state}.", "info")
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
        flash("Storage location and bin name are required.", "danger")
        return _redirect_back("master_data.bins_list")

    dup = db.session.scalar(
        db.select(InventoryBin).filter(
            InventoryBin.location_id == location_id,
            func.lower(InventoryBin.name) == name.lower(),
        )
    )
    if dup and dup.id != bin_id:
        flash(f"Bin '{name}' already exists in the selected location.", "danger")
        return _redirect_back("master_data.bins_list")

    if bin_id:
        b = db.session.get(InventoryBin, bin_id)
        if not b:
            flash("Storage bin not found.", "danger")
            return _redirect_back("master_data.bins_list")
        b.location_id = location_id
        b.name = name[:100]
        b.description = description[:255] if description else None
        b.sort_order = sort_order
        flash(f"Bin '{b.name}' updated.", "success")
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
        flash(f"Bin '{b.name}' created.", "success")

    db.session.commit()
    return _redirect_back("master_data.bins_list")


@master_data_bp.route("/bins/<int:bin_id>/toggle", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_bin(bin_id: int):
    """Activate or deactivate a Storage Bin."""
    b = db.session.get(InventoryBin, bin_id)
    if not b:
        flash("Storage bin not found.", "danger")
        return _redirect_back("master_data.bins_list")

    b.is_active = not b.is_active
    db.session.commit()
    state = "activated" if b.is_active else "deactivated"
    flash(f"Bin '{b.name}' {state}.", "info")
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
        flash("Unit code and name are required.", "danger")
        return _redirect_back("master_data.units_list")

    dup = db.session.scalar(
        db.select(InventoryUnit).filter(func.lower(InventoryUnit.code) == code.lower())
    )
    if dup and dup.id != unit_id:
        flash(f"Unit code '{code}' already exists.", "danger")
        return _redirect_back("master_data.units_list")

    if unit_id:
        unit = db.session.get(InventoryUnit, unit_id)
        if not unit:
            flash("Unit of measure not found.", "danger")
            return _redirect_back("master_data.units_list")
        unit.code = code[:16]
        unit.name = name[:64]
        unit.allow_decimals = allow_decimals
        flash(f"Unit '{unit.code}' updated.", "success")
    else:
        unit = InventoryUnit(
            code=code[:16],
            name=name[:64],
            allow_decimals=allow_decimals,
            is_active=True,
            created_by_id=current_user.id,
        )
        db.session.add(unit)
        flash(f"Unit '{unit.code}' created.", "success")

    db.session.commit()
    return _redirect_back("master_data.units_list")


@master_data_bp.route("/units/<int:unit_id>/toggle", methods=["POST"])
@require_permission("inventory", "WRITE")
def toggle_unit(unit_id: int):
    """Activate or deactivate a Unit of Measure."""
    unit = db.session.get(InventoryUnit, unit_id)
    if not unit:
        flash("Unit of measure not found.", "danger")
        return _redirect_back("master_data.units_list")

    unit.is_active = not unit.is_active
    db.session.commit()
    state = "activated" if unit.is_active else "deactivated"
    flash(f"Unit '{unit.code}' {state}.", "info")
    return _redirect_back("master_data.units_list")
