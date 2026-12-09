# Lire les métriques du prototype événementiel

Pour montrer la qualité à un hôtelier, ouvrir une demande de salle, inspecter l’appel à l’inventaire et retrouver la preuve du résultat affiché. Pour décider d’un déploiement, confronter ensuite plusieurs preuves indépendantes : latence réelle, règles métier respectées sur les cas annotés et résultat obtenu dans le processus commercial.

Le [catalogue](../../observability/metrics_catalog.csv) décrit les 70 indicateurs et variantes de la liste A–G, y compris P90 et les termes du schéma RAG. Chaque identifiant anglais est stable pour la jointure avec les résultats. Les descriptions, formules, unités et populations de calcul sont explicites. Une ligne du catalogue ne constitue pas un résultat observé.

| Statut | Ce que l’on peut vérifier |
|---|---|
| `local` | L’inventaire, la qualification ou les traces synthétiques fournissent des observations sur un périmètre défini. Retrouver la capture, la cohorte et le nombre d’observations pour citer une valeur. Une métrique calculable sur fixture reste une preuve locale. |
| `instrumented` | Le code expose une source utilisable sur un appel réel, notamment les champs optionnels d’usage Bedrock. Contrôler sa présence dans le déploiement et le taux de couverture avant de calculer la métrique. Une exécution hors ligne peut ne produire aucun échantillon de ce type. |
| `planned` | Le tableau spécifie la collecte à ajouter ou la jointure métier à obtenir. Afficher « non mesuré », ou « sans objet pour ce parcours » pour RAG et délégation en leur absence. |

## De la requête à la mesure

1. **Choisir la population.** Fixer fenêtre UTC, environnement, version du graphe et du prompt, modèle, origine de trafic et scénario. Définir l’unité d’analyse : tentative, appel SDK, tour, session, tâche ou dossier. Comparer les résultats à périmètre constant. Ne jamais réunir des durées observées sur un laptop et des appels réseau en production dans une même distribution.
2. **Ouvrir la trace.** Dans les spans normalisés de la capture OpenTelemetry, isoler la paire `trace_id`, `span_id`, les liens parent-enfant, `start_ns`, `end_ns`, le statut et les attributs. La racine `agent.request` donne la durée de traitement couverte. `inventory.search` donne la durée de lecture du calendrier synthétique et le nombre de correspondances. `policy.decide` indique la route retenue. `bedrock.converse` entoure un appel logique SDK avec ses reprises internes. Pour mesurer le délai perçu depuis la réception Outlook, ajouter réception, attente asynchrone et première réponse visible au client. [Instrumentation](../../src/meetings_agent/telemetry.py) · [Lecture sur AWS](AWS.md)
3. **Réconcilier la collecte.** Dédupliquer les spans par couple trace/span. Un appel répété réellement possède un span distinct. Réserver un identifiant d’opération métier et un identifiant d’effet sortant pour rapprocher les reprises entre services. Comparer le nombre de racines au journal d’entrée et les enfants attendus à ceux reçus. Une trace orpheline, un statut inconnu ou une extraction partielle rendent le verdict concerné indéterminé. Compter séparément ces cas et le taux d’échantillonnage. Un appel en attente reste en cours jusqu’à l’échéance fixée.
4. **Calculer avec la bonne granularité.** Pour P95 au rang supérieur, trier les N durées et choisir le rang plafond de 0,95 × N. Avec 12 observations, P95 et P99 correspondent tous deux au maximum. Pour une moyenne par requête, agréger d’abord les tentatives de chaque requête. Une racine et ses enfants couvrent des intervalles qui se chevauchent. Additionner leurs durées surestime le temps de bout en bout.
5. **Publier une valeur vérifiable.** Fournir identifiant, valeur, unité, fenêtre, version, origine et numérateur/dénominateur. Pour tout ratio dont le dénominateur vaut zéro, publier « indisponible ». Compter les résultats non évaluables. Afficher le taux de couverture des champs facultatifs avec le total des appels. Garder les identifiants de trace recherchables dans les journaux et réserver les dimensions de tableaux de bord aux catégories de faible cardinalité.

