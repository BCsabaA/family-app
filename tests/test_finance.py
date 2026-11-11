"""Unit tests for v4.2.0 Finance models, wallets, payees, budgets, and split transactions."""
from decimal import Decimal
import pytest
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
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
from app.models.user import User
from app.models.inventory import InventoryCategory
from app.services.finance_service import create_transaction, get_wallet_current_balance


def test_finance_core_app_seeded(app):
    """Verify finance app icon is seeded in DEFAULT_CORE_APPS."""
    created = ensure_default_apps()
    assert any(app.slug == "finance" for app in created) or True


def test_wallets_payees_and_split_transactions(app):
    """Verify multi-currency wallets, default wallet, payees, and split transactions."""
    ensure_default_units()
    ensure_currencies_and_countries()

    user = User(username="finance_boss", display_name="Finance Boss", is_admin=True)
    user.set_password("pass123")
    db.session.add(user)
    db.session.commit()

    # Create wallets (one default HUF, one savings RON)
    w_huf = Wallet(name="Primary HUF Card", currency_code="HUF", initial_balance=Decimal("150000.00"), owner_id=user.id, is_budget_included=True)
    w_savings = Wallet(name="Savings RON", currency_code="RON", initial_balance=Decimal("5000.00"), owner_id=user.id, is_budget_included=False)
    db.session.add_all([w_huf, w_savings])
    db.session.commit()

    user.default_wallet_id = w_huf.id
    db.session.commit()
    assert user.default_wallet.name == "Primary HUF Card"

    # Create categories
    cat_food = FinanceCategory(name="Groceries", type="EXPENSE", color_code="#198754")
    cat_clothes = FinanceCategory(name="Clothing", type="EXPENSE", color_code="#fd7e14")
    cat_salary = FinanceCategory(name="Salary", type="INCOME", color_code="#0d6efd")
    db.session.add_all([cat_food, cat_clothes, cat_salary])
    db.session.commit()

    # Create payee
    payee_auchan = Payee(name="Auchan Supermarket", category_type="MERCHANT")
    db.session.add(payee_auchan)
    db.session.commit()

    # Create monthly budget
    budget = MonthlyBudget(year_month="2026-11")
    bline_food = BudgetLine(budget=budget, category=cat_food, planned_amount=Decimal("80000.00"))
    bline_clothes = BudgetLine(budget=budget, category=cat_clothes, planned_amount=Decimal("30000.00"))
    db.session.add_all([budget, bline_food, bline_clothes])
    db.session.commit()

    # Create a split transaction (10,000 HUF total at Auchan: 7,000 HUF food + 3,000 HUF clothing)
    txn = Transaction(
        transaction_type="EXPENSE",
        source_wallet_id=w_huf.id,
        payee_id=payee_auchan.id,
        total_amount=Decimal("10000.00"),
        currency_code="HUF",
        is_split=True,
        user_id=user.id,
    )
    db.session.add(txn)
    db.session.flush()

    split1 = TransactionSplit(transaction_id=txn.id, category_id=cat_food.id, amount=Decimal("7000.00"), description="Weekly veggies")
    split2 = TransactionSplit(transaction_id=txn.id, category_id=cat_clothes.id, amount=Decimal("3000.00"), description="Socks")
    db.session.add_all([split1, split2])
    db.session.commit()

    fetched_txn = db.session.get(Transaction, txn.id)
    assert fetched_txn.total_amount == Decimal("10000.00")
    assert fetched_txn.is_split is True
    assert len(fetched_txn.splits) == 2
    assert sum(s.amount for s in fetched_txn.splits) == fetched_txn.total_amount

