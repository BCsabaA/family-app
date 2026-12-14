"""Business logic and service layer for Family Finance, Wallets, Budgets, and Transactions (v4.3.0)."""
from datetime import date, datetime, timezone
from decimal import Decimal
from flask_login import current_user
from sqlalchemy import func
from app.extensions import db
from app.models.finance import (
    BudgetLine,
    FinanceCategory,
    MonthlyBudget,
    Payee,
    Transaction,
    TransactionSplit,
    Wallet,
)
from app.models.inventory import InventoryCategory
from app.models.shopping import Store


class FinanceServiceError(Exception):
    """Custom exception raised for invalid financial or budget operations."""


def _get_current_user_id() -> int | None:
    """Safely return current authenticated user ID or None."""
    if current_user and current_user.is_authenticated:
        return current_user.id
    return None


def get_wallet_current_balance(wallet_id: int) -> Decimal:
    """Calculate a wallet's current balance based on initial balance plus incomes/transfers-in minus expenses/transfers-out."""
    wallet = db.session.get(Wallet, wallet_id)
    if not wallet:
        raise FinanceServiceError("Wallet not found.")

    initial = Decimal(str(wallet.initial_balance or 0))

    # Incomes where target_wallet is this wallet
    incomes = db.session.scalar(
        db.select(func.coalesce(func.sum(Transaction.total_amount), 0)).filter_by(
            transaction_type="INCOME", target_wallet_id=wallet_id
        )
    )

    # Expenses where source_wallet is this wallet
    expenses = db.session.scalar(
        db.select(func.coalesce(func.sum(Transaction.total_amount), 0)).filter_by(
            transaction_type="EXPENSE", source_wallet_id=wallet_id
        )
    )

    # Transfers out (source_wallet is this wallet) -> uses wallet_amount if specified, else total_amount
    transfers_out = db.session.scalars(
        db.select(Transaction).filter_by(transaction_type="TRANSFER", source_wallet_id=wallet_id)
    ).all()
    t_out_sum = sum(
        (Decimal(str(t.wallet_amount)) if t.wallet_amount is not None else Decimal(str(t.total_amount)))
        for t in transfers_out
    )

    # Transfers in (target_wallet is this wallet)
    transfers_in = db.session.scalars(
        db.select(Transaction).filter_by(transaction_type="TRANSFER", target_wallet_id=wallet_id)
    ).all()
    t_in_sum = sum(Decimal(str(t.total_amount)) for t in transfers_in)

    return initial + Decimal(str(incomes)) + t_in_sum - Decimal(str(expenses)) - t_out_sum


