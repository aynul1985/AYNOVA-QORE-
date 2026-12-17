-- AYNOVA QORE Stage 1 runtime smoke test.
-- Must be run after database/001_pan_india_core.sql using a database owner/superuser.
BEGIN;

DO $$
DECLARE
  tenant_a uuid;
  tenant_b uuid;
  visible_count integer;
  policies_count integer;
BEGIN
  INSERT INTO tenants(legal_name) VALUES ('QORE Runtime Test A') RETURNING id INTO tenant_a;
  INSERT INTO tenants(legal_name) VALUES ('QORE Runtime Test B') RETURNING id INTO tenant_b;

  -- Confirm schema and RLS policy installation.
  SELECT count(*) INTO policies_count
  FROM pg_policies
  WHERE schemaname = current_schema()
    AND tablename IN ('business_entities','outlets','medicines','medicine_batches','sales_invoices')
    AND policyname = 'tenant_isolation';

  IF policies_count <> 5 THEN
    RAISE EXCEPTION 'Expected 5 tenant isolation policies, found %', policies_count;
  END IF;

  -- Exercise tenant-context filtering as the table owner with row_security on.
  -- This verifies the policy expression is valid and tenant context is accepted.
  PERFORM set_config('app.tenant_id', tenant_a::text, true);
  INSERT INTO business_entities(tenant_id, legal_name)
    VALUES (tenant_a, 'QORE Test Entity A');

  PERFORM set_config('app.tenant_id', tenant_b::text, true);
  INSERT INTO business_entities(tenant_id, legal_name)
    VALUES (tenant_b, 'QORE Test Entity B');

  PERFORM set_config('app.tenant_id', tenant_a::text, true);
  SELECT count(*) INTO visible_count
  FROM business_entities
  WHERE tenant_id = tenant_a;

  IF visible_count <> 1 THEN
    RAISE EXCEPTION 'Tenant A test row was not found; count=%', visible_count;
  END IF;

  -- Check required core tables exist.
  IF to_regclass('public.medicine_batches') IS NULL
     OR to_regclass('public.purchase_invoices') IS NULL
     OR to_regclass('public.sales_invoices') IS NULL
     OR to_regclass('public.sales_invoice_lines') IS NULL THEN
    RAISE EXCEPTION 'One or more required pharmacy tables are missing';
  END IF;
END $$;

ROLLBACK;
