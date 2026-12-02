CREATE SCHEMA IF NOT EXISTS tender_analysis;
REVOKE ALL ON SCHEMA tender_analysis FROM PUBLIC;

INSERT INTO bidprep.document_types(code,category,label_fr,label_ar)
VALUES('declaration','administrative','Déclaration sur l’honneur','تصريح بالشرف')
ON CONFLICT(code) DO NOTHING;

CREATE TABLE IF NOT EXISTS tender_analysis.sources (
    reference text NOT NULL REFERENCES public.tenders(reference) ON DELETE CASCADE,
    revision text NOT NULL CHECK (length(revision)=64),
    facts jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(reference, revision)
);

CREATE TABLE IF NOT EXISTS tender_analysis.runs (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    reference text NOT NULL,
    lot integer NOT NULL CHECK (lot>=0),
    source_revision text NOT NULL,
    fingerprint text NOT NULL CHECK (length(fingerprint)=64),
    result jsonb NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(company_id,reference,lot,fingerprint),
    FOREIGN KEY(reference,source_revision) REFERENCES tender_analysis.sources(reference,revision) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS analysis_runs_latest
    ON tender_analysis.runs(company_id,reference,lot,created_at DESC);

CREATE TABLE IF NOT EXISTS tender_analysis.reviews (
    company_id uuid NOT NULL REFERENCES public.companies(id) ON DELETE CASCADE,
    reference text NOT NULL,
    lot integer NOT NULL CHECK (lot>=0),
    source_revision text NOT NULL,
    requirement_key text NOT NULL CHECK (length(requirement_key)=64),
    correction text,
    verified_source boolean NOT NULL DEFAULT false,
    evidence_version uuid,
    reference_proofs jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(reference_proofs)='array' AND jsonb_array_length(reference_proofs)<=12),
    checked_evidence boolean NOT NULL DEFAULT false,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(company_id,reference,lot,source_revision,requirement_key),
    FOREIGN KEY(reference,source_revision) REFERENCES tender_analysis.sources(reference,revision) ON DELETE CASCADE,
    FOREIGN KEY(company_id,evidence_version) REFERENCES bidprep.document_versions(company_id,id)
      ON DELETE SET NULL (evidence_version),
    CHECK (correction IS NULL OR length(correction) BETWEEN 1 AND 650)
);

ALTER TABLE tender_analysis.runs ENABLE ROW LEVEL SECURITY;
ALTER TABLE tender_analysis.runs FORCE ROW LEVEL SECURITY;
ALTER TABLE tender_analysis.reviews ENABLE ROW LEVEL SECURITY;
ALTER TABLE tender_analysis.reviews FORCE ROW LEVEL SECURITY;
DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='tender_analysis' AND tablename='runs' AND policyname='company_scope') THEN
    CREATE POLICY company_scope ON tender_analysis.runs
      USING (company_id=nullif(current_setting('sou9na.bid_company',true),'')::uuid)
      WITH CHECK (company_id=nullif(current_setting('sou9na.bid_company',true),'')::uuid);
  END IF;
  IF NOT EXISTS (SELECT 1 FROM pg_policies WHERE schemaname='tender_analysis' AND tablename='reviews' AND policyname='company_scope') THEN
    CREATE POLICY company_scope ON tender_analysis.reviews
      USING (company_id=nullif(current_setting('sou9na.bid_company',true),'')::uuid)
      WITH CHECK (company_id=nullif(current_setting('sou9na.bid_company',true),'')::uuid);
  END IF;
END $$;
