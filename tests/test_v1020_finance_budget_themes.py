"""Integration tests for v10.2.0: Non-pending Finance Transactions Quick Entry, Monthly Budget 0-planned categories & unplanned spend badges, and 6 new Dark/Light themes."""
from datetime import date
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.finance import BudgetLine, FinanceCategory, MonthlyBudget, Payee, Transaction, Wallet
from app.models.user import User
from app.services.finance_service import create_transaction


def test_v1020_transactions_quick_entry_is_finalized_while_qcc_respects_pending(client, app):
    """Quick Entry on /finance/transactions posts non-pending transactions; Desktop QCC still respects quick_transaction_pending."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1020_fin", display_name="Csabi", is_admin=True, quick_transaction_pending=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(name="OTP HUF", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("100000"))
    cat = FinanceCategory(name="Élelmiszer", type="EXPENSE", color_code="#198754")
    db.session.add_all([wallet, cat])
    db.session.flush()

    payee = Payee(name="Spar", category_type="MERCHANT", default_category_id=cat.id)
    db.session.add(payee)
    db.session.flush()
    admin.default_wallet_id = wallet.id
    db.session.commit()

    client.post("/login", data={"username": "v1020_fin", "password": "pass123"})

    # 1. Transactions page Quick Entry -> finalized (is_pending_review=False) with custom memo
    resp_page = client.post(
        "/finance/transactions/quick-add",
        data={
            "entry_source": "transactions_page",
            "transaction_type": "EXPENSE",
            "transaction_date": "2026-12-02",
            "total_amount": "3200",
            "source_wallet_id": str(wallet.id),
            "payee_id": str(payee.id),
            "description": "Kenyer es tej",
        },
        follow_redirects=True,
    )
    assert resp_page.status_code == 200
    t_final = db.session.scalar(db.select(Transaction).filter_by(description="Kenyer es tej"))
    assert t_final is not None
    assert t_final.is_pending_review is False
    assert len(t_final.splits) == 1
    assert t_final.splits[0].category_id == cat.id

    # 2. Desktop QCC Quick Expense (no entry_source) -> still pending because user preference is True
    resp_qcc = client.post(
        "/finance/transactions/quick-add",
        data={
            "next": "/",
            "transaction_type": "EXPENSE",
            "total_amount": "1500",
            "source_wallet_id": str(wallet.id),
            "payee_id": str(payee.id),
            "description": "QCC kave",
        },
        follow_redirects=True,
    )
    assert resp_qcc.status_code == 200
    t_pending = db.session.scalar(db.select(Transaction).filter_by(description="QCC kave"))
    assert t_pending is not None
    assert t_pending.is_pending_review is True


def test_v1020_monthly_budget_lists_unplanned_categories_with_zero_and_flags_unplanned_spend(client, app):
    """Monthly Budget displays unplanned active categories at 0.00, flags unplanned spending, and allows inline single-row budget save."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1020_bud", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(name="Cash", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("50000"))
    cat_planned = FinanceCategory(name="Lakhatas", type="EXPENSE", color_code="#0d6efd", sort_order=10)
    cat_unplanned_spent = FinanceCategory(name="Ajandek", type="EXPENSE", color_code="#d63384", sort_order=20)
    cat_unplanned_zero = FinanceCategory(name="Kert", type="EXPENSE", color_code="#198754", sort_order=30)
    db.session.add_all([wallet, cat_planned, cat_unplanned_spent, cat_unplanned_zero])
    db.session.flush()

    ym = "2026-12"
    budget = MonthlyBudget(year_month=ym)
    db.session.add(budget)
    db.session.flush()
    db.session.add(BudgetLine(budget_id=budget.id, category_id=cat_planned.id, planned_amount=Decimal("40000")))
    db.session.commit()

    # Record an expense on an unplanned category
    create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("7500"),
        currency_code="HUF",
        transaction_date=date(2026, 12, 4),
        source_wallet_id=wallet.id,
        description="Unplanned gift",
        splits=[{"category_id": cat_unplanned_spent.id, "amount": Decimal("7500")}],
    )

    client.post("/login", data={"username": "v1020_bud", "password": "pass123"})

    resp = client.get(f"/finance/?year_month={ym}")
    assert resp.status_code == 200
    html = resp.data.decode("utf-8")
    assert "Lakhatas" in html
    assert "Ajandek" in html
    assert "Kert" in html
    assert "Unplanned" in html
    assert "7,500.00" in html

    # Inline single-category budget save creates a BudgetLine for the previously 0-planned category
    save_resp = client.post(
        "/finance/budgets/save-lines",
        data={"year_month": ym, f"planned_cat_{cat_unplanned_zero.id}": "12000"},
        follow_redirects=True,
    )
    assert save_resp.status_code == 200
    new_line = db.session.scalar(
        db.select(BudgetLine).filter_by(budget_id=budget.id, category_id=cat_unplanned_zero.id)
    )
    assert new_line is not None
    assert new_line.planned_amount == Decimal("12000.00")


def test_v1020_new_dark_and_light_themes_apply_proper_color_modes_and_hu_labels(client, app):
    """Verify all 6 new themes (dark & light) switch cleanly, set correct Bootstrap color mode, and localize in HU."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1020_thm", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "v1020_thm", "password": "pass123"})

    for light_key in ("nordic-light", "blossom-pink", "cherry-cream"):
        r = client.post("/theme", data={"desktop_theme": light_key}, follow_redirects=True)
        assert r.status_code == 200
        html = r.data.decode("utf-8")
        assert 'data-bs-theme="light"' in html
        assert f"theme-{light_key}" in html
        assert "theme-mode-light" in html

    for dark_key in ("crimson-velvet", "rose-noir", "warm-espresso"):
        r = client.post("/theme", data={"desktop_theme": dark_key}, follow_redirects=True)
        assert r.status_code == 200
        html = r.data.decode("utf-8")
        assert 'data-bs-theme="dark"' in html
        assert f"theme-{dark_key}" in html
        assert "theme-mode-dark" in html

    # Verify Hungarian theme labels render in the theme modal
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)
    hu_html = client.get("/").data.decode("utf-8")
    assert "Cseresznyevirág" in hu_html
    assert "Málnakrém" in hu_html
    assert "Bíbor Bársony" in hu_html
