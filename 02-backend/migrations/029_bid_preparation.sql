CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE SCHEMA bidprep;
REVOKE ALL ON SCHEMA bidprep FROM PUBLIC;

CREATE TABLE bidprep.document_types (
    code text PRIMARY KEY, category text NOT NULL, label_fr text NOT NULL, label_ar text NOT NULL,
    expert_validated boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now()
);
INSERT INTO bidprep.document_types (code, category, label_fr, label_ar) VALUES
    ('administrative','administrative','Pièce administrative','وثيقة إدارية'),
    ('cnss','social','Attestation CNSS','شهادة الصندوق الوطني للضمان الاجتماعي'),
    ('fiscal','social','Attestation fiscale','شهادة ضريبية'),
    ('qualification','qualification','Qualification ou certification','تأهيل أو شهادة'),
    ('reference','reference','Attestation de référence','شهادة مرجعية'),
    ('technical','technical','Fiche technique ou catalogue','بطاقة تقنية أو كتالوج'),
    ('authority','administrative','Pouvoir du signataire','تفويض الموقّع'),
    ('guarantee','administrative','Justificatif de caution','إثبات الضمان'),
    ('other','other','Autre justificatif','وثيقة أخرى');

CREATE TABLE bidprep.company_documents (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    id uuid NOT NULL DEFAULT gen_random_uuid(), document_type text NOT NULL REFERENCES bidprep.document_types(code),
    title text NOT NULL, created_at timestamptz NOT NULL DEFAULT now(), deleted_at timestamptz,
    PRIMARY KEY (company_id,id)
);
CREATE TABLE bidprep.document_versions (
    company_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(), document_id uuid NOT NULL,
    version integer NOT NULL CHECK (version > 0), filename text NOT NULL, media_type text NOT NULL,
    size_bytes integer NOT NULL CHECK (size_bytes > 0), sha256 text NOT NULL, encrypted_content bytea NOT NULL,
    issuer text, issue_date date, expiry_date date, expiry_not_applicable boolean NOT NULL DEFAULT false, notes text,
    scan_status text NOT NULL CHECK (scan_status IN ('clean','quarantined')),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id,id), UNIQUE (company_id,document_id,version),
    FOREIGN KEY (company_id,document_id) REFERENCES bidprep.company_documents(company_id,id) ON DELETE CASCADE,
    CHECK (expiry_date IS NULL OR (NOT expiry_not_applicable AND (issue_date IS NULL OR expiry_date >= issue_date)))
);
CREATE TABLE bidprep.preparation_rooms (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    id uuid NOT NULL DEFAULT gen_random_uuid(), reference text NOT NULL REFERENCES public.tenders(reference),
    lot integer NOT NULL CHECK (lot >= 0), title text NOT NULL, submission_date date, opening_date date, opening_source jsonb,
    readiness text NOT NULL DEFAULT 'draft' CHECK (readiness IN ('draft','ready')),
    scope_reviewed boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY (company_id,id), UNIQUE(company_id,reference,lot)
);
CREATE TABLE bidprep.preparation_items (
    company_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(), room_id uuid NOT NULL,
    source_key text NOT NULL, title text NOT NULL, requirement text NOT NULL, source jsonb NOT NULL,
    stage text NOT NULL CHECK (stage IN ('submission','after_selection','unclassified')),
    assignee text, due_date date, comments text, document_version_id uuid,
    confirmation text CHECK (confirmation IN ('reviewed','to_sign')), created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(company_id,id), UNIQUE(company_id,room_id,source_key),
    FOREIGN KEY(company_id,room_id) REFERENCES bidprep.preparation_rooms(company_id,id) ON DELETE CASCADE,
    FOREIGN KEY(company_id,document_version_id) REFERENCES bidprep.document_versions(company_id,id) ON DELETE SET NULL (document_version_id)
);
CREATE TABLE bidprep.generated_documents (
    company_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(), room_id uuid NOT NULL,
    item_id uuid NOT NULL, document_kind text NOT NULL, version integer NOT NULL,
    fields jsonb NOT NULL, provenance jsonb NOT NULL, text_content text NOT NULL, missing jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), approved_at timestamptz,
    PRIMARY KEY(company_id,id), UNIQUE (company_id,item_id,document_kind,version),
    FOREIGN KEY(company_id,room_id) REFERENCES bidprep.preparation_rooms(company_id,id) ON DELETE CASCADE,
    FOREIGN KEY(company_id,item_id) REFERENCES bidprep.preparation_items(company_id,id) ON DELETE CASCADE
);
CREATE TABLE bidprep.suppliers (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE, id uuid NOT NULL DEFAULT gen_random_uuid(),
    name text NOT NULL, categories text[] NOT NULL DEFAULT '{}', city text, notes text, terms text,
    rating smallint CHECK (rating BETWEEN 1 AND 5), created_at timestamptz NOT NULL DEFAULT now(), deleted_at timestamptz,
    PRIMARY KEY(company_id,id)
);
CREATE TABLE bidprep.supplier_contacts (
    company_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(), supplier_id uuid NOT NULL,
    email text, phone text, purpose_note text NOT NULL, whatsapp_opt_in boolean NOT NULL DEFAULT false,
    opted_out_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,id),
    FOREIGN KEY(company_id,supplier_id) REFERENCES bidprep.suppliers(company_id,id) ON DELETE CASCADE,
    CHECK (email IS NOT NULL OR phone IS NOT NULL)
);
CREATE TABLE bidprep.pricing_sheets (
    company_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(), room_id uuid NOT NULL,
    assumptions jsonb NOT NULL DEFAULT '{}', updated_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,id), UNIQUE(company_id,room_id),
    FOREIGN KEY(company_id,room_id) REFERENCES bidprep.preparation_rooms(company_id,id) ON DELETE CASCADE
);
CREATE TABLE bidprep.price_lines (
    company_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(), room_id uuid NOT NULL,
    number text NOT NULL, designation text NOT NULL, quantity numeric(16,4) CHECK (quantity>0), unit text,
    unit_price numeric(18,4) CHECK(unit_price>=0), unit_cost numeric(18,4) CHECK(unit_cost>=0),
    vat numeric(7,4) CHECK (vat BETWEEN 0 AND 100), source jsonb NOT NULL, technical_version_id uuid,
    technical_reviewed boolean NOT NULL DEFAULT false, created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(company_id,id), UNIQUE(company_id,room_id,number),
    FOREIGN KEY(company_id,room_id) REFERENCES bidprep.preparation_rooms(company_id,id) ON DELETE CASCADE,
    FOREIGN KEY(company_id,technical_version_id) REFERENCES bidprep.document_versions(company_id,id) ON DELETE SET NULL (technical_version_id)
);
CREATE TABLE bidprep.rfqs (
    company_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(), room_id uuid NOT NULL,
    response_due date NOT NULL, language text NOT NULL CHECK(language IN ('fr','ar')),
    state text NOT NULL DEFAULT 'draft' CHECK(state IN ('draft','approved')),
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,id),
    FOREIGN KEY(company_id,room_id) REFERENCES bidprep.preparation_rooms(company_id,id) ON DELETE CASCADE
);
CREATE TABLE bidprep.rfq_lines (
    company_id uuid NOT NULL, rfq_id uuid NOT NULL, price_line_id uuid NOT NULL, snapshot jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,rfq_id,price_line_id),
    FOREIGN KEY(company_id,rfq_id) REFERENCES bidprep.rfqs(company_id,id) ON DELETE CASCADE,
    FOREIGN KEY(company_id,price_line_id) REFERENCES bidprep.price_lines(company_id,id)
);
CREATE TABLE bidprep.rfq_recipients (
    company_id uuid NOT NULL, rfq_id uuid NOT NULL, contact_id uuid NOT NULL,
    state text NOT NULL DEFAULT 'prepared' CHECK (state IN ('prepared','dispatching','sent','ambiguous','blocked')),
    provider_ref text, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,rfq_id,contact_id),
    FOREIGN KEY(company_id,rfq_id) REFERENCES bidprep.rfqs(company_id,id) ON DELETE CASCADE,
    FOREIGN KEY(company_id,contact_id) REFERENCES bidprep.supplier_contacts(company_id,id) ON DELETE CASCADE
);
CREATE TABLE bidprep.supplier_quotes (
    company_id uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(), rfq_id uuid NOT NULL, contact_id uuid NOT NULL,
    document_version_id uuid, currency char(3) NOT NULL, expires_on date, lead_days integer CHECK(lead_days>=0),
    warranty text, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,id),
    FOREIGN KEY(company_id,rfq_id,contact_id) REFERENCES bidprep.rfq_recipients(company_id,rfq_id,contact_id) ON DELETE CASCADE,
    FOREIGN KEY(company_id,document_version_id) REFERENCES bidprep.document_versions(company_id,id) ON DELETE SET NULL (document_version_id)
);
CREATE TABLE bidprep.quote_lines (
    company_id uuid NOT NULL, quote_id uuid NOT NULL, price_line_id uuid NOT NULL,
    unit_cost numeric(18,4) NOT NULL CHECK(unit_cost>=0), brand text, notes text, page integer CHECK(page>0),
    conformity text NOT NULL CHECK(conformity IN ('unknown','conforming','nonconforming')), confirmed_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,quote_id,price_line_id),
    FOREIGN KEY(company_id,quote_id) REFERENCES bidprep.supplier_quotes(company_id,id) ON DELETE CASCADE,
    FOREIGN KEY(company_id,price_line_id) REFERENCES bidprep.price_lines(company_id,id)
);
CREATE TABLE bidprep.notification_preferences (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE, kind text NOT NULL,
    enabled boolean NOT NULL DEFAULT true, language text NOT NULL DEFAULT 'fr' CHECK(language IN ('fr','ar')),
    email_enabled boolean NOT NULL DEFAULT false, whatsapp_enabled boolean NOT NULL DEFAULT false,
    quiet_start time, quiet_end time, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,kind)
);
CREATE TABLE bidprep.notifications (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    id uuid NOT NULL DEFAULT gen_random_uuid(), event_key text NOT NULL, kind text NOT NULL, payload jsonb NOT NULL,
    seen_at timestamptz, created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(company_id,id), UNIQUE(company_id,event_key)
);
CREATE TABLE bidprep.approvals (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE, id uuid NOT NULL DEFAULT gen_random_uuid(),
    target_id uuid NOT NULL, action text NOT NULL, actor text NOT NULL, detail jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,id)
);
CREATE TABLE bidprep.notification_deliveries (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    delivery_date date NOT NULL, channel text NOT NULL CHECK(channel IN ('email','whatsapp')),
    state text NOT NULL CHECK(state IN ('dispatching','sent','ambiguous')),
    provider_ref text, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,delivery_date,channel)
);
CREATE TABLE bidprep.audit_events (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    id bigint GENERATED ALWAYS AS IDENTITY, target_id uuid, action text NOT NULL,
    operation_key text, created_at timestamptz NOT NULL DEFAULT now(), PRIMARY KEY(company_id,id),
    UNIQUE(company_id,action,operation_key)
);
CREATE TABLE bidprep.api_budget (
    company_id uuid PRIMARY KEY REFERENCES public.companies(id) ON DELETE CASCADE,
    bucket timestamptz NOT NULL, count integer NOT NULL CHECK(count>0),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX bidprep_item_room ON bidprep.preparation_items(company_id,room_id);
CREATE INDEX bidprep_audit_time ON bidprep.audit_events(company_id,created_at DESC);
CREATE INDEX bidprep_notification_time ON bidprep.notifications(company_id,created_at DESC);
CREATE INDEX bidprep_quote_rfq ON bidprep.supplier_quotes(company_id,rfq_id);

DO $$
DECLARE name text;
BEGIN
    FOR name IN SELECT tablename FROM pg_tables WHERE schemaname='bidprep' AND tablename<>'document_types'
    LOOP
        EXECUTE format('ALTER TABLE bidprep.%I ENABLE ROW LEVEL SECURITY', name);
        EXECUTE format('ALTER TABLE bidprep.%I FORCE ROW LEVEL SECURITY', name);
        EXECUTE format('CREATE POLICY company_scope ON bidprep.%I USING (company_id = nullif(current_setting(''sou9na.bid_company'', true), '''')::uuid) WITH CHECK (company_id = nullif(current_setting(''sou9na.bid_company'', true), '''')::uuid)', name);
    END LOOP;
END $$;