## Rejouer la capture locale

Depuis le dossier du projet, après installation des dépendances verrouillées, exécuter :

```sh
.venv/bin/python -m observability.capture
```

Le chemin affiché mène au répertoire des exports. Dans ce dossier, `spans.jsonl` contient les événements chronométrés et `metrics.csv` associe les valeurs à la cohorte `inventory_eval` et à son nombre d’observations. Une cellule vide signifie que cette capture ne suffit pas à produire la mesure. Un nombre nul d’appels Bedrock peut au contraire être observé sur ce parcours d’inventaire local entièrement capturé. Pour la conformité, `accor.eval.passed` vérifie les salles, le statut et la décision sur la fixture. La décision seule a son propre indicateur `accor.eval.route_correct`. [Programme de capture](../../observability/capture.py)

## Ce qui demande une collecte supplémentaire

| Mesure | Source et contrôles à raccorder |
|---|---|
| **Modèle et coûts** | Lire séparément jetons d’entrée, sortie et cache dans les réponses qui les déclarent. La valeur zéro est recevable uniquement si le fournisseur la renvoie. Les compteurs du dernier résultat ne couvrent pas nécessairement les tentatives interrompues. Pour TTFT et TPOT, instrumenter un flux de contenu et une horloge monotone. Un chunk peut contenir plusieurs jetons. Sans compte et horodatages adaptés, publier le délai du premier chunk sous son propre nom. |
| **Facturation** | Versionner une table de tarifs par fournisseur, modèle, région, date, catégorie de jeton et devise. Appliquer le barème réel du fournisseur, en vérifiant quels compteurs sont inclus ou facturés séparément. Rapprocher ensuite les postes runtime, appels, mémoire, stockage et observabilité avec le relevé de facturation et une règle documentée d’allocation des coûts mutualisés. Tenir à part résidu non attribué et remise. Pour un succès métier, inclure au numérateur les coûts de tous les essais de la cohorte. Les chiffres du calculateur du document source sont hypothétiques. |
| **Fiabilité et délégation** | Enregistrer deadline, statut, code fournisseur normalisé, nombre de reprises et clé d’opération sur les connecteurs. Une réponse vide issue d’une recherche réussie est un résultat valide. Une reprise multiple peut aboutir à une seule action commerciale. Relever les erreurs mémoire dans les événements de la plateforme : une interruption brutale peut empêcher le dernier span. Une délégation métier exige un lien parent/enfant avec résultat consommé. Les assistants mobilisés pour écrire le projet ne figurent pas dans cette population. |
| **Qualité de réponse** | Joindre chaque sortie à un cas annoté et à une grille versionnée. `accor.eval.passed` porte sur le contrat testé par ce cas. L’exactitude des lieux, de l’effectif et du routage ne suffit pas à juger la cohérence générale d’un courriel. Pour la fidélité, examiner aussi les restrictions comme « sous réserve ». Publier les désaccords, les faux succès du juge et la couverture par langue. [Scénarios et critères](../evaluation/QUALITE.md) |
| **Recherche documentaire** | Le calendrier est un inventaire structuré. Pour une future route RAG, journaliser l’identifiant/version d’index, K, le classement, le score, les identifiants distincts des passages et ceux effectivement injectés dans le prompt. Construire des jugements de pertinence indépendants. Garder le même K pour comparer MRR et NDCG. Un gain gradué peut utiliser (2 puissance pertinence − 1) divisé par log2(rang + 1). Distinguer une source pertinente non retrouvée d’une source retrouvée puis omise dans la réponse. |
| **Sécurité** | Faire produire les événements d’autorisation par la couche qui applique le contrôle. Distinguer tentative interdite interceptée et effet externe hors autorisation. Mesurer rappel et faux positifs de détection sur des cas annotés. Un taux d’intervention élevé peut signaler une menace fréquente ou un garde-fou trop strict. Expurger les traces avant évaluation et conserver les résultats catégoriels selon la rétention convenue. |
| **Produit** | Rapprocher sous contrôle d’accès le dossier avec la reprise effective par un commercial, l’enquête, la réservation confirmée, la vente et l’annulation. Définir fenêtre d’attribution et délai d’arrivée des résultats. Compter les avis reçus et invitations émises. Une décision « commercial » indique un aiguillage. Mesurer l’intervention réelle par une action enregistrée. Évaluer les minutes gagnées sur groupes comparables et séparer gains estimés et gains observés. |

