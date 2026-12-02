-- A record of actions declared by the company on the external portal.
CREATE TABLE bidprep.submission_events (
    company_id uuid NOT NULL,
    room_id uuid NOT NULL,
    revision integer NOT NULL CHECK (revision > 0),
    status text NOT NULL CHECK (status IN ('preparing','submitted','under_evaluation','awarded','not_awarded','cancelled','archived')),
    submitted_on date,
    external_reference text,
    evidence_version_id uuid,
    note text,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id,room_id,revision),
    FOREIGN KEY (company_id,room_id) REFERENCES bidprep.preparation_rooms(company_id,id) ON DELETE CASCADE,
    FOREIGN KEY (company_id,evidence_version_id) REFERENCES bidprep.document_versions(company_id,id) ON DELETE SET NULL (evidence_version_id),
    CHECK (status NOT IN ('submitted','under_evaluation','awarded','not_awarded') OR submitted_on IS NOT NULL)
);
ALTER TABLE bidprep.submission_events ENABLE ROW LEVEL SECURITY;
ALTER TABLE bidprep.submission_events FORCE ROW LEVEL SECURITY;
CREATE POLICY company_scope ON bidprep.submission_events
    USING (company_id = nullif(current_setting('sou9na.bid_company', true), '')::uuid)
    WITH CHECK (company_id = nullif(current_setting('sou9na.bid_company', true), '')::uuid);
CREATE INDEX bidprep_submission_recent ON bidprep.submission_events(company_id,created_at DESC);
INSERT INTO bidprep.document_types(code,category,label_fr,label_ar)
VALUES ('submission_receipt','administrative','Reçu de dépôt','وصل إيداع العرض')
ON CONFLICT (code) DO NOTHING;
