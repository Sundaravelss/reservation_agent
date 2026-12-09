# Simuler une demande événementielle

Un client cherche une salle pour 45 personnes à Lyon le 18 mars 2027, de 9 h à midi, en théâtre avec projection. Le graphe Python local consulte un planning fictif, puis applique la politique commerciale. Sur ce créneau, il trouve le salon Confluence. Pour une consultation indicative, il peut proposer une réponse automatique. Une demande de réservation du même salon revient au commercial.

## Essayer la conversation sur le Mac

Depuis la racine du projet, installer l’environnement verrouillé, puis jouer les trois messages synthétiques. Le scénario imprime son identifiant de dossier et s’arrête lorsque la demande de remise atteint le commercial.

```sh
uv sync --locked --extra ci --python 3.12
ENGINE=simulation .venv/bin/python -m demo.scenario
ENGINE=simulation .venv/bin/python -m demo.local_api
```

Ouvrir [l’interface Swagger locale](http://127.0.0.1:8081/docs). Dans **GET /cases/{thread}**, saisir l’identifiant affiché. Dans **POST /cases/{thread}/approve**, utiliser la révision du brouillon et éventuellement un texte corrigé. **Refuse** permet de vérifier un refus sur un autre dossier. Les checkpoints et la boîte simulée sont conservés dans `reports/demo.sqlite`. Les deux commandes peuvent également fonctionner avec l’API Anthropic, qui reçoit alors les textes soumis. [Configurer Claude en local et sur AgentCore](../exploitation/CONFIGURATION.md#utiliser-claude-via-lapi-anthropic)

## Rejouer la tranche locale

Pour examiner les douze cas d’inventaire et leurs réponses attendues, exécuter `.venv/bin/python -m evals.run_inventory` depuis la racine. Le graphe reçoit une requête structurée, les habilitations fournies par le banc de test et une horloge fixe. Les deux nœuds exécutés sont `consulter_inventaire` et `appliquer_regles`. Le résultat contient les salles, la source, la date d’observation et la décision. Les scénarios s’exécutent hors ligne.

| Composant | État vérifiable |
|---|---|
| [Inventaire](../../src/meetings_agent/data/inventaire.json) | 4 hôtels fictifs, 8 salles de réunion, capacités pour 3 dispositions. Calendrier complet des créneaux d’ouverture les 18 et 19 mars 2027, en heure de Paris. Réservations, option et maintenance représentées. Les autres dates donnent « inconnu ». |
| [Graphe](../../src/meetings_agent/availability_graph.py) et [politique](../../src/meetings_agent/policy.py) | Lecture seule, recherche par ville et périmètre, réponse avec modèle de texte, revue ou blocage. La fenêtre de fraîcheur de cinq minutes est une hypothèse testable. |
| [Douze cas exécutables](../../evals/inventory_cases.json) | Disposition, capacité, chevauchement, périmètre, fraîcheur et décision. Les tests unitaires couvrent aussi clarification, relance et escalade. |
| [Runtime](../../demo/runtime.py) | La qualification utilise le moteur sélectionné. En activant `ENABLE_CASE_SIMULATOR=1`, le même point d’entrée peut appeler le graphe conversationnel et son inventaire fictif. Le pilote Outlook nécessite encore une identité commerciale vérifiée, une persistance partagée et l’écriture via Graph. |
| [Architecture](../preparation/PLAN.md) | Parcours cible, dépôt, validations et déploiement. [Identité et mémoire](../conception/MEMOIRE.md) · [Services AWS](../conception/PLATEFORME.md) · [Gouvernance et évaluations](../evaluation/QUALITE.md) · [Configuration](../exploitation/CONFIGURATION.md) |

## Rejouer une revue qualité en français ou en anglais

Le [second graphe LangGraph](../../src/meetings_agent/reviewer.py) audite des traces métier synthétiques. Le premier exemple contient une personnalisation hors périmètre, un défaut de langue et une transmission automatique malgré une demande de remise. Le deuxième illustre une validation correcte.

```sh
.venv/bin/python -m evals.review_turn --case en-mixed-failure --feedback-db /tmp/accor-feedback-demo.sqlite --feedback wrong_language
.venv/bin/python -m evals.review_turn --case fr-handoff-ok
```

Le retour local est lié au cas et à sa version. Le mode par défaut fournit des propositions déterministes avec les spans concernés dans le rapport. L’option `--anthropic-model` utilise l’API Anthropic. L’option `--bedrock-model` appelle Converse pour proposer une modification argumentée à partir du cas synthétique. Le modèle et les droits doivent être disponibles dans le profil choisi. Le banc local attend des traces normalisées et des annotations indépendantes ; l’export CloudWatch, la collecte depuis l’interface et la promotion des changements restent à intégrer. [Langues](../conception/LANGUES.md) · [Boucle d’amélioration](../evaluation/AMELIORATION.md)

## Passage du simulateur à la boîte Outlook

Le simulateur local relie déjà la qualification, l’inventaire, la reprise humaine et la boîte de sortie. L’archive AgentCore contient le service de qualification et le même simulateur conversationnel, activable avec `ENABLE_CASE_SIMULATOR=1`. Une invocation du simulateur nécessite `operation=demo_case`. Une session AgentCore de démo conserve son dossier entre les appels tant que son stockage local est disponible. Pour exécuter toute la conversation sur plusieurs instances, il reste à relier le graphe à un checkpointer partagé, authentifier le commercial, enregistrer les révisions et intentions d’envoi dans un registre partagé et brancher le connecteur d’écriture Graph. Les tests de la boîte de sortie locale couvrent les doublons, les corrections en cours de revue et le refus. Vérifier ensuite l’envoi et la réception sur les deux boîtes de test. [Architecture](../preparation/PLAN.md) · [Configuration](../exploitation/CONFIGURATION.md)
