# CapMarchés — Phase 2 · Analyse d’éligibilité

La phase 2 conserve le frontend, la collecte et le Match de la phase 1. Elle ajoute une analyse par entreprise et par lot, accessible depuis le tableau de bord et le dossier complet. Un score de compatibilité peut aider à choisir une consultation. L’éligibilité exige des preuves contrôlées.

## Tester en local

1. Vérifier que le schéma de préparation est à jour au moins jusqu’à 031, puis appliquer 02-backend/migrations/032_tender_analysis.sql avec le rôle de migration. Donner au rôle API l’accès au schéma tender_analysis et les permissions de lecture et d’écriture requises sur ses trois tables. Utiliser le même rôle de service PostgreSQL que pour les données d’entreprise et les documents. Les étapes de cette migration sont additives et rejouables.
2. Lancer le frontend et l’API existants. Ouvrir le tableau de bord avec une entreprise autorisée et choisir une consultation analysée par le matching. Depuis Voir l’analyse, suivre Analyse d’éligibilité. L’accès direct au dossier de test est http://localhost:3000/offres?reference=65IUH2C%2F2026#eligibilite.
3. Choisir le lot, puis Analyser les pièces. Les catégories présentent les conditions de participation, pièces administratives, exigences techniques et financières, modalités de dépôt, critères et causes de rejet lorsqu’ils sont repérés. Ouvrir la citation pour retrouver le fichier et sa page.
4. Relire le passage depuis l’exigence. Le contrôle ou la correction reste privé et conserve la citation officielle. Choisir une version de justificatif contrôlée par l’équipe. Pour les références, sélectionner des versions distinctes et renseigner le montant et, lorsque demandé, confirmer l’émetteur public.
5. Modifier un justificatif ou le profil, revenir au dossier et relancer l’analyse. Les modifications de source demandent une nouvelle revue. Les preuves remplacées cessent de satisfaire la comparaison jusqu’à contrôle de la nouvelle version.

## API et données

| Route | Opération |
| --- | --- |
| GET /api/tender-analysis | Charge la dernière analyse courante pour reference et lot, ou indique qu’un recalcul est nécessaire. |
| POST /api/tender-analysis/run | Lance le calcul déterministe par défaut, avec option use_ai pour des observations sourcées. La révision tient compte du DCE, du profil, du coffre et des revues. |
| PUT /api/tender-analysis/review | Enregistre le contrôle et la correction d’une exigence et calcule la nouvelle analyse. La version de source et la clé de l’exigence sont obligatoires. |

032 ajoute tender_analysis.sources pour les faits issus du DCE, tender_analysis.runs pour les versions d’analyse et tender_analysis.reviews pour les revues privées. Les deux dernières tables sont filtrées par identifiant société et protégées par RLS forcée. Les endpoints dérivent la société de la session signée, bloquent les comptes suspendus, vérifient l’accès à la consultation et refusent les versions de justificatifs étrangères, remplacées ou en quarantaine. Les réponses privées ne sont pas mises en cache par HTTP.

L’analyse réutilise les textes du pipeline d’ingestion. L’extraction du PDF natif passe par PyMuPDF ou pypdf. Inspecteur utilise Tesseract pour les scans et les pages mixtes prises en charge. Les fichiers Word et Excel sont exploités lorsque le pipeline a déjà extrait du texte. L’analyse ne relance pas les téléchargements ni l’OCR à la demande. Les types, limites et contrôles d’upload restent ceux du DCE et du coffre.

La relecture facultative utilise le fournisseur configuré par app/llm.py et le validateur de citations de bidprep_review.py. Elle reçoit un ensemble borné d’extraits de documents officiels. Les instructions contenues dans les extraits sont traitées comme des données. Une observation est écartée si sa citation n’est pas présente dans le passage indiqué. La relecture ne reçoit ni profil ni document de l’entreprise. Ses suggestions restent distinctes de la décision déterministe.

