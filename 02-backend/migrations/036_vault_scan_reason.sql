ALTER TABLE bidprep.document_versions
    ADD COLUMN IF NOT EXISTS scan_reason text CHECK (
        scan_reason IS NULL OR (
            scan_status = 'quarantined' AND scan_reason IN (
                'scanner_unavailable', 'scanner_timeout', 'scan_unconfirmed', 'threat_detected'
            )
        )
    );
