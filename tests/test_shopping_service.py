"""Unit tests for v3.2.0 Shopping & Store Service Layer (aisle routing, is_stocked, checkout)."""
from decimal import Decimal
import pytest
from app.cli import ensure_currencies_and_countries, ensure_default_units
from app.extensions import db
from app.models.inventory import InventoryBatch, InventoryBin, InventoryCategory, InventoryLocation, InventoryUnit
from app.services.inventory_service import InventoryServiceError, receive_stock
from app.services.shopping_service import (
     add_item_to_shopping_list,
    checkout_cart_items,
    create_catalog_item,
    create_shopping_list,
    create_store,
    import_low_stock_to_list,
    query_shopping_list_items,
    set_store_category_order,
    toggle_cart_item,
)


@pytest.fixture
def shopping_env(app):
    """Seed countries, currencies, units, categories, stores, and bins for service tests."""
    ensure_default_units()
    ensure_currencies_and_countries()

    loc = InventoryLocation(code="PAN", name="Pantry")
    bin_obj = InventoryBin(location=loc, name="Main Shelf")
    cat_produce = InventoryCategory(name="Produce", color_code="#198754")
    cat_dairy = InventoryCategory(name="Dairy", color_code="#0dcaf0")
    cat_diy = InventoryCategory(name="DIY & Tools", color_code="#fd7e14")
    db.session.add_all([loc, bin_obj, cat_produce, cat_dairy, cat_diy])
    db.session.commit()

    unit_pcs = db.session.scalar(db.select(InventoryUnit).filter_by(code="pcs"))

    # Create stores: Auchan RO (defaults to RON), Auchan HU (defaults to HUF), OBI HU (only DIY)
    auchan_ro = create_store(code="AUCHAN-RO", name="Auchan Oradea", country_code="RO")
    auchan_hu = create_store(code="AUCHAN-HU", name="Auchan Debrecen", country_code="HU")
    obi_hu = create_store(code="OBI-HU", name="OBI Barkács", country_code="HU")

    assert auchan_ro.currency_code == "RON"
    assert auchan_hu.currency_code == "HUF"

    # Auchan RO aisle routing: Dairy (10) -> Produce (20)
    set_store_category_order(auchan_ro.id, cat_dairy.id, aisle_order=10, aisle_label="Aisle 1")
    set_store_category_order(auchan_ro.id, cat_produce.id, aisle_order=20, aisle_label="Aisle 2")

    # Auchan HU aisle routing (reversed!): Produce (10) -> Dairy (20) -> DIY (30)
    set_store_category_order(auchan_hu.id, cat_produce.id, aisle_order=10)
    set_store_category_order(auchan_hu.id, cat_dairy.id, aisle_order=20)
    set_store_category_order(auchan_hu.id, cat_diy.id, aisle_order=30)

    # OBI HU sells ONLY DIY & Tools (10)
    set_store_category_order(obi_hu.id, cat_diy.id, aisle_order=10)

    return {
        "bin": bin_obj,
        "unit_pcs": unit_pcs,
        "cat_produce": cat_produce,
        "cat_dairy": cat_dairy,
        "cat_diy": cat_diy,
        "auchan_ro": auchan_ro,
        "auchan_hu": auchan_hu,
        "obi_hu": obi_hu,
    }


