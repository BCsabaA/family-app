"""Unit tests for v4.3.0 Finance Service Layer (wallets balance, transactions, splits, and budgets)."""
from datetime import date
from decimal import Decimal
import pytest
from app.extensions import db
from app.models.finance import BudgetLine, FinanceCategory, Payee, Wallet
from app.services.finance_service import (
    FinanceServiceError,
    clone_budget_from_previous_month,
    create_transaction,
    get_budget_performance,
    get_or_create_monthly_budget,
    get_wallet_current_balance,
)


def test_wallet_balance_calculations(app):
    """Verify wallet balance updates correctly with incomes, expenses, and transfers."""
    w1 = Wallet(name="Wallet A", currency_code="HUF", initial_balance=Decimal("100000.00"))
    w2 = Wallet(name="Wallet B", currency_code="HUF", initial_balance=Decimal("20000.00"))
    cat_food = FinanceCategory(name="Food", type="EXPENSE")
    cat_salary = FinanceCategory(name="Salary", type="INCOME")
    payee = Payee(name="Test Shop", category_type="MERCHANT")
    db.session.add_all([w1, w2, cat_food, cat_salary, payee])
    db.session.commit()

    assert get_wallet_current_balance(w1.id) == Decimal("100000.00")

    # 1. Income into Wallet A (+50,000)
    create_transaction(
        transaction_type="INCOME",
        total_amount=Decimal("50000.00"),
        currency_code="HUF",
        target_wallet_id=w1.id,
    )
    assert get_wallet_current_balance(w1.id) == Decimal("150000.00")

    # 2. Expense from Wallet A (-10,000 split: 7000 + 3000)
    create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("10000.00"),
        currency_code="HUF",
        source_wallet_id=w1.id,
        payee_id=payee.id,
        splits=[
            {"category_id": cat_food.id, "amount": Decimal("7000.00")},
            {"category_id": cat_food.id, "amount": Decimal("3000.00")},
        ],
    )
    assert get_wallet_current_balance(w1.id) == Decimal("140000.00")

    # 3. Transfer from Wallet A to Wallet B (-20,000 on A, +20,000 on B)
    create_transaction(
        transaction_type="TRANSFER",
        total_amount=Decimal("20000.00"),
        currency_code="HUF",
        source_wallet_id=w1.id,
        target_wallet_id=w2.id,
    )
    assert get_wallet_current_balance(w1.id) == Decimal("120000.00")
    assert get_wallet_current_balance(w2.id) == Decimal("40000.00")


def test_split_transaction_validation_errors(app):
    """Verify split amount validation checks sum matching total amount."""
    w1 = Wallet(name="Test Wallet", currency_code="HUF", initial_balance=Decimal("50000.00"))
    cat_food = FinanceCategory(name="Groceries", type="EXPENSE")
    db.session.add_all([w1, cat_food])
    db.session.commit()

    # Mismatch sum: total 10,000 but splits sum to 9,000
    with pytest.raises(FinanceServiceError, match="does not match transaction total"):
        create_transaction(
            transaction_type="EXPENSE",
            total_amount=Decimal("10000.00"),
            currency_code="HUF",
            source_wallet_id=w1.id,
            splits=[{"category_id": cat_food.id, "amount": Decimal("9000.00")}],
        )


def test_budget_performance_and_month_cloning(app):
    """Verify budget performance calculations and previous month cloning."""
    cat_food = FinanceCategory(name="Dining", type="EXPENSE")
    db.session.add(cat_food)
    db.session.commit()

    # Setup October budget
    b_oct = get_or_create_monthly_budget("2026-10")
    db.session.add(BudgetLine(budget=b_oct, category=cat_food, planned_amount=Decimal("50000.00")))
    db.session.commit()

    # Clone into November
    b_nov = clone_budget_from_previous_month("2026-11")
    assert len(b_nov.lines) == 1
    assert b_nov.lines[0].planned_amount == Decimal("50000.00")

    # Add expense in November
    w1 = Wallet(name="Card", currency_code="HUF", initial_balance=Decimal("100000.00"))
    db.session.add(w1)
    db.session.commit()

    create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("20000.00"),
        currency_code="HUF",
        transaction_date=date(2026, 11, 10),
        source_wallet_id=w1.id,
        splits=[{"category_id": cat_food.id, "amount": Decimal("20000.00")}],
    )

    perf = get_budget_performance("2026-11")
    assert len(perf) == 1
    assert perf[0]["planned"] == Decimal("50000.00")
    assert perf[0]["actual"] == Decimal("20000.00")
    assert perf[0]["difference"] == Decimal("30000.00")
    assert perf[0]["percent"] == 40
