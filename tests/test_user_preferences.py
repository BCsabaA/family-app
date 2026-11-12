"""Integration tests for User Preferences and Quick Capture settings (v5.9.0)."""
from decimal import Decimal
from app.extensions import db
from app.models.user import User
from app.models.finance import Wallet, Payee, FinanceCategory
from app.models.task import TaskProject
from app.models.shopping import ShoppingList
from app.models.inventory import InventoryLocation, InventoryBin


def test_user_preferences_settings_update(client, app):
    """Verify that users can update default preferences and pending capture rules via /settings."""
    admin = User(username="pref_admin", display_name="Prefs Admin", is_admin=True)
    admin.set_password("pass123")
    
    wallet = Wallet(name="Pref Wallet", currency_code="HUF", initial_balance=Decimal("10000.00"), owner=admin)
    project = TaskProject(code="PREF", name="Pref Project")
    slist = ShoppingList(name="Pref List")
    loc = InventoryLocation(code="L1", name="Location 1")
    bin_obj = InventoryBin(location=loc, name="Shelf 1")
    payee = Payee(name="Pref Merchant", category_type="MERCHANT")
    cat = FinanceCategory(name="Pref Expense", type="EXPENSE")

    db.session.add_all([admin, wallet, project, slist, loc, bin_obj, payee, cat])
    db.session.commit()

    client.post("/login", data={"username": "pref_admin", "password": "pass123"})

    # POST to update preferences
    response = client.post(
        "/settings",
        data={
            "default_wallet_id": str(wallet.id),
            "default_project_id": str(project.id),
            "default_shopping_list_id": str(slist.id),
            "default_bin_id": str(bin_obj.id),
            "default_payee_id": str(payee.id),
            "default_category_id": str(cat.id),
            "quick_task_pending": "1",
            "quick_transaction_pending": "1",
            "quick_receive_pending": "",  # unchecked
        },
        follow_redirects=True,
    )
    assert response.status_code == 200

    # Refresh user from DB and verify values
    db.session.refresh(admin)
    assert admin.default_wallet_id == wallet.id
    assert admin.default_project_id == project.id
    assert admin.default_shopping_list_id == slist.id
    assert admin.default_bin_id == bin_obj.id
    assert admin.default_payee_id == payee.id
    assert admin.default_category_id == cat.id
    assert admin.quick_task_pending is True
    assert admin.quick_transaction_pending is True
    assert admin.quick_receive_pending is False

def test_start_menu_contains_user_preferences_link(client, app):
    """Verify the global Start menu renders the 'My Preferences' (/settings) link (v5.12.0)."""
    user = User(username="menu_user", display_name="Menu Tester", is_admin=False)
    user.set_password("pass123")
    db.session.add(user)
    db.session.commit()

    client.post("/login", data={"username": "menu_user", "password": "pass123"})

    resp = client.get("/")
    assert resp.status_code == 200
    assert b"My Preferences" in resp.data
    assert b'href="/settings"' in resp.data