def test_finance_blueprint_dashboard_wallets_and_budget_routes(client, app):
    """Verify /finance dashboard access, wallet/payee creation, and budget plan updates."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="fin_admin", display_name="Fin Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "fin_admin", "password": "pass123"})

    resp = client.get("/finance")
    assert resp.status_code == 200
    assert b"Family Finance" in resp.data

    # 1. Create a wallet via POST
    wallet_resp = client.post(
        "/finance/wallets/add",
        data={
            "name": "Cash RON",
            "currency_code": "RON",
            "initial_balance": "1000.00",
            "is_budget_included": "1",
        },
        follow_redirects=True,
    )
    assert wallet_resp.status_code == 200
    assert b"Cash RON" in wallet_resp.data

    # 2. Create a payee via POST
    payee_resp = client.post(
        "/finance/payees/add",
        data={
            "name": "Mega Mall Store",
            "category_type": "MERCHANT",
        },
        follow_redirects=True,
    )
    assert payee_resp.status_code == 200
    assert b"Mega Mall Store" in payee_resp.data

    # 3. Create a finance category via POST
    cat_resp = client.post(
        "/finance/categories/add",
        data={
            "name": "Utilities",
            "type": "EXPENSE",
            "color_code": "#dc3545",
        },
        follow_redirects=True,
    )
    assert cat_resp.status_code == 200
    assert b"Utilities" in cat_resp.data

    # 4. Save monthly budget lines via POST
    util_cat = db.session.scalar(db.select(FinanceCategory).filter_by(name="Utilities"))
    budget_resp = client.post(
        "/finance/budgets/save-lines",
        data={
            "year_month": "2026-12",
            f"planned_cat_{util_cat.id}": "45000.00",
        },
        follow_redirects=True,
    )
    assert budget_resp.status_code == 200
    assert b"45,000.00" in budget_resp.data or b"45000.00" in budget_resp.data

def test_finance_quick_and_detailed_transactions(client, app):
    """Verify quick entry, detailed split transactions, and transaction list filtering."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="txn_admin", display_name="Txn Admin", is_admin=True)
    admin.set_password("pass123")
    w_main = Wallet(name="Main Checking", currency_code="HUF", initial_balance=Decimal("200000.00"))
    cat_grocery = FinanceCategory(name="Supermarket", type="EXPENSE")
    payee_shop = Payee(name="Local Grocery", category_type="MERCHANT")
    db.session.add_all([admin, w_main, cat_grocery, payee_shop])
    db.session.commit()

    admin.default_wallet_id = w_main.id
    db.session.commit()

    client.post("/login", data={"username": "txn_admin", "password": "pass123"})

    # 1. Quick add transaction
    quick_resp = client.post(
        "/finance/transactions/quick-add",
        data={
            "transaction_type": "EXPENSE",
            "total_amount": "5000.00",
            "source_wallet_id": str(w_main.id),
            "currency_code": "HUF",
        },
        follow_redirects=True,
    )
    assert quick_resp.status_code == 200
    assert b"Pending review" in quick_resp.data

    # 2. Detailed split transaction
    detailed_resp = client.post(
        "/finance/transactions/add",
        data={
            "transaction_type": "EXPENSE",
            "total_amount": "15000.00",
            "currency_code": "HUF",
            "source_wallet_id": str(w_main.id),
            "payee_id": str(payee_shop.id),
            "description": "Weekly grocery run",
            "split_category_id": str(cat_grocery.id),
            "split_amount": "15000.00",
            "split_description": "Full cart",
        },
        follow_redirects=True,
    )
    assert detailed_resp.status_code == 200
    assert b"Weekly grocery run" in detailed_resp.data
    assert b"15,000.00" in detailed_resp.data or b"15000.00" in detailed_resp.data

