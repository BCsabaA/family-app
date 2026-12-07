"""Integration tests for v10.4.0 Online Orders: CARRIER payee type, shopping list -> online order bundling, tracking & pickup codes, calendar & inbox alerts, 1-click inventory putaway + finance split logging, backup catalog, and EN/HU i18n."""
from datetime import date, timedelta
from decimal import Decimal
import io
import zipfile
from app.cli import ensure_currencies_and_countries, ensure_default_apps, ensure_default_units
from app.extensions import db
from app.models.finance import FinanceCategory, Payee, Transaction, Wallet
from app.models.inventory import (
    InventoryBatch,
    InventoryBin,
    InventoryCategory,
    InventoryItem,
    InventoryLocation,
    InventoryUnit,
)
from app.models.shopping import OnlineOrder, ShoppingList, ShoppingListItem
from app.models.user import User


def test_v1040_online_order_full_lifecycle_putaway_finance_calendar_inbox_and_i18n(client, app):
    """End-to-end test: create CARRIER payee, bundle shopping list items into OnlineOrder, track in Calendar & Inbox, deliver to Inventory + log Finance with shipping split, export in Backup, and verify HU i18n."""
    ensure_default_apps()
    ensure_default_units()
    ensure_currencies_and_countries()

    admin = User(username="v1040_shop", display_name="Csabi", is_admin=True)
    admin.set_password("pass123")
    db.session.add(admin)
    db.session.flush()

    wallet = Wallet(name="OTP HUF", owner_id=admin.id, currency_code="HUF", initial_balance=Decimal("100000"))
    inv_cat = InventoryCategory(name="Háztartás", color_code="#0d6efd")
    fin_ship_cat = FinanceCategory(name="Szállítás", type="EXPENSE", color_code="#ffc107")
    vendor = Payee(name="Alza.hu", category_type="MERCHANT")
    carrier = Payee(name="Foxpost", category_type="CARRIER")
    loc = InventoryLocation(code="HOM", name="Home")
    db.session.add_all([wallet, inv_cat, fin_ship_cat, vendor, carrier, loc])
    db.session.flush()

    bin_main = InventoryBin(location_id=loc.id, name="Closet")
    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))
    db.session.add(bin_main)
    db.session.flush()

    item_filter = InventoryItem(
        name="Water Filter 3-pack",
        category_id=inv_cat.id,
        unit_id=unit_pcs.id,
        default_bin_id=bin_main.id,
        is_stocked=True,
    )
    item_cable = InventoryItem(
        name="USB-C Cable",
        category_id=inv_cat.id,
        unit_id=unit_pcs.id,
        is_stocked=False,
    )
    slist = ShoppingList(name="Online Needs", status="ACTIVE", created_by_id=admin.id)
    db.session.add_all([item_filter, item_cable, slist])
    db.session.flush()

    line1 = ShoppingListItem(
        list_id=slist.id,
        item_id=item_filter.id,
        planned_quantity=Decimal("2"),
        unit_price=Decimal("4000"),
        status="NEEDED",
    )
    line2 = ShoppingListItem(
        list_id=slist.id,
        item_id=item_cable.id,
        planned_quantity=Decimal("1"),
        unit_price=Decimal("2500"),
        status="NEEDED",
    )
    db.session.add_all([line1, line2])
    db.session.commit()

    client.post("/login", data={"username": "v1040_shop", "password": "pass123"})

    # 1. Verify CARRIER payee type appears in Master Data Payees
    md_payees = client.get("/master-data/payees").data.decode("utf-8")
    assert "CARRIER" in md_payees

    # 2. Create Online Order bundling both shopping list items
    today = date.today()
    pickup_due = today + timedelta(days=1)
    create_resp = client.post(
        "/shopping/orders/create",
        data={
            "vendor_payee_id": str(vendor.id),
            "carrier_payee_id": str(carrier.id),
            "order_number": "ALZ-2026-991",
            "delivery_type": "PARCEL_LOCKER",
            "tracking_number": "FOX123456789",
            "tracking_url": "foxpost.hu/track/FOX123456789",
            "pickup_code": "742918",
            "order_date": today.isoformat(),
            "expected_delivery_date": today.isoformat(),
            "pickup_deadline": pickup_due.isoformat(),
            "shipping_cost": "1290",
            "currency_code": "HUF",
            "payment_status": "COD",
            "list_item_ids": [str(line1.id), str(line2.id)],
        },
        follow_redirects=True,
    )
    assert create_resp.status_code == 200
    order = db.session.scalar(db.select(OnlineOrder).filter_by(order_number="ALZ-2026-991"))
    assert order is not None
    assert order.tracking_url == "https://foxpost.hu/track/FOX123456789"
    assert order.items_subtotal == Decimal("10500.00")
    assert order.grand_total == Decimal("11790.00")

    db.session.expire_all()
    assert db.session.get(ShoppingListItem, line1.id).status == "ORDERED"
    assert db.session.get(ShoppingListItem, line2.id).status == "ORDERED"

    # 3. Advance status to READY_FOR_PICKUP -> appears in Calendar & Evening Inbox
    st_resp = client.post(
        f"/shopping/orders/{order.id}/status",
        data={"status": "READY_FOR_PICKUP"},
        follow_redirects=True,
    )
    assert st_resp.status_code == 200
    assert db.session.get(OnlineOrder, order.id).status == "READY_FOR_PICKUP"

    cal_html = client.get("/calendar/?view=agenda").data.decode("utf-8")
    assert "Alza.hu" in cal_html
    assert "742918" in cal_html

    inbox_html = client.get("/inbox").data.decode("utf-8")
    assert "ALZ-2026-991" in inbox_html
    assert "742918" in inbox_html

    # 4. Deliver & Receive to Inventory + Record Finance Expense (with Shipping split)
    recv_resp = client.post(
        f"/shopping/orders/{order.id}/receive",
        data={
            "fallback_bin_id": str(bin_main.id),
            "wallet_id": str(wallet.id),
            "paid_amount": "11790",
            "shipping_category_id": str(fin_ship_cat.id),
        },
        follow_redirects=True,
    )
    assert recv_resp.status_code == 200
    db.session.expire_all()

    order_done = db.session.get(OnlineOrder, order.id)
    assert order_done.status == "DELIVERED"
    assert order_done.received_to_inventory is True
    assert order_done.linked_transaction_id is not None

    # Stocked item received into Closet bin; both list lines marked PURCHASED
    batch = db.session.scalar(db.select(InventoryBatch).filter_by(item_id=item_filter.id, bin_id=bin_main.id))
    assert batch is not None and batch.quantity == Decimal("2.00")
    assert db.session.get(ShoppingListItem, line1.id).status == "PURCHASED"
    assert db.session.get(ShoppingListItem, line2.id).status == "PURCHASED"

    # Finance transaction has 2 splits: items (10500) + shipping (1290) = 11790, non-pending
    txn = db.session.get(Transaction, order_done.linked_transaction_id)
    assert txn is not None
    assert txn.total_amount == Decimal("11790.00")
    assert txn.payee_id == vendor.id
    assert txn.is_pending_review is False
    assert len(txn.splits) == 2
    assert any(sp.category_id == fin_ship_cat.id and sp.amount == Decimal("1290.00") for sp in txn.splits)

    # 5. Backup export includes shop_online_orders in valid topological order (before shop_list_items)
    bk = client.post(
        "/admin/backups/export",
        data={"tables": ["fin_payees", "fin_transactions", "shop_online_orders", "shop_list_items"]},
    )
    assert bk.status_code == 200
    with zipfile.ZipFile(io.BytesIO(bk.data), "r") as zf:
        names = [n for n in zf.namelist() if n.startswith("tables/")]
        ord_idx = next(i for i, n in enumerate(names) if n.endswith("_shop_online_orders.csv"))
        item_idx = next(i for i, n in enumerate(names) if n.endswith("_shop_list_items.csv"))
        assert ord_idx < item_idx

    # 6. Hungarian localization check
    client.post("/settings", data={"language": "hu"}, follow_redirects=True)
    hu_html = client.get("/shopping/orders?status=all").data.decode("utf-8")
    assert "Online rendelések és csomagkövetés" in hu_html
    assert "Csomagautomata" in hu_html
    assert "Utánvét" in hu_html
