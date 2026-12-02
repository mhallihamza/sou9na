-- Rehydrate private objects into encrypted_content before rolling back.
ALTER TABLE bidprep.document_versions ALTER COLUMN encrypted_content SET NOT NULL;
DROP TRIGGER queue_object_cleanup ON bidprep.document_versions;
DROP FUNCTION bidprep.queue_object_cleanup();
DROP TABLE bidprep.object_cleanup;
ALTER TABLE bidprep.document_versions DROP CONSTRAINT bidprep_version_payload, DROP COLUMN object_key;
ALTER TABLE bidprep.generated_documents DROP CONSTRAINT bidprep_official_payload,
    DROP COLUMN official_filename, DROP COLUMN official_media_type, DROP COLUMN official_encrypted_content;
