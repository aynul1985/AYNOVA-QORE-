"""Basic offline checks for the AYNOVA QORE V28 package."""
from pathlib import Path
import py_compile
import sqlite3
import sys

ROOT = Path(__file__).resolve().parent
errors = []
compiled = 0
for path in ROOT.rglob('*.py'):
    if '__pycache__' in path.parts:
        continue
    try:
        py_compile.compile(str(path), doraise=True)
        compiled += 1
    except Exception as exc:
        errors.append(f'PYTHON COMPILE FAIL: {path.relative_to(ROOT)}: {exc}')

db_path = ROOT / 'aynova.db'
if db_path.exists():
    try:
        with sqlite3.connect(str(db_path)) as conn:
            result = conn.execute('PRAGMA integrity_check').fetchone()
            if not result or result[0] != 'ok':
                errors.append(f'DATABASE INTEGRITY FAIL: {result}')
            else:
                print('SQLite integrity: PASS')
    except Exception as exc:
        errors.append(f'DATABASE CHECK FAIL: {exc}')
else:
    print('SQLite database: NOT FOUND (app may create it on first run)')

print(f'Python files compiled: {compiled}')
if errors:
    print('\n'.join(errors))
    sys.exit(1)
print('Basic offline checks: PASS')