## Vérifications à reproduire

- **Mesures techniques.** Pour une demande capturée, recalculer la durée en millisecondes par (fin − début) / 1 000 000. Vérifier le nombre de racines, le percentile et les traces contenant une erreur. Inspecter le même intervalle dans les journaux du service une fois AWS raccordé.
- **Qualité métier.** Dans la fixture « Lyon, 45 invités, théâtre, projection, le matin », comparer la salle attendue, les faits et la route au résultat réel. Modifier uniquement l’effectif dans une copie de la fixture et vérifier que l’oracle peut détecter une régression. L’équipe détermine quelles interventions sont nécessaires et lesquelles étaient évitables.
- **Données manquantes.** Contrôler qu’une capture sans Bedrock conserve des champs de jetons inconnus, qu’une trace sans racine ne contribue pas au percentile et qu’aucune réservation n’est déduite d’un statut technique OK. Exiger une explication pour les écarts entre journal d’entrée et traces.
- **Coût et reprise.** Tester la même opération logique avec deux tentatives. Compter deux tentatives si elles sont instrumentées individuellement, un appel logique si le SDK les encapsule et un seul effet métier si la réconciliation le confirme. Un coût estimé avec couverture incomplète doit être identifié et rapproché de la facturation.

## Consulter les valeurs après une exécution

Chaque capture crée un nouveau répertoire daté sous `reports/observability/`. Les lignes du CSV décrivent chaque indicateur par cohorte. La colonne `value` vide indique une valeur inconnue pour la capture. La colonne `status` décrit la capacité de collecte du projet. Les durées par opération du CSV sont des moyennes. Les lignes P50 à P99 et les widgets du [dashboard Langfuse](LANGFUSE.md) précisent leur agrégation. Le taux de passage du banc d’inventaire exige une correspondance exacte des salles, du statut et de la route. Le second groupe exécute le réviseur sur des trajectoires annotées, dont une contient des erreurs injectées et une est incomplète. Les chronomètres de cette cohorte mesurent le travail du réviseur local. Les verdicts portent sur les trajectoires qu’il analyse.

Pour enregistrer ultérieurement un agrégat issu d’une enquête, d’un juge ou d’un export de facturation, utiliser `python -m observability.record` avec `--metric` (identifiant du catalogue), `--source` (référence du rapport), `--cohort`, `--start`, `--end` (ISO avec fuseau), `--value` et `--samples`. Les montants exigent aussi `--currency`. La fenêtre, la provenance, l’unité et la taille d’échantillon sont conservées dans `reports/observability/measurements.sqlite`. Un doublon sur métrique, source, cohorte et fenêtre est refusé. Pour le consulter après la première écriture :

```sh
sqlite3 -header -column reports/observability/measurements.sqlite 'SELECT metric, source, cohort, start, end, value, unit, currency, samples FROM measurements ORDER BY end DESC;'
```

Les résultats externes arrivent avec leur propre fenêtre et leur propre source. Les exports de démonstration regroupent les observations OpenTelemetry et les verdicts de leurs cas. Pour la production, dimensionner la rétention et relier les résultats tardifs aux dossiers autorisés avant de former ces agrégats.
