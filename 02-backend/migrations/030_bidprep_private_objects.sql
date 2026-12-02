ALTER TABLE bidprep.document_versions
    ALTER COLUMN encrypted_content DROP NOT NULL,
    ADD COLUMN object_key text UNIQUE,
    ADD CONSTRAINT bidprep_version_payload CHECK ((encrypted_content IS NULL) <> (object_key IS NULL));

CREATE TABLE bidprep.object_cleanup (
    company_id uuid NOT NULL, object_key text NOT NULL, queued_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (company_id, object_key)
);
ALTER TABLE bidprep.object_cleanup ENABLE ROW LEVEL SECURITY;
ALTER TABLE bidprep.object_cleanup FORCE ROW LEVEL SECURITY;
CREATE POLICY company_scope ON bidprep.object_cleanup
    USING (company_id = nullif(current_setting('sou9na.bid_company', true), '')::uuid)
    WITH CHECK (company_id = nullif(current_setting('sou9na.bid_company', true), '')::uuid);

CREATE FUNCTION bidprep.queue_object_cleanup() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.object_key IS NOT NULL THEN
        INSERT INTO bidprep.object_cleanup (company_id, object_key)
        VALUES (OLD.company_id, OLD.object_key) ON CONFLICT DO NOTHING;
    END IF;
    RETURN OLD;
END $$;
CREATE TRIGGER queue_object_cleanup AFTER DELETE ON bidprep.document_versions
    FOR EACH ROW EXECUTE FUNCTION bidprep.queue_object_cleanup();

ALTER TABLE bidprep.generated_documents
    ADD COLUMN official_filename text,
    ADD COLUMN official_media_type text,
    ADD COLUMN official_encrypted_content bytea,
    ADD CONSTRAINT bidprep_official_payload CHECK (
        (official_filename IS NULL AND official_media_type IS NULL AND official_encrypted_content IS NULL)
        OR (official_filename IS NOT NULL AND official_media_type IS NOT NULL AND official_encrypted_content IS NOT NULL)
    );
