ALTER TABLE public.companies
    ADD COLUMN IF NOT EXISTS cnss_number text;

ALTER TABLE public.company_documents
    ADD COLUMN IF NOT EXISTS document_type text NOT NULL DEFAULT 'other',
    ADD COLUMN IF NOT EXISTS issued_on date,
    ADD COLUMN IF NOT EXISTS expires_on date;
