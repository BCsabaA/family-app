"""Integration tests for v10.7.0 Finance Analytics & Charts: monthly planned/actual + doughnut + uncategorized, annual 12-month + cumulative cash-flow, top payees, category trend + active average, currency filter, RBAC, and HU i18n."""
from datetime import date
from decimal import Decimal

from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.application import Application
from app.models.finance import BudgetLine, FinanceCategory, MonthlyBudget, Payee, Transaction, Wallet
from app.models.permission import ACCESS_NONE, Permission
from app.models.user import User
from app.services.finance_service import create_transaction


def test_v1070_analytics_page_and_all_three_chart_apis(client, app):
    """Verify /finance/analytics HTML, monthly API (including uncategorized & over-budget), annual API (excluding TRANSFER), category trend API, currency filter, and HU i18n."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1070_fin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    w_huf = Wallet(name="OTP HUF", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("100000"))
    w_huf2 = Wallet(name="Savings HUF", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("50000"))
    w_eur = Wallet(name="Revolut EUR", owner_id=admin.id, currency_code="EUR", initial_balance=Decimal("500"))
    cat_food = FinanceCategory(name="Élelmiszer", type="EXPENSE", color_code="#198754", sort_order=10)
    cat_fuel = FinanceCategory(name="Üzemanyag", type="EXPENSE", color_code="#dc3545", sort_order=20)
    p_lidl = Payee(name="Lidl", category_type="MERCHANT", default_category=cat_food)
    p_mol = Payee(name="MOL", category_type="MERCHANT", default_category=cat_fuel)
    p_emp = Payee(name="Munkahely", category_type="EMPLOYER")
    db.session.add_all([w_huf, w_huf2, w_eur, cat_food, cat_fuel, p_lidl, p_mol, p_emp])
    db.session.flush()

    # Budgets: Jan 2026 (Food 50k, Fuel 20k) and Feb 2026 (Food 60k)
    b_jan = MonthlyBudget(year_month="2026-01")
    b_feb = MonthlyBudget(year_month="2026-02")
    db.session.add_all([b_jan, b_feb])
    db.session.flush()
    db.session.add_all([
        BudgetLine(budget_id=b_jan.id, category_id=cat_food.id, planned_amount=Decimal("50000")),
        BudgetLine(budget_id=b_jan.id, category_id=cat_fuel.id, planned_amount=Decimal("20000")),
        BudgetLine(budget_id=b_feb.id, category_id=cat_food.id, planned_amount=Decimal("60000")),
    ])
    db.session.commit()

    # Jan 2026 HUF transactions: Income 300k, Food 40k (within), Fuel 25k (over), Uncategorized 5k, Transfer 50k (excluded!)
    create_transaction(
        transaction_type="INCOME",
        total_amount=Decimal("300000"),
        currency_code="HUF",
        transaction_date=date(2026, 1, 5),
        target_wallet_id=w_huf.id,
        payee_id=p_emp.id,
        description="Salary Jan",
    )
    create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("40000"),
        currency_code="HUF",
        transaction_date=date(2026, 1, 10),
        source_wallet_id=w_huf.id,
        payee_id=p_lidl.id,
        splits=[{"category_id": cat_food.id, "amount": Decimal("40000")}],
    )
    create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("25000"),
        currency_code="HUF",
        transaction_date=date(2026, 1, 12),
        source_wallet_id=w_huf.id,
        payee_id=p_mol.id,
        splits=[{"category_id": cat_fuel.id, "amount": Decimal("25000")}],
    )
    # Uncategorized pending expense (no splits)
    create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("5000"),
        currency_code="HUF",
        transaction_date=date(2026, 1, 15),
        source_wallet_id=w_huf.id,
        description="Cash snack",
    )
    # Internal transfer (must NOT be counted as income or expense)
    create_transaction(
        transaction_type="TRANSFER",
        total_amount=Decimal("50000"),
        currency_code="HUF",
        transaction_date=date(2026, 1, 20),
        source_wallet_id=w_huf.id,
        target_wallet_id=w_huf2.id,
    )
    # EUR expense in Jan 2026 (must be excluded when filtering HUF)
    create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("100"),
        currency_code="EUR",
        transaction_date=date(2026, 1, 18),
        source_wallet_id=w_eur.id,
        payee_id=p_lidl.id,
        splits=[{"category_id": cat_food.id, "amount": Decimal("100")}],
    )
    # Feb 2026 HUF food expense 80k (so Jan+Feb food avg = (40k+80k)/2 = 60k)
    create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("80000"),
        currency_code="HUF",
        transaction_date=date(2026, 2, 8),
        source_wallet_id=w_huf.id,
        payee_id=p_lidl.id,
        splits=[{"category_id": cat_food.id, "amount": Decimal("80000")}],
    )

    client.post("/login", data={"username": "v1070_fin", "password": "pass123"})

    # 1. Analytics HTML renders all 6 canvas elements + taskbar submenu link
    page = client.get("/finance/analytics")
    assert page.status_code == 200
    html = page.data.decode("utf-8")
    for canvas_id in (
        "monthlyBudgetChart",
        "monthlyDoughnutChart",
        "annualOverviewChart",
        "cumulativeCashflowChart",
        "topPayeesChart",
        "categoryTrendChart",
    ):
        assert canvas_id in html
    assert "Analytics &amp; Charts" in html

    # 2. Monthly API (2026-01, HUF)
    m_resp = client.get("/finance/api/charts/monthly?year_month=2026-01&currency=HUF")
    assert m_resp.status_code == 200
    m_data = m_resp.get_json()
    assert m_data["status"] == "ok"
    assert m_data["kpi"]["total_planned"] == 70000.0
    assert m_data["kpi"]["total_actual"] == 70000.0  # 40k + 25k + 5k uncategorized (EUR & TRANSFER excluded)
    assert m_data["kpi"]["total_income"] == 300000.0
    assert m_data["kpi"]["net_cashflow"] == 230000.0

    cats_by_id = {c["id"]: c for c in m_data["categories"]}
    assert cats_by_id[cat_food.id]["is_over"] is False
    assert cats_by_id[cat_fuel.id]["is_over"] is True
    assert any(c["is_uncategorized"] and c["actual"] == 5000.0 for c in m_data["categories"])
    assert m_data["top_payees"][0]["name"] == "Lidl"
    assert m_data["top_payees"][0]["amount"] == 40000.0

    # 3. Annual API (2026, HUF)
    a_resp = client.get("/finance/api/charts/annual?year=2026&currency=HUF")
    assert a_resp.status_code == 200
    a_data = a_resp.get_json()
    assert len(a_data["months"]) == 12
    assert a_data["months"][0]["income"] == 300000.0
    assert a_data["months"][0]["planned"] == 70000.0
    assert a_data["months"][0]["actual"] == 70000.0
    assert a_data["months"][0]["cumulative_net"] == 230000.0
    assert a_data["months"][1]["actual"] == 80000.0
    assert a_data["months"][1]["cumulative_net"] == 150000.0  # 230k - 80k
    assert a_data["kpi"]["total_income"] == 300000.0
    assert a_data["kpi"]["total_actual"] == 150000.0
    assert a_data["kpi"]["savings_rate"] == 50.0
    assert a_data["top_payees"][0]["name"] == "Lidl"
    assert a_data["top_payees"][0]["amount"] == 120000.0

    # 4. Category Annual Trend API (Food, 2026, HUF)
    t_resp = client.get(f"/finance/api/charts/category-trend?year=2026&category_id={cat_food.id}&currency=HUF")
    assert t_resp.status_code == 200
    t_data = t_resp.get_json()
    assert t_data["months"][0]["actual"] == 40000.0
    assert t_data["months"][1]["actual"] == 80000.0
    assert t_data["summary"]["total_actual"] == 120000.0
    assert t_data["summary"]["active_month_count"] == 2
    assert t_data["summary"]["avg_active_months"] == 60000.0

    # 5. Hungarian localization check
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)
    hu_html = client.get("/finance/analytics").data.decode("utf-8")
    assert "Pénzügyi elemzések és diagramok" in hu_html
    assert "Havi terv vs. tény kategóriánként" in hu_html
    assert "Kumulált megtakarítás / Cash-flow (éves)" in hu_html


def test_v1070_analytics_enforces_finance_rbac(client, app):
    """Users without finance READ permission receive 403 on analytics page and chart APIs."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    user = User(username="v1070_no_fin", display_name="NoFin", is_admin=False)
    user.set_password("pass123")
    db.session.add(user)
    db.session.flush()

    fin_app = db.session.scalar(db.select(Application).filter_by(slug="finance"))
    if fin_app:
        db.session.add(Permission(user_id=user.id, app_id=fin_app.id, access_level=ACCESS_NONE))
    db.session.commit()

    client.post("/login", data={"username": "v1070_no_fin", "password": "pass123"})

    assert client.get("/finance/analytics").status_code == 403
    assert client.get("/finance/api/charts/monthly").status_code == 403
    assert client.get("/finance/api/charts/annual").status_code == 403
