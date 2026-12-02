# CapMarchés Phase 4

## Audit and implementation

The client uses the active Next.js `frontend` and the FastAPI services in `02-backend`. PostgreSQL stores company-scoped preparation records. Phase 2 already supplied eligibility analysis and source citations. Phase 3 already supplied private document storage, tender-scoped preparation rooms, proposal drafting, pricing, final review and ZIP export. The Phase 4 work connects these services through the official dossier, adds the missing submission history, and exposes evidence and operational priorities at the point where a user needs them.

## Feature status

| Status | Feature | Scope and evidence |
| --- | --- | --- |
| Completed and verified | Official dossier navigation | The overview, eligibility, submission plan, risks, lots, requirements and official documents open individually. Deep links and browser back navigation preserve the section. The overview shows the selected lot and links to preparation, with progress if a workspace exists. |
| Completed and verified | Administrative, technical and financial preparation | The preparation workspace reuses official requirements and vault evidence, opens one working area at a time, and preserves the pricing, review and ZIP workflows. The browser tests covered selecting administrative evidence, drafting and approving a technical section, pricing, final review and exporting. |
| Completed and verified | Submission guidance and tracking | Companies follow the official checklist and record dates, external references, receipt documents and outcomes per lot. The history is revisioned and persists. Receipt ownership, incorrect dates and stale edits are checked on the API. |
| Completed and verified | Vault PDF preview | An authorized user can preview a PDF through the same authenticated, temporary access flow used for downloads. Existing upload, replacement, expiry, versions and reuse remain available. |
| Completed and verified | Targeted tenant-isolation checks | The integration test covered separate companies, private files, suppliers, preparation rooms and submission history. It also exercised the new database row-level security policy directly. |
| Implemented with partial verification | Supplier and quotation management | The supplier directory supports search, categories, profile edits and interaction history sourced from existing quotation requests. Comparison uses recorded amounts, currencies, lead times, quote validity, warranty and commercial terms. Existing email and phone fields are captured during creation. Editing historical contact fields and supplier mail delivery were outside the tested workflow. |
| Implemented with partial verification | Dashboard priorities | Active dossier progress uses the workspace calculation. Pending quotation recipients and recorded outcomes join existing opportunities, submission deadlines and document alerts. The browser validated the dashboard layout with test responses. The live company's metrics have yet to be checked. |
| Partially implemented | AI drafting and claim review | Technical suggestions require an explicit save and human approval. The evidence check flags quantities, amounts or certification claims for review and displays official citations and available reviewed company evidence. The flags identify what needs checking. The product still needs semantic evidence matching, validation of generated conclusions across tender categories, and a live provider run. Existing deterministic administrative templates remain available. |
| Implemented with partial verification | Evidence freshness | A changed DCE fingerprint marks the preparation workspace for re-review. The eligibility engine retains its existing fingerprint checks. The integration test verified that stale source data blocks approval. Checks across every versioned preparation attachment and generation path remain to be run. |
| Blocked by external dependency | Official portal submission and automatic results | An officially supported portal integration is required for automatic submission or status updates. The current workflow links to the official portal where available and records the result declared by the company. |
| Blocked by external dependency | Live AI and delivery verification | End-to-end operational testing requires configured AI and mail services, a deployment with private storage, and controlled recipients. Browser tests exercised the AI-unavailable fallback. |

## Security and database

`02-backend/migrations/034_submission_tracking.sql` is additive and depends on the Phase 2 and Phase 3 migrations. It creates `bidprep.submission_events`, enables and forces company-level row security, adds tenant-bound references to rooms and receipts, and registers the submission-receipt type. Application checks require an active scanned receipt from the same company, reject stale revisions and invalid dates, and audit recorded changes. The migration and integration tests used disposable PostgreSQL. The configured shared database was left untouched.

The test results support the targeted controls above. Production acceptance still requires a staging review of sessions and administrative authorization, secure storage and malware scanning, secrets and environment settings, and a restore rehearsal before applying migrations. Existing list pagination and processing throughput also need a representative load test. Official source text retains the document’s original language.

## Verification

| Check | Result |
| --- | --- |
| Backend test suite | 236 passed. The separate PostgreSQL integration was skipped in the ordinary invocation and passed when run against disposable PostgreSQL. |
| Frontend TypeScript | Passed. |
| ESLint | Passed with nine existing warnings and zero errors. |
| Frontend production build | Passed after fixing a missing type import and replacing iteration that was incompatible with the configured target. |
| Chromium UI workspace smoke | Passed in French at 1366 px and Arabic RTL at 390 px. Covers navigation, loading and error recovery, dossier sections and publicly accessible entry screens using controlled API responses. |
| Chromium preparation smoke | Passed in French at 1440 px and Arabic RTL at 390 px. Covers dossier preparation, private vault preview and upload, proposal editing, financial values, approval, ZIP export and submission tracking using controlled API responses. |
| Chromium with archived official DCE and isolated API | Passed for both lots of `65IUH2C/2026`. Lot 1 used French desktop and lot 2 used Arabic RTL at 390 px. For each lot, the browser ran eligibility analysis through FastAPI, created its own preparation room, recorded a simulated submission and verified persistence after reload. The opportunity header used a captured response. The eligibility and tracking routes used disposable PostgreSQL. |
| Existing services | Ports 3000, 8000 and 8101 responded HTTP 200 after the tests. |

## Browser captures

Captures generated by the test suites are in `output/capmarches-phase4/`. They use test company records and controlled API responses for reproducibility.

| Screen | File |
| --- | --- |
| Dashboard and Dossier complet | `fr-dashboard.png`, `fr-dossier.png` |
| Preparation overview and administrative dossier | `01-overview.png`, `02-administrative.png` |
| Vault selection and technical proposal | `03-vault-selector.png`, `04-technical.png` |
| Financial proposal and final review | `05-financial.png`, `06-final-review.png` |
| Suppliers | `fr-suppliers.png`, `ar-suppliers.png` |
| Submission tracking | `submission-fr.png`, `submission-rtl.png` |
| Mobile and Arabic | `07-mobile-390.png`, `08-arabic-rtl.png` |
| Archived official DCE workflow | `official-lot-1-submission.png`, `official-lot-2-submission.png` |

## Deployment requirements

Deploy the frontend and API together on staging with the preparation feature enabled. Back up the database, apply the pending migrations in order and run smoke tests with two staging companies. Verify private object storage and expiring grants, scan processing, AI citations with the configured provider, supplier email delivery and operational logs. Exercise a procurement dossier through human approval and recorded submission before production rollout. This delivery is ready for code and UX review. Production acceptance remains open.
