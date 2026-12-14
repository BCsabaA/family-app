"""Family Finance routes (Wallets, Payees, Categories, Budgets, Transactions, and Recurring Templates - v5.0.0)."""
from datetime import date
from decimal import Decimal
from flask import abort, flash, redirect, render_template, request, url_for, jsonify
from flask_login import current_user
from flask_babel import gettext as _
from app.blueprints.desktop.routes import POPULAR_ICONS
from app.blueprints.finance import finance_bp
from app.decorators import require_permission
from app.extensions import db
from app.models.finance import (
    BudgetLine,
    FinanceCategory,
    MonthlyBudget,
    Payee,
    RecurringTransaction,
    Transaction,
    TransactionSplit,
    Wallet,
)
from app.models.inventory import InventoryCategory
from app.models.shopping import Currency, Store
from app.models.user import User
from app.services.finance_service import (
    FinanceServiceError,
    clone_budget_from_previous_month,
    create_recurring_template,
    create_transaction,
    generate_recurring_transactions,
    get_annual_analytics,
    get_budget_performance,
    get_category_annual_trend,
    get_monthly_analytics,
    get_net_worth_by_currency,
    get_or_create_monthly_budget,
    get_wallet_current_balance,
)

from app.services.finance_service import sync_inventory_categories_to_finance
from app.services.finance_service import sync_stores_to_payees