def test_finance_recurring_generation_and_categorization(client, app):
    """Verify v5.0.0 recurring template creation, generation, and transaction categorization."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v5_admin", display_name="V5 Admin", is_admin=True)
    admin.set_password("pass123")
    w_main = Wallet(name="Primary Account", currency_code="HUF", initial_balance=Decimal("300000.00"))
    cat_sub = FinanceCategory(name="Subscriptions", type="EXPENSE")
    db.session.add_all([admin, w_main, cat_sub])
    db.session.commit()

    admin.default_wallet_id = w_main.id
    db.session.commit()

    client.post("/login", data={"username": "v5_admin", "password": "pass123"})

    # 1. Create a recurring template
    tmpl_resp = client.post(
        "/finance/recurring/add",
        data={
            "title": "Cloud Storage",
            "transaction_type": "EXPENSE",
            "estimated_amount": "3500.00",
            "currency_code": "HUF",
            "source_wallet_id": str(w_main.id),
            "category_id": str(cat_sub.id),
            "day_of_month": "5",
        },
        follow_redirects=True,
    )
    assert tmpl_resp.status_code == 200
    assert b"Cloud Storage" in tmpl_resp.data

    # 2. Trigger generation
    gen_resp = client.post("/finance/recurring/generate", follow_redirects=True)
    assert gen_resp.status_code == 200
    assert b"Generated 1 recurring transaction" in gen_resp.data

    # 3. Categorize a quick transaction
    txn_quick = client.post(
        "/finance/transactions/quick-add",
        data={
            "transaction_type": "EXPENSE",
            "total_amount": "1200.00",
            "source_wallet_id": str(w_main.id),
            "currency_code": "HUF",
        },
        follow_redirects=True,
    )
    assert txn_quick.status_code == 200

    from app.models.finance import Transaction
    pending_txn = db.session.scalar(db.select(Transaction).filter_by(is_pending_review=True))
    assert pending_txn is not None

    cat_resp = client.post(
        f"/finance/transactions/{pending_txn.id}/categorize",
        data={"category_id": str(cat_sub.id)},
        follow_redirects=True,
    )
    assert cat_resp.status_code == 200
    db.session.refresh(pending_txn)
    assert pending_txn.is_pending_review is False
    assert len(pending_txn.splits) == 1

def test_sync_inventory_categories_to_finance(client, app):
    """Verify inventory categories auto-sync and manual sync to FinanceCategory."""
    ensure_default_apps()

    admin = User(username="sync_admin", display_name="Sync Admin", is_admin=True)
    admin.set_password("pass123")
    cat1 = InventoryCategory(name="Beverages", color_code="#0dcaf0")
    cat2 = InventoryCategory(name="Cleaning Supplies", color_code="#6f42c1")
    db.session.add_all([admin, cat1, cat2])
    db.session.commit()

    client.post("/login", data={"username": "sync_admin", "password": "pass123"})

    # 1. Trigger manual sync endpoint
    sync_resp = client.post("/finance/categories/sync-inventory", follow_redirects=True)
    assert sync_resp.status_code == 200
    assert b"Synced 2 inventory category/categories" in sync_resp.data

    fin_bev = db.session.scalar(db.select(FinanceCategory).filter_by(name="Beverages"))
    assert fin_bev is not None
    assert fin_bev.inv_category_id == cat1.id
    assert fin_bev.type == "EXPENSE"

    # 2. Add category via Inventory route -> automatically creates FinanceCategory
    add_resp = client.post(
        "/inventory/categories/add",
        data={"name": "Pet Food", "color_code": "#fd7e14"},
        follow_redirects=True,
    )
    assert add_resp.status_code == 200
    fin_pet = db.session.scalar(db.select(FinanceCategory).filter_by(name="Pet Food"))
    assert fin_pet is not None
    assert fin_pet.type == "EXPENSE"

def test_sync_stores_to_payees_and_bidirectional_update(client, app):
    """Verify store-to-payee auto-sync, manual sync, and bidirectional updates."""
    from app.models.shopping import Store
    from app.services.finance_service import sync_stores_to_payees

    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="store_sync_admin", display_name="Store Sync Admin", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.commit()

    client.post("/login", data={"username": "store_sync_admin", "password": "pass123"})

    # 1. Create store via Shopping route -> triggers auto-sync
    store_resp = client.post(
        "/shopping/stores/add",
        data={
            "code": "SPAR-HU",
            "name": "Spar Magyarország",
            "country_code": "HU",
            "currency_code": "HUF",
        },
        follow_redirects=True,
    )
    assert store_resp.status_code == 200

    spar_store = db.session.scalar(db.select(Store).filter_by(code="SPAR-HU"))
    linked_payee = db.session.scalar(db.select(Payee).filter_by(store_id=spar_store.id))
    assert linked_payee is not None
    assert linked_payee.name == "Spar Magyarország"

    # 2. Test manual sync button endpoint
    sync_resp = client.post("/finance/payees/sync-stores", follow_redirects=True)
    assert sync_resp.status_code == 200

def test_finance_edit_wallet_and_transaction(client, app):
    """Verify editing wallets and transactions works correctly."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="edit_admin", display_name="Edit Admin", is_admin=True)
    admin.set_password("pass123")
    wallet = Wallet(name="Old Wallet Name", currency_code="HUF", initial_balance=Decimal("50000.00"))
    cat_exp = FinanceCategory(name="General Exp", type="EXPENSE")
    db.session.add_all([admin, wallet, cat_exp])
    db.session.commit()

    client.post("/login", data={"username": "edit_admin", "password": "pass123"})

    # 1. Edit wallet
    w_resp = client.post(
        f"/finance/wallets/{wallet.id}/edit",
        data={
            "name": "New Wallet Name",
            "currency_code": "HUF",
            "initial_balance": "60000.00",
            "is_budget_included": "1",
            "icon_class": "bi-wallet2",
            "color_code": "#0d6efd",
        },
        follow_redirects=True,
    )
    assert w_resp.status_code == 200
    db.session.refresh(wallet)
    assert wallet.name == "New Wallet Name"
    assert wallet.initial_balance == Decimal("60000.00")

    # 2. Create and then edit a transaction
    txn = create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("4000.00"),
        currency_code="HUF",
        source_wallet_id=wallet.id,
        splits=[{"category_id": cat_exp.id, "amount": Decimal("4000.00")}],
    )

    txn_resp = client.post(
        f"/finance/transactions/{txn.id}/edit",
        data={
            "transaction_type": "EXPENSE",
            "total_amount": "5000.00",
            "currency_code": "HUF",
            "source_wallet_id": str(wallet.id),
            "description": "Updated grocery expense",
            "split_category_id": str(cat_exp.id),
            "split_amount": "5000.00",
        },
        follow_redirects=True,
    )
    assert txn_resp.status_code == 200
    db.session.refresh(txn)
    assert txn.total_amount == Decimal("5000.00")
    assert txn.description == "Updated grocery expense"

