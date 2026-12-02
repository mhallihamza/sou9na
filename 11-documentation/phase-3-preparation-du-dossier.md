# CapMarchés · Phase 3 · Préparation d’une offre

## Parcours de l’entreprise

1. Ouvrir une consultation depuis **Dossier complet**, puis **Préparer l’offre** et choisir le lot si nécessaire. Un dossier existant pour ce lot est repris.
2. Dans **Vue d’ensemble**, lire les priorités et les compteurs calculés à partir des exigences obligatoires connues. Le nombre de points bloquants inclut également les contrôles de périmètre, de calendrier et de chiffrage.
3. Dans **Dossier administratif**, filtrer les exigences par état ou rechercher un terme, puis ouvrir le panneau de la pièce. Lire la clause, retrouver sa page, choisir un justificatif compatible dans le coffre et confirmer sa vérification. Les pièces demandées après sélection sont regroupées. Les dispenses explicites sont visibles. Les modèles officiels restent accessibles depuis l’onglet **Modèles Word**.
4. Dans **Proposition technique**, sélectionner une section, examiner les exigences citées et compléter les informations propres à l’entreprise. Enregistrer d’abord, puis approuver la version relue. La reformulation facultative utilise seulement le texte choisi par l’utilisateur et doit être relue. Les justificatifs techniques et les fiches par article conservent leurs contrôles existants.
5. Dans **Proposition financière**, utiliser le bordereau de travail. Les montants sont recalculés côté serveur. Renseigner chaque prix unitaire et le taux applicable. Conserver le document officiel pour vérifier toute quantité ou unité manquante. L’import XLSX, les hypothèses internes et les devis fournisseurs restent disponibles.
6. Dans **Contrôle final**, traiter les points bloquants via les liens, approuver la préparation et télécharger le ZIP pour la vérification finale. Relire, classer, signer puis déposer via le canal officiel indiqué dans le DCE.

## Données et sécurité

- Les exigences sont reprises de l’extraction Phase 2 et filtrées selon le lot. Elles conservent le texte source, le fichier et le repère de page ou d’article disponibles. La révision du DCE est contrôlée à l’approbation et à l’export. Une actualisation après changement remet les confirmations en attente et conserve les anciennes pièces et versions.
- Un seuil de références est réévalué à partir des attestations vérifiées de la Phase 2. Le contrôle couvre les dates, le nombre, le montant minimal et, le cas échéant, le caractère public de l’émetteur déclaré dans la revue.
- Les sections de proposition sont isolées par entreprise et dossier, avec RLS forcée, contrôle d’accès existant et révision optimiste. Une sauvegarde remet la section en brouillon. L’approbation porte sur un texte déjà enregistré qui doit correspondre à la révision courante.
- Le coffre conserve le chiffrement, la validation, la quarantaine, l’historique et les téléchargements temporaires existants. Un lien vers une pièce doit viser une version analysée, active, autorisée et compatible avec le type requis. La date de validité est contrôlée au plus tard à la date de remise ou d’ouverture connue.
- Le ZIP s’appuie sur le contrôle bloquant et le mécanisme d’export existant. Il distingue les documents relus et non signés des brouillons, déduplique les fichiers par version et contient un index. Le classement final suit les enveloppes du règlement de consultation.
- Les tests qui écrivent utilisent une base PostgreSQL locale jetable. Les pièces synthétiques utilisées pour le test n’ont aucune valeur administrative.

## Fichiers Phase 3

| Fichier | Rôle |
| --- | --- |
| `02-backend/migrations/033_preparation_workspace.sql` | Révision d’analyse du dossier et sections de proposition protégées par RLS |
| `02-backend/bidprep_workspace.py` | Adaptation des exigences Phase 2, progression et montants par ligne |
| `02-backend/bidprep_api.py` | Synchronisation, sauvegarde, contrôles et export |
| `02-backend/bidprep_rules.py` | Contrôles bloquants du dossier et liens vers les exigences |
| `02-backend/bidprep_review.py` | Reformulation limitée au texte fourni, en français ou en arabe |
| `frontend/app/preparation/page.tsx` | Navigation, exigences, coffre, éditeur, bordereau et contrôle final |
| `frontend/app/preparation/preparation.module.css` | Interface CapMarchés, tableaux et disposition mobile RTL |
| `02-backend/tests/test_bidprep_integration.py` | Exécution API et vérification du ZIP sur PostgreSQL jetable |
| `02-backend/tests/test_tender_analysis.py` | Régression du passage des exigences par lot |
| `frontend/tests/bid-preparation-smoke.cjs` | Parcours Chromium FR et AR avec API de test simulée |

## API

Sous `/api/preparation`, les routes existantes de création, reprise, coffre, chiffrage, approbation et export sont conservées. La réponse d’un dossier donne aussi la progression, les sections, l’état d’activation du schéma et les montants HT par ligne.

| Méthode et route | Usage |
| --- | --- |
| `POST /rooms/{room_id}/requirements/sync` | Importer ou actualiser la révision Phase 2 pour le lot sélectionné |
| `PUT /rooms/{room_id}/proposal/{section}` | Enregistrer une révision ou approuver une version déjà sauvegardée |
| `POST /rooms/{room_id}/proposal/{section}/rewrite` | Proposer une reformulation à relire |

