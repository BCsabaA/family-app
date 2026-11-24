"""Inventory models package (inv_locations, inv_bins, inv_categories, inv_units, inv_items, inv_batches, inv_transactions)."""
from datetime import datetime, timezone
from app.extensions import db


class InventoryLocation(db.Model):
    """Represents a physical room or major storage area (e.g., Garage, Pantry)."""

    __tablename__ = "inv_locations"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    description = db.Column(db.String(255), nullable=True)
    icon_class = db.Column(db.String(64), nullable=False, default="bi-house-door")
    sort_order = db.Column(db.Integer, nullable=False, default=100)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    bins = db.relationship("InventoryBin", back_populates="location", cascade="all, delete-orphan")
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    def __repr__(self) -> str:
        return f"<InventoryLocation {self.code} ({self.name})>"


class InventoryBin(db.Model):
    """Represents a specific storage spot (shelf, bin) inside a location."""

    __tablename__ = "inv_bins"
    __table_args__ = (
        db.UniqueConstraint("location_id", "name", name="uq_inv_bins_location_name"),
    )

    id = db.Column(db.Integer, primary_key=True)
    location_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_locations.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name = db.Column(db.String(100), nullable=False)
    description = db.Column(db.String(255), nullable=True)
    sort_order = db.Column(db.Integer, nullable=False, default=100)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    location = db.relationship("InventoryLocation", back_populates="bins")
    batches = db.relationship("InventoryBatch", back_populates="bin")
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    def __repr__(self) -> str:
        return f"<InventoryBin {self.name} (location_id={self.location_id})>"


class InventoryCategory(db.Model):
    """Represents a product category (e.g., Dairy, Canned Food, Tools)."""

    __tablename__ = "inv_categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    color_code = db.Column(db.String(32), nullable=False, default="#0d6efd")
    sort_order = db.Column(db.Integer, nullable=False, default=100)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    items = db.relationship("InventoryItem", back_populates="category")
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    def __repr__(self) -> str:
        return f"<InventoryCategory {self.name}>"


class InventoryUnit(db.Model):
    """Represents a unit of measure (e.g., pcs, kg, l)."""

    __tablename__ = "inv_units"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(16), unique=True, nullable=False, index=True)
    name = db.Column(db.String(64), nullable=False)
    allow_decimals = db.Column(db.Boolean, nullable=False, default=False)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    items = db.relationship("InventoryItem", back_populates="unit")
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    def __repr__(self) -> str:
        return f"<InventoryUnit {self.code}>"


class InventoryItem(db.Model):
    """Represents master catalog data for an item."""

    __tablename__ = "inv_items"

    id = db.Column(db.Integer, primary_key=True)
    sku = db.Column(db.String(64), unique=True, nullable=True, index=True)
    name = db.Column(db.String(150), nullable=False, index=True)
    category_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_categories.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    unit_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_units.id", ondelete="RESTRICT"),
        nullable=False,
    )
    default_bin_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_bins.id", ondelete="SET NULL"),
        nullable=True,
    )
    min_quantity = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    notes = db.Column(db.String(500), nullable=True)
    is_stocked = db.Column(db.Boolean, nullable=False, default=True, index=True)
    track_expiration = db.Column(db.Boolean, nullable=False, default=False, index=True)

    is_active = db.Column(db.Boolean, nullable=False, default=True)
    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    category = db.relationship("InventoryCategory", back_populates="items")
    unit = db.relationship("InventoryUnit", back_populates="items")
    default_bin = db.relationship("InventoryBin", foreign_keys=[default_bin_id])
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    batches = db.relationship("InventoryBatch", back_populates="item", cascade="all, delete-orphan")

    def __repr__(self) -> str:
        return f"<InventoryItem {self.name} (sku={self.sku})>"



class InventoryBatch(db.Model):
    """Represents an active stock quant/batch in a specific bin."""

    __tablename__ = "inv_batches"

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    bin_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_bins.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    batch_code = db.Column(db.String(64), nullable=True, index=True)
    expiration_date = db.Column(db.Date, nullable=True, index=True)
    quantity = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    unit_cost = db.Column(db.Numeric(10, 2), nullable=True)
    received_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    item = db.relationship("InventoryItem", back_populates="batches")
    bin = db.relationship("InventoryBin", back_populates="batches")

    def __repr__(self) -> str:
        return f"<InventoryBatch item_id={self.item_id} bin_id={self.bin_id} qty={self.quantity}>"


class InventoryTransaction(db.Model):
    """Audit log for all inventory movements."""

    __tablename__ = "inv_transactions"

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    batch_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_batches.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    from_bin_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_bins.id", ondelete="SET NULL"),
        nullable=True,
    )
    to_bin_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_bins.id", ondelete="SET NULL"),
        nullable=True,
    )
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    movement_type = db.Column(db.String(16), nullable=False)
    quantity = db.Column(db.Numeric(10, 2), nullable=False)
    note = db.Column(db.String(255), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    item = db.relationship("InventoryItem")
    batch = db.relationship("InventoryBatch")
    from_bin = db.relationship("InventoryBin", foreign_keys=[from_bin_id])
    to_bin = db.relationship("InventoryBin", foreign_keys=[to_bin_id])
    user = db.relationship("User")

    def __repr__(self) -> str:
        return f"<InventoryTransaction {self.movement_type} item_id={self.item_id} qty={self.quantity}>"

class InventoryStocktake(db.Model):
    """Represents a physical bin stocktake (count session) for a specific storage bin (v8.6.0)."""

    __tablename__ = "inv_stocktakes"

    id = db.Column(db.Integer, primary_key=True)
    bin_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_bins.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(16), nullable=False, default="OPEN", index=True)  # OPEN, COMPLETED, CANCELLED
    note = db.Column(db.String(255), nullable=True)
    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )
    completed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    bin = db.relationship("InventoryBin")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    lines = db.relationship(
        "InventoryStocktakeLine",
        back_populates="stocktake",
        cascade="all, delete-orphan",
        order_by="InventoryStocktakeLine.id.asc()",
    )

    def __repr__(self) -> str:
        return f"<InventoryStocktake #{self.id} bin_id={self.bin_id} status={self.status}>"


class InventoryStocktakeLine(db.Model):
    """Represents a counted item + expiration_date quantity recorded during a bin stocktake session (v9.6.0)."""

    __tablename__ = "inv_stocktake_lines"

    id = db.Column(db.Integer, primary_key=True)
    stocktake_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_stocktakes.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    item_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    expiration_date = db.Column(db.Date, nullable=True, index=True)
    counted_quantity = db.Column(db.Numeric(10, 2), nullable=False, default=0.00)
    note = db.Column(db.String(255), nullable=True)
    updated_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    stocktake = db.relationship("InventoryStocktake", back_populates="lines")
    item = db.relationship("InventoryItem")

    def __repr__(self) -> str:
        return f"<InventoryStocktakeLine stocktake_id={self.stocktake_id} item_id={self.item_id} exp={self.expiration_date} counted={self.counted_quantity}>"
