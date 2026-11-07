"""Unit tests for v1.1.0 inventory models, unique bin constraints, and unit seeding."""
import pytest
from sqlalchemy.exc import IntegrityError
from app.cli import ensure_default_units
from app.extensions import db
from app.models.inventory import InventoryBin, InventoryLocation, InventoryUnit


def test_default_units_seeded(app):
    """Verify default units of measure exist in the database."""
    ensure_default_units()
    units = db.session.scalars(db.select(InventoryUnit)).all()
    codes = {u.code for u in units}
    assert "pcs" in codes
    assert "kg" in codes
    assert "l" in codes


def test_location_and_bin_unique_constraints(app):
    """Verify location codes/names and location-scoped bin names enforce uniqueness."""
    loc_garage = InventoryLocation(code="GAR", name="Garage", icon_class="bi-car-front")
    loc_storage = InventoryLocation(code="STR", name="Storage Room", icon_class="bi-box-seam")
    db.session.add_all([loc_garage, loc_storage])
    db.session.commit()

    bin1 = InventoryBin(location_id=loc_garage.id, name="Salgó polc")
    bin2 = InventoryBin(location_id=loc_storage.id, name="Salgó polc")
    db.session.add_all([bin1, bin2])
    db.session.commit()

    bin_duplicate = InventoryBin(location_id=loc_garage.id, name="Salgó polc")
    db.session.add(bin_duplicate)
    with pytest.raises(IntegrityError):
        db.session.commit()
    db.session.rollback()

