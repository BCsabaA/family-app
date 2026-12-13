"""Models for Pénzügyi Kategóriák, Zsebek, Partnerek, Havi Keretek, Tranzakciók és Felosztások (v4.2.0)."""
from datetime import date, datetime, timezone
from app.extensions import db


class FinanceCategory(db.Model):
    """Represents a financial budget category (Expense, Income, Saving), optionally linked to an inventory category."""

    __tablename__ = "fin_categories"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    type = db.Column(db.String(20), nullable=False, default="EXPENSE")  # 'EXPENSE', 'INCOME', 'SAVING'
    inv_category_id = db.Column(
        db.Integer,
        db.ForeignKey("inv_categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    color_code = db.Column(db.String(32), nullable=False, default="#0d6efd")
    icon_class = db.Column(db.String(64), nullable=False, default="bi-tag-fill")
    sort_order = db.Column(db.Integer, nullable=False, default=100)
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_pending_review = db.Column(db.Boolean, nullable=False, default=False, index=True)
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

    inv_category = db.relationship("InventoryCategory")
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    def __repr__(self) -> str:
        return f"<FinanceCategory {self.name} ({self.type})>"


class Wallet(db.Model):
    """Represents a financial pocket/wallet with a specific currency and budget inclusion flag."""

    __tablename__ = "fin_wallets"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    owner_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    currency_code = db.Column(
        db.String(3),
        db.ForeignKey("core_currencies.code", ondelete="RESTRICT"),
        nullable=False,
    )
    initial_balance = db.Column(db.Numeric(14, 2), nullable=False, default=0.00)
    color_code = db.Column(db.String(32), nullable=False, default="#198754")
    icon_class = db.Column(db.String(64), nullable=False, default="bi-wallet2")
    is_budget_included = db.Column(db.Boolean, nullable=False, default=True)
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

    owner = db.relationship("User", foreign_keys=[owner_id])
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    currency = db.relationship("Currency")

    def __repr__(self) -> str:
        return f"<Wallet {self.name} ({self.currency_code}, budget={self.is_budget_included})>"


class Payee(db.Model):
    """Represents a transaction partner/merchant/employer/utility provider."""

    __tablename__ = "fin_payees"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    category_type = db.Column(db.String(20), nullable=False, default="MERCHANT")  # MERCHANT, EMPLOYER, FINANCIAL, UTILITY, OTHER
    store_id = db.Column(
        db.Integer,
        db.ForeignKey("core_stores.id", ondelete="SET NULL"),
        nullable=True,
    )
    default_category_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    is_active = db.Column(db.Boolean, nullable=False, default=True)
    is_pending_review = db.Column(db.Boolean, nullable=False, default=False, index=True)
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

    store = db.relationship("Store")
    default_category = db.relationship("FinanceCategory")
    created_by = db.relationship("User", foreign_keys=[created_by_id])
    aliases = db.relationship(
        "PayeeAlias",
        back_populates="payee",
        cascade="all, delete-orphan",
        order_by="PayeeAlias.alias_name.asc()",
    )

    def __repr__(self) -> str:
        return f"<Payee {self.name} ({self.category_type})>"


class MonthlyBudget(db.Model):
    """Represents a monthly budget header (e.g. '2026-11')."""

    __tablename__ = "fin_monthly_budgets"

    id = db.Column(db.Integer, primary_key=True)
    year_month = db.Column(db.String(7), unique=True, nullable=False, index=True)  # 'YYYY-MM'
    notes = db.Column(db.String(255), nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    lines = db.relationship(
        "BudgetLine",
        back_populates="budget",
        cascade="all, delete-orphan",
    )

    def __repr__(self) -> str:
        return f"<MonthlyBudget {self.year_month}>"


class BudgetLine(db.Model):
    """Represents a planned budget amount for a specific category in a given month."""

    __tablename__ = "fin_budget_lines"
    __table_args__ = (
        db.UniqueConstraint("budget_id", "category_id", name="uq_budget_category"),
    )

    id = db.Column(db.Integer, primary_key=True)
    budget_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_monthly_budgets.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    planned_amount = db.Column(db.Numeric(14, 2), nullable=False, default=0.00)

    budget = db.relationship("MonthlyBudget", back_populates="lines")
    category = db.relationship("FinanceCategory")

    def __repr__(self) -> str:
        return f"<BudgetLine budget={self.budget_id} cat={self.category_id} planned={self.planned_amount}>"


# Many-to-Many association table for Transactions and GlobalTags (core_tags)
transaction_tags = db.Table(
    "fin_transaction_tags",
    db.Column("transaction_id", db.Integer, db.ForeignKey("fin_transactions.id", ondelete="CASCADE"), primary_key=True),
    db.Column("tag_id", db.Integer, db.ForeignKey("core_tags.id", ondelete="CASCADE"), primary_key=True),
)


class Transaction(db.Model):
    """Represents a financial transaction (Expense, Income, Transfer) with optional splitting."""

    __tablename__ = "fin_transactions"

    id = db.Column(db.Integer, primary_key=True)
    transaction_type = db.Column(db.String(20), nullable=False, index=True)  # 'EXPENSE', 'INCOME', 'TRANSFER'
    transaction_date = db.Column(db.Date, nullable=False, default=date.today, index=True)
    source_wallet_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_wallets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    target_wallet_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_wallets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    payee_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_payees.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    total_amount = db.Column(db.Numeric(14, 2), nullable=False)
    currency_code = db.Column(
        db.String(3),
        db.ForeignKey("core_currencies.code", ondelete="RESTRICT"),
        nullable=False,
    )
    wallet_amount = db.Column(db.Numeric(14, 2), nullable=True)  # If pocket currency differs
    exchange_rate = db.Column(db.Numeric(12, 6), nullable=True)
    description = db.Column(db.String(255), nullable=True)
    is_split = db.Column(db.Boolean, nullable=False, default=False)
    is_pending_review = db.Column(db.Boolean, nullable=False, default=False)  # Quick-entry flag
    import_batch_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_bank_import_batches.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reconciled_batch_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_bank_import_batches.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    reconciled_at = db.Column(db.DateTime(timezone=True), nullable=True)

    external_ref = db.Column(db.String(128), nullable=True, index=True)
    user_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL"),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    source_wallet = db.relationship("Wallet", foreign_keys=[source_wallet_id])
    target_wallet = db.relationship("Wallet", foreign_keys=[target_wallet_id])
    payee = db.relationship("Payee")
    currency = db.relationship("Currency")
    user = db.relationship("User", foreign_keys=[user_id])
    splits = db.relationship(
        "TransactionSplit",
        back_populates="transaction",
        cascade="all, delete-orphan",
    )
    tags = db.relationship(
        "GlobalTag",
        secondary=transaction_tags,
        lazy="subquery",
        backref=db.backref("transactions", lazy=True),
    )
    import_batch = db.relationship(
        "BankImportBatch",
        foreign_keys=[import_batch_id],
        back_populates="transactions",
    )
    reconciled_batch = db.relationship(
        "BankImportBatch",
        foreign_keys=[reconciled_batch_id],
        back_populates="reconciled_transactions",
    )

    def __repr__(self) -> str:
        return f"<Transaction #{self.id} {self.transaction_type} {self.total_amount} {self.currency_code}>"


class TransactionSplit(db.Model):
    """Represents an individual budget category allocation line for a transaction."""

    __tablename__ = "fin_transaction_splits"

    id = db.Column(db.Integer, primary_key=True)
    transaction_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_transactions.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    category_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_categories.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount = db.Column(db.Numeric(14, 2), nullable=False)
    description = db.Column(db.String(255), nullable=True)

    transaction = db.relationship("Transaction", back_populates="splits")
    category = db.relationship("FinanceCategory")

    def __repr__(self) -> str:
        return f"<TransactionSplit txn={self.transaction_id} cat={self.category_id} amt={self.amount}>"


class RecurringTransaction(db.Model):
    """Represents a recurring transaction template (fixed or estimated amount)."""

    __tablename__ = "fin_recurring_transactions"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(120), nullable=False)
    transaction_type = db.Column(db.String(20), nullable=False)  # 'EXPENSE', 'INCOME', 'TRANSFER'
    source_wallet_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_wallets.id", ondelete="SET NULL"),
        nullable=True,
    )
    target_wallet_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_wallets.id", ondelete="SET NULL"),
        nullable=True,
    )
    payee_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_payees.id", ondelete="SET NULL"),
        nullable=True,
    )
    category_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_categories.id", ondelete="SET NULL"),
        nullable=True,
    )
    estimated_amount = db.Column(db.Numeric(14, 2), nullable=False)
    currency_code = db.Column(
        db.String(3),
        db.ForeignKey("core_currencies.code", ondelete="RESTRICT"),
        nullable=False,
    )
    is_fixed_amount = db.Column(db.Boolean, nullable=False, default=True)
    recurrence_rule = db.Column(db.String(32), nullable=False, default="MONTHLY")  # MONTHLY, WEEKLY, YEARLY
    day_of_month = db.Column(db.Integer, nullable=False, default=1)
    last_generated_date = db.Column(db.Date, nullable=True)
    is_active = db.Column(db.Boolean, nullable=False, default=True)

    source_wallet = db.relationship("Wallet", foreign_keys=[source_wallet_id])
    target_wallet = db.relationship("Wallet", foreign_keys=[target_wallet_id])
    payee = db.relationship("Payee")
    category = db.relationship("FinanceCategory")
    currency = db.relationship("Currency")

    def __repr__(self) -> str:
        return f"<RecurringTransaction {self.title} ({self.estimated_amount} {self.currency_code})>"