## Vérification locale

- Appliquer les migrations existantes puis `033_preparation_workspace.sql` sur une base de développement. Démarrer l’API avec la configuration habituelle et `SOU9NA_BIDPREP=1`. Pour tester les écritures automatisées, réserver une base localhost vide appelée `bidprep_test` et pointer `SOU9NA_BIDPREP_TEST_DSN` vers elle. Le test initialise ses propres tables.
- Depuis le dépôt avec le PYTHONPATH habituel du backend, exécuter `python -m pytest 02-backend/tests`. Depuis `frontend`, exécuter `npm run lint`, `npm run typecheck` et `npm run build`.
- Démarrer le frontend. Pour lancer le test visuel, renseigner `SOU9NA_QA_PLAYWRIGHT` avec le chemin de Playwright, `SOU9NA_BIDPREP_TEST_URL` avec l’adresse du frontend et `SOU9NA_BIDPREP_QA_DIR` avec le dossier de captures, puis lancer `node frontend/tests/bid-preparation-smoke.cjs` depuis le dépôt.
- Pour vérifier manuellement une offre, ouvrir `/preparation?reference=REF&lot=2` avec une session d’entreprise autorisée et une offre visible par celle-ci.

## Limites

- La couverture dépend de la lisibilité des pièces du DCE et de l’extraction Phase 2. Une clause ambiguë, un modèle complexe ou un bordereau partiellement lisible peut nécessiter une comparaison manuelle. Les modèles officiels pris en charge pour le remplissage restent ceux que le moteur Word existant sait traiter.
- La reformulation dépend du fournisseur LLM configuré et présente un texte éditable. Les engagements, qualifications et preuves techniques restent à vérifier par l’entreprise.
- L’éditeur enregistre sur action explicite. Une version révisée redevient un brouillon et la sortie de section est protégée quand du texte reste à enregistrer.
- L’export est une préparation pour vérification humaine. La signature électronique et le dépôt relèvent de l’entreprise.

## Contrôles effectués

- Sur les archives officielles de `65IUH2C/2026`, l’extraction reprise par la préparation associe le lot 1 à une estimation de **746 520 MAD** et une caution de **13 400 MAD**, puis le lot 2 à une estimation de **252 840 MAD** et une caution de **4 500 MAD**. Le règlement cite deux attestations de référence, chacune au seuil de 50 % de l’estimation, dans `RC.pdf`, article 6, pages 4–5.
- Le test API sur PostgreSQL jetable vérifie l’isolation, l’historique et le renouvellement d’une pièce expirée, le contrôle d’un brouillon, le refus d’une révision périmée, le chiffrage, l’approbation et l’ouverture des fichiers PDF, DOCX et XLSX du ZIP. Le fournisseur IA y est simulé.
- Les captures Chromium ci-dessous utilisent un dossier de démonstration et une API simulée pour les parcours visuels. Les opérations d’écriture et les fichiers d’export sont vérifiés séparément par le test API sur la base jetable.
- La migration 033 a été vérifiée sur la base jetable. Elle n’a pas été appliquée à la base configurée pour le service existant.

## Captures Chromium

1. [Vue d’ensemble](../output/phase-3-preparation/01-overview.png)
2. [Dossier administratif](../output/phase-3-preparation/02-administrative.png)
3. [Sélecteur du coffre-fort](../output/phase-3-preparation/03-vault-selector.png)
4. [Proposition technique](../output/phase-3-preparation/04-technical.png)
5. [Proposition financière](../output/phase-3-preparation/05-financial.png)
6. [Contrôle final](../output/phase-3-preparation/06-final-review.png)
7. [Mobile à 390 px](../output/phase-3-preparation/07-mobile-390.png)
8. [Proposition technique en arabe RTL](../output/phase-3-preparation/08-arabic-rtl.png)

## Résultats de la compilation et des tests

- Build de production et vérification TypeScript terminés. Pour le build Windows de vérification, le worker webpack a été désactivé dans la copie de travail de test.
- Suite backend hors base PostgreSQL jetable. **236 réussites** et **1 test d’intégration exclu** de cette exécution. Ce scénario d’intégration a été exécuté séparément sur PostgreSQL jetable.
- Les services existants ont été contrôlés sans redémarrage du scraper.
- Chromium a aussi créé un dossier distinct pour chacun des lots archivés de `65IUH2C/2026` en utilisant l’API de préparation et PostgreSQL jetables. La fiche d’opportunité provenait de l’archive locale. Les deux parcours ont affiché le montant de caution attendu, sa source et le seuil de références.
  [Lot 1 en français](../output/phase-3-preparation/09-lot-1.png) · [Lot 2 en arabe](../output/phase-3-preparation/09-lot-2.png)
- Le contrôle ESLint a terminé sans erreur, avec neuf avertissements dans des fichiers extérieurs au parcours de préparation.

## État d’activation

La Phase 3 est disponible dans le code de la branche `validation` et a été vérifiée sur une pile locale isolée. Le service sur le port 3000 utilise son déploiement existant. L’activation pour les comptes de l’environnement partagé nécessite le déploiement de cette version et l’application de la migration 033. Le test Chromium avec l’archive n’a pas déposé d’offre et le test de reformulation n’a pas utilisé un fournisseur LLM externe.