def create_transaction(
    transaction_type: str,
    total_amount: Decimal | float | str,
    currency_code: str,
    transaction_date: date | None = None,
    source_wallet_id: int | None = None,
    target_wallet_id: int | None = None,
    payee_id: int | None = None,
    description: str | None = None,
    wallet_amount: Decimal | float | str | None = None,
    exchange_rate: Decimal | float | str | None = None,
    splits: list[dict] | None = None,
    tag_ids: list[int] | None = None,
    inline_tag_names: str | list[str] | None = None,
    is_pending_override: bool | None = None,
) -> Transaction:
    """Create a new financial transaction (EXPENSE, INCOME, TRANSFER) with optional splits and pending support."""
    t_type = (transaction_type or "").strip().upper()
    if t_type not in {"EXPENSE", "INCOME", "TRANSFER"}:
        raise FinanceServiceError(f"Invalid transaction type '{transaction_type}'.")

    amount = Decimal(str(total_amount or 0))
    if amount < 0 or (amount == 0 and not is_pending_override):
        raise FinanceServiceError("Transaction amount must be greater than zero.")

    # Validate wallets based on type
    if t_type == "EXPENSE":
        if not source_wallet_id:
            raise FinanceServiceError("Source wallet is required for expenses.")
    elif t_type == "INCOME":
        if not target_wallet_id:
            raise FinanceServiceError("Target wallet is required for incomes.")
    elif t_type == "TRANSFER":
        if not source_wallet_id or not target_wallet_id:
            raise FinanceServiceError("Both source and target wallets are required for transfers.")
        if source_wallet_id == target_wallet_id:
            raise FinanceServiceError("Source and target wallets cannot be identical.")

    # Validate splits if provided
    resolved_splits = []
    has_zero_split = False
    if splits:
        split_total = Decimal("0.00")
        for sp in splits:
            s_amt = Decimal(str(sp.get("amount", 0) or 0))
            if s_amt < 0 or (s_amt == 0 and not is_pending_override):
                raise FinanceServiceError("Split amounts must be greater than zero.")
            if s_amt == 0:
                has_zero_split = True
            split_total += s_amt
            resolved_splits.append({
                "category_id": int(sp["category_id"]),
                "amount": s_amt,
                "description": sp.get("description"),
            })

        if not is_pending_override and abs(split_total - amount) > Decimal("0.01"):
            raise FinanceServiceError(
                f"Split amounts total ({split_total}) does not match transaction total amount ({amount})."
            )

    from app.services.task_service import resolve_tags

    if is_pending_override is not None:
        pending_flag = bool(is_pending_override) or has_zero_split or amount == 0
    else:
        pending_flag = (not bool(resolved_splits)) or has_zero_split or amount == 0

    txn = Transaction(
        transaction_type=t_type,
        transaction_date=transaction_date or date.today(),
        source_wallet_id=source_wallet_id,
        target_wallet_id=target_wallet_id,
        payee_id=payee_id,
        total_amount=amount,
        currency_code=currency_code.strip().upper(),
        wallet_amount=Decimal(str(wallet_amount)) if wallet_amount is not None and str(wallet_amount).strip() != "" else None,
        exchange_rate=Decimal(str(exchange_rate)) if exchange_rate is not None and str(exchange_rate).strip() != "" else None,
        description=description.strip()[:255] if description else None,
        is_split=bool(resolved_splits and len(resolved_splits) > 1),
        is_pending_review=pending_flag,
        user_id=_get_current_user_id(),
    )
    txn.tags = resolve_tags(tag_ids=tag_ids, inline_tag_names=inline_tag_names)
    db.session.add(txn)
    db.session.flush()

    if resolved_splits:
        for sp in resolved_splits:
            db.session.add(
                TransactionSplit(
                    transaction_id=txn.id,
                    category_id=sp["category_id"],
                    amount=sp["amount"],
                    description=sp.get("description"),
                )
            )

    db.session.commit()
    return txn


def get_or_create_monthly_budget(year_month: str) -> MonthlyBudget:
    """Retrieve or create a MonthlyBudget header for the given 'YYYY-MM' string."""
    clean_ym = year_month.strip()
    if len(clean_ym) != 7 or clean_ym[4] != "-":
        raise FinanceServiceError(f"Invalid year-month format '{year_month}' (expected YYYY-MM).")

    budget = db.session.scalar(db.select(MonthlyBudget).filter_by(year_month=clean_ym))
    if not budget:
        budget = MonthlyBudget(year_month=clean_ym)
        db.session.add(budget)
        db.session.commit()
    return budget


def clone_budget_from_previous_month(target_year_month: str) -> MonthlyBudget:
    """Clone budget lines from the preceding month into the target month if target has no lines yet."""
    target_budget = get_or_create_monthly_budget(target_year_month)
    if target_budget.lines:
        return target_budget  # Already has lines, do not overwrite

    # Calculate previous year-month
    try:
        parts = target_year_month.split("-")
        y, m = int(parts[0]), int(parts[1])
        if m == 1:
            prev_ym = f"{y - 1}-12"
        else:
            prev_ym = f"{y}-{m - 1:02d}"
    except (ValueError, IndexError) as exc:
        raise FinanceServiceError("Invalid year-month format.") from exc

    prev_budget = db.session.scalar(db.select(MonthlyBudget).filter_by(year_month=prev_ym))
    if prev_budget and prev_budget.lines:
        for pline in prev_budget.lines:
            db.session.add(
                BudgetLine(
                    budget_id=target_budget.id,
                    category_id=pline.category_id,
                    planned_amount=pline.planned_amount,
                )
            )
        db.session.commit()

    return target_budget