class BankImportProfile(db.Model):
    """Saved reusable column-mapping profile for CSV/XLSX bank exports (e.g. OTP, Revolut — v10.5.0)."""

    __tablename__ = "fin_bank_import_profiles"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), unique=True, nullable=False)
    default_wallet_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_wallets.id", ondelete="SET NULL"),
        nullable=True,
    )
    # 'auto', 'utf-8-sig', 'cp1250', 'latin-1'
    file_encoding = db.Column(db.String(32), nullable=False, default="auto")
    # 'auto', ';', ',', '\t'
    csv_delimiter = db.Column(db.String(8), nullable=False, default="auto")
    skip_rows = db.Column(db.Integer, nullable=False, default=0)
    sheet_name = db.Column(db.String(120), nullable=True)
    # 'auto' or strptime pattern (e.g. '%Y.%m.%d')
    date_format = db.Column(db.String(32), nullable=False, default="auto")
    # 'signed' (negative=expense, positive=income) | 'debit_credit' (separate columns)
    amount_mode = db.Column(db.String(20), nullable=False, default="signed")
    invert_sign = db.Column(db.Boolean, nullable=False, default=False)
    match_window_days = db.Column(db.Integer, nullable=False, default=4)

    # JSON dict mapping logical fields -> exact header name in file
    column_mapping_json = db.Column(db.Text, nullable=False, default="{}")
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

    default_wallet = db.relationship("Wallet", foreign_keys=[default_wallet_id])
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    def __repr__(self) -> str:
        return f"<BankImportProfile {self.name} ({self.amount_mode})>"


