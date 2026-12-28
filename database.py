import os
import sqlite3

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'aynova.db')

def get_db():
    db = sqlite3.connect(DB_PATH)
    db.execute('PRAGMA foreign_keys = ON')
    return db

def create_tables():
    db = get_db()
    cursor = db.cursor()

    cursor.execute("""
    CREATE TABLE IF NOT EXISTS medicines (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        generic_name TEXT,
        company TEXT,
        batch_no TEXT,
        purchase_price REAL,
        mrp REAL,
        quantity INTEGER DEFAULT 0,
        expiry_date TEXT,
        rack_no TEXT
    )
    """)

    cursor.execute("""CREATE TABLE IF NOT EXISTS suppliers (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL, phone TEXT, address TEXT,
        opening_due REAL DEFAULT 0
    )""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS purchases (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        invoice_no TEXT NOT NULL,
        supplier_id INTEGER NOT NULL,
        purchase_date TEXT NOT NULL,
        subtotal REAL NOT NULL DEFAULT 0,
        discount REAL NOT NULL DEFAULT 0,
        tax REAL NOT NULL DEFAULT 0,
        grand_total REAL NOT NULL DEFAULT 0,
        paid REAL NOT NULL DEFAULT 0,
        notes TEXT,
        FOREIGN KEY(supplier_id) REFERENCES suppliers(id),
        UNIQUE(supplier_id, invoice_no)
    )""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS purchase_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        purchase_id INTEGER NOT NULL,
        medicine_id INTEGER NOT NULL,
        medicine_name TEXT NOT NULL,
        batch_no TEXT, expiry_date TEXT,
        quantity INTEGER NOT NULL,
        free_quantity INTEGER NOT NULL DEFAULT 0,
        purchase_rate REAL NOT NULL,
        mrp REAL DEFAULT 0,
        line_total REAL NOT NULL,
        FOREIGN KEY(purchase_id) REFERENCES purchases(id),
        FOREIGN KEY(medicine_id) REFERENCES medicines(id)
    )""")

    cursor.execute("""CREATE TABLE IF NOT EXISTS supplier_payments (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        supplier_id INTEGER NOT NULL,
        payment_date TEXT NOT NULL,
        amount REAL NOT NULL CHECK(amount > 0),
        payment_mode TEXT DEFAULT '', reference TEXT DEFAULT '', notes TEXT DEFAULT '',
        FOREIGN KEY(supplier_id) REFERENCES suppliers(id)
    )""")
    # V14: invoice-level supplier payment allocations.
    cursor.execute("""CREATE TABLE IF NOT EXISTS supplier_payment_allocations (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        payment_id INTEGER NOT NULL,
        purchase_id INTEGER NOT NULL,
        amount REAL NOT NULL CHECK(amount > 0),
        FOREIGN KEY(payment_id) REFERENCES supplier_payments(id),
        FOREIGN KEY(purchase_id) REFERENCES purchases(id),
        UNIQUE(payment_id, purchase_id)
    )""")
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_payment_allocation_purchase ON supplier_payment_allocations(purchase_id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_payment_supplier_date ON supplier_payments(supplier_id,payment_date)')

    # Migrate older databases from globally-unique invoice numbers to supplier-scoped uniqueness.
    cursor.execute("SELECT sql FROM sqlite_master WHERE type='table' AND name='purchases'")
    purchase_sql = (cursor.fetchone() or [''])[0] or ''
    if 'UNIQUE(SUPPLIER_ID, INVOICE_NO)' not in ' '.join(purchase_sql.upper().split()):
        db.commit()
        db.execute('PRAGMA foreign_keys = OFF')
        db.execute("""CREATE TABLE purchases_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT, invoice_no TEXT NOT NULL,
            supplier_id INTEGER NOT NULL, purchase_date TEXT NOT NULL,
            subtotal REAL NOT NULL DEFAULT 0, discount REAL NOT NULL DEFAULT 0,
            tax REAL NOT NULL DEFAULT 0, grand_total REAL NOT NULL DEFAULT 0,
            paid REAL NOT NULL DEFAULT 0, notes TEXT,
            FOREIGN KEY(supplier_id) REFERENCES suppliers(id),
            UNIQUE(supplier_id, invoice_no))""")
        db.execute("INSERT INTO purchases_new (id,invoice_no,supplier_id,purchase_date,subtotal,discount,tax,grand_total,paid,notes) SELECT id,invoice_no,supplier_id,purchase_date,subtotal,discount,tax,grand_total,paid,notes FROM purchases")
        db.execute('DROP TABLE purchases')
        db.execute('ALTER TABLE purchases_new RENAME TO purchases')
        db.execute('PRAGMA foreign_keys = ON')

    # V7: retain cancelled invoices for audit; never physically delete purchase history.
    purchase_columns = {row[1] for row in cursor.execute('PRAGMA table_info(purchases)').fetchall()}
    if 'status' not in purchase_columns:
        cursor.execute("ALTER TABLE purchases ADD COLUMN status TEXT NOT NULL DEFAULT 'ACTIVE'")

    # V8 purchase return audit tables
    cursor.execute('''CREATE TABLE IF NOT EXISTS purchase_returns (
        id INTEGER PRIMARY KEY AUTOINCREMENT, purchase_id INTEGER NOT NULL,
        supplier_id INTEGER NOT NULL, return_date TEXT NOT NULL,
        credit_total REAL NOT NULL DEFAULT 0, reason TEXT DEFAULT '',
        status TEXT NOT NULL DEFAULT 'ACTIVE',
        FOREIGN KEY(purchase_id) REFERENCES purchases(id),
        FOREIGN KEY(supplier_id) REFERENCES suppliers(id))''')
    cursor.execute('''CREATE TABLE IF NOT EXISTS purchase_return_items (
        id INTEGER PRIMARY KEY AUTOINCREMENT, return_id INTEGER NOT NULL,
        purchase_item_id INTEGER NOT NULL, medicine_id INTEGER NOT NULL,
        medicine_name TEXT NOT NULL, batch_no TEXT DEFAULT '',
        quantity INTEGER NOT NULL CHECK(quantity > 0), return_rate REAL NOT NULL DEFAULT 0,
        line_total REAL NOT NULL DEFAULT 0,
        free_quantity INTEGER NOT NULL DEFAULT 0 CHECK(free_quantity >= 0),
        FOREIGN KEY(return_id) REFERENCES purchase_returns(id),
        FOREIGN KEY(purchase_item_id) REFERENCES purchase_items(id),
        FOREIGN KEY(medicine_id) REFERENCES medicines(id))''')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_return_purchase ON purchase_returns(purchase_id,status)')
    return_item_columns = {row[1] for row in cursor.execute('PRAGMA table_info(purchase_return_items)').fetchall()}
    if 'free_quantity' not in return_item_columns:
        cursor.execute('ALTER TABLE purchase_return_items ADD COLUMN free_quantity INTEGER NOT NULL DEFAULT 0')

    # V10: allow a free-only return (paid quantity = 0).
    # Older V8/V9 schemas required quantity > 0, which rejected free-only returns.
    return_table_sql = (cursor.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='purchase_return_items'"
    ).fetchone() or [''])[0] or ''
    if 'CHECK(QUANTITY>0)' in ''.join(return_table_sql.upper().split()):
        db.commit()
        db.execute('PRAGMA foreign_keys = OFF')
        db.execute('BEGIN')
        db.execute('''CREATE TABLE purchase_return_items_v10 (
            id INTEGER PRIMARY KEY AUTOINCREMENT, return_id INTEGER NOT NULL,
            purchase_item_id INTEGER NOT NULL, medicine_id INTEGER NOT NULL,
            medicine_name TEXT NOT NULL, batch_no TEXT DEFAULT '',
            quantity INTEGER NOT NULL CHECK(quantity >= 0),
            return_rate REAL NOT NULL DEFAULT 0,
            line_total REAL NOT NULL DEFAULT 0,
            free_quantity INTEGER NOT NULL DEFAULT 0 CHECK(free_quantity >= 0),
            CHECK(quantity + free_quantity > 0),
            FOREIGN KEY(return_id) REFERENCES purchase_returns(id),
            FOREIGN KEY(purchase_item_id) REFERENCES purchase_items(id),
            FOREIGN KEY(medicine_id) REFERENCES medicines(id))''')
        db.execute('''INSERT INTO purchase_return_items_v10
            (id,return_id,purchase_item_id,medicine_id,medicine_name,batch_no,
             quantity,return_rate,line_total,free_quantity)
            SELECT id,return_id,purchase_item_id,medicine_id,medicine_name,batch_no,
                   quantity,return_rate,line_total,free_quantity
            FROM purchase_return_items''')
        db.execute('DROP TABLE purchase_return_items')
        db.execute('ALTER TABLE purchase_return_items_v10 RENAME TO purchase_return_items')
        db.commit()
        db.execute('PRAGMA foreign_keys = ON')
        cursor = db.cursor()

    cursor.execute('CREATE INDEX IF NOT EXISTS idx_return_item ON purchase_return_items(purchase_item_id)')

    cursor.execute('CREATE INDEX IF NOT EXISTS idx_purchase_supplier ON purchases(supplier_id, purchase_date)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_purchase_items_purchase ON purchase_items(purchase_id)')
    # V17: Sales and billing tables.
    cursor.execute("CREATE TABLE IF NOT EXISTS sales (id INTEGER PRIMARY KEY AUTOINCREMENT, sale_no TEXT NOT NULL UNIQUE, sale_date TEXT NOT NULL, customer_name TEXT NOT NULL DEFAULT 'Walk-in Customer', customer_phone TEXT DEFAULT '', subtotal REAL NOT NULL DEFAULT 0 CHECK(subtotal >= 0), discount REAL NOT NULL DEFAULT 0 CHECK(discount >= 0), grand_total REAL NOT NULL DEFAULT 0 CHECK(grand_total >= 0), paid REAL NOT NULL DEFAULT 0 CHECK(paid >= 0), payment_mode TEXT NOT NULL DEFAULT 'Cash', status TEXT NOT NULL DEFAULT 'COMPLETED')")
    cursor.execute("CREATE TABLE IF NOT EXISTS sale_items (id INTEGER PRIMARY KEY AUTOINCREMENT, sale_id INTEGER NOT NULL, medicine_id INTEGER NOT NULL, medicine_name TEXT NOT NULL, batch_no TEXT DEFAULT '', expiry_date TEXT DEFAULT '', quantity INTEGER NOT NULL CHECK(quantity > 0), sale_rate REAL NOT NULL CHECK(sale_rate >= 0), purchase_rate REAL NOT NULL DEFAULT 0, line_total REAL NOT NULL CHECK(line_total >= 0), FOREIGN KEY(sale_id) REFERENCES sales(id), FOREIGN KEY(medicine_id) REFERENCES medicines(id))")
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_date ON sales(sale_date,status)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_sale_items_sale ON sale_items(sale_id)')
    # V29: GST-ready distributor-style sales invoice fields.
    sale_cols = {r[1] for r in cursor.execute('PRAGMA table_info(sale_items)').fetchall()}
    for col, ddl in [('free_quantity', 'INTEGER NOT NULL DEFAULT 0'), ('mrp', 'REAL NOT NULL DEFAULT 0'), ('hsn_code', "TEXT NOT NULL DEFAULT ''"), ('gst_rate', 'REAL NOT NULL DEFAULT 0'), ('taxable_value', 'REAL NOT NULL DEFAULT 0'), ('sgst_amount', 'REAL NOT NULL DEFAULT 0'), ('cgst_amount', 'REAL NOT NULL DEFAULT 0')]:
        if col not in sale_cols:
            cursor.execute(f'ALTER TABLE sale_items ADD COLUMN {col} {ddl}')
    sale_head_cols = {r[1] for r in cursor.execute('PRAGMA table_info(sales)').fetchall()}
    for col, ddl in [('gst_total', 'REAL NOT NULL DEFAULT 0'), ('discount_percent', 'REAL NOT NULL DEFAULT 0')]:
        if col not in sale_head_cols:
            cursor.execute(f'ALTER TABLE sales ADD COLUMN {col} {ddl}')

    # V18: Sales returns and refunds. Returned medicines are quarantined, not auto-restocked.
    cursor.execute("CREATE TABLE IF NOT EXISTS sale_returns (id INTEGER PRIMARY KEY AUTOINCREMENT, return_no TEXT NOT NULL UNIQUE, sale_id INTEGER NOT NULL, return_date TEXT NOT NULL, reason TEXT NOT NULL DEFAULT '', refund_amount REAL NOT NULL DEFAULT 0 CHECK(refund_amount >= 0), refund_mode TEXT NOT NULL DEFAULT 'Cash', status TEXT NOT NULL DEFAULT 'COMPLETED', FOREIGN KEY(sale_id) REFERENCES sales(id))")
    cursor.execute("CREATE TABLE IF NOT EXISTS sale_return_items (id INTEGER PRIMARY KEY AUTOINCREMENT, return_id INTEGER NOT NULL, sale_item_id INTEGER NOT NULL, medicine_name TEXT NOT NULL, batch_no TEXT DEFAULT '', quantity INTEGER NOT NULL CHECK(quantity > 0), sale_rate REAL NOT NULL CHECK(sale_rate >= 0), refund_value REAL NOT NULL CHECK(refund_value >= 0), disposition TEXT NOT NULL DEFAULT 'QUARANTINE', FOREIGN KEY(return_id) REFERENCES sale_returns(id), FOREIGN KEY(sale_item_id) REFERENCES sale_items(id))")
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_sale_returns_sale ON sale_returns(sale_id, return_date)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_sale_return_items_item ON sale_return_items(sale_item_id)')
    # V19: Customer master and optional link from sales to registered customers.
    cursor.execute("CREATE TABLE IF NOT EXISTS customers (id INTEGER PRIMARY KEY AUTOINCREMENT, customer_code TEXT NOT NULL UNIQUE, name TEXT NOT NULL, phone TEXT NOT NULL DEFAULT '', email TEXT DEFAULT '', address TEXT DEFAULT '', notes TEXT DEFAULT '', opening_due REAL NOT NULL DEFAULT 0 CHECK(opening_due >= 0), is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)), created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
    sales_columns = {row[1] for row in cursor.execute("PRAGMA table_info(sales)").fetchall()}
    if 'customer_id' not in sales_columns:
        cursor.execute('ALTER TABLE sales ADD COLUMN customer_id INTEGER REFERENCES customers(id)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_customers_phone ON customers(phone)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_sales_customer ON sales(customer_id, sale_date)')
    # V20: customer collection audit trail; sale_id NULL means collection against opening balance.
    cursor.execute("""CREATE TABLE IF NOT EXISTS customer_collections (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        customer_id INTEGER NOT NULL,
        sale_id INTEGER,
        collection_date TEXT NOT NULL,
        amount REAL NOT NULL CHECK(amount > 0),
        payment_mode TEXT NOT NULL DEFAULT 'Cash',
        reference TEXT DEFAULT '', notes TEXT DEFAULT '',
        FOREIGN KEY(customer_id) REFERENCES customers(id),
        FOREIGN KEY(sale_id) REFERENCES sales(id)
    )""")
    # V31 compatibility: repair older customer tables before the due/collection pages query them.
    customer_columns = {row[1] for row in cursor.execute('PRAGMA table_info(customers)').fetchall()}
    customer_compat_columns = [
        ('customer_code', "TEXT NOT NULL DEFAULT ''"),
        ('name', "TEXT NOT NULL DEFAULT ''"),
        ('phone', "TEXT NOT NULL DEFAULT ''"),
        ('email', "TEXT DEFAULT ''"),
        ('address', "TEXT DEFAULT ''"),
        ('notes', "TEXT DEFAULT ''"),
        ('opening_due', "REAL NOT NULL DEFAULT 0"),
        ('is_active', "INTEGER NOT NULL DEFAULT 1"),
        ('created_at', "TEXT NOT NULL DEFAULT ''"),
    ]
    for column, ddl in customer_compat_columns:
        if column not in customer_columns:
            cursor.execute(f'ALTER TABLE customers ADD COLUMN {column} {ddl}')
    seen_customer_codes = set()
    for customer_id, current_code in cursor.execute(
            'SELECT id,customer_code FROM customers ORDER BY id').fetchall():
        code = (current_code or '').strip()
        if not code or code in seen_customer_codes:
            code = f'AYN-CUS-{customer_id:06d}'
            suffix = 1
            while code in seen_customer_codes:
                code = f'AYN-CUS-{customer_id:06d}-{suffix}'
                suffix += 1
            cursor.execute('UPDATE customers SET customer_code=? WHERE id=?', (code, customer_id))
        seen_customer_codes.add(code)
    cursor.execute('UPDATE customers SET created_at=CURRENT_TIMESTAMP WHERE created_at IS NULL OR TRIM(created_at)=\'\'')
    cursor.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_customers_code_unique ON customers(customer_code)')

    collection_columns = {row[1] for row in cursor.execute('PRAGMA table_info(customer_collections)').fetchall()}
    collection_compat_columns = [
        ('customer_id', 'INTEGER NOT NULL DEFAULT 0'),
        ('sale_id', 'INTEGER'),
        ('collection_date', "TEXT NOT NULL DEFAULT ''"),
        ('amount', 'REAL NOT NULL DEFAULT 0'),
        ('payment_mode', "TEXT NOT NULL DEFAULT 'Cash'"),
        ('reference', "TEXT DEFAULT ''"),
        ('notes', "TEXT DEFAULT ''"),
    ]
    for column, ddl in collection_compat_columns:
        if column not in collection_columns:
            cursor.execute(f'ALTER TABLE customer_collections ADD COLUMN {column} {ddl}')

    cursor.execute('CREATE INDEX IF NOT EXISTS idx_customer_collections_customer ON customer_collections(customer_id, collection_date)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_customer_collections_sale ON customer_collections(sale_id)')
    # V21: Expense management with audit-friendly voiding (no hard delete).
    cursor.execute("""CREATE TABLE IF NOT EXISTS expenses (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        expense_no TEXT NOT NULL UNIQUE,
        expense_date TEXT NOT NULL,
        category TEXT NOT NULL,
        description TEXT NOT NULL,
        amount REAL NOT NULL CHECK(amount > 0),
        payment_mode TEXT NOT NULL DEFAULT 'Cash',
        reference TEXT NOT NULL DEFAULT '',
        notes TEXT NOT NULL DEFAULT '',
        status TEXT NOT NULL DEFAULT 'ACTIVE' CHECK(status IN ('ACTIVE','VOID')),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    # V31 compatibility: older local databases may have a partial expenses table.
    expense_columns = {row[1] for row in cursor.execute('PRAGMA table_info(expenses)').fetchall()}
    expense_compat_columns = [
        ('expense_no', "TEXT NOT NULL DEFAULT ''"),
        ('expense_date', "TEXT NOT NULL DEFAULT ''"),
        ('category', "TEXT NOT NULL DEFAULT 'Other'"),
        ('description', "TEXT NOT NULL DEFAULT 'Legacy expense'"),
        ('amount', 'REAL NOT NULL DEFAULT 0'),
        ('payment_mode', "TEXT NOT NULL DEFAULT 'Cash'"),
        ('reference', "TEXT NOT NULL DEFAULT ''"),
        ('notes', "TEXT NOT NULL DEFAULT ''"),
        ('status', "TEXT NOT NULL DEFAULT 'ACTIVE'"),
        ('created_at', "TEXT NOT NULL DEFAULT ''"),
    ]
    for column, ddl in expense_compat_columns:
        if column not in expense_columns:
            cursor.execute(f'ALTER TABLE expenses ADD COLUMN {column} {ddl}')
    seen_expense_numbers = set()
    for expense_id, current_no in cursor.execute(
            'SELECT id,expense_no FROM expenses ORDER BY id').fetchall():
        number = (current_no or '').strip()
        if not number or number in seen_expense_numbers:
            number = f'EXP-LEGACY-{expense_id:08d}'
            cursor.execute('UPDATE expenses SET expense_no=? WHERE id=?', (number, expense_id))
        seen_expense_numbers.add(number)
    cursor.execute("UPDATE expenses SET created_at=CURRENT_TIMESTAMP WHERE created_at IS NULL OR TRIM(created_at)=''")
    cursor.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_expenses_number_unique ON expenses(expense_no)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_expenses_date_status ON expenses(expense_date,status)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_expenses_category ON expenses(category,status)')
    # V23: GST registration/settings metadata. Does not infer tax rates for medicines.
    cursor.execute("""CREATE TABLE IF NOT EXISTS gst_settings (
        id INTEGER PRIMARY KEY CHECK(id=1), business_name TEXT NOT NULL DEFAULT '',
        gstin TEXT NOT NULL DEFAULT '', state_name TEXT NOT NULL DEFAULT '',
        registration_type TEXT NOT NULL DEFAULT 'Unregistered',
        updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
    )""")
    cursor.execute("INSERT OR IGNORE INTO gst_settings(id) VALUES(1)")
    # V24: internal medicine barcode/SKU. Existing rows receive stable AYN-prefixed codes.
    medicine_columns = {row[1] for row in cursor.execute('PRAGMA table_info(medicines)').fetchall()}
    if 'barcode' not in medicine_columns:
        cursor.execute('ALTER TABLE medicines ADD COLUMN barcode TEXT')
    cursor.execute("UPDATE medicines SET barcode='AYN' || printf('%08d', id) WHERE barcode IS NULL OR TRIM(barcode)=''")
    cursor.execute('CREATE UNIQUE INDEX IF NOT EXISTS idx_medicines_barcode_unique ON medicines(barcode)')
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_medicine_name_batch ON medicines(name, batch_no)')
    # V26: staff accounts and auditable authentication events. Existing business data is untouched.
    cursor.execute("""CREATE TABLE IF NOT EXISTS users (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL UNIQUE COLLATE NOCASE,
        password_hash TEXT NOT NULL, full_name TEXT NOT NULL DEFAULT '',
        role TEXT NOT NULL DEFAULT 'STAFF' CHECK(role IN ('ADMIN','STAFF')),
        is_active INTEGER NOT NULL DEFAULT 1 CHECK(is_active IN (0,1)),
        created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        last_login TEXT
    )""")
    cursor.execute("""CREATE TABLE IF NOT EXISTS auth_events (
        id INTEGER PRIMARY KEY AUTOINCREMENT, username TEXT NOT NULL,
        event_type TEXT NOT NULL, event_time TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        remote_addr TEXT DEFAULT ''
    )""")
    cursor.execute('CREATE INDEX IF NOT EXISTS idx_auth_events_time ON auth_events(event_time)')
    db.commit()
    db.close()

if __name__ == '__main__':
    create_tables()
    print("AYNOVA Database Created Successfully")
