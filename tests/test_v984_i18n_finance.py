"""Integration tests for v9.8.4: EN/HU localization across Family Finance dashboard, transactions, recurring modals, and route flashes."""
from decimal import Decimal
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.finance import RecurringTransaction, Wallet
from app.models.user import User


def test_v984_finance_pages_recurring_modals_and_flashes_localized_en_and_hu(client, app):
    """Verify /finance and /finance/transactions render cleanly in EN by default, render Edit Recurring modals inside content, and switch to HU."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v984_admin", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    wallet = Wallet(name="OTP HUF", currency_code="HUF", initial_balance=Decimal("100000.00"))
    db.session.add_all([admin, wallet])
    db.session.flush()

    rec = RecurringTransaction(
        title="Internet Bill",
        transaction_type="EXPENSE",
        estimated_amount=Decimal("8900.00"),
        currency_code="HUF",
        source_wallet_id=wallet.id,
        recurrence_rule="MONTHLY",
        day_of_month=10,
        is_active=True,
    )
    db.session.add(rec)
    db.session.commit()

    client.post("/login", data={"username": "v984_admin", "password": "pass123"})

    # 1. Default EN mode — clean English headings (no stray Hungarian parentheticals) + Edit Recurring Modal rendered inside block
    fin_en = client.get("/finance/").data.decode("utf-8")
    assert "Family Finance &amp; Budgets" in fin_en
    assert "Monthly Budget Plan &amp; Actuals" in fin_en
    assert f'id="editRecurringModal{rec.id}"' in fin_en
    assert "(Kiadás)" not in fin_en

    txn_en = client.get("/finance/transactions").data.decode("utf-8")
    assert "Transactions &amp; Splits" in txn_en
    assert "Category Splits" in txn_en
    assert "(Forrás zseb)" not in txn_en
    assert "(Tételsoros felosztás)" not in txn_en

    # 2. Switch user language to Hungarian ("hu")
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)

    fin_hu = client.get("/finance/").data.decode("utf-8")
    assert "Családi pénzügyek és költségvetés" in fin_hu
    assert "Havi költségvetési terv és tényadatok" in fin_hu
    assert "Aktív ismétlődő sablonok" in fin_hu

    txn_hu = client.get("/finance/transactions").data.decode("utf-8")
    assert "Tranzakciók és tételek" in txn_hu
    assert "Tételsoros felosztás" in txn_hu
    assert "Részletes tranzakció" in txn_hu

    # Localized flash when creating a new wallet in Hungarian mode
    w_hu = client.post(
        "/finance/wallets/add",
        data={
            "name": "Készpénz",
            "currency_code": "HUF",
            "initial_balance": "15000",
            "is_budget_included": "1",
        },
        follow_redirects=True,
    ).data.decode("utf-8")
    assert "pénztárca létrehozva" in w_hu