class BankImportBatch(db.Model):
    """Audit log entry for a completed bank statement import (supports 1-click rollback — v10.5.0)."""

    __tablename__ = "fin_bank_import_batches"

    id = db.Column(db.Integer, primary_key=True)
    batch_name = db.Column(db.String(160), nullable=False, index=True)
    profile_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_bank_import_profiles.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    wallet_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_wallets.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    original_filename = db.Column(db.String(255), nullable=False)
    period_from = db.Column(db.Date, nullable=True)
    period_to = db.Column(db.Date, nullable=True)
    rows_total = db.Column(db.Integer, nullable=False, default=0)
    rows_imported = db.Column(db.Integer, nullable=False, default=0)
    rows_reconciled = db.Column(db.Integer, nullable=False, default=0)

    rows_skipped_duplicate = db.Column(db.Integer, nullable=False, default=0)
    rows_skipped_error = db.Column(db.Integer, nullable=False, default=0)
    new_payees_count = db.Column(db.Integer, nullable=False, default=0)
    new_categories_count = db.Column(db.Integer, nullable=False, default=0)
    imported_by_id = db.Column(
        db.Integer,
        db.ForeignKey("core_users.id", ondelete="SET NULL", use_alter=True),
        nullable=True,
    )
    created_at = db.Column(
        db.DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
        index=True,
    )

    profile = db.relationship("BankImportProfile", foreign_keys=[profile_id])
    wallet = db.relationship("Wallet", foreign_keys=[wallet_id])
    imported_by = db.relationship("User", foreign_keys=[imported_by_id])
    transactions = db.relationship(
        "Transaction",
        foreign_keys="Transaction.import_batch_id",
        back_populates="import_batch",
    )
    reconciled_transactions = db.relationship(
        "Transaction",
        foreign_keys="Transaction.reconciled_batch_id",
        back_populates="reconciled_batch",
    )

    def __repr__(self) -> str:
        return f"<BankImportBatch #{self.id} {self.batch_name} ({self.rows_imported} imported)>"

class PayeeAlias(db.Model):
    """Maps raw bank-statement merchant names (e.g. 'LIDL 1042 BUDAPEST') to a canonical Payee (v10.6.0)."""

    __tablename__ = "fin_payee_aliases"

    id = db.Column(db.Integer, primary_key=True)
    alias_name = db.Column(db.String(160), nullable=False)
    normalized_alias = db.Column(db.String(160), unique=True, nullable=False, index=True)
    payee_id = db.Column(
        db.Integer,
        db.ForeignKey("fin_payees.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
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

    payee = db.relationship("Payee", back_populates="aliases")
    created_by = db.relationship("User", foreign_keys=[created_by_id])

    def __repr__(self) -> str:
        return f"<PayeeAlias '{self.alias_name}' -> payee_id={self.payee_id}>"
