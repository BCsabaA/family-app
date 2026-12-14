"""Regression tests for v10.6.1: Payees Master Data 'None' default category filter & searchable category select in Add/Edit modals."""
from app.cli import ensure_currencies_and_countries, ensure_default_apps
from app.extensions import db
from app.models.finance import FinanceCategory, Payee
from app.models.user import User


def test_v1061_payees_none_default_category_filter_and_searchable_select(client, app):
    """Verify /master-data/payees filters uncategorized payees via default_category_id=none and renders searchable category selects in modals."""
    ensure_default_apps()
    ensure_currencies_and_countries()

    admin = User(username="v1061_adm", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)

    cat_food = FinanceCategory(name="Élelmiszer", type="EXPENSE", color_code="#198754")
    db.session.add(cat_food)
    db.session.flush()

    p_with_cat = Payee(name="Lidl Categorized", category_type="MERCHANT", default_category_id=cat_food.id)
    p_no_cat = Payee(name="Mystery Merchant", category_type="MERCHANT", default_category_id=None)
    db.session.add_all([p_with_cat, p_no_cat])
    db.session.commit()

    client.post("/login", data={"username": "v1061_adm", "password": "pass123"})

    # 1. Filter default_category_id=none returns only uncategorized payees and renders searchable select widgets
    resp_none = client.get("/master-data/payees?default_category_id=none")
    assert resp_none.status_code == 200
    html_none = resp_none.data.decode("utf-8")
    assert "Mystery Merchant" in html_none
    assert "Lidl Categorized" not in html_none
    assert "add_payee_default_cat_container" in html_none
    assert f"edit_payee_default_cat_{p_no_cat.id}_container" in html_none

    # 2. Filter specific category returns only matching categorized payee
    resp_cat = client.get(f"/master-data/payees?default_category_id={cat_food.id}")
    assert resp_cat.status_code == 200
    html_cat = resp_cat.data.decode("utf-8")
    assert "Lidl Categorized" in html_cat
    assert "Mystery Merchant" not in html_cat

    # 3. Saving edited payee with default_category_id via searchable select persists cleanly
    save_resp = client.post(
        "/master-data/payees/save",
        data={
            "payee_id": str(p_no_cat.id),
            "name": "Mystery Merchant",
            "category_type": "MERCHANT",
            "default_category_id": str(cat_food.id),
        },
        follow_redirects=True,
    )
    assert save_resp.status_code == 200
    db.session.expire_all()
    assert db.session.get(Payee, p_no_cat.id).default_category_id == cat_food.id
