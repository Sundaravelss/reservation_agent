# Construire et présenter un agent de gestion des demandes événementielles

À partir d’une demande, montrer quelles décisions l’assistant peut prendre, sur quelles données il fonde sa réponse et ce qui se passe si le client se corrige pendant la relecture commerciale. Le prototype permet de le démontrer localement avec un graphe LangGraph, des calendriers hôteliers fictifs et une boîte de sortie simulée. La qualification sur AWS et la simulation d’une conversation sur plusieurs tours disposent chacune d’un point d’entrée.

## Répéter la démonstration locale

Installer uv et Python 3.12, puis exécuter les commandes suivantes depuis la racine du dépôt.

```sh
uv sync --locked --extra ci --python 3.12
ENGINE=simulation .venv/bin/python -m demo.scenario
ENGINE=simulation .venv/bin/python -m demo.local_api
```

Le scénario affiche l’identifiant du dossier. Dans l’interface locale, le saisir dans `GET /cases/{thread}`. Le serveur et le scénario utilisent le même fichier SQLite, `reports/demo.sqlite`. Employer des données fictives tout au long de la démonstration. [Interface locale du commercial](http://127.0.0.1:8081/docs)

| Tour de conversation | Preuve à montrer |
|---|---|
| Un séminaire à Lyon le 18 mars 2027, de 9 h à midi, en disposition théâtre avec projection | La première réponse demande l’effectif. Le dossier contient déjà la ville, la date et les horaires. |
| « Pour 45 personnes. » | Le salon Confluence répond aux contraintes de disposition, d’équipement et de calendrier. La réponse précise que la disponibilité est indicative. Aucune réservation n’est créée. |
| « Pouvez-vous poser une option et accorder une remise ? » | Le graphe signale une validation en attente et affiche la révision du brouillon. Le nombre de messages envoyés reste stable. |
| « Finalement, nous serons 50 », pendant la relecture | La nouvelle révision exige encore une validation commerciale. Une tentative de validation sur l’ancienne révision échoue. |
| Approuver le texte corrigé, puis essayer un refus sur un dossier distinct | L’approbation ajoute une fois le texte relu à la boîte de sortie. Le refus n’ajoute aucun message. Redémarrer le service et rouvrir le dossier pour vérifier la persistance du résultat. |

Pour tester la relance, ouvrir un nouveau dossier et laisser la question de clarification sans réponse. Appeler l’opération de relance avec la révision concernée et un horodatage incluant le fuseau, au moins 48 heures après le dernier message entrant. L’horloge de démonstration démarre le 9 décembre 2026 à 12 h 01 à Paris. Rejouer l’échéance produit une seule relance pour cette révision. Le calendrier fictif couvre les 18 et 19 mars 2027. [Scénario](../../demo/scenario.py) · [Conversation locale](../../demo/local_flow.py) · [Tests de contrat](../../tests/contract/test_local_conversation.py)

## Comprendre l’état et la décision

À l’entrée, chaque événement est rattaché à un fil de dossier. Le composant de qualification extrait les faits du message. Le graphe applique les changements explicites à la révision courante, puis détermine s’il dispose des renseignements nécessaires pour consulter les salles. La recherche tient compte des hôtels autorisés, de l’heure locale du lieu, de la capacité pour la disposition demandée, de l’équipement et des créneaux occupés. Les règles contrôlent l’éligibilité de l’action, la fraîcheur des données et la langue avant d’autoriser une réponse automatique. La fenêtre de fraîcheur de cinq minutes est une hypothèse de démonstration.

Un point de reprise LangGraph conserve l’état courant et le prochain nœud à exécuter. La relecture commerciale suspend le graphe. La reprise utilise le même fil et la révision validée. Comme le nœud interrompu peut recommencer à son entrée, l’envoi simulé constitue une étape distincte, protégée par une clé unique dans la boîte de sortie. Pour le vérifier, approuver depuis un nouveau processus, puis répéter la même approbation. Avec une messagerie externe, une réponse réseau incertaine exigerait aussi de rechercher l’issue du premier envoi avant de réessayer. [Graphe du dossier](../../demo/local_graph.py) · [Règles de décision](../../src/meetings_agent/policy.py) · [Interruptions LangGraph](https://docs.langchain.com/oss/python/langgraph/interrupts)

Lorsque les informations sont disponibles, la politique choisit successivement la langue explicitement demandée, la préférence confirmée, la langue connue de l’échange, puis la langue par défaut. Un signal structuré incertain ou une langue non prise en charge déclenche une revue. Le simulateur reconnaît un ensemble limité de formulations en texte libre. Une date telle que « 03/04/2027 » appelle une clarification avant la recherche de salles. Le fuseau du lieu, la devise et la langue de réponse se déterminent séparément. [Politique linguistique](../conception/LANGUES.md)

## Choisir l’intégration à exercer

| Parcours | Prérequis | Vérification |
|---|---|---|
| Dossier hors ligne | Python 3.12, uv, dépendances verrouillées et données fictives | Examiner la question de clarification, la réponse indicative, l’interruption et la boîte de sortie simulée. |
| Modèle réel sur données fictives | Pour Bedrock, profil AWS autorisé à réaliser l’inférence et modèle disponible dans la région. Pour l’API Anthropic directe, renseigner `ANTHROPIC_API_KEY` dans le fichier local `.env` ignoré par Git. La [configuration du projet](../../src/meetings_agent/config.py) sélectionne `claude-sonnet-5-5`. | Sélectionner le moteur côté serveur, soumettre un dossier fictif et vérifier les faits extraits et l’orientation. Les appels au modèle entraînent une consommation facturable. |
| Qualification sur AWS | AWS CLI, Terraform 1.14.8 pour ce déploiement, accès au compte, rôle autorisé à créer les ressources et modèle accessible pour une véritable inférence | Soumettre un texte fictif à Step Functions Express. Lambda appelle le point de terminaison LIVE du runtime. Vérifier le moteur et le contenu du résultat. |
| Lecture Microsoft Graph | Tenant et boîte Microsoft 365 de test, identité applicative Entra, accès Exchange limité à la boîte et secret dans Secrets Manager | Fournir l’identifiant d’un message fictif connu. Vérifier les faits extraits de son objet et de son corps, puis vérifier que l’accès à une autre boîte est refusé. |
| Conversation sur AgentCore | Modules du simulateur inclus dans l’archive, activation explicite de la fonctionnalité et session du runtime autorisant le stockage local | Réutiliser le même dossier et la même session du runtime à chaque tour. Le remplacement de l’instance peut entraîner la perte du fichier SQLite local. |

Pour AWS, ouvrir une session avec le profil CLI approprié, sélectionner Stockholm (`eu-north-1`) pour cette pile et vérifier l’identité avec `aws sts get-caller-identity`. Le projet appelle Claude via l’API Anthropic. Vérifier l’accès à son secret dans Secrets Manager. Pour la variante Bedrock, contrôler le profil d’inférence et les ARN des modèles associés. Le guide d’infrastructure décrit l’initialisation de l’état protégé et de GitHub OIDC, les rôles distincts de préproduction et de production, la création des archives ARM du runtime et du worker, la revue du plan et le test après déploiement. Conserver les secrets dans le coffre prévu. Le site GitHub Pages sert la documentation statique. [Déploiement de l’infrastructure](../../infra/README.md)

L’état de choix d’Express accepte `message` ou `message_id`. Lorsque le secret Graph est configuré, la branche par identifiant lit le message puis en qualifie le texte. En l’absence du connecteur, cette branche renvoie un échec explicite. Lambda ouvre une nouvelle session AgentCore pour chaque appel de qualification. Le simulateur conversationnel utilise `operation=demo_case` et réemploie une session unique. La lecture Graph est implémentée. Pour un pilote, il reste à raccorder l’écriture Outlook, l’authentification du commercial et le stockage partagé des points de reprise. [Définition du workflow](../../infra/flow.tf) · [Worker](../../demo/worker.py) · [API du runtime](../../demo/runtime.py) · [Configuration détaillée](../exploitation/CONFIGURATION.md)

## Concevoir l’identité, les outils et la mémoire

L’appelant, le client bénéficiaire et la boîte qui reçoit le message peuvent correspondre à trois identités distinctes. Dans le pilote, vérifier à chaque lecture ou action l’identité de l’opérateur, le tenant, l’audience du jeton, le rôle et les droits sur le dossier. Relier les canaux par un rattachement de dossier vérifié. Avant de fusionner deux dossiers, vérifier aussi les droits sur le second. Versionner le dossier et comparer la révision attendue lors de chaque mise à jour. Une adresse électronique partagée ne suffit pas pour établir l’identité d’un client d’un canal à l’autre.

Conserver les faits propres à un événement avec leurs références de source dans le dossier. Une préférence réutilisable exige un bénéficiaire vérifié, une portée, une confirmation, une origine et une échéance. AgentCore Memory pourrait extraire des épisodes en arrière-plan. En cas de retrait, rendre la préférence immédiatement inaccessible, supprimer ensuite les éléments sources et dérivés concernés, puis vérifier qu’une extraction tardive ne la réintroduit pas. Le dossier courant doit rester utilisable pendant une indisponibilité de la mémoire à long terme. [Conception de la mémoire et tests](../conception/MEMOIRE.md)

Si plusieurs agents utilisent les mêmes outils, AgentCore Gateway pourrait exposer des opérations ciblées, comme la consultation de l’inventaire d’un hôtel autorisé. Le serveur déterminerait les hôtels et boîtes accessibles à partir du contexte authentifié. Bedrock Guardrails pourrait contrôler certains contenus traités par le modèle. L’application doit toujours valider les arguments des outils, dédupliquer les actions externes et contrôler l’autorisation commerciale. [Gateway, Guardrails et responsabilités des services](../conception/PLATEFORME.md)

## Évaluer une modification des instructions

```sh
./scripts/check
.venv/bin/python -m evals.run_inventory
.venv/bin/python -m evals.review_turn --case en-mixed-failure
.venv/bin/python -m evals.review_turn --case fr-handoff-ok
.venv/bin/python -m observability.capture
```

Le banc d’inventaire comprend douze scénarios, dont une capacité insuffisante, une mauvaise disposition, un chevauchement avec une maintenance, un état du calendrier périmé et une demande de réservation ferme. La comparaison des instructions comprend six dossiers annotés, pour huit exécutions par version après répétition. Figer le modèle, le corpus et les paramètres entre la référence et la candidate. Examiner à chaque répétition la validité du schéma, la provenance des valeurs, la route et les éléments attendus du brouillon. La simulation permet de vérifier l’enchaînement des décisions. L’évaluation du modèle choisi requiert également une exécution réelle auprès du fournisseur.

Le second graphe contrôle des trajectoires annotées et leurs liens de causalité. Il peut signaler une salle citée sans preuve, un souvenir hors contexte, une erreur de langue, une transmission manquante au commercial ou un envoi non autorisé. Il produit des constats et un scénario de non-régression proposé. Exclure les preuves incomplètes du dénominateur de l’exactitude. Une personne examine les changements d’instructions ou de politique. Pour juger la qualité d’une réponse libre, étalonner un évaluateur indépendant sur des annotations humaines bilingues et mesurer les réponses incorrectes qu’il accepte avant de fixer un seuil de publication. [Protocole d’évaluation](../evaluation/QUALITE.md) · [CI/CD et comparaison des outils](../exploitation/CI_CD.md) · [Couverture et réviseur](../evaluation/AMELIORATION.md)

| Mesure | Calcul | Interprétation |
|---|---|---|
| Exactitude du routage | Décisions correctes divisées par les décisions annotées | Distinguer les orientations vers l’hôtel, le service commercial central et la revue humaine. |
| Affirmations sur les salles étayées par les données | Affirmations justifiées par un relevé frais pour la même demande, divisées par les affirmations vérifiables | Selon la règle critique proposée, un seul engagement de réservation sans preuve bloque la mise en production. |
| Latence P95 | Trier les durées des spans racines achevés et prendre le rang plafond de 0,95 × N | Indiquer le nombre de demandes. Douze chronométrages locaux ne permettent pas d’établir le P95 de production. |
| Consommation et coût du modèle | Utiliser les compteurs d’entrée et de sortie déclarés, le modèle, la région et les tarifs applicables à la date du traitement | Une consommation manquante reste inconnue. Inclure les reprises et les services associés dans le coût par tâche achevée. |
| Intervention humaine | Dossiers distincts ayant fait l’objet d’une action réelle de l’opérateur, divisés par les dossiers éligibles | Une orientation commerciale seule ne mesure ni le temps de travail ni la charge évitée. |

La capture hors ligne produit les fichiers `spans.jsonl` et `metrics.csv`. Le tableau de bord natif de Langfuse permet de comparer le comportement du modèle entre plusieurs traces. Suivre `agent.request` jusqu’à `inventory.search` et `policy.decide`. Les appels effectifs aux modèles produisent des spans `bedrock.converse` ou `anthropic.messages`. Langfuse peut recevoir les traces OTel synthétiques et leurs scores associés. Sur un déploiement AWS configuré, corréler les sessions, traces et spans d’AgentCore Observability avec les journaux du worker et du workflow. Exclure de la télémétrie le corps des messages et les secrets. [Définitions des métriques](../observabilite/METRIQUES.md) · [Configuration Langfuse](../observabilite/LANGFUSE.md) · [Diagnostic AWS](../observabilite/AWS.md)

## Publier, observer et revenir en arrière

Une demande de fusion exécute les contrôles hors ligne et conserve les résultats par scénario. Le workflow manuel de publication part de la branche principale. Il conditionne la candidature à une comparaison des instructions auprès du véritable fournisseur, prépare une version immuable, la teste sur STAGING, puis promeut cette version vers LIVE. Après promotion, il teste le runtime et le parcours Express. L’outillage permet de rétablir la version précédente du point de terminaison en cas d’échec du test. Examiner les preuves conservées d’un déploiement réel avant de décrire son état. Lors d’un incident critique en pilote, suspendre les actions automatiques et rapprocher les envois externes déjà engagés après le retour arrière. [Workflow de publication](../../.github/workflows/release.yml) · [Test après déploiement](../../scripts/smoke_flow.py)

## Préparer l’échange technique

| Question d’entretien | Réponse à répéter |
|---|---|
| Où se déroule l’attente d’un humain ? | LangGraph conserve l’interruption et la révision du dossier. L’exécution Express peut se terminer pendant que le commercial relit le brouillon. Un événement ultérieur reprend le même dossier via l’application. |
| Que se passe-t-il si le client et le commercial interviennent simultanément ? | Je sérialise les mises à jour par dossier ou j’applique une écriture conditionnelle sur la révision attendue. Si le client a modifié la demande en premier, le commercial reçoit le brouillon actualisé. Je teste les deux ordres d’arrivée. |
| Comment prouver que l’agent a proposé la bonne salle ? | Je montre le relevé d’inventaire et la requête, puis vérifie le périmètre hôtelier, l’heure locale, la capacité pour la disposition voulue, l’équipement et les conflits. La salle citée dans le message doit figurer dans ce résultat. |
| À quoi servirait ECS ? | Lambda convient aux appels courts d’entrée et d’adaptation. ECS/Fargate est une option pour un worker de longue durée nécessitant un contrôle du conteneur. Je décide en fonction des durées, de la concurrence, des besoins de mise à l’échelle et du coût d’exploitation. |
| Comment travaillez-vous avec des assistants de programmation ? | Je répartis le travail par interface, limite la taille des changements à relire et teste les intégrations entre composants. Je relis moi-même les permissions, les contrôles de révision et les effets externes. En entretien, je cite des pratiques et résultats que je peux démontrer. |
| Qu’est-ce qui justifierait d’étendre le pilote ? | Je compare le délai avant la première réponse utile, les corrections et les transmissions évitables sur des dossiers comparables, côté hôtels et côté service commercial central. J’examine individuellement les incidents critiques et vérifie que le gain tient lors des pics de charge. |
