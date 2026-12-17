-- AYNOVA QORE Stage 1 PostgreSQL foundation
-- Generated replacement pack. Review and test in a non-production database first.
BEGIN;

CREATE EXTENSION IF NOT EXISTS pgcrypto;

CREATE TABLE IF NOT EXISTS tenants (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    legal_name text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    active boolean NOT NULL DEFAULT true
);

CREATE TABLE IF NOT EXISTS users (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    email text NOT NULL,
    display_name text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, email)
);

CREATE TABLE IF NOT EXISTS business_entities (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    legal_name text NOT NULL,
    trade_name text,
    pan text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS outlets (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    business_entity_id uuid NOT NULL,
    outlet_name text NOT NULL,
    address text,
    state_code char(2),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, business_entity_id)
      REFERENCES business_entities(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS gst_registrations (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    business_entity_id uuid NOT NULL,
    gstin varchar(15) NOT NULL,
    state_code char(2) NOT NULL,
    active boolean NOT NULL DEFAULT true,
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, gstin),
    FOREIGN KEY (tenant_id, business_entity_id)
      REFERENCES business_entities(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS suppliers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    supplier_name text NOT NULL,
    gstin varchar(15),
    phone text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS customers (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    customer_name text NOT NULL,
    phone text,
    gstin varchar(15),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS medicine_categories (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    category_name text NOT NULL,
    UNIQUE (tenant_id, id),
    UNIQUE (tenant_id, category_name)
);

CREATE TABLE IF NOT EXISTS medicines (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    category_id uuid,
    medicine_name text NOT NULL,
    generic_name text,
    manufacturer text,
    hsn_code text,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, category_id)
      REFERENCES medicine_categories(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS medicine_batches (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    medicine_id uuid NOT NULL,
    outlet_id uuid NOT NULL,
    batch_number text NOT NULL,
    expiry_month date NOT NULL,
    purchase_price numeric(14,2) NOT NULL DEFAULT 0 CHECK (purchase_price >= 0),
    selling_price numeric(14,2) NOT NULL DEFAULT 0 CHECK (selling_price >= 0),
    quantity_on_hand integer NOT NULL DEFAULT 0 CHECK (quantity_on_hand >= 0),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, medicine_id) REFERENCES medicines(tenant_id, id),
    FOREIGN KEY (tenant_id, outlet_id) REFERENCES outlets(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS stock_movements (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    batch_id uuid NOT NULL,
    movement_type text NOT NULL,
    quantity integer NOT NULL,
    reference_no text,
    created_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, batch_id) REFERENCES medicine_batches(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS purchase_invoices (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    outlet_id uuid NOT NULL,
    supplier_id uuid NOT NULL,
    invoice_number text NOT NULL,
    invoice_date date NOT NULL,
    total_amount numeric(14,2) NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, outlet_id) REFERENCES outlets(tenant_id, id),
    FOREIGN KEY (tenant_id, supplier_id) REFERENCES suppliers(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS purchase_invoice_lines (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    purchase_invoice_id uuid NOT NULL,
    batch_id uuid NOT NULL,
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price numeric(14,2) NOT NULL CHECK (unit_price >= 0),
    FOREIGN KEY (tenant_id, purchase_invoice_id) REFERENCES purchase_invoices(tenant_id, id),
    FOREIGN KEY (tenant_id, batch_id) REFERENCES medicine_batches(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS sales_invoices (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    outlet_id uuid NOT NULL,
    customer_id uuid,
    invoice_number text NOT NULL,
    invoice_date timestamptz NOT NULL DEFAULT now(),
    discount_amount numeric(14,2) NOT NULL DEFAULT 0,
    total_amount numeric(14,2) NOT NULL DEFAULT 0,
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, outlet_id) REFERENCES outlets(tenant_id, id),
    FOREIGN KEY (tenant_id, customer_id) REFERENCES customers(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS sales_invoice_lines (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    sales_invoice_id uuid NOT NULL,
    batch_id uuid NOT NULL,
    quantity integer NOT NULL CHECK (quantity > 0),
    unit_price numeric(14,2) NOT NULL CHECK (unit_price >= 0),
    hsn_snapshot text,
    gst_rate_percent numeric(5,2) NOT NULL DEFAULT 0,
    cgst numeric(14,2) NOT NULL DEFAULT 0,
    sgst numeric(14,2) NOT NULL DEFAULT 0,
    igst numeric(14,2) NOT NULL DEFAULT 0,
    FOREIGN KEY (tenant_id, sales_invoice_id) REFERENCES sales_invoices(tenant_id, id),
    FOREIGN KEY (tenant_id, batch_id) REFERENCES medicine_batches(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS payment_transactions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    sales_invoice_id uuid,
    purchase_invoice_id uuid,
    payment_mode text NOT NULL,
    amount numeric(14,2) NOT NULL CHECK (amount >= 0),
    paid_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (tenant_id, sales_invoice_id) REFERENCES sales_invoices(tenant_id, id),
    FOREIGN KEY (tenant_id, purchase_invoice_id) REFERENCES purchase_invoices(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS tax_rate_versions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    hsn_code text NOT NULL,
    gst_rate_percent numeric(5,2) NOT NULL CHECK (gst_rate_percent >= 0),
    effective_from date NOT NULL,
    effective_to date,
    UNIQUE (tenant_id, id)
);

CREATE TABLE IF NOT EXISTS prescriptions (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    customer_id uuid,
    prescriber_name text,
    prescription_date date,
    notes text,
    FOREIGN KEY (tenant_id, customer_id) REFERENCES customers(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS returns (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    sales_invoice_id uuid,
    return_date timestamptz NOT NULL DEFAULT now(),
    reason text,
    UNIQUE (tenant_id, id),
    FOREIGN KEY (tenant_id, sales_invoice_id) REFERENCES sales_invoices(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS return_lines (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    return_id uuid NOT NULL,
    batch_id uuid NOT NULL,
    quantity integer NOT NULL CHECK (quantity > 0),
    FOREIGN KEY (tenant_id, return_id) REFERENCES returns(tenant_id, id),
    FOREIGN KEY (tenant_id, batch_id) REFERENCES medicine_batches(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS expenses (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    outlet_id uuid,
    expense_date date NOT NULL DEFAULT CURRENT_DATE,
    description text NOT NULL,
    amount numeric(14,2) NOT NULL CHECK (amount >= 0),
    FOREIGN KEY (tenant_id, outlet_id) REFERENCES outlets(tenant_id, id)
);

CREATE TABLE IF NOT EXISTS audit_logs (
    id bigserial PRIMARY KEY,
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    actor_user_id uuid,
    action text NOT NULL,
    entity_type text NOT NULL,
    entity_id uuid,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS app_settings (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    tenant_id uuid NOT NULL REFERENCES tenants(id),
    setting_key text NOT NULL,
    setting_value jsonb NOT NULL DEFAULT '{}'::jsonb,
    UNIQUE (tenant_id, setting_key)
);

CREATE TABLE IF NOT EXISTS state_master (
    state_code char(2) PRIMARY KEY,
    state_name text NOT NULL,
    is_union_territory boolean NOT NULL DEFAULT false
);

INSERT INTO state_master(state_code, state_name, is_union_territory) VALUES
('01','Jammu and Kashmir',FALSE),('02','Himachal Pradesh',FALSE),
('03','Punjab',FALSE),('04','Chandigarh',TRUE),('05','Uttarakhand',FALSE),
('06','Haryana',FALSE),('07','Delhi',TRUE),('08','Rajasthan',FALSE),
('09','Uttar Pradesh',FALSE),('10','Bihar',FALSE),('11','Sikkim',FALSE),
('12','Arunachal Pradesh',FALSE),('13','Nagaland',FALSE),('14','Manipur',FALSE),
('15','Mizoram',FALSE),('16','Tripura',FALSE),('17','Meghalaya',FALSE),
('18','Assam',FALSE),('19','West Bengal',FALSE),('20','Jharkhand',FALSE),
('21','Odisha',FALSE),('22','Chhattisgarh',FALSE),('23','Madhya Pradesh',FALSE),
('24','Gujarat',FALSE),('25','Daman and Diu',TRUE),('26','Dadra and Nagar Haveli',TRUE),
('27','Maharashtra',FALSE),('28','Andhra Pradesh (Old)',FALSE),('29','Karnataka',FALSE),
('30','Goa',FALSE),('31','Lakshadweep',TRUE),('32','Kerala',FALSE),
('33','Tamil Nadu',FALSE),('34','Puducherry',TRUE),('35','Andaman and Nicobar Islands',TRUE),
('36','Telangana',FALSE),('37','Andhra Pradesh',FALSE),('38','Ladakh',TRUE)
ON CONFLICT (state_code) DO UPDATE SET state_name=EXCLUDED.state_name,
 is_union_territory=EXCLUDED.is_union_territory;

-- Tenant-scoped row-level security. The application must set app.tenant_id
-- for every transaction after authenticating the tenant.
DO $$
DECLARE t text;
BEGIN
  FOREACH t IN ARRAY ARRAY[
    'users','business_entities','outlets','gst_registrations','suppliers',
    'customers','medicine_categories','medicines','medicine_batches',
    'stock_movements','purchase_invoices','purchase_invoice_lines',
    'sales_invoices','sales_invoice_lines','payment_transactions',
    'tax_rate_versions','prescriptions','returns','return_lines',
    'expenses','audit_logs','app_settings'
  ] LOOP
    EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %I FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('DROP POLICY IF EXISTS tenant_isolation ON %I', t);
    EXECUTE format(
      'CREATE POLICY tenant_isolation ON %I USING (tenant_id = nullif(current_setting(''app.tenant_id'', true), '''')::uuid) WITH CHECK (tenant_id = nullif(current_setting(''app.tenant_id'', true), '''')::uuid)',
      t
    );
  END LOOP;
END $$;

CREATE INDEX IF NOT EXISTS idx_medicine_batches_tenant_expiry
    ON medicine_batches(tenant_id, expiry_month);
CREATE INDEX IF NOT EXISTS idx_sales_invoices_tenant_date
    ON sales_invoices(tenant_id, invoice_date);
CREATE INDEX IF NOT EXISTS idx_purchase_invoices_tenant_date
    ON purchase_invoices(tenant_id, invoice_date);

COMMIT;
