from flask import Flask, render_template, request, redirect, url_for, flash, session, g
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
import os
import re
import math
import sqlite3
from database import get_db, create_tables

app = Flask(__name__)
# Keep sessions valid across restarts on a local installation. Set AYNOVA_SECRET_KEY
# from the environment on managed deployments; never publish the generated key file.
def _load_secret_key():
    configured = os.environ.get('AYNOVA_SECRET_KEY')
    if configured:
        return configured
    key_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.aynova_secret_key')
    try:
        with open(key_file, 'rb') as handle:
            key = handle.read().strip()
        if len(key) >= 32:
            return key
    except FileNotFoundError:
        pass
    key = os.urandom(48)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    try:
        fd = os.open(key_file, flags, 0o600)
        with os.fdopen(fd, 'wb') as handle:
            handle.write(key)
    except FileExistsError:
        with open(key_file, 'rb') as handle:
            key = handle.read().strip()
    return key

app.secret_key = _load_secret_key()
app.config.update(SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax', SESSION_COOKIE_SECURE=False)

@app.route('/health')
def health_check():
    db = get_db()
    try:
        result = db.execute('PRAGMA integrity_check').fetchone()[0]
        if result != 'ok':
            return {'status': 'error', 'database': result}, 500
        db.execute("SELECT COUNT(*) FROM medicines").fetchone()
        return {'status': 'ok', 'database': 'ok'}, 200
    finally:
        db.close()

@app.errorhandler(Exception)
def report_internal_error(error):
    import traceback
    details = traceback.format_exc()
    data_dir = os.environ.get('AYNOVA_DATA_DIR') or os.path.dirname(os.path.abspath(__file__))
    try:
        os.makedirs(data_dir, exist_ok=True)
        with open(os.path.join(data_dir, 'aynova_server_error.log'), 'a', encoding='utf-8') as log:
            log.write(details + '\\n--- request: ' + request.path + ' ---\\n')
    except Exception:
        pass
    # Local Android WebView only: expose a diagnostic message so the fault can be identified.
    return ('AYNOVA ERP internal error\\nPath: ' + request.path + '\\n' + str(error), 500,
            {'Content-Type': 'text/plain; charset=utf-8'})

def parse_expiry_month(value):
    """Normalize medicine expiry to the last calendar day of MM/YYYY."""
    from datetime import date
    import calendar
    value = (value or '').strip()
    if not value:
        raise ValueError('Expiry month is required.')
    year = month = None
    if re.fullmatch(r'\d{4}-\d{2}', value):
        year, month = map(int, value.split('-'))
    elif re.fullmatch(r'\d{4}-\d{2}-\d{2}', value):
        parsed = date.fromisoformat(value)
        year, month = parsed.year, parsed.month
    elif re.fullmatch(r'(0[1-9]|1[0-2])/\d{4}', value):
        month, year = map(int, value.split('/'))
    elif re.fullmatch(r'(0[1-9]|1[0-2])-\d{4}', value):
        month, year = map(int, value.split('-'))
    elif re.fullmatch(r'\d{2}/\d{2}/\d{4}', value):
        # Backward compatibility for older DD/MM/YYYY entries.
        parsed = date.fromisoformat(__import__('datetime').datetime.strptime(value, '%d/%m/%Y').date().isoformat())
        year, month = parsed.year, parsed.month
    else:
        raise ValueError('Invalid expiry month.')
    if not 1 <= month <= 12 or not 1900 <= year <= 2200:
        raise ValueError('Invalid expiry month.')
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, last_day).isoformat()


create_tables()

def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if not session.get('user_id'):
            return redirect(url_for('login', next=request.path))
        return view(*args, **kwargs)
    return wrapped

def admin_required(view):
    @wraps(view)
    @login_required
    def wrapped(*args, **kwargs):
        if session.get('role') != 'ADMIN':
            return 'Administrator permission required.', 403
        return view(*args, **kwargs)
    return wrapped

@app.before_request
def enforce_login():
    public = {'login', 'setup_admin', 'static', 'pwa_manifest', 'service_worker', 'offline_page'}
    if request.endpoint not in public and request.endpoint is not None and not session.get('user_id'):
        db = get_db()
        count = db.execute('SELECT COUNT(*) FROM users').fetchone()[0]
        db.close()
        target = 'setup_admin' if count == 0 else 'login'
        return redirect(url_for(target, next=request.path))