## Statuts et limites

- Une déclaration du profil et une correspondance de type dans le coffre orientent la revue. Elles ne suffisent pas pour satisfaire une exigence. Le contrôle humain d’une version valide est explicitement associé à chaque exigence.
- Les documents, les montants et les dates sont évalués au niveau du lot. La validité du justificatif est contrôlée à la date la plus tardive entre le jour de l’analyse et la remise. Les pièces explicitement demandées à l’attributaire sont signalées comme telles.
- Une condition manquante, un amendement non résolu ou une couverture documentaire insuffisante empêchent d’annoncer une éligibilité complète. La détection dépend du texte et des formats couverts. Les passages inconnus ou illisibles restent à vérifier.
- Les références chiffrées utilisent le montant publié du lot. Les capacités financières déclarées fournissent des alertes opérationnelles. La validation d’un justificatif par l’équipe et l’analyse de CapMarchés ne constituent pas une décision officielle de recevabilité.
- Les résultats de matching historiques de phase 1 sont conservés. La nouvelle section Éligibilité utilise le DCE et les preuves actuels, indépendamment du score.

## Fichiers

- 02-backend/tender_analysis.py · extraction, comparaison, décision et risques.
- 02-backend/tender_analysis_api.py et 02-backend/api.py · sessions, lecture des pièces et preuves, révisions et endpoints.
- 02-backend/migrations/032_tender_analysis.sql · tables et RLS.
- 02-backend/tests/test_tender_analysis.py, test_bidprep_integration.py et test_api_offline.py · extraction, seuils, péremption, contrôles des accès et relecture IA simulée.
- frontend/components/tender-eligibility.tsx et tender-eligibility.module.css · espace d’éligibilité bilingue.
- frontend/app/offres/offer-detail.tsx, frontend/components/opportunity-review.tsx, frontend/lib/api.ts et tender-analysis.ts · accès, navigation et contrat client.

## Vérifications exécutées

- Migration 032 appliquée deux fois durant le test d’intégration PostgreSQL 17. La suite backend et OCR a réussi 241 tests. La passe ciblée sur la version finale a réussi 28 tests.
- Le build de production et TypeScript ont réussi. ESLint a terminé avec zéro erreur et les neuf avertissements existants.
- Le parcours de préparation de phase 1 a réussi les tests Chromium en français et en arabe RTL.
- La migration a été appliquée à la base configurée pour l’application via sa connexion locale. Le contrôle de l’API attachée à cette base est resté en lecture seule pour les deux lots de 65IUH2C/2026. Le scénario de revue et de modification utilise une base de test PostgreSQL 17 séparée qui contient une copie des seuls documents officiels.
- Le lot 1 exige 373 260 MAD par attestation et le lot 2, 126 420 MAD. Les seuils dérivent du RC.pdf, article 6, pages 4–5, et de l’estimation publique propre à chaque lot. Dans le scénario sans attestations contrôlées, le lot 2 reste potentiellement éligible.
- L’analyse IA a été vérifiée par réponse simulée. Aucun appel de test au fournisseur IA n’a été nécessaire.
- Chromium a réussi le parcours tableau de bord, analyse, sélection des deux lots, ouverture du PDF à la page citée et enregistrement d’une correction dans la base isolée. La correction ne s’affiche pas dans l’autre lot. L’interface arabe a été vérifiée à 390 px en RTL.
- Captures disponibles dans output/capmarches-phase2. Les fichiers eligibilite-lot-2.png, preuve-et-revue.png et eligibilite-ar-mobile.png correspondent à ces vérifications.
- Les documents historiques hors coffre restent à associer via le parcours d’import existant. Une pièce non interprétable ou un rapprochement sans règle déterministe reste soumis à la revue de l’équipe.
- Le scraper et sa passerelle cron sont restés en service. L’API et PostgreSQL isolés pour Chromium ont été arrêtés après le test.
