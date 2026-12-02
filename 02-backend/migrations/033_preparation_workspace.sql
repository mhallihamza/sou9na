ALTER TABLE bidprep.preparation_rooms ADD COLUMN analysis_revision text;

CREATE TABLE bidprep.proposal_sections (
    company_id uuid NOT NULL,
    room_id uuid NOT NULL,
    section text NOT NULL CHECK (section IN ('understanding','methodology','technical','planning','team','equipment','quality','safety','references','other')),
    content text NOT NULL CHECK (length(content) <= 12000),
    revision integer NOT NULL DEFAULT 1 CHECK (revision >= 1),
    approved_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, room_id, section),
    FOREIGN KEY (company_id, room_id) REFERENCES bidprep.preparation_rooms(company_id,id) ON DELETE CASCADE
);
ALTER TABLE bidprep.proposal_sections ENABLE ROW LEVEL SECURITY;
ALTER TABLE bidprep.proposal_sections FORCE ROW LEVEL SECURITY;
CREATE POLICY company_scope ON bidprep.proposal_sections
    USING (company_id = nullif(current_setting('sou9na.bid_company', true), '')::uuid)
    WITH CHECK (company_id = nullif(current_setting('sou9na.bid_company', true), '')::uuid);
