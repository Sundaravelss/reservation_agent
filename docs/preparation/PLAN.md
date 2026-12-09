# Assistant commercial pour les demandes de réunions et d’événements

## Le dossier à montrer en entretien

Une organisatrice écrit « Nous organisons un séminaire à Lyon le 18 mars 2027 pour 45 personnes. » L’agent demande directement les horaires et la disposition. Elle répond « De 9 h à midi, en théâtre avec projection. » Une consultation du planning fictif trouve le salon Confluence. L’agent peut indiquer cette disponibilité datée dans le fil. Si elle ajoute « Bloquez-le et accordez-nous 10 % », la fiche passe au commercial avec le relevé, le texte du client et le motif de l’escalade. Le commercial examine l’offre et valide sa réponse. Le cas retenu couvre une demande, une précision, une consultation et un engagement commercial. Le planning fictif est en lecture seule. Pour annoncer une réservation confirmée, le parcours cible doit aussi obtenir une référence de réservation effective du système hôtelier.

**Hypothèses de démonstration.** L’équipe produit approuve les modèles de réponses factuelles. La politique versionnée décide entre réponse automatique, revue commerciale et blocage. Une demande multi-sites est attribuée au central selon une règle à confirmer avec le responsable produit. Un inventaire de salles de réunion fictives permet de montrer une disponibilité indicative. La réservation ferme exige un système transactionnel distinct.

## Parcours de bout en bout

| Étape | Action et résultat observable |
|---|---|
| Réception | La synchronisation Graph récupère le courriel dans la boîte de test. L’entrée événementielle déduplique puis rattache l’événement au dossier. Le chat authentifié peut reprendre ce dossier après contrôle d’accès. |
| Qualification | Le graphe rattache chaque fait à un extrait. Une question factuelle, produite avec un modèle de texte approuvé, peut partir automatiquement dans le fil si le destinataire et la révision sont vérifiés. Une ambiguïté d’identité bloque la personnalisation. |
| Recherche | L’outil vérifie ville, créneau, capacité dans la disposition demandée, équipements, calendrier et périmètre d’hôtels. Le résultat porte sa source et son heure. Une donnée fraîche peut alimenter une indication sans engagement. Une donnée périmée ou inconnue déclenche une revue. |
| Décision à risque | Une qualification qui contient aussi une demande de prix négocié, d’option ferme, de réservation, de transmission à un tiers ou un conflit de faits passe au commercial. Le doute sur l’intention rend la demande inéligible à l’envoi automatique. L’interface montre le motif, la preuve et le texte proposé. |
| Envoi | Le graphe appelle un outil serveur de réponse Outlook. Le connecteur charge le brouillon autorisé, vérifie destinataires, contenu, révision et statut, puis utilise son identité Exchange pour envoyer depuis la boîte commerciale. L’autorisation provient de la politique pour une clarification et du commercial pour un engagement. |
| Réponse et relance | Un nouveau message réactive la qualification. Après le délai fictif, une seule relance neutre est éligible sur un dossier ordinaire en attente du client. Une négociation en cours revient au commercial. Réponse, clôture, opposition ou opération d’envoi incertaine bloquent la relance. Délai métier candidat de deux jours ouvrés. Le simulateur actuel teste une échéance de 48 heures avec une horloge avancée à la demande. |

**Éléments disponibles.** Le [guide de démarrage](../../README.md) permet de rejouer le graphe local d’inventaire et de décision. Le [contrat mémoire et identité](../conception/MEMOIRE.md), la [conception AWS](../conception/PLATEFORME.md) et le [plan d’évaluation](../evaluation/QUALITE.md) précisent les intégrations à construire.

## Où intervient Step Functions