def get_budget_performance(year_month: str, include_unplanned: bool = False) -> list[dict]:
    """Calculate planned vs actual spending per category for the given month."""
    budget = db.session.scalar(db.select(MonthlyBudget).filter_by(year_month=year_month))
    if not budget and not include_unplanned:
        return []

    # Parse date range for the month
    try:
        parts = year_month.split("-")
        y, m = int(parts[0]), int(parts[1])
        start_date = date(y, m, 1)
        if m == 12:
            end_date = date(y + 1, 1, 1)
        else:
            end_date = date(y, m + 1, 1)
    except ValueError as exc:
        raise FinanceServiceError("Invalid year-month.") from exc

    # Aggregate actual split amounts per category within date range
    actuals = db.session.execute(
        db.select(
            TransactionSplit.category_id,
            func.coalesce(func.sum(TransactionSplit.amount), 0),
        )
        .join(Transaction, Transaction.id == TransactionSplit.transaction_id)
        .filter(
            Transaction.transaction_date >= start_date,
            Transaction.transaction_date < end_date,
            Transaction.transaction_type == "EXPENSE",
        )
        .group_by(TransactionSplit.category_id)
    ).all()
    actual_map = {row[0]: Decimal(str(row[1])) for row in actuals}

    planned_map: dict[int, Decimal] = {}
    planned_categories: list[FinanceCategory] = []
    if budget:
        for line in budget.lines:
            planned_map[line.category_id] = Decimal(str(line.planned_amount))
            if line.category is not None:
                planned_categories.append(line.category)

    if include_unplanned:
        all_budgetable = db.session.scalars(
            db.select(FinanceCategory)
            .filter(
                FinanceCategory.is_active.is_(True),
                FinanceCategory.type.in_(("EXPENSE", "SAVING")),
            )
            .order_by(FinanceCategory.sort_order.asc(), FinanceCategory.name.asc())
        ).all()
        seen_ids = {c.id for c in all_budgetable}
        ordered_categories = list(all_budgetable)
        for extra_cat in planned_categories:
            if extra_cat.id not in seen_ids:
                ordered_categories.append(extra_cat)
                seen_ids.add(extra_cat.id)
        for cat_id in actual_map:
            if cat_id not in seen_ids:
                extra_cat = db.session.get(FinanceCategory, cat_id)
                if extra_cat is not None:
                    ordered_categories.append(extra_cat)
                    seen_ids.add(extra_cat.id)
    else:
        ordered_categories = planned_categories

    performance = []
    for cat in ordered_categories:
        planned = planned_map.get(cat.id, Decimal("0.00"))
        actual = actual_map.get(cat.id, Decimal("0.00"))
        diff = planned - actual
        pct = int(round((actual / planned) * 100)) if planned > 0 else (100 if actual > 0 else 0)
        is_planned = planned > 0
        performance.append({
            "category": cat,
            "planned": planned,
            "actual": actual,
            "difference": diff,
            "percent": pct,
            "is_planned": is_planned,
            "is_unplanned_spend": (not is_planned and actual > 0),
            "has_activity": (planned > 0 or actual > 0),
        })

    if include_unplanned:
        performance.sort(
            key=lambda row: (
                0 if row["has_activity"] else 1,
                row["category"].sort_order if row["category"].sort_order is not None else 100,
                (row["category"].name or "").lower(),
            )
        )

    return performance

from app.models.finance import RecurringTransaction


