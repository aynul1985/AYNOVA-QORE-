"""Offline integration checks for AYNOVA QORE. No live pharmacy data is modified."""
from __future__ import annotations
import importlib.util
from contextlib import closing
import shutil
import sqlite3
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
errors: list[str] = []

# 1) Re-run schema creation against an isolated copy to check migration idempotence.
with tempfile.TemporaryDirectory(prefix='aynova_check_') as tmp:
    tmp_path = Path(tmp)
    test_db = tmp_path / 'aynova_test.db'
    shutil.copy2(ROOT / 'aynova.db', test_db)
    import database
    original_db_path = database.DB_PATH
    try:
        database.DB_PATH = str(test_db)
        database.create_tables()
        database.create_tables()
        with sqlite3.connect(test_db) as con:
            integrity = con.execute('PRAGMA integrity_check').fetchone()[0]
            fk_errors = con.execute('PRAGMA foreign_key_check').fetchall()
            tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if integrity != 'ok': errors.append(f'Schema migration integrity failed: {integrity}')
        if fk_errors: errors.append(f'Foreign key violations: {fk_errors[:5]}')
        required = {'medicines','purchases','purchase_items','supplier_payments','supplier_payment_allocations',
                    'sales','sale_items','sale_returns','sale_return_items','customers','customer_collections',
                    'expenses','gst_settings','users','auth_events'}
        missing = sorted(required - tables)
        if missing: errors.append(f'Missing required tables: {missing}')
        print('Database migration idempotence: ' + ('PASS' if not errors else 'CHECK'))
        print('SQLite foreign-key check: ' + ('PASS' if not fk_errors else 'FAIL'))
    except Exception as exc:
        errors.append(f'Database migration test failed: {exc}')
    finally:
        database.DB_PATH = original_db_path

# 2) Parse every HTML template if Jinja2 is available (Flask dependency).
try:
    from jinja2 import Environment, FileSystemLoader
    env = Environment(loader=FileSystemLoader(str(ROOT / 'templates')))
    template_errors = []
    for template in sorted((ROOT / 'templates').glob('*.html')):
        try: env.get_template(template.name)
        except Exception as exc: template_errors.append(f'{template.name}: {exc}')
    if template_errors: errors.extend(template_errors)
    print(f'Jinja templates parsed: {len(list((ROOT / "templates").glob("*.html")))}; ' + ('PASS' if not template_errors else 'FAIL'))
except ImportError:
    print('Jinja template parse: SKIPPED (install Flask requirements first)')

# 3) Exercise backup/restore on a temporary database, never on the live database.
spec = importlib.util.spec_from_file_location('aynova_backup_restore', ROOT / 'backup_restore.py')
backup_module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(backup_module)
with tempfile.TemporaryDirectory(prefix='aynova_backup_check_') as tmp:
    tmp_path = Path(tmp)
    live = tmp_path / 'live.db'
    backups = tmp_path / 'backups'
    with closing(sqlite3.connect(live)) as con:
        con.execute('CREATE TABLE check_data(value TEXT)')
        con.execute("INSERT INTO check_data VALUES('before')")
        con.commit()
    old_db, old_dir = backup_module.DB, backup_module.BACKUP_DIR
    try:
        backup_module.DB, backup_module.BACKUP_DIR = live, backups
        made = backup_module.backup()
        with closing(sqlite3.connect(live)) as con:
            con.execute("UPDATE check_data SET value='after'")
            con.commit()
        backup_module.restore(made)
        with closing(sqlite3.connect(live)) as con:
            restored = con.execute('SELECT value FROM check_data').fetchone()[0]
        if restored != 'before': errors.append(f'Backup restore mismatch: {restored}')
        print('Backup + restore round-trip: ' + ('PASS' if restored == 'before' else 'FAIL'))
    except Exception as exc:
        errors.append(f'Backup/restore test failed: {exc}')
    finally:
        backup_module.DB, backup_module.BACKUP_DIR = old_db, old_dir

if errors:
    print('\nFAILURES:')
    for error in errors: print('- ' + error)
    raise SystemExit(1)
print('Offline integration checks: PASS')
