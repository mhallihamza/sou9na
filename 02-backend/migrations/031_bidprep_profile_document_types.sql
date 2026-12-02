INSERT INTO bidprep.document_types (code, category, label_fr, label_ar) VALUES
    ('rc', 'administrative', 'Extrait du registre du commerce', 'مستخرج من السجل التجاري'),
    ('ice', 'administrative', 'Justificatif ICE', 'وثيقة المعرّف الموحد للمقاولة'),
    ('certification', 'qualification', 'Certification ou autorisation fabricant', 'شهادة مطابقة أو ترخيص من المصنّع'),
    ('financial', 'administrative', 'Justificatif de capacité financière', 'إثبات القدرة المالية'),
    ('insurance', 'administrative', 'Attestation d’assurance', 'شهادة التأمين')
ON CONFLICT (code) DO NOTHING;
