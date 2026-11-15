"""Models for Currencies, Countries, Stores, Store Category Routing, and Shopping Lists (v3.1.0)."""
from datetime import datetime, timezone
from app.extensions import db

# Many-to-Many association tables with GlobalTag (core_tags)
store_tags = db.Table(
    "core_store_tags",
    db.Column("store_id", db.Integer, db.ForeignKey("core_stores.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("core_tags.id", ondelete="CASCADE"), primary_key=True),
)

shopping_list_tags = db.Table(
    "shop_list_tags",
    db.Column("list_id", db.Integer, db.ForeignKey("shop_lists.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("core_tags.id", ondelete="CASCADE"), primary_key=True),
)

shopping_item_tags = db.Table(
    "shop_item_tags",
    db.Column("list_item_id", db.Integer, db.ForeignKey("shop_list_items.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("core_tags.id", ondelete="CASCADE"), primary_key=True),
)


class Currency(db.Model):
    """Represents an ISO 4217 currency in core_currencies."""

    __tablename__ = "core_currencies"

    code = db.Column(db.String(3), primary_key=True)  # e.g. 'HUF', 'RON', 'EUR'
    name = db.Column(db.String(64), nullable=False)
    symbol = db.Column(db.String(8), nullable=False)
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

    created_by = db.relationship("User", foreign_keys=[created_by_id])

    def __repr__(self) -> str:
        return f"<Currency {self.code} ({self.symbol})>"


class Country(db.Model):
    """Represents an ISO 3166-1 alpha-2 country in core_countries."""

    __tablename__ = "core_countries"

    code = db.Column(db.String(2), primary_key=True)  # e.g. 'HU', 'RO', 'AT'
    name = db.Column(db.String(100), unique=True, nullable=False)
    default_currency_code = db.Column(
        db.String(3),
        db.ForeignKey("core_currencies.code", ondelete="SET NULL"),
        nullable=True,
    )
    flag_emoji = db.Column(db.String(16), nullable=True)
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

    default_currency = db.relationship("Currency")
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    def __repr__(self) -> str:
        return f"<Country {self.code} ({self.name})>"


class Store(db.Model):
    """Represents a physical or online store linked to a country and currency."""

    __tablename__ = "core_stores"

    id = db.Column(db.Integer, primary_key=True)
    code = db.Column(db.String(32), unique=True, nullable=False, index=True)
    name = db.Column(db.String(120), nullable=False)
    country_code = db.Column(
        db.String(2),
        db.ForeignKey("core_countries.code", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    currency_code = db.Column(
        db.String(3),
        db.ForeignKey("core_currencies.code", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    city_or_address = db.Column(db.String(255), nullable=True)
    color_code = db.Column(db.String(32), nullable=False, default="#0d6efd")
    icon_class = db.Column(db.String(64), nullable=False, default="bi-shop")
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

    country = db.relationship("Country")
    currency = db.relationship("Currency")
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    store_categories = db.relationship(
        "StoreCategory",
        back_populates="store",
        cascade="all, delete-orphan",
        order_by="StoreCategory.aisle_order.asc()",
    )
    tags = db.relationship(
        "GlobalTag",
        secondary=store_tags,
        lazy="subquery",
        backref=db.backref("stores", lazy=True),
    )

    def __repr__(self) -> str:
        return f"<Store {self.code} ({self.country_code}/{self.currency_code})>"


class StoreCategory(db.Model):
    """Maps an InventoryCategory to a Store with a customizable walk-through aisle_order."""

    __tablename__ = "shop_store_categories"
    __table_args__ = (
        db.UniqueConstraint("store_id", "category_id", name="uq_shop_store_category"),
    )

    id = db.Column(db.Integer, primary_key=True)
    store_id = db.Column(
        db.Integer,
        db.ForeignKey("core_stores.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_categories.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    aisle_order = db.Column(db.Integer, nullable=False, default=100, index=True)
    aisle_label = db.Column(db.String(64), nullable=True)

    store = db.relationship("Store", back_populates="store_categories")
    category = db.relationship("InventoryCategory")

    def __repr__(self) -> str:
        return f"<StoreCategory store={self.store_id} cat={self.category_id} order={self.aisle_order}>"


class ShoppingList(db.Model):
    """Represents a named shopping list."""

    __tablename__ = "shop_lists"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    default_store_id = db.Column(
        db.Integer,
        db.ForeignKey("core_stores.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status = db.Column(db.String(20), nullable=False, default="ACTIVE", index=True)  # ACTIVE, ARCHIVED
    created_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    default_store = db.relationship("Store")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    items = db.relationship(
        "ShoppingListItem",
        back_populates="shopping_list",
        cascade="all, delete-orphan",
    )
    tags = db.relationship(
        "GlobalTag",
        secondary=shopping_list_tags,
        lazy="subquery",
        backref=db.backref("shopping_lists", lazy=True),
    )

    def __repr__(self) -> str:
        return f"<ShoppingList #{self.id} {self.name} ({self.status})>"


class ShoppingListItem(db.Model):
    """Represents an individual line item on a shopping list referencing the unified Master Catalog (inv_items)."""

    __tablename__ = "shop_list_items"

    id = db.Column(db.Integer, primary_key=True)
    list_id = db.Column(
        db.Integer,
        db.ForeignKey("shop_lists.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    item_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    planned_quantity = db.Column(db.Numeric(12, 3), nullable=False, default=1.000)
    purchased_quantity = db.Column(db.Numeric(12, 3), nullable=True)
    unit_price = db.Column(db.Numeric(12, 2), nullable=True)
    preferred_store_id = db.Column(
        db.Integer,
        db.ForeignKey("core_stores.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    status = db.Column(db.String(20), nullable=False, default="NEEDED", index=True)  # NEEDED, IN_CART, PURCHASED
    note = db.Column(db.String(255), nullable=True)
    added_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    checked_at = db.Column(db.DateTime(timezone=True), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    shopping_list = db.relationship("ShoppingList", back_populates="items")
    item = db.relationship("InventoryItem")
    preferred_store = db.relationship("Store")
    added_by = db.relationship("User", foreign_keys=[added_by_id])
    tags = db.relationship(
        "GlobalTag",
        secondary=shopping_item_tags,
        lazy="subquery",
        backref=db.backref("shopping_list_items", lazy=True),
    )

    def __repr__(self) -> str:
        return f"<ShoppingListItem #{self.id} item={self.item_id} qty={self.planned_quantity} ({self.status})>"