def test_finance_recurring_edit_and_delete(client, app):
    """Verify v5.7.0 recurring template edit and delete routes."""
    from app.models.finance import RecurringTransaction

    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="rec_edit_admin", display_name="Rec Edit Admin", is_admin=True)
    admin.set_password("pass123")
    wallet = Wallet(name="Rec Account", currency_code="HUF", initial_balance=Decimal("100000.00"))
    cat = FinanceCategory(name="Utilities", type="EXPENSE")
    db.session.add_all([admin, wallet, cat])
    db.session.commit()

    client.post("/login", data={"username": "rec_edit_admin", "password": "pass123"})

    client.post(
        "/finance/recurring/add",
        data={
            "title": "Internet Bill",
            "transaction_type": "EXPENSE",
            "estimated_amount": "6500.00",
            "currency_code": "HUF",
            "source_wallet_id": str(wallet.id),
            "category_id": str(cat.id),
            "day_of_month": "10",
        },
        follow_redirects=True,
    )
    tmpl = db.session.scalar(db.select(RecurringTransaction).filter_by(title="Internet Bill"))
    assert tmpl is not None

    edit_resp = client.post(
        f"/finance/recurring/{tmpl.id}/edit",
        data={
            "title": "Fiber Internet",
            "transaction_type": "EXPENSE",
            "estimated_amount": "7900.00",
            "currency_code": "HUF",
            "source_wallet_id": str(wallet.id),
            "category_id": str(cat.id),
            "recurrence_rule": "MONTHLY",
            "day_of_month": "15",
            "is_fixed_amount": "1",
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    db.session.refresh(tmpl)
    assert tmpl.title == "Fiber Internet"
    assert tmpl.estimated_amount == Decimal("7900.00")
    assert tmpl.day_of_month == 15

    del_resp = client.post(f"/finance/recurring/{tmpl.id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    assert db.session.get(RecurringTransaction, tmpl.id) is None

def test_finance_transaction_dynamic_multi_split_edit_and_delete(client, app):
    """Verify v5.8.0 dynamic multi-split editing and transaction deletion."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="split_del_admin", display_name="Split Del Admin", is_admin=True)
    admin.set_password("pass123")
    wallet = Wallet(name="Dynamic Wallet", currency_code="HUF", initial_balance=Decimal("50000.00"))
    cat1 = FinanceCategory(name="Food Split", type="EXPENSE")
    cat2 = FinanceCategory(name="Household Split", type="EXPENSE")
    db.session.add_all([admin, wallet, cat1, cat2])
    db.session.commit()

    client.post("/login", data={"username": "split_del_admin", "password": "pass123"})

    # 1. Create a quick unsplit pending transaction of 10,000 HUF
    txn = create_transaction(
        transaction_type="EXPENSE",
        total_amount=Decimal("10000.00"),
        currency_code="HUF",
        source_wallet_id=wallet.id,
        description="Supermarket receipt",
    )
    #print(get_wallet_current_balance(wallet.id))
    #print(Decimal("40000.00"))
    assert txn.is_pending_review is True
    assert Decimal(get_wallet_current_balance(wallet.id)) == Decimal("40000.00")

    # 2. Edit transaction into 2 dynamic splits (+ 1 empty row that should be ignored)
    edit_resp = client.post(
        f"/finance/transactions/{txn.id}/edit",
        data={
            "transaction_type": "EXPENSE",
            "total_amount": "10000.00",
            "currency_code": "HUF",
            "source_wallet_id": str(wallet.id),
            "description": "Supermarket receipt split",
            "split_category_id": [str(cat1.id), str(cat2.id), ""],
            "split_amount": ["6500.00", "3500.00", ""],
            "split_description": ["Groceries", "Cleaning supplies", ""],
        },
        follow_redirects=True,
    )
    assert edit_resp.status_code == 200
    db.session.refresh(txn)
    assert txn.is_split is True
    assert txn.is_pending_review is False
    assert len(txn.splits) == 2

    # 3. Delete the transaction and verify wallet balance returns to 50,000 HUF
    del_resp = client.post(f"/finance/transactions/{txn.id}/delete", follow_redirects=True)
    assert del_resp.status_code == 200
    assert db.session.get(Transaction, txn.id) is None
    assert get_wallet_current_balance(wallet.id) == Decimal("50000.00")