@finance_bp.route("", methods=["GET"])
@finance_bp.route("/", methods=["GET"])
@require_permission("finance", "READ")
def index():
    """Render Finance Overview, Wallets, Payees, Categories, Monthly Budget, and Net Worth Summary."""
    today = date.today()
    default_ym = f"{today.year}-{today.month:02d}"
    year_month = request.args.get("year_month", default_ym).strip()

    wallets = db.session.scalars(db.select(Wallet).filter_by(is_active=True).order_by(Wallet.name.asc())).all()
    wallet_balances = {w.id: get_wallet_current_balance(w.id) for w in wallets}
    net_worth = get_net_worth_by_currency()

    payees = db.session.scalars(db.select(Payee).filter_by(is_active=True).order_by(Payee.name.asc())).all()
    categories = db.session.scalars(db.select(FinanceCategory).filter_by(is_active=True).order_by(FinanceCategory.sort_order.asc(), FinanceCategory.name.asc())).all()
    currencies = db.session.scalars(db.select(Currency).filter_by(is_active=True).order_by(Currency.code.asc())).all()
    stores = db.session.scalars(db.select(Store).filter_by(is_active=True).order_by(Store.name.asc())).all()
    inv_categories = db.session.scalars(db.select(InventoryCategory).order_by(InventoryCategory.name.asc())).all()
    users = db.session.scalars(db.select(User).filter_by(active=True).order_by(User.display_name.asc())).all()

    budget = get_or_create_monthly_budget(year_month)
    budget_performance = get_budget_performance(year_month, include_unplanned=True)

    total_planned = sum(line.planned_amount for line in budget.lines)
    total_actual = sum(p["actual"] for p in budget_performance)

    # Pending review count (quick entries without category splits)
    pending_count = db.session.scalar(
        db.select(db.func.count(Transaction.id)).filter_by(is_pending_review=True)
    ) or 0

    recurring_templates = db.session.scalars(
        db.select(RecurringTransaction).filter_by(is_active=True).order_by(RecurringTransaction.day_of_month.asc())
    ).all()

    return render_template(
        "finance/index.html",
        wallets=wallets,
        wallet_balances=wallet_balances,
        net_worth=net_worth,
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
        pending_count=pending_count,
        recurring_templates=recurring_templates,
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
        flash(_("Created wallet '%(name)s' (%(currency)s).", name=wallet.name, currency=wallet.currency_code), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not create wallet: %(error)s", error=exc), "danger")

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
        flash(_("Created payee '%(name)s'.", name=payee.name), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not create payee: %(error)s", error=exc), "danger")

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
        flash(_("Created finance category '%(name)s'.", name=cat.name), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not create category: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.index"))


@finance_bp.route("/budgets/save-lines", methods=["POST"])
@require_permission("finance", "WRITE")
def save_budget_lines():
    """Save or update planned budget amounts for categories in a specific month."""
    year_month = request.form.get("year_month", "").strip()
    try:
        budget = get_or_create_monthly_budget(year_month)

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
        flash(_("Updated budget plan for %(month)s.", month=year_month), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not update budget: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.index", year_month=year_month))


@finance_bp.route("/budgets/clone-previous", methods=["POST"])
@require_permission("finance", "WRITE")
def clone_budget():
    """Clone budget lines from the preceding month."""
    year_month = request.form.get("year_month", "").strip()
    try:
        clone_budget_from_previous_month(year_month)
        flash(_("Successfully cloned budget plan into %(month)s.", month=year_month), "success")
    except FinanceServiceError as exc:
        flash(_("Could not clone budget: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.index", year_month=year_month))


@finance_bp.route("/transactions", methods=["GET"])
@require_permission("finance", "READ")
def transactions_list():
    """Render filterable transactions list with pending review flags."""
    wallet_id = request.args.get("wallet_id", type=int)
    category_id = request.args.get("category_id", type=int)
    payee_id = request.args.get("payee_id", type=int)
    txn_type = request.args.get("type", "").strip().upper()
    pending_only = request.args.get("pending", type=int)

    stmt = db.select(Transaction).order_by(Transaction.transaction_date.desc(), Transaction.id.desc())
    if wallet_id:
        stmt = stmt.filter((Transaction.source_wallet_id == wallet_id) | (Transaction.target_wallet_id == wallet_id))
    if payee_id:
        stmt = stmt.filter_by(payee_id=payee_id)
    if txn_type in {"EXPENSE", "INCOME", "TRANSFER"}:
        stmt = stmt.filter_by(transaction_type=txn_type)
    if pending_only:
        stmt = stmt.filter_by(is_pending_review=True)
    if category_id:
        stmt = stmt.join(TransactionSplit).filter(TransactionSplit.category_id == category_id)
    raw_date_from = request.args.get("date_from", "").strip()
    raw_date_to = request.args.get("date_to", "").strip()
    if raw_date_from:
        try:
            stmt = stmt.filter(Transaction.transaction_date >= date.fromisoformat(raw_date_from))
        except ValueError:
            pass
    if raw_date_to:
        try:
            stmt = stmt.filter(Transaction.transaction_date <= date.fromisoformat(raw_date_to))
        except ValueError:
            pass

    transactions = db.session.scalars(stmt.limit(100)).all()
    wallets = db.session.scalars(db.select(Wallet).filter_by(is_active=True).order_by(Wallet.name.asc())).all()
    categories = db.session.scalars(db.select(FinanceCategory).filter_by(is_active=True).order_by(FinanceCategory.name.asc())).all()
    payees = db.session.scalars(db.select(Payee).filter_by(is_active=True).order_by(Payee.name.asc())).all()

    return render_template(
        "finance/transactions.html",
        transactions=transactions,
        wallets=wallets,
        categories=categories,
        payees=payees,
        selected_wallet_id=wallet_id,
        selected_category_id=category_id,
        selected_payee_id=payee_id,
        selected_type=txn_type,
        pending_only=pending_only,
        today=date.today().isoformat(),
    )

@finance_bp.route("/transactions/add", methods=["POST"])
@require_permission("finance", "WRITE")
def add_transaction_detailed():
    """Record a detailed transaction with payee, description, splits, and custom wallet amounts."""
    try:
        transaction_type = request.form.get("transaction_type", "EXPENSE")
        total_amount = request.form.get("total_amount", "0")
        currency_code = request.form.get("currency_code", "HUF")
        transaction_date = request.form.get("transaction_date") or None
        source_wallet_id = request.form.get("source_wallet_id", type=int) or None
        target_wallet_id = request.form.get("target_wallet_id", type=int) or None
        payee_id = request.form.get("payee_id", type=int) or None
        description = request.form.get("description", "") or None
        wallet_amount = request.form.get("wallet_amount", "") or None
        exchange_rate = request.form.get("exchange_rate", "") or None
        inline_tags = request.form.get("inline_tags", "")

        splits = []
        raw_cat_ids = request.form.getlist("split_category_id")
        amounts = request.form.getlist("split_amount")
        notes = request.form.getlist("split_description")

        for i in range(len(raw_cat_ids)):
            cat_str = raw_cat_ids[i].strip()
            amt_str = amounts[i].strip() if i < len(amounts) else ""
            if cat_str and amt_str:
                splits.append({
                    "category_id": int(cat_str),
                    "amount": amt_str,
                    "description": notes[i].strip() if i < len(notes) and notes[i].strip() else None,
                })

        parsed_date = date.fromisoformat(transaction_date) if transaction_date else None

        create_transaction(
            transaction_type=transaction_type,
            total_amount=total_amount,
            currency_code=currency_code,
            transaction_date=parsed_date,
            source_wallet_id=source_wallet_id,
            target_wallet_id=target_wallet_id,
            payee_id=payee_id,
            description=description,
            wallet_amount=wallet_amount,
            exchange_rate=exchange_rate,
            splits=splits if splits else None,
            inline_tag_names=inline_tags,
        )
        flash(_("Transaction recorded successfully."), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not record transaction: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.transactions_list"))


@finance_bp.route("/transactions/<int:txn_id>/categorize", methods=["POST"])
@require_permission("finance", "WRITE")
def categorize_transaction(txn_id: int):
    """Assign categories/splits to a pending transaction."""
    txn = db.session.get(Transaction, txn_id)
    if txn is None:
        abort(404)

    try:
        category_id = request.form.get("category_id", type=int)
        if not category_id:
            raise FinanceServiceError("Category is required.")

        # Clear existing splits if any, add full amount split
        for sp in list(txn.splits):
            db.session.delete(sp)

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
        flash(_("Transaction categorized successfully."), "success")
    except FinanceServiceError as exc:
        flash(_("Could not record transaction: %(error)s", error=exc), "danger")

    return redirect(request.referrer or url_for("finance.transactions_list"))


@finance_bp.route("/transactions/<int:txn_id>/delete", methods=["POST"])
@require_permission("finance", "WRITE")
def delete_transaction(txn_id: int):
    """Delete a transaction."""
    txn = db.session.get(Transaction, txn_id)
    if txn is None:
        abort(404)

    db.session.delete(txn)
    db.session.commit()
    flash(_("Transaction deleted."), "info")
    return redirect(request.referrer or url_for("finance.transactions_list"))


@finance_bp.route("/recurring/add", methods=["POST"])
@require_permission("finance", "WRITE")
def add_recurring():
    """Create a new recurring template."""
    try:
        title = request.form.get("title", "")
        transaction_type = request.form.get("transaction_type", "EXPENSE")
        estimated_amount = request.form.get("estimated_amount", "0")
        currency_code = request.form.get("currency_code", "HUF")
        source_wallet_id = request.form.get("source_wallet_id", type=int) or None
        target_wallet_id = request.form.get("target_wallet_id", type=int) or None
        payee_id = request.form.get("payee_id", type=int) or None
        category_id = request.form.get("category_id", type=int) or None
        is_fixed = str(request.form.get("is_fixed_amount", "1")).lower() in ("1", "true", "on", "yes")
        recurrence_rule = request.form.get("recurrence_rule", "MONTHLY")
        day_of_month = request.form.get("day_of_month", 1, type=int)

        tmpl = create_recurring_template(
            title=title,
            transaction_type=transaction_type,
            estimated_amount=estimated_amount,
            currency_code=currency_code,
            source_wallet_id=source_wallet_id,
            target_wallet_id=target_wallet_id,
            payee_id=payee_id,
            category_id=category_id,
            is_fixed_amount=is_fixed,
            recurrence_rule=recurrence_rule,
            day_of_month=day_of_month,
        )
        flash(_("Created recurring template '%(title)s'.", title=tmpl.title), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not create template: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.index"))


@finance_bp.route("/recurring/generate", methods=["POST"])
@require_permission("finance", "WRITE")
def generate_recurring():
    """Manually trigger recurring transactions generation for current month."""
    try:
        generated = generate_recurring_transactions()
        flash(_("Generated %(count)d recurring transaction(s).", count=len(generated)), "success")
    except FinanceServiceError as exc:
        flash(_("Could not generate transactions: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.index"))

@finance_bp.route("/categories/sync-inventory", methods=["POST"])
@require_permission("finance", "WRITE")
def sync_inventory_categories():
    """Sync all missing inventory categories into finance categories."""
    try:
        synced = sync_inventory_categories_to_finance()
        flash(_("Synced %(count)d inventory category/categories into Finance.", count=len(synced)), "success")
    except Exception as exc:
        flash(_("Error syncing categories: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.index"))

@finance_bp.route("/payees/sync-stores", methods=["POST"])
@require_permission("finance", "WRITE")
def sync_stores():
    """Sync all missing stores into financial payees."""
    try:
        synced = sync_stores_to_payees()
        flash(_("Synced %(count)d store(s) into Payees.", count=len(synced)), "success")
    except Exception as exc:
        flash(_("Error syncing stores: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.index"))

@finance_bp.route("/wallets/<int:wallet_id>/edit", methods=["POST"])
@require_permission("finance", "WRITE")
def edit_wallet(wallet_id: int):
    """Edit an existing financial wallet."""
    wallet = db.session.get(Wallet, wallet_id)
    if wallet is None:
        abort(404)

    try:
        name = request.form.get("name", "")
        currency_code = request.form.get("currency_code", "")
        initial_balance = request.form.get("initial_balance", "0") or "0"
        owner_id = request.form.get("owner_id", type=int) or None
        color_code = request.form.get("color_code", "#198754")
        icon_class = request.form.get("icon_class", "bi-wallet2")
        is_budget_included = str(request.form.get("is_budget_included", "0")).lower() in ("1", "true", "on", "yes")

        if not name or not currency_code:
            raise FinanceServiceError("Wallet name and currency are required.")

        wallet.name = name.strip()[:100]
        wallet.currency_code = currency_code.strip().upper()
        wallet.initial_balance = Decimal(str(initial_balance))
        wallet.owner_id = owner_id
        wallet.color_code = color_code.strip()[:32]
        wallet.icon_class = icon_class.strip()[:64]
        wallet.is_budget_included = is_budget_included

        db.session.commit()
        flash(_("Updated wallet '%(name)s'.", name=wallet.name), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not update wallet: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.index"))


@finance_bp.route("/payees/<int:payee_id>/edit", methods=["POST"])
@require_permission("finance", "WRITE")
def edit_payee(payee_id: int):
    """Edit an existing payee/merchant."""
    payee = db.session.get(Payee, payee_id)
    if payee is None:
        abort(404)

    try:
        name = request.form.get("name", "")
        category_type = request.form.get("category_type", "MERCHANT")
        store_id = request.form.get("store_id", type=int) or None
        default_category_id = request.form.get("default_category_id", type=int) or None

        if not name:
            raise FinanceServiceError("Payee name is required.")

        payee.name = name.strip()[:120]
        payee.category_type = category_type.strip().upper()
        payee.store_id = store_id
        payee.default_category_id = default_category_id

        db.session.commit()
        flash(_("Updated payee '%(name)s'.", name=payee.name), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not update payee: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.index"))


@finance_bp.route("/categories/<int:cat_id>/edit", methods=["POST"])
@require_permission("finance", "WRITE")
def edit_category(cat_id: int):
    """Edit an existing finance category."""
    cat = db.session.get(FinanceCategory, cat_id)
    if cat is None:
        abort(404)

    try:
        name = request.form.get("name", "")
        type_str = request.form.get("type", "EXPENSE")
        inv_category_id = request.form.get("inv_category_id", type=int) or None
        color_code = request.form.get("color_code", "#0d6efd")
        icon_class = request.form.get("icon_class", "bi-tag-fill")
        sort_order = request.form.get("sort_order", 100, type=int)

        if not name:
            raise FinanceServiceError("Category name is required.")

        cat.name = name.strip()[:100]
        cat.type = type_str.strip().upper()
        cat.inv_category_id = inv_category_id
        cat.color_code = color_code.strip()[:32]
        cat.icon_class = icon_class.strip()[:64]
        cat.sort_order = sort_order

        db.session.commit()
        flash(_("Updated finance category '%(name)s'.", name=cat.name), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not update category: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.index"))


@finance_bp.route("/transactions/<int:txn_id>/edit", methods=["POST"])
@require_permission("finance", "WRITE")
def edit_transaction(txn_id: int):
    """Edit an existing financial transaction and its dynamic splits."""
    txn = db.session.get(Transaction, txn_id)
    if txn is None:
        abort(404)

    try:
        transaction_type = request.form.get("transaction_type", "EXPENSE")
        total_amount = request.form.get("total_amount", "0") or "0"
        currency_code = request.form.get("currency_code", "HUF")
        transaction_date = request.form.get("transaction_date") or None
        source_wallet_id = request.form.get("source_wallet_id", type=int) or None
        target_wallet_id = request.form.get("target_wallet_id", type=int) or None
        payee_id = request.form.get("payee_id", type=int) or None
        description = request.form.get("description", "") or None
        wallet_amount = request.form.get("wallet_amount", "") or None
        exchange_rate = request.form.get("exchange_rate", "") or None

        amount = Decimal(str(total_amount))

        # Parse dynamic splits (paired by index across raw string lists)
        splits = []
        raw_cat_ids = request.form.getlist("split_category_id")
        amounts = request.form.getlist("split_amount")
        notes = request.form.getlist("split_description")

        split_total = Decimal("0.00")
        has_zero_split = False
        for i in range(len(raw_cat_ids)):
            cat_str = raw_cat_ids[i].strip()
            amt_str = amounts[i].strip() if i < len(amounts) else ""
            if not cat_str or not amt_str:
                continue

            cat_id = int(cat_str)
            s_amt = Decimal(str(amt_str))
            if s_amt < 0:
                raise FinanceServiceError("Split amounts cannot be negative.")
            if s_amt == 0:
                has_zero_split = True
            split_total += s_amt
            splits.append({
                "category_id": cat_id,
                "amount": s_amt,
                "description": notes[i].strip() if i < len(notes) and notes[i].strip() else None,
            })

        # If total_amount was 0 (e.g. from a pending checkout) and splits were priced, auto-calculate total_amount
        if amount == 0 and split_total > 0:
            amount = split_total

        if amount <= 0 and not has_zero_split:
            raise FinanceServiceError("Transaction amount must be greater than zero.")

        if splits and not has_zero_split and abs(split_total - amount) > Decimal("0.01"):
            raise FinanceServiceError(
                f"Split amounts total ({split_total}) does not match transaction total amount ({amount})."
            )

        txn.transaction_type = transaction_type.strip().upper()
        txn.total_amount = amount
        txn.currency_code = currency_code.strip().upper()
        txn.transaction_date = date.fromisoformat(transaction_date) if transaction_date else txn.transaction_date
        txn.source_wallet_id = source_wallet_id
        txn.target_wallet_id = target_wallet_id
        txn.payee_id = payee_id
        txn.description = description.strip()[:255] if description else None
        txn.wallet_amount = Decimal(str(wallet_amount)) if wallet_amount is not None and str(wallet_amount).strip() != "" else None
        txn.exchange_rate = Decimal(str(exchange_rate)) if exchange_rate is not None and str(exchange_rate).strip() != "" else None
        txn.is_split = bool(splits and len(splits) > 1)
        txn.is_pending_review = (not bool(splits)) or has_zero_split or amount == 0

        # Replace existing splits
        for sp in list(txn.splits):
            db.session.delete(sp)
        db.session.flush()

        if splits:
            for sp in splits:
                db.session.add(
                    TransactionSplit(
                        transaction_id=txn.id,
                        category_id=sp["category_id"],
                        amount=sp["amount"],
                        description=sp["description"],
                    )
                )

        db.session.commit()
        flash(_("Transaction updated successfully."), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not update transaction: %(error)s", error=exc), "danger")

    return redirect(url_for("finance.transactions_list"))

@finance_bp.route("/recurring/<int:tmpl_id>/edit", methods=["POST"])
@require_permission("finance", "WRITE")
def edit_recurring(tmpl_id: int):
    """Edit an existing recurring transaction template."""
    tmpl = db.session.get(RecurringTransaction, tmpl_id)
    if tmpl is None:
        abort(404)

    try:
        title = request.form.get("title", "").strip()
        transaction_type = request.form.get("transaction_type", "EXPENSE").strip().upper()
        estimated_amount = request.form.get("estimated_amount", "0") or "0"
        currency_code = request.form.get("currency_code", "HUF").strip().upper()
        source_wallet_id = request.form.get("source_wallet_id", type=int) or None
        target_wallet_id = request.form.get("target_wallet_id", type=int) or None
        payee_id = request.form.get("payee_id", type=int) or None
        category_id = request.form.get("category_id", type=int) or None
        is_fixed = str(request.form.get("is_fixed_amount", "0")).lower() in ("1", "true", "on", "yes")
        recurrence_rule = request.form.get("recurrence_rule", "MONTHLY").strip().upper()
        day_of_month = request.form.get("day_of_month", 1, type=int)

        if not title:
            raise FinanceServiceError("Template title is required.")

        amt = Decimal(str(estimated_amount))
        if amt <= 0:
            raise FinanceServiceError("Estimated amount must be greater than zero.")

        tmpl.title = title[:120]
        tmpl.transaction_type = transaction_type
        tmpl.estimated_amount = amt
        tmpl.currency_code = currency_code
        tmpl.source_wallet_id = source_wallet_id
        tmpl.target_wallet_id = target_wallet_id
        tmpl.payee_id = payee_id
        tmpl.category_id = category_id
        tmpl.is_fixed_amount = is_fixed
        tmpl.recurrence_rule = recurrence_rule
        tmpl.day_of_month = max(1, min(31, int(day_of_month)))

        db.session.commit()
        flash(_("Updated recurring template '%(title)s'.", title=tmpl.title), "success")
    except (FinanceServiceError, ValueError) as exc:
        flash(_("Could not update recurring template: %(error)s", error=exc), "danger")
    return redirect(url_for("finance.index"))


@finance_bp.route("/recurring/<int:tmpl_id>/delete", methods=["POST"])
@require_permission("finance", "WRITE")
def delete_recurring(tmpl_id: int):
    """Delete a recurring transaction template."""
    tmpl = db.session.get(RecurringTransaction, tmpl_id)
    if tmpl is None:
        abort(404)

    title = tmpl.title
    db.session.delete(tmpl)
    db.session.commit()
    flash(_("Deleted recurring template '%(title)s'.", title=title), "info")
    return redirect(url_for("finance.index"))

@finance_bp.route("/transactions/quick-add", methods=["POST"])
@require_permission("finance", "WRITE")
def quick_add_transaction():
    """Quickly capture an expense/income. Transactions page quick entry posts finalized (non-pending) single-line records; Desktop QCC respects quick_transaction_pending."""
    try:
        total_amount = Decimal(str(request.form.get("total_amount", "0") or "0"))
        transaction_type = request.form.get("transaction_type", "EXPENSE").strip().upper()
        wallet_id = request.form.get("source_wallet_id", type=int) or getattr(current_user, "default_wallet_id", None)
        payee_id = request.form.get("payee_id", type=int) or getattr(current_user, "default_payee_id", None)
        category_id = request.form.get("category_id", type=int)
        if not category_id and payee_id:
            payee_obj = db.session.get(Payee, payee_id)
            if payee_obj and payee_obj.default_category_id:
                category_id = payee_obj.default_category_id
        if not category_id:
            category_id = getattr(current_user, "default_category_id", None)

        raw_date = (request.form.get("transaction_date") or "").strip()
        parsed_date = date.fromisoformat(raw_date) if raw_date else None

        is_transactions_page = request.form.get("entry_source") == "transactions_page"
        raw_desc = request.form.get("description", "").strip()
        description = raw_desc if raw_desc else (None if is_transactions_page else "Quick capture")
        is_pending_pref = False if is_transactions_page else getattr(current_user, "quick_transaction_pending", True)

        if not wallet_id:
            raise FinanceServiceError("No default wallet configured.")

        wallet = db.session.get(Wallet, wallet_id)
        currency_code = request.form.get("currency_code") or (wallet.currency_code if wallet else "HUF")

        splits = None
        if category_id and not is_pending_pref:
            splits = [{"category_id": category_id, "amount": total_amount, "description": description}]

        txn = create_transaction(
            transaction_type=transaction_type,
            total_amount=total_amount,
            currency_code=currency_code,
            transaction_date=parsed_date,
            source_wallet_id=wallet_id if transaction_type == "EXPENSE" else None,
            target_wallet_id=wallet_id if transaction_type == "INCOME" else None,
            payee_id=payee_id,
            description=description,
            splits=splits,
        )

        if category_id and is_pending_pref:
            db.session.add(
                TransactionSplit(
                    transaction_id=txn.id,
                    category_id=category_id,
                    amount=total_amount,
                    description=description,
                )
            )
            txn.is_pending_review = True
            db.session.commit()
        elif not is_pending_pref:
            txn.is_pending_review = False
            db.session.commit()

        if is_transactions_page:
            flash(_("Transaction recorded successfully."), "success")
        elif txn.is_pending_review:
            flash(_("Quick transaction captured (Pending review)."), "success")
        else:
            flash(_("Quick transaction captured."), "success")
    except Exception as exc:
        flash(_("Could not capture quick transaction: %(error)s", error=exc), "danger")

    return redirect(request.form.get("next") or url_for("finance.transactions_list"))

# =====================================================================
# v10.7.0 — FINANCE ANALYTICS & CHARTS PAGE + JSON APIs
# =====================================================================


@finance_bp.route("/analytics", methods=["GET"])
@require_permission("finance", "READ")
def analytics():
    """Render the interactive Finance Analytics & Charts dashboard (6 Chart.js views)."""
    today = date.today()
    currencies = db.session.scalars(
        db.select(Currency).filter_by(is_active=True).order_by(Currency.code.asc())
    ).all()
    categories = db.session.scalars(
        db.select(FinanceCategory)
        .filter(
            FinanceCategory.is_active.is_(True),
            FinanceCategory.type.in_(("EXPENSE", "SAVING")),
        )
        .order_by(FinanceCategory.sort_order.asc(), FinanceCategory.name.asc())
    ).all()

    default_currency = getattr(current_user, "default_currency_code", None) or "HUF"
    return render_template(
        "finance/analytics.html",
        currencies=currencies,
        categories=categories,
        default_currency=default_currency,
        initial_year=today.year,
        initial_month=today.month,
    )


@finance_bp.route("/api/charts/monthly", methods=["GET"])
@require_permission("finance", "READ")
def api_charts_monthly():
    """JSON API for Monthly Planned vs. Actual, Spending Breakdown doughnut, KPIs, and Monthly Top Payees."""
    today = date.today()
    default_ym = f"{today.year}-{today.month:02d}"
    year_month = (request.args.get("year_month") or default_ym).strip()
    currency = request.args.get("currency", "").strip()
    try:
        data = get_monthly_analytics(year_month=year_month, currency_code=currency)
        return jsonify({"status": "ok", **data}), 200
    except FinanceServiceError as exc:
        return jsonify({"status": "error", "error": str(exc)}), 400


@finance_bp.route("/api/charts/annual", methods=["GET"])
@require_permission("finance", "READ")
def api_charts_annual():
    """JSON API for Annual 12-Month Income/Planned/Actual, Cumulative Cash-Flow, KPIs, and Annual Top Payees."""
    today = date.today()
    year = request.args.get("year", today.year, type=int) or today.year
    currency = request.args.get("currency", "").strip()
    try:
        data = get_annual_analytics(year=year, currency_code=currency)
        return jsonify({"status": "ok", **data}), 200
    except FinanceServiceError as exc:
        return jsonify({"status": "error", "error": str(exc)}), 400


@finance_bp.route("/api/charts/category-trend", methods=["GET"])
@require_permission("finance", "READ")
def api_charts_category_trend():
    """JSON API for 12-month Planned vs. Actual + active-month average for a selected FinanceCategory."""
    today = date.today()
    year = request.args.get("year", today.year, type=int) or today.year
    category_id = request.args.get("category_id", type=int)
    currency = request.args.get("currency", "").strip()
    if not category_id:
        return jsonify({"status": "error", "error": "category_id is required."}), 400
    try:
        data = get_category_annual_trend(year=year, category_id=category_id, currency_code=currency)
        return jsonify({"status": "ok", **data}), 200
    except FinanceServiceError as exc:
        return jsonify({"status": "error", "error": str(exc)}), 400
