"""Idempotent schema upgrade for purchase compliance and batch inventory.

This adds data fields only. It does not certify tax rates, create legal invoices,
or replace supplier tax documents. Rates must be verified against source invoices
and applicable GST classification before operational use.
"""
import sqlite3


_COLUMNS = {
    "suppliers": {
        "gstin": "TEXT NOT NULL DEFAULT ''",
        "state_code": "TEXT NOT NULL DEFAULT ''",
        "drug_license_no": "TEXT NOT NULL DEFAULT ''",
    },
    "medicines": {
        "hsn_code": "TEXT NOT NULL DEFAULT ''",
        "gst_rate": "REAL NOT NULL DEFAULT 0 CHECK(gst_rate >= 0)",
        "manufacturer": "TEXT NOT NULL DEFAULT ''",
        "pack_size": "TEXT NOT NULL DEFAULT ''",
        "unit_name": "TEXT NOT NULL DEFAULT 'unit'",
    },
    "purchases": {
        "supplier_gstin_snapshot": "TEXT NOT NULL DEFAULT ''",
        "supplier_state_code": "TEXT NOT NULL DEFAULT ''",
        "place_of_supply_state_code": "TEXT NOT NULL DEFAULT ''",
        "taxable_total": "REAL NOT NULL DEFAULT 0 CHECK(taxable_total >= 0)",
        "cgst_total": "REAL NOT NULL DEFAULT 0 CHECK(cgst_total >= 0)",
        "sgst_total": "REAL NOT NULL DEFAULT 0 CHECK(sgst_total >= 0)",
        "igst_total": "REAL NOT NULL DEFAULT 0 CHECK(igst_total >= 0)",
        "round_off": "REAL NOT NULL DEFAULT 0",
        "invoice_kind": "TEXT NOT NULL DEFAULT 'PURCHASE'",
        "source_document_ref": "TEXT NOT NULL DEFAULT ''",
    },
    "purchase_items": {
        "hsn_code": "TEXT NOT NULL DEFAULT ''",
        "gst_rate": "REAL NOT NULL DEFAULT 0 CHECK(gst_rate >= 0)",
        "taxable_value": "REAL NOT NULL DEFAULT 0 CHECK(taxable_value >= 0)",
        "cgst_amount": "REAL NOT NULL DEFAULT 0 CHECK(cgst_amount >= 0)",
        "sgst_amount": "REAL NOT NULL DEFAULT 0 CHECK(sgst_amount >= 0)",
        "igst_amount": "REAL NOT NULL DEFAULT 0 CHECK(igst_amount >= 0)",
        "discount_amount": "REAL NOT NULL DEFAULT 0 CHECK(discount_amount >= 0)",
        "pack_quantity": "INTEGER NOT NULL DEFAULT 1 CHECK(pack_quantity > 0)",
        "unit_name": "TEXT NOT NULL DEFAULT 'unit'",
    },
}


def migrate_purchase_compliance(db):
    """Add purchase, supplier and batch-level tax/document fields once."""
    if not isinstance(db, sqlite3.Connection):
        raise TypeError("Expected an open sqlite3.Connection")

    try:
        for table, columns in _COLUMNS.items():
            existing = {
                row[1] for row in db.execute(f"PRAGMA table_info({table})").fetchall()
            }
            if not existing:
                raise RuntimeError(f"Required base table is missing: {table}")
            for name, declaration in columns.items():
                if name not in existing:
                    db.execute(
                        f"ALTER TABLE {table} ADD COLUMN {name} {declaration}"
                    )

        db.execute("""
            CREATE TABLE IF NOT EXISTS purchase_document_audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                purchase_id INTEGER NOT NULL,
                event_type TEXT NOT NULL,
                event_note TEXT NOT NULL DEFAULT '',
                actor_user_id INTEGER,
                event_time TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY(purchase_id) REFERENCES purchases(id)
            )
        """)
        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_purchase_document_audit_invoice
            ON purchase_document_audit(purchase_id, event_time)
        """)
        db.execute("""
            CREATE INDEX IF NOT EXISTS idx_purchase_item_hsn
            ON purchase_items(hsn_code)
        """)
        db.commit()
    except Exception:
        db.rollback()
        raise