def create_recurring_template(
    title: str,
    transaction_type: str,
    estimated_amount: Decimal | float | str,
    currency_code: str,
    source_wallet_id: int | None = None,
    target_wallet_id: int | None = None,
    payee_id: int | None = None,
    category_id: int | None = None,
    is_fixed_amount: bool = True,
    recurrence_rule: str = "MONTHLY",
    day_of_month: int = 1,
) -> RecurringTransaction:
    """Create a recurring transaction template."""
    clean_title = (title or "").strip()
    if not clean_title:
        raise FinanceServiceError("Template title is required.")

    amt = Decimal(str(estimated_amount))
    if amt <= 0:
        raise FinanceServiceError("Estimated amount must be greater than zero.")

    template = RecurringTransaction(
        title=clean_title[:120],
        transaction_type=transaction_type.strip().upper(),
        estimated_amount=amt,
        currency_code=currency_code.strip().upper(),
        source_wallet_id=source_wallet_id,
        target_wallet_id=target_wallet_id,
        payee_id=payee_id,
        category_id=category_id,
        is_fixed_amount=bool(is_fixed_amount),
        recurrence_rule=recurrence_rule.strip().upper(),
        day_of_month=max(1, min(31, int(day_of_month))),
        is_active=True,
    )
    db.session.add(template)
    db.session.commit()
    return template


def generate_recurring_transactions(target_date: date | None = None) -> list[Transaction]:
    """Generate due transactions from active recurring templates for the target month."""
    t_date = target_date or date.today()
    templates = db.session.scalars(
        db.select(RecurringTransaction).filter_by(is_active=True)
    ).all()

    generated: list[Transaction] = []
    for tmpl in templates:
        # Check if already generated for this year and month
        if tmpl.last_generated_date:
            if (
                tmpl.last_generated_date.year == t_date.year
                and tmpl.last_generated_date.month == t_date.month
            ):
                continue

        # Clamp day of month to avoid invalid dates (e.g. Feb 30)
        day = min(tmpl.day_of_month, 28)
        txn_date = date(t_date.year, t_date.month, day)

        splits = None
        if tmpl.category_id:
            splits = [{
                "category_id": tmpl.category_id,
                "amount": tmpl.estimated_amount,
                "description": f"Recurring: {tmpl.title}",
            }]

        txn = create_transaction(
            transaction_type=tmpl.transaction_type,
            total_amount=tmpl.estimated_amount,
            currency_code=tmpl.currency_code,
            transaction_date=txn_date,
            source_wallet_id=tmpl.source_wallet_id,
            target_wallet_id=tmpl.target_wallet_id,
            payee_id=tmpl.payee_id,
            description=f"[Recurring] {tmpl.title}",
            splits=splits,
        )

        tmpl.last_generated_date = txn_date
        generated.append(txn)

    db.session.commit()
    return generated


def get_net_worth_by_currency() -> dict[str, dict[str, Decimal]]:
    """Group all active wallet balances by currency and budget inclusion (operational vs savings)."""
    wallets = db.session.scalars(db.select(Wallet).filter_by(is_active=True)).all()
    summary: dict[str, dict[str, Decimal]] = {}

    for w in wallets:
        curr = w.currency_code
        if curr not in summary:
            summary[curr] = {"operational": Decimal("0.00"), "savings": Decimal("0.00"), "total": Decimal("0.00")}

        bal = get_wallet_current_balance(w.id)
        if w.is_budget_included:
            summary[curr]["operational"] += bal
        else:
            summary[curr]["savings"] += bal
        summary[curr]["total"] += bal

    return summary

def sync_inventory_categories_to_finance() -> list[FinanceCategory]:
    """Import missing InventoryCategories into FinanceCategory as EXPENSE items and link them."""
    inv_cats = db.session.scalars(
        db.select(InventoryCategory).order_by(InventoryCategory.id.asc())
    ).all()

    created: list[FinanceCategory] = []
    for icat in inv_cats:
        # Check if already linked
        existing_link = db.session.scalar(
            db.select(FinanceCategory).filter_by(inv_category_id=icat.id)
        )
        if existing_link:
            continue

        # Check if a finance category exists with the same name
        existing_by_name = db.session.scalar(
            db.select(FinanceCategory).filter_by(name=icat.name)
        )
        if existing_by_name:
            existing_by_name.inv_category_id = icat.id
            created.append(existing_by_name)
        else:
            new_cat = FinanceCategory(
                name=icat.name,
                type="EXPENSE",
                inv_category_id=icat.id,
                color_code=icat.color_code or "#0d6efd",
                icon_class="bi-tag-fill",
                sort_order=icat.sort_order if hasattr(icat, "sort_order") else 100,
            )
            db.session.add(new_cat)
            created.append(new_cat)

    db.session.commit()
    return created