@app.route('/setup', methods=['GET', 'POST'])
def setup_admin():
    db = get_db()
    count = db.execute('SELECT COUNT(*) FROM users').fetchone()[0]
    if count:
        db.close()
        return redirect(url_for('login'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        full_name = request.form.get('full_name', '').strip()
        password = request.form.get('password', '')
        confirm = request.form.get('confirm_password', '')
        if not re.fullmatch(r'[A-Za-z0-9_.-]{4,32}', username):
            flash('Username must be 4–32 characters: letters, numbers, dot, underscore or hyphen.')
        elif len(password) < 10:
            flash('Password must be at least 10 characters.')
        elif password != confirm:
            flash('Passwords do not match.')
        else:
            db.execute('INSERT INTO users(username,password_hash,full_name,role) VALUES(?,?,?,?)',
                       (username, generate_password_hash(password), full_name, 'ADMIN'))
            db.commit(); db.close()
            flash('Administrator account created. Please sign in.')
            return redirect(url_for('login'))
    db.close()
    return render_template('auth_setup.html')

@app.route('/login', methods=['GET', 'POST'])
def login():
    if session.get('user_id'):
        return redirect(url_for('home'))
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        db = get_db()
        row = db.execute('SELECT id,username,password_hash,full_name,role,is_active FROM users WHERE username=? COLLATE NOCASE', (username,)).fetchone()
        valid = bool(row and row[5] and check_password_hash(row[2], password))
        db.execute('INSERT INTO auth_events(username,event_type,remote_addr) VALUES(?,?,?)',
                   (username, 'LOGIN_SUCCESS' if valid else 'LOGIN_FAILED', request.remote_addr or ''))
        if valid:
            db.execute('UPDATE users SET last_login=CURRENT_TIMESTAMP WHERE id=?', (row[0],))
            db.commit(); db.close()
            session.clear(); session['user_id']=row[0]; session['username']=row[1]
            session['full_name']=row[3]; session['role']=row[4]
            return redirect(request.args.get('next') or url_for('home'))
        db.commit(); db.close()
        flash('Invalid username/password or inactive account.')
    return render_template('auth_login.html')

@app.route('/logout', methods=['POST'])
@login_required
def logout():
    session.clear()
    return redirect(url_for('login'))

@app.route('/users', methods=['GET', 'POST'])
@admin_required
def users_manage():
    db = get_db()
    if request.method == 'POST':
        username=request.form.get('username','').strip(); full_name=request.form.get('full_name','').strip()
        password=request.form.get('password',''); role=request.form.get('role','STAFF')
        if not re.fullmatch(r'[A-Za-z0-9_.-]{4,32}', username) or len(password)<10 or role not in ('ADMIN','STAFF'):
            flash('Check username, role and password (minimum 10 characters).')
        else:
            try:
                db.execute('INSERT INTO users(username,password_hash,full_name,role) VALUES(?,?,?,?)',
                           (username,generate_password_hash(password),full_name,role))
                db.commit(); flash('User created.')
            except sqlite3.IntegrityError:
                flash('That username already exists.')
    rows=db.execute('SELECT id,username,full_name,role,is_active,created_at,last_login FROM users ORDER BY id').fetchall()
    db.close(); return render_template('users.html', users=rows)

@app.route('/users/<int:user_id>/toggle', methods=['POST'])
@admin_required
def user_toggle(user_id):
    if user_id == session.get('user_id'):
        flash('You cannot deactivate your own account.')
        return redirect(url_for('users_manage'))
    db=get_db(); db.execute('UPDATE users SET is_active=CASE is_active WHEN 1 THEN 0 ELSE 1 END WHERE id=?',(user_id,)); db.commit(); db.close()
    return redirect(url_for('users_manage'))

@app.route('/')
def home():
    # Keep the connection open until every dashboard query has completed.
    # The previous version closed it after the alert queries and then reused
    # the cursor, which caused SQLite "Cannot operate on a closed database".
    db = get_db()
    try:
        cursor = db.cursor()
        cursor.execute(
            "SELECT name, quantity FROM medicines WHERE quantity <= 2 ORDER BY quantity ASC"
        )
        low_stock = cursor.fetchall()

        cursor.execute("""
            SELECT name, batch_no, quantity, expiry_date, rack_no,
            CAST(julianday(date(expiry_date)) -
            julianday(date('now','localtime')) AS INTEGER)
            FROM medicines
            WHERE quantity > 0
            AND expiry_date IS NOT NULL
            AND TRIM(expiry_date) != ''
            AND date(expiry_date) <= date('now','+90 days','localtime')
            ORDER BY date(expiry_date) ASC
        """)
        expiry_alerts = cursor.fetchall()

        cursor.execute("SELECT COUNT(*) FROM medicines")
        total_medicines = cursor.fetchone()[0] or 0
        cursor.execute("SELECT COUNT(*) FROM medicines WHERE COALESCE(quantity,0) <= 2")
        low_stock_count = cursor.fetchone()[0] or 0
        cursor.execute("""SELECT COALESCE(SUM(grand_total),0)
                          FROM sales
                          WHERE status='COMPLETED'
                          AND date(sale_date)=date('now','localtime')""")
        today_sales = cursor.fetchone()[0] or 0
        cursor.execute("""SELECT COALESCE(SUM(si.quantity * si.purchase_rate),0)
                          FROM sale_items si
                          JOIN sales s ON s.id=si.sale_id
                          WHERE s.status='COMPLETED'
                          AND date(s.sale_date)=date('now','localtime')""")
        today_cogs = cursor.fetchone()[0] or 0
        cursor.execute("""SELECT COALESCE(SUM(amount),0)
                          FROM expenses
                          WHERE status='ACTIVE'
                          AND date(expense_date)=date('now','localtime')""")
        today_expenses = cursor.fetchone()[0] or 0
        today_profit = today_sales - today_cogs - today_expenses
    finally:
        db.close()

    return render_template('index.html',
                           low_stock=low_stock,
                           expiry_alerts=expiry_alerts,
                           total_medicines=total_medicines,
                           low_stock_count=low_stock_count,
                           today_sales=today_sales,
                           today_profit=today_profit)



@app.route('/dashboard')
def business_dashboard():
    db = get_db()
    cur = db.cursor()
    # Current-day and month-to-date operational summaries.
    cur.execute("SELECT COALESCE(SUM(grand_total),0), COALESCE(SUM(paid),0), COUNT(*) FROM sales WHERE status='COMPLETED' AND date(sale_date)=date('now','localtime')")
    today_sales, today_collected, today_bills = cur.fetchone()
    cur.execute("SELECT COALESCE(SUM(refund_amount),0) FROM sale_returns WHERE status='COMPLETED' AND date(return_date)=date('now','localtime')")
    today_refunds = cur.fetchone()[0] or 0
    cur.execute("SELECT COALESCE(SUM(grand_total),0), COUNT(*) FROM sales WHERE status='COMPLETED' AND date(sale_date)>=date('now','start of month','localtime')")
    month_sales, month_bills = cur.fetchone()
    cur.execute("SELECT COALESCE(SUM(refund_amount),0) FROM sale_returns WHERE status='COMPLETED' AND date(return_date)>=date('now','start of month','localtime')")
    month_refunds = cur.fetchone()[0] or 0
    cur.execute("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE status='ACTIVE' AND date(expense_date)>=date('now','start of month','localtime')")
    month_expenses = cur.fetchone()[0] or 0
    cur.execute("SELECT COALESCE(SUM(si.quantity * si.purchase_rate),0) FROM sale_items si JOIN sales s ON s.id=si.sale_id WHERE s.status='COMPLETED' AND date(s.sale_date)>=date('now','start of month','localtime')")
    month_cogs = cur.fetchone()[0] or 0
    cur.execute("SELECT COUNT(*), COALESCE(SUM(quantity),0) FROM medicines WHERE quantity<=2")
    low_stock_count, low_stock_units = cur.fetchone()
    cur.execute("SELECT COUNT(*) FROM medicines WHERE quantity>0 AND expiry_date IS NOT NULL AND TRIM(expiry_date)<>'' AND date(expiry_date)<=date('now','+90 days','localtime')")
    expiry_count = cur.fetchone()[0]
    cur.execute("SELECT COUNT(*) FROM customers WHERE is_active=1")
    active_customers = cur.fetchone()[0]
    cur.execute("SELECT COALESCE(SUM(CASE WHEN s.grand_total-s.paid>0 THEN s.grand_total-s.paid ELSE 0 END),0) FROM sales s WHERE s.status='COMPLETED'")
    sales_due = cur.fetchone()[0] or 0
    cur.execute("SELECT COALESCE(SUM(opening_due),0) FROM customers WHERE is_active=1")
    opening_due = cur.fetchone()[0] or 0
    cur.execute("SELECT COALESCE(SUM(amount),0) FROM customer_collections WHERE sale_id IS NULL")
    collections = cur.fetchone()[0] or 0
    # Customer due card uses invoice dues plus opening balances less recorded collections.
    customer_due = max(0, sales_due + opening_due - collections)
    cur.execute("SELECT sale_no, sale_date, customer_name, grand_total, paid FROM sales WHERE status='COMPLETED' ORDER BY id DESC LIMIT 8")
    recent_sales = cur.fetchall()
    cur.execute("SELECT name, quantity, expiry_date FROM medicines WHERE quantity<=2 ORDER BY quantity ASC, name LIMIT 8")
    low_stock_items = cur.fetchall()
    db.close()
    month_net_sales = max(0, (month_sales or 0) - month_refunds)
    month_estimated_profit = month_net_sales - (month_cogs or 0) - (month_expenses or 0)
    return render_template('dashboard.html', today_sales=today_sales or 0, today_collected=today_collected or 0, today_refunds=today_refunds, today_bills=today_bills, month_net_sales=month_net_sales, month_bills=month_bills, month_expenses=month_expenses, month_cogs=month_cogs, month_estimated_profit=month_estimated_profit, low_stock_count=low_stock_count, low_stock_units=low_stock_units, expiry_count=expiry_count, active_customers=active_customers, customer_due=customer_due, recent_sales=recent_sales, low_stock_items=low_stock_items)


@app.route('/medicines')
def medicines():
    search = request.args.get('search', '').strip()
    db = get_db()
    cursor = db.cursor()
    cursor.execute("""
        SELECT * FROM medicines
        WHERE name LIKE ? OR generic_name LIKE ?
        OR company LIKE ? OR batch_no LIKE ?
        ORDER BY id DESC
    """, (f'%{search}%', f'%{search}%', f'%{search}%', f'%{search}%'))
    data = cursor.fetchall()
    db.close()
    return render_template('medicines.html', medicines=data, search=search)

@app.route('/medicines/add', methods=['POST'])
def add_medicine():
    name = request.form.get('name', '').strip()

    if not name:
        return "Medicine name is required", 400

    generic = request.form.get('generic_name', '')
    company = request.form.get('company', '')
    batch = request.form.get('batch_no', '')
    purchase = float(request.form.get('purchase_price') or 0)
    mrp = float(request.form.get('mrp') or 0)
    quantity = int(request.form.get('quantity') or 0)
    expiry_input = request.form.get('expiry_date', '').strip()
    try:
        expiry = parse_expiry_month(expiry_input)
    except ValueError:
        return "Enter expiry as MM/YYYY (for example 06/2028).", 400
    rack = request.form.get('rack_no', '')

    db = get_db()
    cursor = db.cursor()

    cursor.execute("""
        INSERT INTO medicines
        (name, generic_name, company, batch_no,
         purchase_price, mrp, quantity, expiry_date, rack_no)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (name, generic, company, batch, purchase,
          mrp, quantity, expiry, rack))

    db.commit()
    db.close()

    return redirect('/medicines')


@app.route('/medicines/edit/<int:medicine_id>', methods=['GET', 'POST'])
def edit_medicine(medicine_id):
    db = get_db()
    cursor = db.cursor()
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if not name:
            db.close()
            return "Medicine name is required", 400
        expiry_input = request.form.get('expiry_date', '').strip()
        try:
            expiry = parse_expiry_month(expiry_input)
        except ValueError:
            db.close()
            return "Enter expiry as MM/YYYY (for example 06/2028).", 400
        values = (
            name, request.form.get('generic_name', ''),
            request.form.get('company', ''),
            request.form.get('batch_no', ''),
            float(request.form.get('purchase_price') or 0),
            float(request.form.get('mrp') or 0),
            int(request.form.get('quantity') or 0),
            expiry,
            request.form.get('rack_no', ''), medicine_id
        )
        cursor.execute("""UPDATE medicines SET
        name=?, generic_name=?, company=?, batch_no=?,
        purchase_price=?, mrp=?, quantity=?, expiry_date=?,
        rack_no=? WHERE id=?""", values)
        db.commit()
        db.close()
        return redirect('/medicines')

    cursor.execute("SELECT * FROM medicines WHERE id=?", (medicine_id,))
    medicine = cursor.fetchone()
    db.close()
    if medicine is None:
        return "Medicine not found", 404
    return render_template('edit_medicine.html', medicine=medicine)



@app.route('/suppliers', methods=['GET', 'POST'])
def suppliers():
    db = get_db(); c = db.cursor()
    if request.method == 'POST':
        name = request.form.get('name', '').strip()
        if not name:
            db.close(); return 'Supplier name is required.', 400
        try:
            opening_due = float(request.form.get('opening_due') or 0)
            if not math.isfinite(opening_due) or opening_due < 0: raise ValueError
        except ValueError:
            db.close(); return 'Opening due must be zero or a positive amount.', 400
        c.execute('INSERT INTO suppliers(name, phone, address, opening_due) VALUES(?,?,?,?)',
                  (name, request.form.get('phone','').strip(), request.form.get('address','').strip(), opening_due))
        db.commit()
    c.execute('''SELECT s.id,s.name,s.phone,s.address,s.opening_due,
                 s.opening_due + COALESCE((SELECT SUM(grand_total-paid) FROM purchases p WHERE p.supplier_id=s.id AND p.status='ACTIVE'),0)
                 - COALESCE((SELECT SUM(amount) FROM supplier_payments sp WHERE sp.supplier_id=s.id),0)
                 - COALESCE((SELECT SUM(credit_total) FROM purchase_returns pr WHERE pr.supplier_id=s.id AND pr.status='ACTIVE'),0)
                 FROM suppliers s ORDER BY s.name COLLATE NOCASE''')
    rows = c.fetchall(); db.close()
    return render_template('suppliers.html', suppliers=rows)

@app.route('/purchase')
def purchase_list():
    db = get_db(); c = db.cursor()
    c.execute('''SELECT p.id,p.invoice_no,p.purchase_date,s.name,p.grand_total,
                 ROUND(p.paid+COALESCE(a.allocated,0),2) paid,
                 ROUND(p.grand_total-p.paid-COALESCE(a.allocated,0),2) due,p.status
                 FROM purchases p JOIN suppliers s ON s.id=p.supplier_id
                 LEFT JOIN (SELECT purchase_id,SUM(amount) allocated FROM supplier_payment_allocations GROUP BY purchase_id) a
                   ON a.purchase_id=p.id
                 ORDER BY p.id DESC''')
    rows = c.fetchall(); db.close()
    return render_template('purchase_list.html', purchases=rows)

@app.route('/purchase/new')
def purchase_new():
    db = get_db(); c = db.cursor()
    c.execute('SELECT id,name FROM suppliers ORDER BY name COLLATE NOCASE')
    rows = c.fetchall()
    c.execute('SELECT DISTINCT name FROM medicines WHERE TRIM(COALESCE(name,\'\'))<>\'\' ORDER BY name COLLATE NOCASE')
    medicine_names = [r[0] for r in c.fetchall()]
    db.close()
    return render_template('purchase_new.html', suppliers=rows, medicine_names=medicine_names)

@app.route('/purchase/save', methods=['POST'])
def purchase_save():
    from datetime import date
    supplier_id = request.form.get('supplier_id', type=int)
    invoice_no = request.form.get('invoice_no', '').strip()
    purchase_date = request.form.get('purchase_date') or date.today().isoformat()
    if not supplier_id or not invoice_no:
        return 'Supplier and supplier invoice number are required.', 400
    try:
        # Reject malformed dates before saving.
        date.fromisoformat(purchase_date)
        names = request.form.getlist('medicine_name[]')
        batches = request.form.getlist('batch_no[]')
        expiries = request.form.getlist('expiry_date[]')
        quantities = request.form.getlist('quantity[]')
        frees = request.form.getlist('free_quantity[]')
        rates = request.form.getlist('purchase_rate[]')
        mrps = request.form.getlist('mrp[]')
        lengths = {len(x) for x in (names,batches,expiries,quantities,frees,rates,mrps)}
        if len(lengths) != 1:
            raise ValueError('Incomplete medicine row.')
        lines=[]; subtotal=0.0
        for name,batch,expiry,qty,free,rate,mrp in zip(names,batches,expiries,quantities,frees,rates,mrps):
            name=name.strip()
            if not name: continue
            qty=int(qty); free=int(free or 0); rate=float(rate); mrp=float(mrp or 0)
            if (qty < 0 or free < 0 or qty + free <= 0 or rate < 0 or mrp < 0
                    or not math.isfinite(rate) or not math.isfinite(mrp)):
                raise ValueError('Invalid quantity or price.')
            if expiry:
                expiry = parse_expiry_month(expiry)
            line_total=round(qty*rate,2)
            subtotal=round(subtotal+line_total,2)
            lines.append((name,batch.strip(),expiry,qty,free,rate,mrp,line_total))
        discount=float(request.form.get('discount') or 0)
        tax=float(request.form.get('tax') or 0)
        paid=float(request.form.get('paid') or 0)
        if (not all(math.isfinite(v) for v in (discount,tax,paid))
                or not lines or min(discount,tax,paid) < 0 or discount > subtotal):
            raise ValueError('Invalid totals or no medicine items.')
        grand=round(subtotal-discount+tax,2)
        if paid > grand:
            raise ValueError('Paid amount cannot exceed invoice total.')
    except (ValueError, TypeError):
        return 'Please check date, medicine rows, quantities, rates, discount, tax and paid amount.', 400

    db=get_db(); c=db.cursor()
    try:
        c.execute('SELECT id FROM suppliers WHERE id=?',(supplier_id,))
        if not c.fetchone(): raise ValueError('Supplier not found.')
        c.execute('''INSERT INTO purchases(invoice_no,supplier_id,purchase_date,subtotal,discount,tax,grand_total,paid,notes)
                     VALUES(?,?,?,?,?,?,?,?,?)''',
                  (invoice_no,supplier_id,purchase_date,subtotal,discount,tax,grand,paid,request.form.get('notes','').strip()))
        purchase_id=c.lastrowid
        for name,batch,expiry,qty,free,rate,mrp,line_total in lines:
            c.execute('''SELECT id FROM medicines WHERE lower(trim(name))=lower(trim(?))
                         AND lower(trim(coalesce(batch_no,'')))=lower(trim(?)) LIMIT 1''',(name,batch))
            found=c.fetchone()
            if found:
                medicine_id=found[0]
                c.execute('''UPDATE medicines SET quantity=COALESCE(quantity,0)+?, purchase_price=?, mrp=?,
                             expiry_date=CASE WHEN ? IS NULL OR TRIM(?)='' THEN expiry_date ELSE ? END WHERE id=?''',
                             (qty+free,rate,mrp,expiry,expiry,expiry,medicine_id))
            else:
                c.execute('''INSERT INTO medicines(name,batch_no,purchase_price,mrp,quantity,expiry_date)
                             VALUES(?,?,?,?,?,?)''',(name,batch,rate,mrp,qty+free,expiry))
                medicine_id=c.lastrowid
            c.execute('''INSERT INTO purchase_items(purchase_id,medicine_id,medicine_name,batch_no,expiry_date,
                         quantity,free_quantity,purchase_rate,mrp,line_total) VALUES(?,?,?,?,?,?,?,?,?,?)''',
                      (purchase_id,medicine_id,name,batch,expiry,qty,free,rate,mrp,line_total))
        db.commit()
    except sqlite3.IntegrityError as e:
        db.rollback(); db.close()
        if 'UNIQUE constraint failed: purchases.supplier_id, purchases.invoice_no' in str(e):
            return 'This invoice number is already recorded for this supplier.', 400
        return 'Purchase could not be saved because of a database constraint. No stock was changed.', 400
    except Exception:
        db.rollback(); db.close(); raise
    db.close()
    return redirect('/purchase')


@app.route('/purchase/<int:purchase_id>/cancel', methods=['POST'])
def purchase_cancel(purchase_id):
    """Cancel an unpaid invoice and reverse its received stock atomically."""
    db = get_db()
    try:
        # Acquire the write lock before validating to prevent races.
        db.execute('BEGIN IMMEDIATE')
        c = db.cursor()
        c.execute('SELECT status, paid, supplier_id FROM purchases WHERE id=?', (purchase_id,))
        purchase = c.fetchone()
        if not purchase:
            db.rollback()
            return 'Purchase invoice not found.', 404
        if purchase[0] != 'ACTIVE':
            db.rollback()
            return 'This purchase is already cancelled.', 400
        if (purchase[1] or 0) > 0:
            db.rollback()
            return 'This invoice has a recorded payment. Reconcile/refund the payment before cancellation.', 400

        # Block only payments allocated to this invoice. Legacy unallocated payments
        # remain visible as unapplied credits and are not silently assigned.
        c.execute('SELECT COALESCE(SUM(a.amount),0) FROM supplier_payment_allocations a JOIN supplier_payments sp ON sp.id=a.payment_id WHERE a.purchase_id=?', (purchase_id,))
        if (c.fetchone()[0] or 0) > 0:
            db.rollback()
            return 'This invoice has allocated supplier payments. Reverse/reconcile those allocations before cancellation.', 400

        c.execute("SELECT COUNT(*) FROM purchase_returns WHERE purchase_id=? AND status='ACTIVE'", (purchase_id,))
        if (c.fetchone()[0] or 0) > 0:
            db.rollback()
            return 'This invoice has purchase returns. Cancellation is blocked; reconcile the return first.', 400

        c.execute('''SELECT medicine_id, SUM(quantity + free_quantity)
                     FROM purchase_items WHERE purchase_id=? GROUP BY medicine_id''', (purchase_id,))
        stock_rows = c.fetchall()

        # Validate all items before changing any stock.
        for medicine_id, units in stock_rows:
            c.execute('SELECT quantity FROM medicines WHERE id=?', (medicine_id,))
            row = c.fetchone()
            if row is None or (row[0] or 0) < units:
                raise ValueError(
                    'Cancellation blocked: current stock is lower than the quantity received on this invoice. '
                    'Check sales/stock before proceeding.'
                )

        for medicine_id, units in stock_rows:
            c.execute('UPDATE medicines SET quantity=COALESCE(quantity,0)-? WHERE id=?',
                      (units, medicine_id))
        c.execute("UPDATE purchases SET status='CANCELLED' WHERE id=? AND status='ACTIVE'", (purchase_id,))
        if c.rowcount != 1:
            raise ValueError('Purchase status changed. Please reload and try again.')
        db.commit()
    except ValueError as exc:
        db.rollback()
        return str(exc), 400
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()

    return redirect(f'/purchase/{purchase_id}')


@app.route('/suppliers/<int:supplier_id>/ledger')
def supplier_ledger(supplier_id):
    db=get_db(); c=db.cursor()
    c.execute('SELECT id,name,phone,address,opening_due FROM suppliers WHERE id=?',(supplier_id,))
    supplier=c.fetchone()
    if not supplier:
        db.close(); return 'Supplier not found',404
    c.execute('SELECT COALESCE(SUM(grand_total-paid),0) FROM purchases WHERE supplier_id=? AND status=\"ACTIVE\"',(supplier_id,))
    purchase_due=c.fetchone()[0] or 0
    c.execute('SELECT COALESCE(SUM(amount),0) FROM supplier_payments WHERE supplier_id=?',(supplier_id,))
    payments=c.fetchone()[0] or 0
    c.execute("SELECT COALESCE(SUM(credit_total),0) FROM purchase_returns WHERE supplier_id=? AND status='ACTIVE'",(supplier_id,))
    returns=c.fetchone()[0] or 0
    balance=round((supplier[4] or 0)+purchase_due-payments-returns,2)
    c.execute('''SELECT * FROM (
                 SELECT '' AS entry_date,'Opening Due' AS entry_type,'Opening balance' AS details,
                        opening_due AS debit,0 AS credit,0 AS sort_id FROM suppliers WHERE id=?
                 UNION ALL SELECT purchase_date,'Purchase',invoice_no,grand_total,paid,id
                        FROM purchases WHERE supplier_id=? AND status='ACTIVE'
                 UNION ALL SELECT payment_date,'Payment',COALESCE(payment_mode,'') || ' ' || COALESCE(reference,''),0,amount,id
                        FROM supplier_payments WHERE supplier_id=?
                 UNION ALL SELECT return_date,'Purchase Return','Credit note #' || id,0,credit_total,id FROM purchase_returns WHERE supplier_id=? AND status='ACTIVE'
                 ) ORDER BY entry_date,sort_id''',(supplier_id,supplier_id,supplier_id,supplier_id))
    entries=c.fetchall()
    c.execute('''SELECT p.id,p.invoice_no,ROUND(p.grand_total-p.paid-COALESCE(a.allocated,0),2) due
                 FROM purchases p LEFT JOIN (SELECT purchase_id,SUM(amount) allocated FROM supplier_payment_allocations GROUP BY purchase_id) a ON a.purchase_id=p.id
                 WHERE p.supplier_id=? AND p.status='ACTIVE' AND p.grand_total-p.paid-COALESCE(a.allocated,0)>0.0001 ORDER BY p.purchase_date,p.id''',(supplier_id,))
    open_invoices=c.fetchall(); db.close()
    return render_template('supplier_ledger.html',supplier=supplier,entries=entries,balance=balance,open_invoices=open_invoices)

@app.route('/suppliers/<int:supplier_id>/payment', methods=['POST'])
def supplier_payment(supplier_id):
    from datetime import date
    try:
        amount=float(request.form.get('amount') or 0)
        purchase_id=request.form.get('purchase_id', type=int)
        payment_date=request.form.get('payment_date') or date.today().isoformat()
        date.fromisoformat(payment_date)
        if not math.isfinite(amount) or amount<=0 or not purchase_id: raise ValueError
    except (ValueError,TypeError):
        return 'Choose an invoice and enter a valid payment amount and date.',400
    db=get_db(); c=db.cursor()
    try:
        db.execute('BEGIN IMMEDIATE')
        c.execute("SELECT id,grand_total,paid FROM purchases WHERE id=? AND supplier_id=? AND status='ACTIVE'",(purchase_id,supplier_id))
        invoice=c.fetchone()
        if not invoice: raise ValueError('Active invoice not found for this supplier.')
        c.execute('SELECT COALESCE(SUM(amount),0) FROM supplier_payment_allocations WHERE purchase_id=?',(purchase_id,))
        allocated=c.fetchone()[0] or 0
        due=round(invoice[1]-invoice[2]-allocated,2)
        if amount > due + 0.0001: raise ValueError(f'Payment exceeds this invoice due (₹ {due:.2f}).')
        c.execute('INSERT INTO supplier_payments(supplier_id,payment_date,amount,payment_mode,reference,notes) VALUES(?,?,?,?,?,?)',
                  (supplier_id,payment_date,amount,request.form.get('payment_mode','').strip(),request.form.get('reference','').strip(),request.form.get('notes','').strip()))
        payment_id=c.lastrowid
        c.execute('INSERT INTO supplier_payment_allocations(payment_id,purchase_id,amount) VALUES(?,?,?)',(payment_id,purchase_id,amount))
        db.commit()
    except ValueError as exc:
        db.rollback(); db.close(); return str(exc),400
    except Exception:
        db.rollback(); db.close(); raise
    db.close()
    return redirect(f'/suppliers/{supplier_id}/ledger')

@app.route('/purchase/<int:purchase_id>/return', methods=['GET', 'POST'])
def purchase_return(purchase_id):
    from datetime import date
    db=get_db(); c=db.cursor()
    c.execute('SELECT id,invoice_no,supplier_id,status FROM purchases WHERE id=?',(purchase_id,))
    purchase=c.fetchone()
    if not purchase: db.close(); return 'Purchase invoice not found.',404
    if purchase[3] != 'ACTIVE': db.close(); return 'Cancelled invoices cannot be returned.',400
    if request.method == 'GET':
        c.execute('''SELECT pi.id,pi.medicine_name,pi.batch_no,pi.expiry_date,pi.quantity,pi.purchase_rate,pi.mrp,
          pi.free_quantity,
          COALESCE((SELECT SUM(pri.quantity) FROM purchase_return_items pri JOIN purchase_returns pr ON pr.id=pri.return_id
          WHERE pri.purchase_item_id=pi.id AND pr.status='ACTIVE'),0),
          COALESCE((SELECT SUM(pri.free_quantity) FROM purchase_return_items pri JOIN purchase_returns pr ON pr.id=pri.return_id
          WHERE pri.purchase_item_id=pi.id AND pr.status='ACTIVE'),0)
          FROM purchase_items pi WHERE pi.purchase_id=? ORDER BY pi.id''',(purchase_id,))
        items=c.fetchall(); db.close()
        return render_template('purchase_return.html',purchase=purchase,items=items,today=date.today().isoformat())
    try:
        return_date=request.form.get('return_date') or date.today().isoformat(); date.fromisoformat(return_date)
        ids=request.form.getlist('purchase_item_id[]')
        quantities=request.form.getlist('return_quantity[]')
        free_quantities=request.form.getlist('return_free_quantity[]')
        if len(ids)!=len(quantities) or len(ids)!=len(free_quantities): raise ValueError()
        requested=[]
        for raw_id,raw_qty,raw_free in zip(ids,quantities,free_quantities):
            item_id=int(raw_id); qty=int(raw_qty or 0); free_qty=int(raw_free or 0)
            if qty<0 or free_qty<0: raise ValueError()
            if qty or free_qty: requested.append((item_id,qty,free_qty))
        if not requested or len({x[0] for x in requested})!=len(requested): raise ValueError()
    except (ValueError,TypeError):
        db.close(); return 'Check return date and enter valid non-negative paid/free quantities.',400
    try:
        c.execute('SELECT status FROM purchases WHERE id=?',(purchase_id,))
        if c.fetchone()[0]!='ACTIVE': raise ValueError('Invoice is not active.')
        prepared=[]; total=0.0
        for item_id,qty,free_qty in requested:
            c.execute('SELECT medicine_id,medicine_name,batch_no,quantity,free_quantity,purchase_rate FROM purchase_items WHERE id=? AND purchase_id=?',(item_id,purchase_id))
            item=c.fetchone()
            if not item: raise ValueError('Invalid purchase item.')
            c.execute('''SELECT COALESCE(SUM(pri.quantity),0),COALESCE(SUM(pri.free_quantity),0)
              FROM purchase_return_items pri JOIN purchase_returns pr ON pr.id=pri.return_id
              WHERE pri.purchase_item_id=? AND pr.status='ACTIVE' ''',(item_id,))
            already_paid,already_free=c.fetchone()
            if qty>item[3]-already_paid: raise ValueError(f'Return quantity exceeds remaining paid purchase quantity: {item[1]} / {item[2]}.')
            if free_qty>item[4]-already_free: raise ValueError(f'Return quantity exceeds remaining free quantity: {item[1]} / {item[2]}.')
            stock=c.execute('SELECT quantity FROM medicines WHERE id=?',(item[0],)).fetchone()
            total_stock=qty+free_qty
            if not stock or (stock[0] or 0)<total_stock: raise ValueError(f'Insufficient stock for total return quantity: {item[1]} / {item[2]}.')
            line=round(qty*item[5],2); total=round(total+line,2)
            prepared.append((item_id,item[0],item[1],item[2] or '',qty,free_qty,item[5],line,total_stock))
        c.execute('INSERT INTO purchase_returns(purchase_id,supplier_id,return_date,credit_total,reason) VALUES(?,?,?,?,?)',
                  (purchase_id,purchase[2],return_date,total,request.form.get('reason','').strip()))
        return_id=c.lastrowid
        for item_id,mid,name,batch,qty,free_qty,rate,line,total_stock in prepared:
            c.execute('UPDATE medicines SET quantity=COALESCE(quantity,0)-? WHERE id=?',(total_stock,mid))
            c.execute('''INSERT INTO purchase_return_items(return_id,purchase_item_id,medicine_id,medicine_name,batch_no,quantity,return_rate,line_total,free_quantity)
                         VALUES(?,?,?,?,?,?,?,?,?)''',
                      (return_id,item_id,mid,name,batch,qty,rate,line,free_qty))
        db.commit()
    except ValueError as exc:
        db.rollback(); db.close(); return str(exc),400
    except Exception:
        db.rollback(); db.close(); raise
    db.close(); return redirect(f'/purchase/{purchase_id}/return-history')

@app.route('/purchase/<int:purchase_id>/return-history')
def purchase_return_history(purchase_id):
    db=get_db(); c=db.cursor()
    c.execute('SELECT id,invoice_no FROM purchases WHERE id=?',(purchase_id,)); purchase=c.fetchone()
    if not purchase: db.close(); return 'Purchase invoice not found.',404
    c.execute('''SELECT pr.id,pr.return_date,pr.credit_total,pr.reason,pri.medicine_name,pri.batch_no,pri.quantity,pri.return_rate,pri.line_total,pri.free_quantity
      FROM purchase_returns pr LEFT JOIN purchase_return_items pri ON pri.return_id=pr.id
      WHERE pr.purchase_id=? AND pr.status='ACTIVE' ORDER BY pr.id DESC,pri.id''',(purchase_id,))
    rows=c.fetchall(); db.close()
    return render_template('purchase_return_history.html',purchase=purchase,rows=rows)

@app.route('/purchase/<int:purchase_id>')
def purchase_detail(purchase_id):
    db=get_db(); c=db.cursor()
    c.execute('''SELECT p.id,p.invoice_no,p.purchase_date,s.name,p.subtotal,p.discount,p.tax,p.grand_total,p.paid,p.notes,p.status
                 FROM purchases p JOIN suppliers s ON s.id=p.supplier_id WHERE p.id=?''',(purchase_id,))
    purchase=c.fetchone()
    if not purchase: db.close(); return 'Purchase invoice not found',404
    c.execute('SELECT medicine_name,batch_no,expiry_date,quantity,free_quantity,purchase_rate,mrp,line_total FROM purchase_items WHERE purchase_id=? ORDER BY id',(purchase_id,))
    items=c.fetchall()
    c.execute('SELECT COALESCE(SUM(amount),0) FROM supplier_payment_allocations WHERE purchase_id=?',(purchase_id,))
    allocated_payment=c.fetchone()[0] or 0
    total_paid=round((purchase[8] or 0)+allocated_payment,2)
    db.close()
    return render_template('purchase_detail.html',purchase=purchase,items=items,allocated_payment=allocated_payment,total_paid=total_paid)


# ---------------- V17: SALES & BILLING (POS) ----------------
@app.route('/customers', methods=['GET', 'POST'])
def customers_list():
    db=get_db(); c=db.cursor()
    if request.method == 'POST':
        name=request.form.get('name','').strip(); phone=request.form.get('phone','').strip()
        email=request.form.get('email','').strip(); address=request.form.get('address','').strip(); notes=request.form.get('notes','').strip()
        try: opening_due=float(request.form.get('opening_due') or 0)
        except ValueError: db.close(); return 'Invalid opening due.',400
        if not name or opening_due < 0 or not math.isfinite(opening_due): db.close(); return 'Customer name and a valid non-negative opening due are required.',400
        if phone and c.execute('SELECT 1 FROM customers WHERE phone=? AND phone<>'' AND is_active=1',(phone,)).fetchone(): db.close(); return 'This phone number is already registered to an active customer.',409
        c.execute('SELECT COALESCE(MAX(id),0)+1 FROM customers'); next_id=c.fetchone()[0]
        code=f'AYN-CUS-{next_id:06d}'
        c.execute('INSERT INTO customers(customer_code,name,phone,email,address,notes,opening_due) VALUES(?,?,?,?,?,?,?)',(code,name,phone,email,address,notes,opening_due)); db.commit(); db.close(); return redirect('/customers')
    search=request.args.get('search','').strip()
    c.execute("""SELECT cu.id,cu.customer_code,cu.name,cu.phone,cu.is_active,
        COUNT(s.id),COALESCE(SUM(s.grand_total),0),
        ROUND(MAX(cu.opening_due-COALESCE((SELECT SUM(cc.amount) FROM customer_collections cc WHERE cc.customer_id=cu.id AND cc.sale_id IS NULL),0),0)
        + COALESCE(SUM(MAX(s.grand_total-s.paid,0)),0),2)
        FROM customers cu
        LEFT JOIN sales s ON s.customer_id=cu.id AND s.status<>'CANCELLED'
        WHERE (?='' OR cu.name LIKE ? OR cu.phone LIKE ? OR cu.customer_code LIKE ?)
        GROUP BY cu.id ORDER BY cu.name COLLATE NOCASE""",(search,f'%{search}%',f'%{search}%',f'%{search}%'))
    rows=c.fetchall(); db.close(); return render_template('customers.html',customers=rows,search=search)

@app.route('/customers/<int:customer_id>')
def customer_detail(customer_id):
    db=get_db(); c=db.cursor(); c.execute('SELECT id,customer_code,name,phone,email,address,notes,opening_due,is_active FROM customers WHERE id=?',(customer_id,)); customer=c.fetchone()
    if not customer: db.close(); return 'Customer not found.',404
    c.execute('SELECT id,sale_no,sale_date,grand_total,paid,ROUND(grand_total-paid,2),payment_mode,status FROM sales WHERE customer_id=? ORDER BY id DESC',(customer_id,)); invoices=c.fetchall()
    c.execute("SELECT COUNT(*),COALESCE(SUM(grand_total),0),COALESCE(SUM(paid),0) FROM sales WHERE customer_id=? AND status<>'CANCELLED'",(customer_id,)); totals=c.fetchone()
    c.execute('SELECT COALESCE(SUM(amount),0) FROM customer_collections WHERE customer_id=? AND sale_id IS NULL',(customer_id,)); opening_collected=c.fetchone()[0] or 0
    opening_remaining=max(0,round((customer[7] or 0)-opening_collected,2))
    c.execute('SELECT cc.id,cc.collection_date,cc.amount,cc.payment_mode,cc.reference,cc.notes,cc.sale_id,s.sale_no FROM customer_collections cc LEFT JOIN sales s ON s.id=cc.sale_id WHERE cc.customer_id=? ORDER BY cc.id DESC',(customer_id,)); collections=c.fetchall()
    c.execute("SELECT id,sale_no,grand_total,paid,ROUND(grand_total-paid,2) FROM sales WHERE customer_id=? AND status<>'CANCELLED' AND grand_total>paid ORDER BY sale_date,id",(customer_id,)); due_invoices=c.fetchall()
    invoice_due=round(sum(max(0,r[4]) for r in due_invoices),2); total_due=round(opening_remaining+invoice_due,2)
    db.close()
    from datetime import date
    return render_template('customer_detail.html',customer=customer,invoices=invoices,totals=totals,collections=collections,opening_remaining=opening_remaining,due_invoices=due_invoices,total_due=total_due,today=date.today().isoformat())

@app.route('/customers/<int:customer_id>/edit', methods=['POST'])
def customer_edit(customer_id):
    name=request.form.get('name','').strip(); phone=request.form.get('phone','').strip(); email=request.form.get('email','').strip(); address=request.form.get('address','').strip(); notes=request.form.get('notes','').strip()
    if not name: return 'Customer name is required.',400
    db=get_db(); c=db.cursor()
    if phone and c.execute("SELECT 1 FROM customers WHERE phone=? AND id<>? AND phone<>'' AND is_active=1",(phone,customer_id)).fetchone(): db.close(); return 'This phone number is already registered to another active customer.',409
    c.execute('UPDATE customers SET name=?,phone=?,email=?,address=?,notes=? WHERE id=?',(name,phone,email,address,notes,customer_id)); db.commit(); exists=c.rowcount; db.close()
    if not exists: return 'Customer not found.',404
    return redirect(f'/customers/{customer_id}')

@app.route('/customers/<int:customer_id>/status', methods=['POST'])
def customer_status(customer_id):
    db=get_db(); c=db.cursor(); c.execute('UPDATE customers SET is_active=CASE WHEN is_active=1 THEN 0 ELSE 1 END WHERE id=?',(customer_id,)); changed=c.rowcount; db.commit(); db.close()
    if not changed: return 'Customer not found.',404
    return redirect(f'/customers/{customer_id}')

# ---------------- V20: CUSTOMER DUE & COLLECTION ----------------
@app.route('/customers/<int:customer_id>/collection', methods=['POST'])
def customer_collection_save(customer_id):
    from datetime import date
    try:
        amount=float(request.form.get('amount') or 0)
        collection_date=request.form.get('collection_date') or date.today().isoformat()
        date.fromisoformat(collection_date)
        sale_raw=request.form.get('sale_id','').strip()
        sale_id=int(sale_raw) if sale_raw else None
        mode=request.form.get('payment_mode','Cash').strip()
        if mode not in ('Cash','UPI','Card','Bank'): raise ValueError()
        if not math.isfinite(amount) or amount<=0: raise ValueError()
    except (ValueError,TypeError):
        return 'Enter a valid date, positive amount and payment mode.',400
    reference=request.form.get('reference','').strip()[:120]
    notes=request.form.get('notes','').strip()[:500]
    db=get_db(); c=db.cursor()
    try:
        db.execute('BEGIN IMMEDIATE')
        c.execute('SELECT opening_due FROM customers WHERE id=? AND is_active=1',(customer_id,)); customer=c.fetchone()
        if not customer: raise ValueError('Active customer not found.')
        if sale_id is None:
            c.execute("SELECT COALESCE(SUM(amount),0) FROM customer_collections WHERE customer_id=? AND sale_id IS NULL",(customer_id,))
            opening_remaining=round((customer[0] or 0)-(c.fetchone()[0] or 0),2)
            if amount>opening_remaining+0.001: raise ValueError(f'Collection exceeds opening due. Remaining opening due: ₹{max(0,opening_remaining):.2f}')
        else:
            c.execute('SELECT grand_total,paid FROM sales WHERE id=? AND customer_id=? AND status<>\'CANCELLED\'',(sale_id,customer_id)); invoice=c.fetchone()
            if not invoice: raise ValueError('Invoice does not belong to this customer or is unavailable.')
            due=round((invoice[0] or 0)-(invoice[1] or 0),2)
            if amount>due+0.001: raise ValueError(f'Collection exceeds invoice due. Remaining invoice due: ₹{max(0,due):.2f}')
            c.execute('UPDATE sales SET paid=ROUND(paid+?,2) WHERE id=?',(amount,sale_id))
        c.execute('INSERT INTO customer_collections(customer_id,sale_id,collection_date,amount,payment_mode,reference,notes) VALUES(?,?,?,?,?,?,?)',(customer_id,sale_id,collection_date,amount,mode,reference,notes))
        db.commit()
    except ValueError as exc:
        db.rollback(); db.close(); return str(exc),400
    except Exception:
        db.rollback(); db.close(); raise
    db.close(); return redirect(f'/customers/{customer_id}')

@app.route('/customer-dues')
def customer_dues():
    db=get_db(); c=db.cursor()
    c.execute("""SELECT id,customer_code,name,phone,due FROM (
      SELECT cu.id,cu.customer_code,cu.name,cu.phone,
      ROUND(MAX(cu.opening_due-COALESCE((SELECT SUM(cc.amount) FROM customer_collections cc WHERE cc.customer_id=cu.id AND cc.sale_id IS NULL),0),0)
      + COALESCE((SELECT SUM(s.grand_total-s.paid) FROM sales s WHERE s.customer_id=cu.id AND s.status<>'CANCELLED'),0),2) AS due
      FROM customers cu WHERE cu.is_active=1
      ) WHERE due>0.009 ORDER BY due DESC,name COLLATE NOCASE""")
    rows=c.fetchall(); total=round(sum(r[4] for r in rows),2); db.close()
    return render_template('customer_dues.html',customers=rows,total=total)

@app.route('/sales')
def sales_list():
    db=get_db(); c=db.cursor()
    c.execute("SELECT id,sale_no,sale_date,customer_name,grand_total,paid,ROUND(grand_total-paid,2),payment_mode,status FROM sales ORDER BY id DESC LIMIT 500")
    rows=c.fetchall(); db.close()
    return render_template('sales_list.html', sales=rows)

@app.route('/sales/new')
def sales_new():
    db=get_db(); c=db.cursor()
    c.execute("SELECT id,name,batch_no,quantity,mrp,purchase_price,expiry_date,barcode FROM medicines WHERE COALESCE(quantity,0)>0 ORDER BY name COLLATE NOCASE,batch_no")
    medicines=c.fetchall(); c.execute("SELECT id,customer_code,name,phone FROM customers WHERE is_active=1 ORDER BY name COLLATE NOCASE"); customers=c.fetchall(); db.close()
    from datetime import date
    return render_template('sales_new.html', medicines=medicines, customers=customers, today=date.today().isoformat())

@app.route('/sales/save', methods=['POST'])
def sales_save():
    from datetime import date
    try:
        sale_date=request.form.get('sale_date') or date.today().isoformat()
        date.fromisoformat(sale_date)
        ids=request.form.getlist('medicine_id[]'); quantities=request.form.getlist('quantity[]'); rates=request.form.getlist('sale_rate[]'); frees=request.form.getlist('free_quantity[]'); hsns=request.form.getlist('hsn_code[]'); taxes=request.form.getlist('gst_rate[]')
        if not ids or len(ids)!=len(quantities) or len(ids)!=len(rates) or len(ids)!=len(frees) or len(ids)!=len(hsns) or len(ids)!=len(taxes): raise ValueError('Add at least one complete medicine row.')
        discount=float(request.form.get('discount') or 0); paid=float(request.form.get('paid') or 0); discount_percent=float(request.form.get('discount_percent') or 0)
        if not math.isfinite(discount) or not math.isfinite(paid) or not math.isfinite(discount_percent) or discount<0 or paid<0 or not 0<=discount_percent<=100: raise ValueError('Discount and paid amount must be valid non-negative amounts.')
        customer_id_raw=request.form.get('customer_id','').strip()
        customer_id=int(customer_id_raw) if customer_id_raw else None
        customer=request.form.get('customer_name','').strip() or 'Walk-in Customer'
        phone=request.form.get('customer_phone','').strip()
        mode=request.form.get('payment_mode','Cash').strip() or 'Cash'
        if mode not in ('Cash','UPI','Card','Bank','Credit','Mixed'): raise ValueError('Select a valid payment mode.')
        requested=[]
        for raw_id,raw_qty,raw_rate,raw_free,raw_hsn,raw_tax in zip(ids,quantities,rates,frees,hsns,taxes):
            mid=int(raw_id); qty=int(raw_qty); rate=float(raw_rate); free=max(0,int(raw_free or 0)); hsn=raw_hsn.strip()[:20]; tax=float(raw_tax or 0)
            if qty<=0 or rate<0 or not math.isfinite(rate) or tax not in (0,5,12,18,28): raise ValueError('Check quantity, rate and GST rate (0, 5, 12, 18 or 28).')
            requested.append((mid,qty,rate,free,hsn,tax))
        if len({x[0] for x in requested})!=len(requested): raise ValueError('Do not repeat the same batch in multiple rows.')
    except (ValueError,TypeError):
        return 'Please check date, medicine batches, quantities, rates, discount and payment.',400
    db=get_db(); c=db.cursor()
    try:
        db.execute('BEGIN IMMEDIATE'); prepared=[]; subtotal=0.0
        if customer_id is not None:
            c.execute('SELECT name,phone FROM customers WHERE id=? AND is_active=1',(customer_id,)); registered=c.fetchone()
            if not registered: raise ValueError('Selected customer is unavailable or inactive.')
            customer,phone=registered
        for mid,qty,rate,free,hsn,tax in requested:
            c.execute('SELECT id,name,batch_no,quantity,mrp,purchase_price,expiry_date FROM medicines WHERE id=?',(mid,)); med=c.fetchone()
            if not med: raise ValueError('A selected medicine batch no longer exists.')
            if (med[3] or 0)<qty+free: raise ValueError(f'Insufficient stock: {med[1]} / {med[2] or "No batch"}. Available: {med[3] or 0}.')
            if med[6]:
                try: expiry=date.fromisoformat(med[6])
                except ValueError: expiry=None
                if expiry and expiry<date.today(): raise ValueError(f'Expired batch cannot be sold: {med[1]} / {med[2] or "No batch"}.')
            line=round(qty*rate,2); subtotal=round(subtotal+line,2); prepared.append((med,qty,rate,line,free,hsn,tax))
        if discount_percent: discount=round(subtotal*discount_percent/100,2)
        if discount>subtotal: raise ValueError('Discount cannot exceed subtotal.')
        taxable_after_discount=max(0,subtotal-discount); gst_total=0.0
        for med,qty,rate,line,free,hsn,tax in prepared:
            gst_total += round(max(0,line-(discount*line/subtotal if subtotal else 0))*tax/100,2)
        gst_total=round(gst_total,2); grand=round(taxable_after_discount+gst_total,2)
        if paid>grand: raise ValueError('Paid amount cannot exceed bill total.')
        prefix='AYN-'+sale_date.replace('-','')+'-'
        c.execute('SELECT sale_no FROM sales WHERE sale_no LIKE ? ORDER BY id DESC LIMIT 1',(prefix+'%',)); last=c.fetchone(); seq=1
        if last:
            try: seq=int(last[0].rsplit('-',1)[1])+1
            except (ValueError,IndexError): seq=1
        sale_no=f'{prefix}{seq:04d}'
        c.execute('INSERT INTO sales(sale_no,sale_date,customer_name,customer_phone,subtotal,discount,grand_total,paid,payment_mode,customer_id,gst_total,discount_percent) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(sale_no,sale_date,customer,phone,subtotal,discount,grand,paid,mode,customer_id,gst_total,discount_percent))
        sale_id=c.lastrowid
        for med,qty,rate,line,free,hsn,tax in prepared:
            c.execute('UPDATE medicines SET quantity=COALESCE(quantity,0)-? WHERE id=? AND COALESCE(quantity,0)>=?',(qty+free,med[0],qty+free))
            if c.rowcount!=1: raise ValueError(f'Stock changed while billing: {med[1]}. Please retry.')
            c.execute('INSERT INTO sale_items(sale_id,medicine_id,medicine_name,batch_no,expiry_date,quantity,sale_rate,purchase_rate,line_total,free_quantity,mrp,hsn_code,gst_rate,taxable_value,sgst_amount,cgst_amount) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',(sale_id,med[0],med[1],med[2] or '',med[6] or '',qty,rate,med[5] or 0,line,free,med[4] or 0,hsn,tax,round(max(0,line-(discount*line/subtotal if subtotal else 0)),2),round(max(0,line-(discount*line/subtotal if subtotal else 0))*tax/200,2),round(max(0,line-(discount*line/subtotal if subtotal else 0))*tax/200,2)))
        db.commit()
    except ValueError as exc:
        db.rollback(); db.close(); return str(exc),400
    except Exception:
        db.rollback(); db.close(); raise
    db.close(); return redirect(f'/sales/{sale_id}')

@app.route('/sales/<int:sale_id>')
def sales_detail(sale_id):
    db=get_db(); c=db.cursor()
    c.execute('SELECT id,sale_no,sale_date,customer_name,customer_phone,subtotal,discount,grand_total,paid,payment_mode,status,gst_total FROM sales WHERE id=?',(sale_id,)); sale=c.fetchone()
    if not sale: db.close(); return 'Sales invoice not found.',404
    c.execute('SELECT medicine_name,batch_no,expiry_date,quantity,sale_rate,line_total,free_quantity,hsn_code,gst_rate,sgst_amount,cgst_amount,mrp FROM sale_items WHERE sale_id=? ORDER BY id',(sale_id,)); items=c.fetchall()
    c.execute('SELECT business_name,gstin,state_name,registration_type FROM gst_settings WHERE id=1')
    gst_settings=c.fetchone()
    db.close()
    return render_template('sales_detail.html',sale=sale,items=items,gst_settings=gst_settings)


# ---------------- V18: SALES RETURN & REFUND ----------------
@app.route('/sales/<int:sale_id>/return')
def sales_return_form(sale_id):
    db=get_db(); c=db.cursor()
    c.execute('SELECT id,sale_no,sale_date,customer_name,grand_total,subtotal,discount FROM sales WHERE id=?',(sale_id,)); sale=c.fetchone()
    if not sale: db.close(); return 'Sales invoice not found.',404
    c.execute('''SELECT si.id,si.medicine_name,si.batch_no,si.quantity,si.sale_rate,
        COALESCE((SELECT SUM(sri.quantity) FROM sale_return_items sri WHERE sri.sale_item_id=si.id),0) returned_qty
        FROM sale_items si WHERE si.sale_id=? ORDER BY si.id''',(sale_id,))
    items=c.fetchall(); db.close()
    return render_template('sales_return.html',sale=sale,items=items)

@app.route('/sales/<int:sale_id>/return/save',methods=['POST'])
def sales_return_save(sale_id):
    from datetime import date
    try:
        return_date=request.form.get('return_date') or date.today().isoformat(); date.fromisoformat(return_date)
        reason=request.form.get('reason','').strip()
        mode=request.form.get('refund_mode','Cash').strip()
        if mode not in ('Cash','UPI','Card','Bank','Credit Note'): raise ValueError()
        ids=request.form.getlist('sale_item_id[]'); qtys=request.form.getlist('quantity[]')
        if not ids or len(ids)!=len(qtys): raise ValueError()
        requested=[]
        for raw_id,raw_qty in zip(ids,qtys):
            iid=int(raw_id); qty=int(raw_qty)
            if qty<0: raise ValueError()
            if qty: requested.append((iid,qty))
        if not requested or len({x[0] for x in requested})!=len(requested): raise ValueError()
    except (ValueError,TypeError): return 'Invalid return date, quantities or refund method.',400
    db=get_db(); c=db.cursor()
    try:
        db.execute('BEGIN IMMEDIATE')
        c.execute('SELECT id,sale_no,grand_total,subtotal,discount FROM sales WHERE id=?',(sale_id,)); sale=c.fetchone()
        if not sale: raise ValueError('Sales invoice not found.')
        factor=(sale[2]/sale[3]) if sale[3] else 0
        prepared=[]; total_refund=0.0
        for iid,qty in requested:
            c.execute('SELECT id,medicine_name,batch_no,quantity,sale_rate FROM sale_items WHERE id=? AND sale_id=?',(iid,sale_id)); item=c.fetchone()
            if not item: raise ValueError('A returned item does not belong to this invoice.')
            c.execute('SELECT COALESCE(SUM(quantity),0) FROM sale_return_items WHERE sale_item_id=?',(iid,)); already=c.fetchone()[0]
            if qty>item[3]-already: raise ValueError(f'Return quantity exceeds remaining sold quantity for {item[1]}.')
            value=round(qty*item[4]*factor,2); total_refund=round(total_refund+value,2)
            prepared.append((item,qty,value))
        prefix='RET-'+return_date.replace('-','')+'-'
        c.execute('SELECT return_no FROM sale_returns WHERE return_no LIKE ? ORDER BY id DESC LIMIT 1',(prefix+'%',)); last=c.fetchone(); seq=1
        if last:
            try: seq=int(last[0].rsplit('-',1)[1])+1
            except (ValueError,IndexError): seq=1
        return_no=f'{prefix}{seq:04d}'
        c.execute('INSERT INTO sale_returns(return_no,sale_id,return_date,reason,refund_amount,refund_mode) VALUES(?,?,?,?,?,?)',(return_no,sale_id,return_date,reason,total_refund,mode))
        rid=c.lastrowid
        for item,qty,value in prepared:
            c.execute('INSERT INTO sale_return_items(return_id,sale_item_id,medicine_name,batch_no,quantity,sale_rate,refund_value,disposition) VALUES(?,?,?,?,?,?,?,?)',(rid,item[0],item[1],item[2] or '',qty,item[4],value,'QUARANTINE'))
        c.commit()
    except ValueError as exc:
        db.rollback(); db.close(); return str(exc),400
    except Exception:
        db.rollback(); db.close(); raise
    db.close(); return redirect(f'/sales/{sale_id}/returns')

@app.route('/sales/<int:sale_id>/returns')
def sales_return_history(sale_id):
    db=get_db(); c=db.cursor()
    c.execute('SELECT id,sale_no FROM sales WHERE id=?',(sale_id,)); sale=c.fetchone()
    if not sale: db.close(); return 'Sales invoice not found.',404
    c.execute('SELECT id,return_no,return_date,reason,refund_amount,refund_mode FROM sale_returns WHERE sale_id=? ORDER BY id DESC',(sale_id,)); returns=c.fetchall()
    c.execute('SELECT COALESCE(SUM(refund_amount),0) FROM sale_returns WHERE sale_id=?',(sale_id,)); total=c.fetchone()[0] or 0
    db.close(); return render_template('sales_return_history.html',sale=sale,returns=returns,total=total)



# V21: Expense Management
EXPENSE_CATEGORIES = [
    'Rent', 'Staff Salary', 'Electricity', 'Internet & Phone', 'Transport',
    'Packaging', 'Office Supplies', 'Maintenance', 'License & Fees',
    'Bank Charges', 'Other'
]
PAYMENT_MODES = ['Cash', 'UPI', 'Card', 'Bank Transfer']

@app.route('/expenses', methods=['GET', 'POST'])
def expenses():
    db = get_db(); c = db.cursor()
    if request.method == 'POST':
        expense_date = request.form.get('expense_date', '').strip()
        category = request.form.get('category', '').strip()
        description = request.form.get('description', '').strip()
        mode = request.form.get('payment_mode', 'Cash').strip()
        reference = request.form.get('reference', '').strip()
        notes = request.form.get('notes', '').strip()
        try:
            amount = round(float(request.form.get('amount', '0')), 2)
            from datetime import date
            date.fromisoformat(expense_date)
            if amount <= 0 or category not in EXPENSE_CATEGORIES or mode not in PAYMENT_MODES or not description:
                raise ValueError('Invalid expense details.')
            prefix = 'EXP-' + expense_date.replace('-', '') + '-'
            c.execute('SELECT expense_no FROM expenses WHERE expense_no LIKE ? ORDER BY id DESC LIMIT 1', (prefix + '%',))
            last = c.fetchone(); seq = 1
            if last:
                try: seq = int(last[0].rsplit('-', 1)[1]) + 1
                except (ValueError, IndexError): seq = 1
            expense_no = f'{prefix}{seq:04d}'
            c.execute('''INSERT INTO expenses(expense_no,expense_date,category,description,amount,payment_mode,reference,notes)
                         VALUES(?,?,?,?,?,?,?,?)''', (expense_no, expense_date, category, description, amount, mode, reference, notes))
            db.commit(); db.close()
            return redirect(url_for('expenses', saved=expense_no))
        except (ValueError, TypeError):
            db.close(); return 'Invalid expense: enter a valid date, category, description and positive amount.', 400
    start = request.args.get('start', '').strip(); end = request.args.get('end', '').strip()
    category_filter = request.args.get('category', '').strip()
    where = ["status='ACTIVE'"]; args = []
    if start: where.append('expense_date >= ?'); args.append(start)
    if end: where.append('expense_date <= ?'); args.append(end)
    if category_filter in EXPENSE_CATEGORIES: where.append('category = ?'); args.append(category_filter)
    c.execute('SELECT id,expense_no,expense_date,category,description,amount,payment_mode,reference FROM expenses WHERE ' + ' AND '.join(where) + ' ORDER BY expense_date DESC,id DESC', args)
    rows = c.fetchall()
    c.execute('SELECT COALESCE(SUM(amount),0),COUNT(*) FROM expenses WHERE ' + ' AND '.join(where), args)
    total, count = c.fetchone()
    db.close()
    return render_template('expenses.html', expenses=rows, total=total, count=count,
                           categories=EXPENSE_CATEGORIES, modes=PAYMENT_MODES,
                           start=start, end=end, category_filter=category_filter,
                           saved=request.args.get('saved', ''))

@app.route('/expenses/<int:expense_id>/void', methods=['POST'])
def expense_void(expense_id):
    db = get_db(); c = db.cursor()
    c.execute("UPDATE expenses SET status='VOID' WHERE id=? AND status='ACTIVE'", (expense_id,))
    db.commit(); changed = c.rowcount; db.close()
    if not changed: return 'Expense not found or already void.', 404
    return redirect(url_for('expenses'))


@app.route('/reports/profit-loss')
def profit_loss_report():
    """Period P&L using sales, completed refunds, sold-item costs and active expenses."""
    from datetime import date
    start = request.args.get('start', '').strip()
    end = request.args.get('end', '').strip()
    try:
        if start: date.fromisoformat(start)
        if end: date.fromisoformat(end)
        if start and end and start > end: raise ValueError
    except ValueError:
        return 'Invalid date range. Use YYYY-MM-DD and ensure start is not after end.', 400

    db = get_db(); c = db.cursor()
    sales_where = ["s.status <> 'CANCELLED'"]; sales_args = []
    return_where = ["sr.status = 'COMPLETED'"]; return_args = []
    expense_where = ["e.status = 'ACTIVE'"]; expense_args = []
    if start:
        sales_where.append('s.sale_date >= ?'); sales_args.append(start)
        return_where.append('sr.return_date >= ?'); return_args.append(start)
        expense_where.append('e.expense_date >= ?'); expense_args.append(start)
    if end:
        sales_where.append('s.sale_date <= ?'); sales_args.append(end)
        return_where.append('sr.return_date <= ?'); return_args.append(end)
        expense_where.append('e.expense_date <= ?'); expense_args.append(end)

    c.execute('SELECT COALESCE(SUM(s.grand_total),0), COUNT(*) FROM sales s WHERE ' + ' AND '.join(sales_where), sales_args)
    gross_sales, sale_count = c.fetchone()
    c.execute('SELECT COALESCE(SUM(sr.refund_amount),0), COUNT(*) FROM sale_returns sr WHERE ' + ' AND '.join(return_where), return_args)
    sales_returns, return_count = c.fetchone()
    c.execute('SELECT COALESCE(SUM(si.quantity * si.purchase_rate),0) FROM sale_items si JOIN sales s ON s.id=si.sale_id WHERE ' + ' AND '.join(sales_where), sales_args)
    cost_of_goods = c.fetchone()[0] or 0
    c.execute('SELECT COALESCE(SUM(e.amount),0), COUNT(*) FROM expenses e WHERE ' + ' AND '.join(expense_where), expense_args)
    total_expenses, expense_count = c.fetchone()
    c.execute('SELECT e.category, COALESCE(SUM(e.amount),0) AS amount FROM expenses e WHERE ' + ' AND '.join(expense_where) + ' GROUP BY e.category ORDER BY amount DESC, e.category', expense_args)
    expense_breakdown = c.fetchall()
    db.close()

    net_sales = round((gross_sales or 0) - (sales_returns or 0), 2)
    gross_profit = round(net_sales - (cost_of_goods or 0), 2)
    net_profit = round(gross_profit - (total_expenses or 0), 2)
    margin = round((gross_profit / net_sales) * 100, 2) if net_sales else 0
    return render_template('profit_loss.html', start=start, end=end,
        gross_sales=round(gross_sales or 0,2), sales_returns=round(sales_returns or 0,2),
        net_sales=net_sales, sale_count=sale_count, return_count=return_count,
        cost_of_goods=round(cost_of_goods or 0,2), gross_profit=gross_profit,
        total_expenses=round(total_expenses or 0,2), expense_count=expense_count,
        net_profit=net_profit, margin=margin, expense_breakdown=expense_breakdown)


@app.route('/gst-tax', methods=['GET', 'POST'])
def gst_tax_report():
    """GST setup and purchase input-tax register; does not fabricate sales GST."""
    from datetime import date
    db = get_db(); c = db.cursor()
    if request.method == 'POST':
        business_name = request.form.get('business_name', '').strip()
        gstin = request.form.get('gstin', '').strip().upper()
        state_name = request.form.get('state_name', '').strip()
        registration_type = request.form.get('registration_type', 'Unregistered').strip()
        if registration_type not in ('Regular', 'Composition', 'Unregistered') or len(gstin) > 15 or (gstin and len(gstin) != 15):
            db.close(); return 'Enter a valid GSTIN (15 characters) or leave it blank, and select a valid registration type.', 400
        c.execute("UPDATE gst_settings SET business_name=?,gstin=?,state_name=?,registration_type=?,updated_at=CURRENT_TIMESTAMP WHERE id=1",
                  (business_name, gstin, state_name, registration_type))
        db.commit(); db.close()
        return redirect(url_for('gst_tax_report', saved='1'))
    start = request.args.get('start', '').strip(); end = request.args.get('end', '').strip()
    try:
        if start: date.fromisoformat(start)
        if end: date.fromisoformat(end)
        if start and end and start > end: raise ValueError
    except ValueError:
        db.close(); return 'Invalid date range. Use YYYY-MM-DD and ensure start is not after end.', 400
    c.execute('SELECT business_name,gstin,state_name,registration_type FROM gst_settings WHERE id=1')
    settings = c.fetchone()
    where = ["COALESCE(status,'ACTIVE') <> 'CANCELLED'"]; args = []
    if start: where.append('purchase_date >= ?'); args.append(start)
    if end: where.append('purchase_date <= ?'); args.append(end)
    c.execute('SELECT p.id,p.invoice_no,p.purchase_date,s.name,p.subtotal,p.tax,p.grand_total,p.status FROM purchases p JOIN suppliers s ON s.id=p.supplier_id WHERE ' + ' AND '.join('p.' + x if x.startswith('purchase_date') else x.replace('status', 'p.status') for x in where) + ' ORDER BY p.purchase_date DESC,p.id DESC', args)
    purchases = c.fetchall()
    c.execute('SELECT COALESCE(SUM(tax),0),COUNT(*) FROM purchases WHERE ' + ' AND '.join(where), args)
    input_tax_total, invoice_count = c.fetchone()
    db.close()
    return render_template('gst_tax.html', settings=settings, purchases=purchases,
        input_tax_total=round(input_tax_total or 0,2), invoice_count=invoice_count,
        start=start, end=end, saved=request.args.get('saved') == '1')


@app.route('/barcodes')
def barcode_management():
    """Barcode lookup and print-label workspace. Codes are internal AYN SKU values."""
    search = request.args.get('search', '').strip()
    db = get_db(); c = db.cursor()
    if search:
        like = f'%{search}%'
        c.execute("SELECT id,name,batch_no,barcode,mrp,quantity,expiry_date FROM medicines WHERE name LIKE ? OR batch_no LIKE ? OR barcode LIKE ? ORDER BY name COLLATE NOCASE,batch_no", (like,like,like))
    else:
        c.execute("SELECT id,name,batch_no,barcode,mrp,quantity,expiry_date FROM medicines ORDER BY name COLLATE NOCASE,batch_no LIMIT 500")
    rows = c.fetchall(); db.close()
    return render_template('barcodes.html', medicines=rows, search=search)

@app.route('/barcodes/print/<int:medicine_id>')
def barcode_print_one(medicine_id):
    db=get_db(); c=db.cursor()
    c.execute('SELECT id,name,batch_no,barcode,mrp,expiry_date FROM medicines WHERE id=?',(medicine_id,))
    medicine=c.fetchone(); db.close()
    if not medicine: return 'Medicine not found.',404
    return render_template('barcode_print.html', medicines=[medicine], title='Medicine Barcode Label')

@app.route('/barcodes/print-sheet', methods=['POST'])
def barcode_print_sheet():
    ids=[]
    for raw in request.form.getlist('medicine_id'):
        try: ids.append(int(raw))
        except (ValueError,TypeError): pass
    ids=list(dict.fromkeys(ids))[:100]
    if not ids: return 'Select at least one medicine to print.',400
    marks=','.join('?' for _ in ids)
    db=get_db(); c=db.cursor()
    c.execute(f'SELECT id,name,batch_no,barcode,mrp,expiry_date FROM medicines WHERE id IN ({marks}) ORDER BY name COLLATE NOCASE,batch_no',ids)
    rows=c.fetchall(); db.close()
    if not rows: return 'No selected medicines found.',404
    return render_template('barcode_print.html', medicines=rows, title='Medicine Barcode Labels')



@app.route('/database-backup')
@admin_required
def database_backup_page():
    return render_template('database_backup.html')

@app.route('/database-backup/download')
@admin_required
def database_backup_download():
    """Download a verified SQLite database snapshot, not a text SQL dump."""
    import io
    from datetime import datetime
    from flask import send_file

    db = get_db()
    target = sqlite3.connect(':memory:')
    try:
        # SQLite's backup API includes committed WAL content in a consistent snapshot.
        db.backup(target)
        check = target.execute('PRAGMA integrity_check').fetchone()
        if not check or str(check[0]).strip().lower() != 'ok':
            return 'Backup verification failed. No file was downloaded.', 500

        # Serialize the verified database as a real SQLite file. A .sql file made
        # from iterdump() is text and cannot be treated as a database backup.
        if not hasattr(target, 'serialize'):
            return 'This Python SQLite build cannot create a binary database backup.', 500
        payload = target.serialize()
        if not payload or not payload.startswith(b'SQLite format 3\x00'):
            return 'Backup file format verification failed. No file was downloaded.', 500

        stream = io.BytesIO(payload)
        filename = 'AYNOVA_ERP_backup_' + datetime.now().strftime('%Y%m%d_%H%M%S') + '.db'
        response = send_file(
            stream,
            mimetype='application/vnd.sqlite3',
            as_attachment=True,
            download_name=filename,
            max_age=0
        )
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        return response
    finally:
        target.close()
        db.close()

@app.route('/manifest.webmanifest')
def pwa_manifest():
    from flask import send_from_directory
    return send_from_directory(os.path.dirname(os.path.abspath(__file__)), 'manifest.webmanifest', mimetype='application/manifest+json')

@app.route('/sw.js')
def service_worker():
    from flask import send_from_directory
    response = send_from_directory(os.path.dirname(os.path.abspath(__file__)), 'sw.js', mimetype='application/javascript')
    response.headers['Service-Worker-Allowed'] = '/'
    response.headers['Cache-Control'] = 'no-cache'
    return response

@app.route('/offline')
def offline_page():
    return render_template('offline.html')

@app.after_request
def add_pwa_support(response):
    if response.mimetype == 'text/html' and response.direct_passthrough is False:
        try:
            body = response.get_data(as_text=True)
            pwa_head = '<link rel="manifest" href="/manifest.webmanifest"><meta name="theme-color" content="#174d35"><meta name="mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-capable" content="yes"><meta name="apple-mobile-web-app-title" content="AYNOVA ERP"><link rel="apple-touch-icon" href="/static/icons/aynova-192.png">'
            pwa_script = '<script>if("serviceWorker" in navigator){window.addEventListener("load",()=>navigator.serviceWorker.register("/sw.js").catch(()=>{}));}</script>'
            if '</head>' in body and 'rel="manifest"' not in body:
                body = body.replace('</head>', pwa_head + '</head>', 1)
            if '</body>' in body and 'navigator.serviceWorker.register' not in body:
                body = body.replace('</body>', pwa_script + '</body>', 1)
            response.set_data(body)
        except Exception:
            pass
    return response

if __name__ == '__main__':
    app.run(host='0.0.0.0', port=5000, debug=False)
