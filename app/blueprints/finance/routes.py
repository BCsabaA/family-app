"""Family Finance routes (Wallets, Payees, Categories, and Monthly Budgets - v4.4.0)."""
from datetime import date
from decimal import Decimal
from flask import abort, flash, redirect, render_template, request, url_for
from app.blueprints.desktop.routes import POPULAR_ICONS
from app.blueprints.finance import finance_bp
from app.decorators import require_permission
from app.extensions import db
from app.models.finance import (
    BudgetLine,
    FinanceCategory,
    MonthlyBudget,
    Payee,
    Wallet,
)
from app.models.inventory import InventoryCategory
from app.models.shopping import Currency, Store
from app.models.user import User
from app.services.finance_service import (
    FinanceServiceError,
    clone_budget_from_previous_month,
    get_budget_performance,
    get_or_create_monthly_budget,
    get_wallet_current_balance,
)


@finance_bp.route("", methods=["GET"])
@finance_bp.route("/", methods=["GET"])
@require_permission("finance", "READ")
def index():
    """Render Finance Overview, Wallets, Payees, Categories, and Monthly Budget Performance."""
    # Current month string 'YYYY-MM'
    today = date.today()
    default_ym = f"{today.year}-{today.month:02d}"
    year_month = request.args.get("year_month", default_ym).strip()

    wallets = db.session.scalars(db.select(Wallet).filter_by(is_active=True).order_by(Wallet.name.asc())).all()
    wallet_balances = {w.id: get_wallet_current_balance(w.id) for w in wallets}

    payees = db.session.scalars(db.select(Payee).filter_by(is_active=True).order_by(Payee.name.asc())).all()
    categories = db.session.scalars(db.select(FinanceCategory).filter_by(is_active=True).order_by(FinanceCategory.sort_order.asc(), FinanceCategory.name.asc())).all()
    currencies = db.session.scalars(db.select(Currency).filter_by(is_active=True).order_by(Currency.code.asc())).all()
    stores = db.session.scalars(db.select(Store).filter_by(is_active=True).order_by(Store.name.asc())).all()
    inv_categories = db.session.scalars(db.select(InventoryCategory).order_by(InventoryCategory.name.asc())).all()
    users = db.session.scalars(db.select(User).filter_by(active=True).order_by(User.display_name.asc())).all()

    budget = get_or_create_monthly_budget(year_month)
    budget_performance = get_budget_performance(year_month)

    total_planned = sum(line.planned_amount for line in budget.lines)
    total_actual = sum(p["actual"] for p in budget_performance)

    return render_template(
        "finance/index.html",
        wallets=wallets,
        wallet_balances=wallet_balances,
        payees=payees,
        categories=categories,
        currencies=currencies,
        stores=stores,
        inv_categories=inv_categories,
        users=users,
        budget=budget,
        budget_performance=budget_performance,
        year_month=year_month,
        total_planned=total_planned,
        total_actual=total_actual,
        popular_icons=POPULAR_ICONS,
    )


@finance_bp.route("/wallets/add", methods=["POST"])
@require_permission("finance", "WRITE")
def add_wallet():
    """Create a new financial wallet (pocket)."""
    try:
        name = request.form.get("name", "")
        currency_code = request.form.get("currency_code", "")
        initial_balance = request.form.get("initial_balance", "0") or "0"
        owner_id = request.form.get("owner_id", type=int) or None
        color_code = request.form.get("color_code", "#198754")
        icon_class = request.form.get("icon_class", "bi-wallet2")
        is_budget_included = str(request.form.get("is_budget_included", "1")).lower() in ("1", "true", "on", "yes")

        if not name or not currency_code:
            raise FinanceServiceError("Wallet name and currency are required.")

        wallet = Wallet(
            name=name.strip()[:100],
            currency_code=currency_code.strip().upper(),
            initial_balance=Decimal(str(initial_balance)),
            owner_id=owner_id,
            color_code=color_code.strip()[:32],
            icon_class=icon_class.strip()[:64],
            is_budget_included=is_budget_included,
        )
        db.session.add(wallet)
        db.session.commit()
        flash(f"Created wallet '{wallet.name}' ({wallet.currency_code}).", "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(f"Could not create wallet: {exc}", "danger")

    return redirect(url_for("finance.index"))


@finance_bp.route("/payees/add", methods=["POST"])
@require_permission("finance", "WRITE")
def add_payee():
    """Create a new financial payee / merchant / employer."""
    try:
        name = request.form.get("name", "")
        category_type = request.form.get("category_type", "MERCHANT")
        store_id = request.form.get("store_id", type=int) or None
        default_category_id = request.form.get("default_category_id", type=int) or None

        if not name:
            raise FinanceServiceError("Payee name is required.")

        payee = Payee(
            name=name.strip()[:120],
            category_type=category_type.strip().upper(),
            store_id=store_id,
            default_category_id=default_category_id,
        )
        db.session.add(payee)
        db.session.commit()
        flash(f"Created payee '{payee.name}'.", "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(f"Could not create payee: {exc}", "danger")

    return redirect(url_for("finance.index"))


@finance_bp.route("/categories/add", methods=["POST"])
@require_permission("finance", "WRITE")
def add_category():
    """Create a new unified finance budget category."""
    try:
        name = request.form.get("name", "")
        type_str = request.form.get("type", "EXPENSE")
        inv_category_id = request.form.get("inv_category_id", type=int) or None
        color_code = request.form.get("color_code", "#0d6efd")
        icon_class = request.form.get("icon_class", "bi-tag-fill")
        sort_order = request.form.get("sort_order", 100, type=int)

        if not name:
            raise FinanceServiceError("Category name is required.")

        cat = FinanceCategory(
            name=name.strip()[:100],
            type=type_str.strip().upper(),
            inv_category_id=inv_category_id,
            color_code=color_code.strip()[:32],
            icon_class=icon_class.strip()[:64],
            sort_order=sort_order,
        )
        db.session.add(cat)
        db.session.commit()
        flash(f"Created finance category '{cat.name}'.", "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(f"Could not create category: {exc}", "danger")

    return redirect(url_for("finance.index"))


@finance_bp.route("/budgets/save-lines", methods=["POST"])
@require_permission("finance", "WRITE")
def save_budget_lines():
    """Save or update planned budget amounts for categories in a specific month."""
    year_month = request.form.get("year_month", "").strip()
    try:
        budget = get_or_create_monthly_budget(year_month)

        # Process each category amount from form
        for key, val in request.form.items():
            if key.startswith("planned_cat_"):
                cat_id = int(key.replace("planned_cat_", ""))
                amount = Decimal(str(val.strip() or "0"))

                bline = db.session.scalar(
                    db.select(BudgetLine).filter_by(budget_id=budget.id, category_id=cat_id)
                )
                if bline:
                    bline.planned_amount = amount
                elif amount > 0:
                    db.session.add(BudgetLine(budget_id=budget.id, category_id=cat_id, planned_amount=amount))

        db.session.commit()
        flash(f"Updated budget plan for {year_month}.", "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(f"Could not update budget: {exc}", "danger")

    return redirect(url_for("finance.index", year_month=year_month))


@finance_bp.route("/budgets/clone-previous", methods=["POST"])
@require_permission("finance", "WRITE")
def clone_budget():
    """Clone budget lines from the preceding month."""
    year_month = request.form.get("year_month", "").strip()
    try:
        clone_budget_from_previous_month(year_month)
        flash(f"Successfully cloned budget plan into {year_month}.", "success")
    except FinanceServiceError as exc:
        flash(f"Could not clone budget: {exc}", "danger")

    return redirect(url_for("finance.index", year_month=year_month))