def sync_stores_to_payees() -> list[Payee]:
    """Import missing Stores into Payee records (MERCHANT type) and link them."""
    stores = db.session.scalars(db.select(Store).filter_by(is_active=True)).all()
    created: list[Payee] = []

    for store in stores:
        # Check if already linked by store_id
        existing_by_store = db.session.scalar(
            db.select(Payee).filter_by(store_id=store.id)
        )
        if existing_by_store:
            # Ensure name matches
            if existing_by_store.name != store.name:
                existing_by_store.name = store.name[:120]
            continue

        # Check if payee exists with the same name
        existing_by_name = db.session.scalar(
            db.select(Payee).filter_by(name=store.name)
        )
        if existing_by_name:
            existing_by_name.store_id = store.id
            existing_by_name.category_type = "MERCHANT"
            created.append(existing_by_name)
        else:
            new_payee = Payee(
                name=store.name[:120],
                category_type="MERCHANT",
                store_id=store.id,
            )
            db.session.add(new_payee)
            created.append(new_payee)

    db.session.commit()
    return created

# =====================================================================
# v10.7.0 — FINANCE ANALYTICS & CHARTS AGGREGATION LAYER
# =====================================================================


def _parse_year_month_range(year_month: str) -> tuple[int, int, date, date]:
    """Parse 'YYYY-MM' into (year, month, start_date, next_month_start_date)."""
    clean = (year_month or "").strip()
    try:
        parts = clean.split("-")
        y, m = int(parts[0]), int(parts[1])
        start_d = date(y, m, 1)
        end_d = date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)
        return y, m, start_d, end_d
    except (ValueError, IndexError) as exc:
        raise FinanceServiceError(f"Invalid year-month '{year_month}' (expected YYYY-MM).") from exc


def _normalize_currency_filter(currency_code: str | None) -> str | None:
    clean = (currency_code or "").strip().upper()
    if not clean or clean == "ALL":
        return None
    return clean[:3]


def _top_expense_payees(start_date: date, end_date: date, currency_code: str | None = None, limit: int = 10) -> list[dict]:
    """Return top expense payees in [start_date, end_date), excluding TRANSFER transactions."""
    stmt = (
        db.select(
            Transaction.payee_id,
            func.coalesce(func.sum(Transaction.total_amount), 0).label("total_spent"),
            func.count(Transaction.id).label("txn_count"),
        )
        .filter(
            Transaction.transaction_date >= start_date,
            Transaction.transaction_date < end_date,
            Transaction.transaction_type == "EXPENSE",
        )
    )
    if currency_code:
        stmt = stmt.filter(Transaction.currency_code == currency_code)

    rows = db.session.execute(
        stmt.group_by(Transaction.payee_id)
        .order_by(func.sum(Transaction.total_amount).desc())
        .limit(limit)
    ).all()

    payee_ids = [r[0] for r in rows if r[0] is not None]
    payees_by_id = (
        {
            p.id: p.name
            for p in db.session.scalars(db.select(Payee).filter(Payee.id.in_(payee_ids))).all()
        }
        if payee_ids
        else {}
    )

    result = []
    for pid, total_val, cnt in rows:
        amt = Decimal(str(total_val or 0)).quantize(Decimal("0.01"))
        if amt <= 0:
            continue
        result.append(
            {
                "payee_id": pid,
                "name": payees_by_id.get(pid) if pid is not None else None,
                "amount": float(amt),
                "count": int(cnt or 0),
            }
        )
    return result