def test_store_aisle_order_alphabetical_sorting_and_uncategorized_switch(shopping_env):
    """Verify shopping list filters by store categories, sorts by aisle_order then ABC, and toggles uncategorized."""
    unit_pcs = shopping_env["unit_pcs"]
    cat_produce = shopping_env["cat_produce"]
    cat_dairy = shopping_env["cat_dairy"]
    cat_diy = shopping_env["cat_diy"]

    # Create items (note alphabetical order inside Produce: Apples vs. Bananas)
    bananas = create_catalog_item("Bananas", unit_pcs.id, category_id=cat_produce.id, is_stocked=False)
    apples = create_catalog_item("Apples", unit_pcs.id, category_id=cat_produce.id, is_stocked=False)
    yogurt = create_catalog_item("Greek Yogurt", unit_pcs.id, category_id=cat_dairy.id, is_stocked=True)
    paint = create_catalog_item("Wall Paint", unit_pcs.id, category_id=cat_diy.id, is_stocked=True)
    magazine = create_catalog_item("Parking Ticket", unit_pcs.id, category_id=None, is_stocked=False)

    slist = create_shopping_list("Master Shopping List")
    for it in [bananas, apples, yogurt, paint, magazine]:
        add_item_to_shopping_list(slist.id, it.id, planned_quantity=2)

    # 1. Filter for Auchan RO (has Dairy=10, Produce=20; does NOT have DIY) + hide uncategorized
    ro_rows = query_shopping_list_items(
        slist.id,
        store_id=shopping_env["auchan_ro"].id,
        include_uncategorized=False,
    )
    ro_names = [r["line"].item.name for r in ro_rows]
    # Dairy (10) comes first, then Produce (20) sorted alphabetically (Apples, Bananas)
    assert ro_names == ["Greek Yogurt", "Apples", "Bananas"]

    # 2. Filter for Auchan RO + show uncategorized -> 'Parking Ticket' appears at the end
    ro_with_uncat = query_shopping_list_items(
        slist.id,
        store_id=shopping_env["auchan_ro"].id,
        include_uncategorized=True,
    )
    assert [r["line"].item.name for r in ro_with_uncat] == [
        "Greek Yogurt",
        "Apples",
        "Bananas",
        "Parking Ticket",
    ]

    # 3. Filter for Auchan HU (Produce=10, Dairy=20, DIY=30) -> Produce comes before Dairy!
    hu_rows = query_shopping_list_items(
        slist.id,
        store_id=shopping_env["auchan_hu"].id,
        include_uncategorized=False,
    )
    assert [r["line"].item.name for r in hu_rows] == [
        "Apples",
        "Bananas",
        "Greek Yogurt",
        "Wall Paint",
    ]

    # 4. Filter for OBI HU (only DIY=10) -> only Wall Paint appears
    obi_rows = query_shopping_list_items(
        slist.id,
        store_id=shopping_env["obi_hu"].id,
        include_uncategorized=False,
    )
    assert [r["line"].item.name for r in obi_rows] == ["Wall Paint"]


def test_is_stocked_enforcement_low_stock_import_and_checkout(shopping_env):
    """Verify non-stocked items reject receive_stock, low-stock imports work, and checkout receives stocked items."""
    unit_pcs = shopping_env["unit_pcs"]
    bin_obj = shopping_env["bin"]

    stocked_pasta = create_catalog_item(
        "Spaghetti Pasta",
        unit_pcs.id,
        category_id=shopping_env["cat_produce"].id,
        is_stocked=True,
        default_bin_id=bin_obj.id,
        min_quantity=5,
    )
    non_stocked_bakery = create_catalog_item(
        "Fresh Pretzel",
        unit_pcs.id,
        is_stocked=False,
    )

    # 1. Non-stocked item cannot be received into inventory bins directly
    with pytest.raises(InventoryServiceError, match="non-stocked"):
        receive_stock(item_id=non_stocked_bakery.id, bin_id=bin_obj.id, quantity=1)

    # 2. Import low-stock items onto shopping list (Spaghetti has 0 in stock, min_quantity=5 -> shortage=5)
    slist = create_shopping_list("Restock List")
    imported = import_low_stock_to_list(slist.id)
    assert len(imported) == 1
    assert imported[0].item_id == stocked_pasta.id
    assert imported[0].planned_quantity == Decimal("5")

    # Add non-stocked item as well
    line_pretzel = add_item_to_shopping_list(slist.id, non_stocked_bakery.id, planned_quantity=2)

    # 3. Put both items IN_CART and run checkout
    toggle_cart_item(imported[0].id, purchased_quantity=6, unit_price=450)
    toggle_cart_item(line_pretzel.id, purchased_quantity=2, unit_price=300)

    summary = checkout_cart_items(slist.id)
    assert summary["stocked_to_inventory"] == 1
    assert summary["completed_non_stocked"] == 1
    assert summary["total_checked_out"] == 2

    # Verify Spaghetti was automatically received into default_bin_id in Inventory!
    batch = db.session.scalar(db.select(InventoryBatch).filter_by(item_id=stocked_pasta.id))
    assert batch is not None
    assert batch.quantity == Decimal("6")
    assert batch.bin_id == bin_obj.id
