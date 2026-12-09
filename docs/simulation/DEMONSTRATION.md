# Du courriel événementiel à la revue commerciale centrale

Une entreprise organise un séminaire. L’équipe de l’hôtel qualifie le courriel entrant et vérifie une salle. Lorsque le client élargit la recherche à deux villes et demande un devis, l’équipe commerciale centrale reprend le même dossier. Le commercial approuve la réponse destinée au client. Les tarifs et la réservation restent à confirmer.

## Parcours à jouer dans le chat

| Tour | Message de l’organisateur | Ce que l’on doit observer |
|---|---|---|
| 1 | Bonjour, nous organisons un séminaire à Lyon le 18 mars 2027 de 09:00 à 12:00. Nous souhaitons une salle en théâtre avec projection. | L’assistant retient les critères et demande combien de personnes viendront. |
| 2 | Nous serons 45 participants. | Le planning fictif permet de proposer le salon Confluence pour ce créneau, à titre indicatif. |
| 3 | Pour ce même séminaire, pouvez-vous comparer Lyon et Paris et préparer un devis groupe avant de réserver ? | Le dossier passe en **Central sales review**. Un brouillon est visible et aucun nouveau message ne part avant la décision. |
| 4 | Dans la vue commerciale, préciser les deux villes et la prochaine étape, puis choisir **Approve reply**. | Une seule réponse approuvée apparaît dans la conversation et dans la boîte de sortie simulée. |

Le chat joue le rôle du fil de courriels. Localement, LangGraph conserve les tours et l’interruption de validation dans SQLite. Microsoft Graph représente l’intégration courriel cible. Les composants AWS et les preuves de déploiement sont décrits dans le [guide d’architecture](../conception/PLATEFORME.md).

## Essayer la conversation sur le Mac

Pour présenter le chat, lancer `./scripts/chat` depuis la racine du projet et ouvrir [le chat local](http://127.0.0.1:8095/). Pendant la conversation, montrer comment le dossier se complète, puis demander une comparaison multi-sites et un devis pour faire apparaître la revue commerciale. Le calendrier fictif des salles couvre la période du 9 décembre 2026 au 31 décembre 2027. Le 9 décembre 2026 est la date de référence des expressions comme « demain ».

La présentation s’inspire du site de réservation Accor. La photographie « Rustic conference room », prise par Rose Abrams à l’hôtel Nynäs Havsbad en Suède, est reproduite sous licence CC BY 4.0. Pour la démo, elle a été recadrée, redimensionnée à 1 100 × 749 pixels et compressée en JPEG. Les choix de mise en page et d’interaction s’appuient sur les deux guides de conception. [Photographie originale sur Wikimedia Commons](https://commons.wikimedia.org/wiki/File:Rustic_conference_room.jpg) · [Licence CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) · [Site Accor](https://all.accor.com/a/en.html) · [UI UX Pro Max](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) · [Impeccable](https://github.com/pbakaus/impeccable)

Depuis la racine du projet, installer l’environnement verrouillé, puis jouer les trois messages synthétiques. Le scénario imprime son identifiant de dossier et s’arrête lorsque le dossier atteint le commercial central. Ajouter `--approve` pour jouer aussi sa relecture et vérifier le dernier message de la boîte de sortie.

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
| [Inventaire](../../src/meetings_agent/data/inventaire.json) | 9 hôtels fictifs, 18 salles de réunion, capacités pour 3 dispositions. Créneaux de 8 h à 20 h en heure de Paris, du 9 décembre 2026 au 31 décembre 2027. Réservations, option et maintenance représentées. Les autres dates donnent « inconnu ». |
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
