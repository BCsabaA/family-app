Inventory Module Specification (v2.0.0)

1. Overview & Objectives

The inventory module (inv_) is the first functional application added to family-app in v2.0.0. It provides a robust, multi-location, multi-bin, batch-tracked warehouse management system tailored for home and family asset control. It shares the central PostgreSQL database and enforces per-user RBAC permissions (READ or WRITE).


2. Database Schema (inv_ tables)

2.1. inv_locations (Storage Locations / Rooms)

Represents physical rooms or major areas (e.g., Garage, Pantry, Kitchen Fridge).


id (PK, Integer)

code (String(32), Unique, Not Null) — e.g., 'GAR', 'PNT'

name (String(100), Unique, Not Null) — e.g., 'Garage', 'Pantry'

description (String(255), Nullable)

icon_class (String(64), Default: 'bi-house-door')

sort_order (Integer, Default: 100)

is_active (Boolean, Default: True, Not Null)

2.2. inv_bins (Storage Bins / Shelves within Locations)

Represents specific storage spots inside locations (e.g., Salgó polc, Top Shelf).


id (PK, Integer)

location_id (FK -> inv_locations.id, On Delete Cascade, Not Null, Index)

name (String(100), Not Null) — e.g., 'Salgó polc'

description (String(255), Nullable)

sort_order (Integer, Default: 100)

is_active (Boolean, Default: True, Not Null)

Unique Constraint: (location_id, name) (allows identical bin names across different locations).

2.3. inv_categories (Item Categories)

id (PK, Integer)

name (String(100), Unique, Not Null)

color_code (String(32), Default: '#0d6efd', Not Null)

sort_order (Integer, Default: 100)

2.4. inv_units (Units of Measure)

id (PK, Integer)

code (String(16), Unique, Not Null) — e.g., 'pcs', 'kg', 'l'

name (String(64), Not Null) — e.g., 'Pieces', 'Kilograms'

allow_decimals (Boolean, Default: False, Not Null)

2.5. inv_items (Item Master Data / Catalog)

id (PK, Integer)

sku / barcode (String(64), Unique, Nullable, Index)

name (String(150), Not Null, Index)

category_id (FK -> inv_categories.id, On Delete Set Null, Nullable, Index)

unit_id (FK -> inv_units.id, On Delete Restrict, Not Null)

default_bin_id (FK -> inv_bins.id, On Delete Set Null, Nullable)

min_quantity (Numeric(10, 2), Default: 0.00, Not Null) — Reorder alert threshold (on total stock)

notes (String(500), Nullable)

is_active (Boolean, Default: True, Not Null)

created_at (DateTime(timezone=True), Not Null)

2.6. inv_batches (Active Stock Quants per Bin)

Tracks active batches with quantities and expiration dates across bins.


id (PK, Integer)

item_id (FK -> inv_items.id, On Delete Cascade, Not Null, Index)

bin_id (FK -> inv_bins.id, On Delete Restrict, Not Null, Index)

batch_code (String(64), Nullable, Index)

expiration_date (Date, Nullable, Index)

quantity (Numeric(10, 2), Not Null, Default: 0.00)

unit_cost (Numeric(10, 2), Nullable)

received_at (DateTime(timezone=True), Not Null)

updated_at (DateTime(timezone=True), Not Null)

2.7. inv_transactions (Stock Movement Audit Log)

id (PK, Integer)

item_id (FK -> inv_items.id, On Delete Cascade, Not Null, Index)

batch_id (FK -> inv_batches.id, On Delete Set Null, Nullable, Index)

from_bin_id (FK -> inv_bins.id, On Delete Set Null, Nullable)

to_bin_id (FK -> inv_bins.id, On Delete Set Null, Nullable)

user_id (FK -> core_users.id, On Delete Set Null, Nullable, Index)

movement_type (String(16), Not Null) — 'RECEIPT', 'ISSUE', 'TRANSFER', 'ADJUST', 'SCRAP'

quantity (Numeric(10, 2), Not Null)

note (String(255), Nullable)

created_at (DateTime(timezone=True), Not Null, Index)