def get_monthly_analytics(year_month: str, currency_code: str | None = None) -> dict:
    """Return monthly Planned vs. Actual by category, doughnut breakdown, KPIs, and top payees."""
    y, m, start_date, end_date = _parse_year_month_range(year_month)
    curr = _normalize_currency_filter(currency_code)

    # 1. Load planned budget lines for the month
    budget = db.session.scalar(db.select(MonthlyBudget).filter_by(year_month=f"{y}-{m:02d}"))
    planned_map: dict[int, Decimal] = {}
    planned_categories: list[FinanceCategory] = []
    if budget:
        for line in budget.lines:
            amt = Decimal(str(line.planned_amount or 0)).quantize(Decimal("0.01"))
            planned_map[line.category_id] = amt
            if line.category is not None:
                planned_categories.append(line.category)

    # 2. Load EXPENSE transactions in date range (and optional currency) + aggregate splits & uncategorized remainder
    exp_stmt = db.select(Transaction).filter(
        Transaction.transaction_date >= start_date,
        Transaction.transaction_date < end_date,
        Transaction.transaction_type == "EXPENSE",
    )
    if curr:
        exp_stmt = exp_stmt.filter(Transaction.currency_code == curr)
    expense_txns = db.session.scalars(exp_stmt).all()

    actual_map: dict[int, Decimal] = {}
    uncategorized_actual = Decimal("0.00")
    total_actual_expense = Decimal("0.00")

    for txn in expense_txns:
        t_amt = Decimal(str(txn.total_amount or 0)).quantize(Decimal("0.01"))
        total_actual_expense += t_amt
        split_sum = Decimal("0.00")
        for sp in txn.splits:
            s_amt = Decimal(str(sp.amount or 0)).quantize(Decimal("0.01"))
            actual_map[sp.category_id] = actual_map.get(sp.category_id, Decimal("0.00")) + s_amt
            split_sum += s_amt
        remainder = t_amt - split_sum
        if remainder > Decimal("0.00"):
            uncategorized_actual += remainder

    # 3. Monthly INCOME total
    inc_stmt = db.select(func.coalesce(func.sum(Transaction.total_amount), 0)).filter(
        Transaction.transaction_date >= start_date,
        Transaction.transaction_date < end_date,
        Transaction.transaction_type == "INCOME",
    )
    if curr:
        inc_stmt = inc_stmt.filter(Transaction.currency_code == curr)
    total_income = Decimal(str(db.session.scalar(inc_stmt) or 0)).quantize(Decimal("0.01"))

    # 4. Build unified category list (active EXPENSE/SAVING + any category with budget or actual)
    active_cats = db.session.scalars(
        db.select(FinanceCategory)
        .filter(
            FinanceCategory.is_active.is_(True),
            FinanceCategory.type.in_(("EXPENSE", "SAVING")),
        )
        .order_by(FinanceCategory.sort_order.asc(), FinanceCategory.name.asc())
    ).all()
    seen_ids = {c.id for c in active_cats}
    ordered_cats = list(active_cats)
    for extra in planned_categories:
        if extra.id not in seen_ids:
            ordered_cats.append(extra)
            seen_ids.add(extra.id)
    for cid in actual_map:
        if cid not in seen_ids:
            extra_cat = db.session.get(FinanceCategory, cid)
            if extra_cat is not None:
                ordered_cats.append(extra_cat)
                seen_ids.add(extra_cat.id)

    categories_payload = []
    for cat in ordered_cats:
        planned = planned_map.get(cat.id, Decimal("0.00"))
        actual = actual_map.get(cat.id, Decimal("0.00"))
        diff = planned - actual
        categories_payload.append(
            {
                "id": cat.id,
                "name": cat.name,
                "type": cat.type,
                "color": cat.color_code or "#0d6efd",
                "planned": float(planned),
                "actual": float(actual),
                "difference": float(diff),
                "is_over": bool(actual > planned and actual > 0),
                "is_unplanned": bool(planned == 0 and actual > 0),
                "has_activity": bool(planned > 0 or actual > 0),
                "is_uncategorized": False,
            }
        )

    categories_payload.sort(
        key=lambda row: (
            0 if row["has_activity"] else 1,
            -row["actual"],
            -row["planned"],
            row["name"].lower(),
        )
    )

    if uncategorized_actual > Decimal("0.00"):
        categories_payload.append(
            {
                "id": None,
                "name": None,
                "type": "EXPENSE",
                "color": "#6c757d",
                "planned": 0.0,
                "actual": float(uncategorized_actual),
                "difference": float(-uncategorized_actual),
                "is_over": True,
                "is_unplanned": True,
                "has_activity": True,
                "is_uncategorized": True,
            }
        )

    total_planned = sum(planned_map.values(), Decimal("0.00"))
    net_cashflow = total_income - total_actual_expense
    savings_rate = (
        round(float((net_cashflow / total_income) * Decimal("100")), 1)
        if total_income > 0
        else None
    )

    return {
        "year": y,
        "month": m,
        "year_month": f"{y}-{m:02d}",
        "currency": curr or "ALL",
        "kpi": {
            "total_planned": float(total_planned),
            "total_actual": float(total_actual_expense),
            "difference": float(total_planned - total_actual_expense),
            "total_income": float(total_income),
            "net_cashflow": float(net_cashflow),
            "savings_rate": savings_rate,
        },
        "categories": categories_payload,
        "top_payees": _top_expense_payees(start_date, end_date, currency_code=curr, limit=10),
    }


