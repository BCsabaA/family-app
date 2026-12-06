"""Inventory models package (locations, bins, categories, units, items, alt units, barcodes, batches, transactions, stocktakes)."""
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
    """Represents a unit of measure (e.g., pcs, kg, l, pack)."""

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
    """Represents master catalog data for an item (base unit stored on unit_id)."""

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
    alt_units = db.relationship(
        "InventoryItemUnit",
        back_populates="item",
        cascade="all, delete-orphan",
        order_by="InventoryItemUnit.conversion_factor.asc()",
    )
    barcodes = db.relationship(
        "InventoryItemBarcode",
        back_populates="item",
        cascade="all, delete-orphan",
        order_by="InventoryItemBarcode.is_primary.desc(), InventoryItemBarcode.id.asc()",
    )

    @property
    def primary_barcode(self) -> str | None:
        """Return the primary barcode string if defined, else the first barcode or legacy SKU."""
        for bc in self.barcodes:
            if bc.is_primary:
                return bc.barcode
        if self.barcodes:
            return self.barcodes[0].barcode
        return self.sku

    @property
    def default_receive_unit_id(self) -> int:
        """Return the default unit ID for receiving/counting (alt unit if marked, else base unit)."""
        for au in self.alt_units:
            if au.is_default_receive:
                return au.unit_id
        return self.unit_id

    def __repr__(self) -> str:
        return f"<InventoryItem {self.name} (sku={self.sku})>"


class InventoryItemUnit(db.Model):
    """Alternative unit of measure with conversion factor to the item's base unit (v10.3.0)."""

    __tablename__ = "inv_item_units"
    __table_args__ = (
        db.UniqueConstraint("item_id", "unit_id", name="uq_inv_item_units_item_unit"),
    )

    id = db.Column(db.Integer, primary_key=True)
    item_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    unit_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_units.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    # 1 of this unit = conversion_factor * item.unit (e.g. 1 pack = 6 bottles -> 6.0000)
    conversion_factor = db.Column(db.Numeric(12, 4), nullable=False, default=1.0000)
    is_default_receive = db.Column(db.Boolean, nullable=False, default=False)
    is_default_display = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    item = db.relationship("InventoryItem", back_populates="alt_units")
    unit = db.relationship("InventoryUnit")

    def __repr__(self) -> str:
        return f"<InventoryItemUnit item_id={self.item_id} unit_id={self.unit_id} x{self.conversion_factor}>"


class InventoryItemBarcode(db.Model):
    """Multiple EAN/UPC barcodes per catalog item, optionally tied to a specific unit (v10.3.0)."""

    __tablename__ = "inv_item_barcodes"

    id = db.Column(db.Integer, primary_key=True)
    barcode = db.Column(db.String(64), unique=True, nullable=False, index=True)
    item_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    unit_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_units.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    label = db.Column(db.String(120), nullable=True)
    is_primary = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    item = db.relationship("InventoryItem", back_populates="barcodes")
    unit = db.relationship("InventoryUnit")

    def __repr__(self) -> str:
        return f"<InventoryItemBarcode {self.barcode} item_id={self.item_id}>"


class InventoryBatch(db.Model):
    """Represents an active stock quant/batch in a specific bin (always stored in base unit)."""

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
    is_opened = db.Column(db.Boolean, nullable=False, default=False, index=True)
    opened_at = db.Column(db.DateTime(timezone=True), nullable=True)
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
        return f"<InventoryBatch item_id={self.item_id} bin_id={self.bin_id} opened={self.is_opened} qty={self.quantity}>"


class InventoryTransaction(db.Model):
    """Audit log for all inventory movements (RECEIPT, ISSUE, TRANSFER, ADJUST, SCRAP, OPEN)."""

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
    """Represents a physical bin stocktake (count session) for a specific storage bin."""

    __tablename__ = "inv_stocktakes"

    id = db.Column(db.Integer, primary_key=True)
    bin_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_bins.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    status = db.Column(db.String(16), nullable=False, default="OPEN", index=True)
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
    """Represents a counted (item, expiration_date, is_opened) quantity in base units (v10.3.0)."""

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
    is_opened = db.Column(db.Boolean, nullable=False, default=False, index=True)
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
        return f"<InventoryStocktakeLine stocktake_id={self.stocktake_id} item_id={self.item_id} exp={self.expiration_date} opened={self.is_opened} counted={self.counted_quantity}>"
