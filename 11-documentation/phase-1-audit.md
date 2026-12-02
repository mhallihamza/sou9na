# CapMarchés — Audit technique de phase 1

Périmètre examiné sur validation, base e591e75. La maquette de référence est capmarches_dashboard_preview.html. Le dépôt possède deux applications Next.js indépendantes. frontend/ est l’entrée active du lanceur local, de la page publique et du proxy FastAPI. Les références à 01-frontend/ sont documentaires. Aucun import, script de livraison ni configuration active ne pointe vers ce répertoire.

| Domaine | Architecture d’origine | Constat avant intervention |
| --- | --- | --- |
| Interface | Next.js App Router, React/TypeScript, CSS Modules et Tailwind. Frontend principal et ancienne interface à données de démonstration. | L’entrée dashboard superpose catalogue et synthèse. Les informations opérationnelles du coffre et de la préparation manquent au tableau de bord. |
| API et agents | FastAPI et psycopg, routes dashboard et préparation, PostgreSQL, Régisseur et agents LangGraph/A2A, outils MCP. Sources du portail, RAG et canaux configurables. | Les contrats doivent rester compatibles. Next.js 14.2.5 est hors support. |
| Données | Tables entreprises, consultations, scores, verdicts, projection de matching, archives DCE et schéma bidprep avec clés tenant et RLS. Migrations SQL numérotées, variantes historiques 005/006. | Vérifier l’état réel du schéma et distinguer les variantes historiques des migrations à appliquer. |
| Sessions | Jeton signé, rôles entreprise/admin, invitations et autorisation du coffre par session. | La portée du dashboard est résolue par email au lieu de l’identifiant signé. Certaines routes acceptent une session suspendue. /tenders accepte des filtres de score pour une autre entreprise. |
| Documents | DCE séparé des documents privés. Objets chiffrés, versionnement, quarantaine et ticket de téléchargement. | Préserver les filtres tenant, les contrôles de formats, la quarantaine et le ticket. |
| Tests | Pytest hors ligne, intégration PostgreSQL optionnelle et Playwright. | DEPLOY.md cite une configuration Compose absente de cette révision. |

Priorités retenues. Stabiliser les permissions entreprise et les filtres de score, retirer l’interface historique, mettre à niveau Next.js et livrer la vue de pilotage et le dossier dans le frontend actif.

## Livraison de phase 1

- Le frontend historique a été retiré. Les documents d’architecture antérieurs restent des archives de conception. Les deux applications n’avaient ni composants ni dépendances d’exécution partagés.
- Le frontend actif utilise Next.js 16.4.6 et React 19. La charte CapMarchés applique le logo fourni et les quatre couleurs de la maquette. La navigation s’appuie sur les fonctions existantes et conserve le français et l’arabe.
- L’accueil regroupe les opportunités existantes, la préparation en cours, les échéances et les alertes. Les indicateurs de préparation et du coffre proviennent du nouvel endpoint de lecture /api/preparation/overview. La progression est exprimée en pièces contrôlées et les données indisponibles sont signalées.
- Le dossier expose les informations officielles, les lots, la décision, le plan de dépôt, les exigences, les pièces et l’action de préparation. Les téléchargements de source, le PDF, le ZIP et le parcours de préparation sont conservés.
- Le backend lie désormais la portée à l’identifiant d’entreprise signé, refuse les sessions d’entreprises suspendues et borne les filtres de scores à l’entreprise du demandeur. Les comptes administrateurs faibles ne bénéficient plus du mot de passe par défaut. En local, une clé de session a été générée dans la configuration ignorée.
- L’aperçu de préparation réutilise le contrôle d’accès tenant, les règles de validité documentaire et la revue des dossiers. Aucune nouvelle migration n’est nécessaire.

## Vérifications de données

| Vérification | Résultat |
| --- | --- |
| Dépendances de production frontend | npm audit a retourné zéro vulnérabilité pour l’arbre installé. |
| Tests backend | 230 réussis avec PostgreSQL 17 jetable. Le test d’intégration applique 029–031, vérifie les liens de téléchargement temporaires, le refus interentreprise et l’isolement de la synthèse. |
| Schéma local en lecture seule | Projection de matching, archives DCE, détails des lots, objets privés et types de documents présents. 21 tables bidprep imposent RLS. |
| Contrat HTTP | Dashboard, fiche consultation et aperçu de préparation ont répondu en 200 avec une session entreprise. Les lectures anonymes, la société tierce et l’accès admin depuis un compte entreprise ont été refusés dans les vérifications. |
| Scraper | Les PID du scraper 8101 et de la passerelle cron 8111 sont restés stables pendant les déploiements API et frontend. |