def get_annual_analytics(year: int, currency_code: str | None = None) -> dict:
    """Return 12-month Income vs. Planned vs. Actual, cumulative cash-flow, annual KPIs, and top payees."""
    y = max(2000, min(2100, int(year)))
    curr = _normalize_currency_filter(currency_code)
    start_date = date(y, 1, 1)
    end_date = date(y + 1, 1, 1)

    income_by_month = {m: Decimal("0.00") for m in range(1, 13)}
    expense_by_month = {m: Decimal("0.00") for m in range(1, 13)}
    planned_by_month = {m: Decimal("0.00") for m in range(1, 13)}

    # 1. Aggregate INCOME and EXPENSE transactions per month (TRANSFER excluded)
    txn_stmt = db.select(
        Transaction.transaction_date,
        Transaction.transaction_type,
        Transaction.total_amount,
    ).filter(
        Transaction.transaction_date >= start_date,
        Transaction.transaction_date < end_date,
        Transaction.transaction_type.in_(("INCOME", "EXPENSE")),
    )
    if curr:
        txn_stmt = txn_stmt.filter(Transaction.currency_code == curr)

    for t_date, t_type, t_amt in db.session.execute(txn_stmt).all():
        amt = Decimal(str(t_amt or 0)).quantize(Decimal("0.01"))
        if t_type == "INCOME":
            income_by_month[t_date.month] += amt
        elif t_type == "EXPENSE":
            expense_by_month[t_date.month] += amt

    # 2. Aggregate MonthlyBudget planned totals for YYYY-01 .. YYYY-12
    budgets = db.session.scalars(
        db.select(MonthlyBudget).filter(MonthlyBudget.year_month.like(f"{y}-%"))
    ).all()
    for b in budgets:
        try:
            b_month = int(b.year_month.split("-")[1])
        except (ValueError, IndexError):
            continue
        if 1 <= b_month <= 12:
            planned_by_month[b_month] = sum(
                (Decimal(str(ln.planned_amount or 0)) for ln in b.lines),
                Decimal("0.00"),
            ).quantize(Decimal("0.01"))

    # 3. Build 12-month series + cumulative net cash-flow
    months_payload = []
    running_net = Decimal("0.00")
    for m in range(1, 13):
        inc = income_by_month[m]
        exp = expense_by_month[m]
        pln = planned_by_month[m]
        net = inc - exp
        running_net += net
        months_payload.append(
            {
                "month": m,
                "year_month": f"{y}-{m:02d}",
                "income": float(inc),
                "planned": float(pln),
                "actual": float(exp),
                "net": float(net),
                "cumulative_net": float(running_net),
            }
        )

    total_income = sum(income_by_month.values(), Decimal("0.00"))
    total_planned = sum(planned_by_month.values(), Decimal("0.00"))
    total_actual = sum(expense_by_month.values(), Decimal("0.00"))
    net_cashflow = total_income - total_actual
    savings_rate = (
        round(float((net_cashflow / total_income) * Decimal("100")), 1)
        if total_income > 0
        else None
    )

    return {
        "year": y,
        "currency": curr or "ALL",
        "kpi": {
            "total_income": float(total_income),
            "total_planned": float(total_planned),
            "total_actual": float(total_actual),
            "net_cashflow": float(net_cashflow),
            "savings_rate": savings_rate,
        },
        "months": months_payload,
        "top_payees": _top_expense_payees(start_date, end_date, currency_code=curr, limit=10),
    }