**LangGraph porte la validation commerciale.** Une seule instance logique de la conversation suit un dossier identifié par un `thread_id` stable. Chaque message client déclenche un tour. Un tour ordinaire peut se terminer après une réponse automatique. Une demande de remise ou d’engagement atteint un nœud qui appelle `interrupt()`. Un checkpointer durable enregistre le point de reprise et le runtime rend la main. Le commercial accède au dossier depuis une interface authentifiée. [Interruptions LangGraph](https://docs.langchain.com/oss/python/langgraph/interrupts)

| Événement | Traitement proposé | Résultat observable |
|---|---|---|
| Le client écrit | La passerelle rattache le message au dossier, déduplique et sérialise les événements de ce dossier. Le graphe fusionne les faits sourcés, qualifie l’intention et interroge l’inventaire si nécessaire. | Question ciblée ou disponibilité indicative envoyée automatiquement quand la politique l’autorise. |
| Le client demande une remise ou une réservation ferme | Le graphe présente le texte, les destinataires, le motif et la révision au commercial via une interruption persistée. | Le dossier apparaît dans sa file de validation. |
| Le commercial approuve, modifie ou refuse | Le backend contrôle son identité, son périmètre et la révision, enregistre sa décision puis appelle `Command(resume=...)` sur le même fil. Le nœud interrompu recommence à son entrée. L’écriture Outlook se trouve dans un nœud ultérieur. | Approbation du texte final ou refus tracé. Une modification ultérieure du texte ou des destinataires appelle une nouvelle autorisation. |
| Le client écrit durant la revue | L’entrée enregistre le message et invalide conditionnellement la proposition en cours. Un événement interne d’annulation/révision reprend l’interruption concernée avant le traitement de la nouvelle demande. | Un clic tardif est refusé. Un nouveau brouillon prend en compte le dernier message. |
| L’échéance de relance arrive | Dans le pilote proposé, EventBridge Scheduler déclenche à 48 h une vérification pour le dossier et la révision concernés. Le graphe relit le statut, la dernière réponse et le reçu d’envoi. | Une seule relance neutre sur un dossier éligible. Une réponse, une clôture ou une opposition rend l’échéance caduque. |

**Rôle de Step Functions.** Le dépôt définit une machine Express courte pour lire un message Outlook puis invoquer le runtime de qualification. Pour la prochaine démo locale, LangGraph et son checkpointer suffisent à orchestrer la validation et l’envoi simulé. Sur AWS, la machine d’ingestion peut se terminer dès que le graphe rend la main. Un rappel ponctuel relève d’EventBridge Scheduler. Un parcours durable comportant plusieurs étapes conditionnelles peut justifier Step Functions Standard. Une campagne d’évaluation par lots peut aussi employer Standard avec ECS. [Pile actuelle](../../demo/stack.yaml) · [Types de workflows AWS](https://docs.aws.amazon.com/step-functions/latest/dg/choosing-workflow-type.html)

**État et concurrence.** Le checkpointer conserve le fil et son interruption. Le registre métier conserve les faits validés, la révision, l’autorisation liée au texte et aux destinataires, ainsi que l’opération d’envoi. La clé de dédoublonnage d’un message entrant inclut tenant, boîte et identifiant immuable. Chaque événement métier est durable avant tentative de reprise. Les écritures conditionnelles et la reprise par dossier protègent contre un double clic ou deux courriels concurrents. [Persistance LangGraph](https://docs.langchain.com/oss/python/langgraph/persistence)

**Que se passe-t-il si Graph a accepté l’envoi mais que Lambda a perdu la réponse ?** Réserver une clé métier unique par dossier, action et révision. Créer le brouillon Graph avec `createReply`, demander un identifiant immuable et le conserver avant d’envoyer. Contrôler le contenu et tous les destinataires par rapport à la version approuvée, y compris les changements faits dans Outlook. Pour le bac à sable, borner les destinataires aux boîtes de test. Sur timeout de création ou d’envoi, rapprocher les brouillons et Éléments envoyés, puis passer en revue manuelle si le résultat reste indéterminé. Un 202 signifie que Graph a accepté la soumission ; l’apparition dans Éléments envoyés peut être différée. Une réponse client et un envoi Outlook peuvent aussi se croiser en transit. La vérification finale réduit cette fenêtre ; exposer l’historique au commercial si elle se produit. [Créer la réponse](https://learn.microsoft.com/en-us/graph/api/message-createreply?view=graph-rest-1.0) · [Envoyer le brouillon](https://learn.microsoft.com/en-us/graph/api/message-send?view=graph-rest-1.0) · [Identifiants immuables](https://learn.microsoft.com/en-us/graph/outlook-immutable-id)

## Pourquoi ces outils

| Outil | Besoin concret | Preuve à montrer |
|---|---|---|
| Python et LangGraph | Exprimer les étapes et tester séparément extraction, rapprochement avec les faits précédents, décision et génération de brouillon. | Trace des nœuds pour « finalement » et « également ». |
| Bedrock et AgentCore Runtime | Appeler un modèle pour interpréter le français libre et héberger le graphe Python derrière une interface d’invocation IAM. | Même entrée traitée localement puis par une version identifiée du runtime. [Invocation AWS](https://docs.aws.amazon.com/bedrock-agentcore/latest/APIReference/API_InvokeAgentRuntime.html) |
| Microsoft Graph | Conserver identité, fil Outlook, réception et envoi depuis la boîte commerciale. | Courriel de test entrant et réponse réellement reçue dans la seconde boîte. [Suivi incrémental](https://learn.microsoft.com/en-us/graph/delta-query-messages) |
| Step Functions, Lambda et DynamoDB | Orchestrer les intégrations, déclencher une relance à échéance et conserver les décisions et reçus malgré les doublons. | Après une réponse client, l’échéance se déclenche et le contrôle de révision écarte la relance. |
| ECS sur Fargate et Docker | Exécuter en lot le même évaluateur empaqueté avec ses dépendances quand les répétitions multi-modèles dépassent le budget d’une Lambda. Une tâche ponctuelle écrit les résultats et s’arrête. | Pour 12 exemples, lancer le runner localement ou en CI. Quand la campagne le justifie, utiliser le même conteneur avec `ecs:runTask.sync` dans un workflow d’évaluation distinct. [Intégration ECS](https://docs.aws.amazon.com/step-functions/latest/dg/connect-ecs.html) |
| Git, CI, Jira et shell | Livrer des tranches démontrables. Un ticket décrit un comportement observable, une petite PR apporte le changement et ses preuves. | Diff du prompt, résultat avant/après, test de doublon et procédure de retour à la version précédente. |

## Structure cible du dépôt Python

Le futur dépôt peut s’appeler `meetings-events-agent`. La structure ci-dessous est une cible de construction. Le répertoire actuel `demo/` permet déjà de qualifier un message, de reprendre un dossier local et de simuler une réponse sous contrôle commercial. [Structure officielle LangGraph](https://docs.langchain.com/oss/python/langgraph/application-structure) · [Tests d’un graphe](https://docs.langchain.com/oss/python/langgraph/test)

```text
meetings-events-agent/
├── README.md                     # démarrage local, scénario et preuves vérifiées
├── pyproject.toml                 # package, dépendances et outils de test
├── uv.lock
├── langgraph.json                # export du graphe pour le serveur de développement
├── .env.example                  # noms de paramètres et exemples fictifs
├── .gitignore
├── src/meetings_agent/
│   ├── graph.py                  # construction du StateGraph, export pour le dev
│   ├── state.py                  # faits, sources, version et résultat du tour
│   ├── nodes.py                  # extraire, valider, orienter, rédiger
│   ├── prompts/                  # instructions versionnées avec le code
│   ├── policy.py                 # transitions métier, destinataires et relances
│   ├── adapters/                 # Bedrock, Outlook Graph et stockage
│   └── runtime.py                # point d’entrée HTTP AgentCore
├── services/
│   ├── workflow/                 # handlers Lambda d’ingestion, reprise et envoi
│   └── commercial/               # fiche, authentification et API de décision
├── infra/
│   ├── template.yaml             # SAM/CloudFormation, rôles, stockage et paramètres
│   └── reminder.tf                 # échéance ponctuelle EventBridge Scheduler (pilote)
├── tests/
│   ├── unit/                     # fusion des faits, routage, éligibilité à la relance
│   ├── contract/                 # contrats Graph, AgentCore et reprise humaine
│   └── e2e/                      # deux identités, approbation, envoi et réponse
├── evals/
│   ├── datasets/                 # dossiers synthétiques annotés dev et réserve
│   ├── graders.py                # assertions déterministes et grille humaine
│   ├── run.py                    # comparaison des candidats, manifeste et résultats
│   └── Dockerfile                # même runner pour CI et campagnes ECS
├── scripts/                      # commandes de démo, smoke test et nettoyage
├── docs/                         # architecture, procédure de déploiement et exploitation
└── .github/workflows/            # vérifications de PR, évaluations et promotion
```

**Contrat d’un tour.** Entrée : identifiant du dossier, révision attendue, dernier message et faits connus avec leurs sources. Sortie : modifications proposées avec preuves, champs à préciser, équipe suggérée, texte proposé et version des instructions. Le nœud d’envoi de l’agent appelle le connecteur avec la référence de l’opération autorisée. Le connecteur charge les destinataires et le texte depuis le registre métier. Les identifiants OAuth restent dans cet adaptateur. Le passage entre services transporte des identifiants et des versions ; la fiche et les contenus Outlook restent dans le stockage métier à accès restreint.

**Livraison.** Prévoir des commandes reproductibles pour installer depuis le lockfile, lancer la démo locale, exécuter les tests, comparer deux prompts et déployer dans le bac à sable. En PR, utiliser des réponses enregistrées et synthétiques pour la CI rapide. Avant promotion, lancer un smoke test Graph/AgentCore sur les boîtes de test et un lot de cas sur le modèle réellement utilisé. Versionner code, prompt, modèle, configuration d’inférence et corpus dans le rapport. Promouvoir la version exacte qui a passé les contrôles. Prévoir le retour à l’agent et aux instructions précédents tout en laissant les dossiers ouverts terminer sur une version compatible.

## Ordre de construction pour les 3 h 30

| Fenêtre | Livraison visée | Critère de passage |
|---|---|---|
| 0–20 min | Fixer les règles de la démo et vérifier les accès depuis le bon profil | Appel modèle structuré, accès à la boîte et à un destinataire test, capacité de déployer à Stockholm (`eu-north-1`). |
| 20–65 min | Première tranche locale, de la réception à l’approbation et à l’envoi simulé | Un commercial modifie le texte. Un double clic produit un seul envoi simulé. Le refus en produit zéro. |
| 65–115 min | Relier la tranche à AgentCore et aux deux boîtes de test | Checkpoint du graphe retrouvé après reprise par le valideur, message exact reçu. Commencer par une synchronisation Graph déclenchée depuis l’interface. |
| 115–150 min | Ajouter réponse, relance et protections de concurrence | Réponse dans le même fil ; relance après délai court ; annulation d’une relance en présence d’une réponse. |
| 150–175 min | Rejouer les tests et comparer les versions sur les cas réservés. Vérifier l’interface avec l’identité de démo | Tableau des régressions et une trace par branche. |
| 175–210 min | Répéter en français et préparer les questions de conception | Démo de quatre minutes, une défaillance expliquée et un résultat mesuré. |

Avec des comptes à créer, l’intégration réelle et la publication d’un accès invité dans ce délai restent incertaines. Si un accès manque au premier jalon, garder le parcours complet en simulation pour la répétition et afficher le mode de chaque intégration. Pour la publication, prévoir une interface authentifiée avec accès limité aux deux boîtes du bac à sable, rôle commercial test et test d’isolation depuis une autre identité. Le webhook automatique et la campagne Fargate viennent après le premier parcours vérifié.

## Langues et amélioration continue

Le premier graphe sélectionne les textes validés en français ou en anglais à partir de signaux structurés. Le second examine les traces et le feedback du commercial, mesure les écarts et propose une modification accompagnée d’un test. Les deux rôles et leurs droits sont séparés. [Politique de langue](../conception/LANGUES.md) · [Agent d’amélioration](../evaluation/AMELIORATION.md) · [Démo locale](../../README.md)

## Laboratoire de non-régression

Viser 12 dossiers pour le premier corpus synthétique annoté avec les équipes hôtel et centrale. Distinguer les cas utilisés pour ajuster les instructions et les cas réservés à la décision de publication. Couvrir au minimum une demande complète, un effectif absent, une demande multi-sites, une correction, deux dates contradictoires, une demande hors sujet et une consigne trompeuse dans le courriel.

Fixer le modèle, la configuration, les outils et le corpus. Comparer les versions A et B des instructions sur chaque exemple. Rejouer trois fois les cas sensibles pour mesurer l’instabilité. Vérifier par code les champs, les décisions et les actions. Faire noter la pertinence et le ton du brouillon par un humain sur une grille courte. Conserver pour chaque échec l’entrée synthétique, l’attendu, les deux sorties et le motif.

Critère proposé pour la démo : bloquer toute version qui invente un engagement commercial, mélange deux dossiers ou enfreint une règle critique. Afficher les décomptes bruts de bonnes orientations et de clarifications inutiles, avec le nombre de cas. Après mise en production, suivre le taux de correction humaine et le délai jusqu’à la prise en charge par segment hôtel/central. Une nouvelle erreur confirmée alimente le corpus après anonymisation.

## Questions à répéter à voix haute

| Question | Réponse à construire en français |
|---|---|
| Quelle valeur pour un hôtel ? | « Le commercial reçoit un dossier qualifié et voit immédiatement ce qu’il doit demander au client. Je mesurerais le délai de première réponse et le nombre de dossiers qu’il doit reprendre. » |
| Pourquoi LangGraph et Step Functions ensemble ? | « LangGraph porte les décisions qui dépendent du contenu et de l’état du dossier. Step Functions coordonne les appels AWS et leurs échecs. Je peux tester la décision métier sans connecter une boîte mail. » |
| Que se passe-t-il si le client se corrige ? | « Je conserve la source et l’ordre des messages. Une correction explicite remplace la valeur active. Si deux valeurs restent plausibles, je pose une question ciblée. » |
| Comment démontrez-vous qu’un nouveau prompt améliore le service ? | « Je compare les deux versions sur les mêmes dossiers annotés. Je regarde quels dossiers changent de route et combien de clarifications deviennent inutiles. Une erreur critique suffit à suspendre la publication. » |
| Que faites-vous si Graph répond 403 ou 429 ? | « Pour un 403, je contrôle l’identité et le périmètre Exchange. Pour un 429, j’utilise le délai indiqué par Graph et une reprise bornée. L’interface montre la lecture en attente ou en échec. » |
| Comment travaillez-vous avec un assistant de programmation ? | « Je sépare connecteurs, graphe et évaluations avec un contrat commun. Je relis les permissions et les effets externes, puis je demande à chaque petite demande de fusion une preuve d’exécution. » Illustrer ensuite avec une expérience personnelle vérifiable. |
| Comment passer du pilote à plusieurs équipes ? | « Je recueille les corrections des utilisateurs du pilote, j’annote les désaccords hôtel/central avec le produit, puis j’ouvre un segment à la fois avec les opérations. Je prépare le retour à la version précédente. » |

Pour l’anglais professionnel, répéter en 30 secondes : “The assistant can ask for missing details and report room availability from the latest inventory check. When a customer asks for a binding booking or a discount, the sales representative receives the evidence and takes over.”


## Épreuves de mise en service

| Épreuve | Observation exigée |
|---|---|
| Un commercial refuse, ou un autre commercial tente de valider hors de son périmètre | Zéro envoi et motif visible. |
| Le client écrit pendant la relecture, ou le destinataire du brouillon change | Approbation périmée ; la nouvelle version revient à l’écran. |
| Double clic, webhook répété, redémarrage après acceptation Graph | Une opération métier réservée. Si son issue reste ambiguë, aucun nouvel envoi automatique. |
| Réponse avant échéance, silence jusqu’à l’échéance, puis dossier clôturé | Respectivement zéro relance, une seule relance neutre si éligible, zéro relance supplémentaire. |
| Prompt candidat interprétant « finalement Paris » comme un deuxième site | Régression du routage repérée sur le cas réservé et version bloquée selon la règle métier. |

Une mesure produit à défendre en entretien est le temps entre réception et première réponse **utile**, automatique ou validée par le commercial, accompagné du taux de brouillons réécrits et des relances superflues. Ces trois mesures permettent de voir si l’on aide réellement le commercial.

[Configuration AWS et Microsoft Graph](../exploitation/CONFIGURATION.md)