## Points qui restent à traiter

- DEPLOY.md conserve une ancienne recette Compose. Cette révision n’inclut pas le manifeste correspondant. Valider la configuration réelle et le secret stable des sessions avant de livrer sur un environnement partagé.
- Vérifier séparément les variantes historiques des migrations 005 et 006 si une reconstruction complète d’une ancienne base est nécessaire. Les migrations récentes de préparation ont été rejouées sur une base jetable.
- Les avertissements du lint sont documentés dans les résultats. Les tests Python signalent des dépréciations FastAPI, Starlette et LangGraph. Programmer leur traitement dans une intervention de maintenance distincte.
- Les routes dédiées à l’équipe, aux paramètres généraux et aux demandes de devis transversales ne sont pas exposées dans le menu. Les fonctions de devis existantes restent accessibles dans une salle de préparation.
- Faire valider la version locale et la terminologie par l’équipe, puis vérifier la même livraison en préproduction avec une entreprise de test. Phase 2 est hors de cette livraison.

## Référence du framework

[Politique de support Next.js](https://nextjs.org/support-policy) · [Release Next.js 16.4.6](https://github.com/vercel/next.js/releases/tag/v16.4.6)

## Vérifications de l’interface

- Lint ESLint terminé avec zéro erreur et neuf avertissements. Build de production et vérification TypeScript réussis.
- Chromium a vérifié la redirection sans session, le refus des identifiants invalides, les KPI issus de l’API, Mes dossiers, la recherche par référence, l’analyse, le dossier et la source PDF à la bonne page.
- Sur 65IUH2C/2026, la sélection des deux lots change le seuil des attestations. Le lot 2 indique 126 420 MAD et les cinq articles. Le lot 1 indique 373 260 MAD.
- Tableau de bord et dossier vérifiés à 390 px, puis tableau de bord contrôlé en arabe RTL. Les tests du coffre, des étapes de préparation, de l’approbation et de l’export ZIP passent en français et en arabe à 360 px avec des fixtures.
- Captures anonymisées conservées dans output/capmarches-phase1. Les fichiers dashboard.png, analyse.png, dossier.png et mobile-dashboard.png montrent le parcours.
- L’analyse d’un dossier déjà scoré peut encore afficher le statut de qualification du calcul enregistré alors que le plan de dépôt dispose d’exigences extraites plus récemment. La phase de stabilisation conserve les règles et signale ce cas pour un contrôle ultérieur.

## Inventaire des changements

### Fichiers créés

- 11-documentation/phase-1-audit.md
- frontend/components/cap-ui.tsx
- frontend/components/cap-ui.module.css
- frontend/components/company-header.tsx
- frontend/components/dashboard-overview.tsx
- frontend/components/dashboard-overview.module.css
- frontend/eslint.config.mjs
- frontend/components/capmarches-brand.tsx
- frontend/components/capmarches-brand.module.css
- frontend/public/capmarches-mark.png

### Fichiers modifiés

- 02-backend/.env.example
- 02-backend/api.py
- 02-backend/app/config.py
- 02-backend/app/db.py
- 02-backend/bidprep_api.py
- 02-backend/dashboard_api.py
- 02-backend/tests/test_api_offline.py
- 02-backend/tests/test_bidprep_integration.py
- README.md
- frontend/app/admin/page.tsx
- frontend/app/brand-loader.tsx
- frontend/app/dashboard/dashboard-workspace.tsx
- frontend/app/dashboard/dashboard.module.css
- frontend/app/dashboard/layout.tsx
- frontend/app/dashboard/page.tsx
- frontend/app/globals.css
- frontend/app/layout.tsx
- frontend/app/login/page.tsx
- frontend/app/offres/offer-detail.tsx
- frontend/app/onboarding/page.tsx
- frontend/app/preparation/page.tsx
- frontend/components/chat-panel.tsx
- frontend/components/company-page.tsx
- frontend/components/company-sidebar.tsx
- frontend/components/decision-brief.tsx
- frontend/components/tender-workspace.module.css
- frontend/next.config.mjs
- frontend/package-lock.json
- frontend/package.json
- frontend/public/landing.html
- frontend/tsconfig.json

### Fichiers obsolètes retirés de frontend/

- frontend/.eslintrc.json
- frontend/app/favicon.ico
- frontend/app/fonts/GeistMonoVF.woff
- frontend/app/fonts/GeistVF.woff
- frontend/app/icon.svg
- frontend/components/tender-card.tsx

Le répertoire 01-frontend/ a été retiré. Ses 43 fichiers versionnés sont supprimés de la révision de travail. Les anciens artefacts générés sont archivés localement hors de ce répertoire.
