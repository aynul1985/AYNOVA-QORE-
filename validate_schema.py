#!/usr/bin/env python3
"""Static safety checks for the AYNOVA QORE PostgreSQL foundation.
Does not replace execution against a real PostgreSQL server.
"""
from pathlib import Path
import re, sys
SQL = Path(__file__).parent / 'database' / '001_pan_india_core.sql'
s = SQL.read_text(encoding='utf-8')
checks=[]
def check(name, ok, detail=''):
    checks.append((name, bool(ok), detail))

# Structural checks
check('BEGIN/COMMIT transaction wrapper', bool(re.search(r'^BEGIN;\s', s, re.M)) and s.strip().endswith('COMMIT;'))
check('No destructive DROP statements', not re.search(r'\bDROP\s+(TABLE|SCHEMA|DATABASE)\b', s, re.I))
tables = re.findall(r'CREATE TABLE IF NOT EXISTS\s+(\w+)\s*\((.*?)\n\);', s, re.I|re.S)
table_map = {n: body for n,body in tables}
check('Core tables declared', len(table_map) >= 20, f'{len(table_map)} tables found')
# All RLS target tables must exist and carry tenant_id.
rls_block = re.search(r"FOREACH t IN ARRAY ARRAY\[(.*?)\] LOOP", s, re.S)
rls_names = re.findall(r"'([a-z_]+)'", rls_block.group(1)) if rls_block else []
missing=[]; no_tenant=[]
for n in rls_names:
    if n not in table_map: missing.append(n)
    elif not re.search(r'\btenant_id\b', table_map[n], re.I): no_tenant.append(n)
check('RLS target tables exist', not missing, ','.join(missing))
check('RLS targets have tenant_id', not no_tenant, ','.join(no_tenant))
# Verify composite FK referenced keys have matching unique constraints / primary keys.
# These are the cross-tenant references in the line-item and stock tables.
for tbl in ('medicine_batches','purchase_invoices','sales_invoices','suppliers','customers','gst_registrations','outlets','business_entities'):
    body=table_map.get(tbl,'')
    check(f'{tbl} has tenant-scoped id uniqueness', bool(re.search(r'UNIQUE\s*\(\s*tenant_id\s*,\s*id\s*\)', body, re.I)) or bool(re.search(r'PRIMARY KEY\s*\(\s*tenant_id\s*,\s*id\s*\)',body,re.I)), 'required by composite tenant foreign keys')
check('RLS uses transaction/session tenant context', "current_setting(''app.tenant_id'',true)" in s)
check('Tax rates are effective-dated', all(x in table_map.get('tax_rate_versions','') for x in ('effective_from','effective_to','hsn_code')))
check('Invoice tax snapshots stored', all(x in table_map.get('sales_invoice_lines','') for x in ('hsn_snapshot','gst_rate_percent','cgst','sgst','igst')))
check('State master seeded', len(re.findall(r"\('(?:0[1-9]|[1-3][0-9])','[^']+',(?:TRUE|FALSE)\)", s)) >= 36)
check('No hard-coded GST rate values', not re.search(r'gst_rate\s*=\s*(5|12|18|28)',s,re.I))

for name,ok,detail in checks:
    print(f"{'PASS' if ok else 'FAIL'} | {name}" + (f" — {detail}" if detail else ''))
failed=[x for x in checks if not x[1]]
print(f'RESULT: {len(checks)-len(failed)}/{len(checks)} PASS; {len(failed)} FAIL')
if failed: sys.exit(1)