def get_category_annual_trend(year: int, category_id: int, currency_code: str | None = None) -> dict:
    """Return 12-month Planned vs. Actual trend + active-month average for a single FinanceCategory."""
    y = max(2000, min(2100, int(year)))
    curr = _normalize_currency_filter(currency_code)
    cat = db.session.get(FinanceCategory, category_id)
    if cat is None:
        raise FinanceServiceError("Finance category not found.")

    start_date = date(y, 1, 1)
    end_date = date(y + 1, 1, 1)
    target_txn_type = "INCOME" if cat.type == "INCOME" else "EXPENSE"

    planned_by_month = {m: Decimal("0.00") for m in range(1, 13)}
    actual_by_month = {m: Decimal("0.00") for m in range(1, 13)}

    # 1. Planned budget lines for this category across the year
    bl_rows = db.session.execute(
        db.select(MonthlyBudget.year_month, BudgetLine.planned_amount)
        .join(BudgetLine, BudgetLine.budget_id == MonthlyBudget.id)
        .filter(
            MonthlyBudget.year_month.like(f"{y}-%"),
            BudgetLine.category_id == cat.id,
        )
    ).all()
    for ym, p_amt in bl_rows:
        try:
            m_idx = int(ym.split("-")[1])
        except (ValueError, IndexError):
            continue
        if 1 <= m_idx <= 12:
            planned_by_month[m_idx] = Decimal(str(p_amt or 0)).quantize(Decimal("0.01"))

    # 2. Actual split amounts for this category across the year
    sp_stmt = (
        db.select(Transaction.transaction_date, TransactionSplit.amount)
        .join(Transaction, Transaction.id == TransactionSplit.transaction_id)
        .filter(
            Transaction.transaction_date >= start_date,
            Transaction.transaction_date < end_date,
            Transaction.transaction_type == target_txn_type,
            TransactionSplit.category_id == cat.id,
        )
    )
    if curr:
        sp_stmt = sp_stmt.filter(Transaction.currency_code == curr)

    for t_date, s_amt in db.session.execute(sp_stmt).all():
        actual_by_month[t_date.month] += Decimal(str(s_amt or 0)).quantize(Decimal("0.01"))

    months_payload = [
        {
            "month": m,
            "year_month": f"{y}-{m:02d}",
            "planned": float(planned_by_month[m]),
            "actual": float(actual_by_month[m]),
        }
        for m in range(1, 13)
    ]

    total_planned = sum(planned_by_month.values(), Decimal("0.00"))
    total_actual = sum(actual_by_month.values(), Decimal("0.00"))
    active_months = [v for v in actual_by_month.values() if v > 0]
    avg_active = (
        (total_actual / Decimal(len(active_months))).quantize(Decimal("0.01"))
        if active_months
        else Decimal("0.00")
    )

    return {
        "year": y,
        "currency": curr or "ALL",
        "category": {
            "id": cat.id,
            "name": cat.name,
            "type": cat.type,
            "color": cat.color_code or "#0d6efd",
        },
        "months": months_payload,
        "summary": {
            "total_planned": float(total_planned),
            "total_actual": float(total_actual),
            "avg_active_months": float(avg_active),
            "active_month_count": len(active_months),
        },
    }
