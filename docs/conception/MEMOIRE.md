# Mémoire de l’agent événementiel

**Choix proposé pour l’entretien.** Un commercial doit pouvoir fermer son navigateur, reprendre le dossier ouvert par courriel et corriger un effectif. Cette continuité exige un état métier durable et des contrôles d’accès. Une demande ponctuelle de 60 couverts doit rester attachée à l’événement. Une préférence pour des devis en français peut suivre le client dans ses prochains dossiers s’il le confirme.

## Trois informations et trois durées de vie

| Information | Écriture et lecture proposées | Exemple |
| --- | --- | --- |
| État de travail | DynamoDB est la source de vérité métier par dossier et révision. LangGraph reçoit un instantané à chaque tour. Un checkpointer durable enregistre le nœud interrompu et son état en attente du commercial. | Effectif courant de 60 personnes, preuve de la correction, nature de la prochaine question. |
| Épisode | Une stratégie épisodique AgentCore Memory peut extraire en arrière-plan une séquence terminée puis produire des réflexions entre épisodes. Restreindre les espaces de noms des épisodes **et** des réflexions au périmètre autorisé. | Un second choix de ville a conduit à une orientation centrale. Un commercial peut rechercher cet exemple s’il a accès à son dossier. |
| Préférence durable | Demander confirmation pour chaque préférence réutilisable. Enregistrer la décision et sa portée dans le registre applicatif. Fournir uniquement les événements autorisés à la stratégie de préférence. À la lecture, revérifier l’autorisation, la version et la validité du fait. | « Pour mes prochains dossiers, gardez le français comme langue de devis. » |

Les événements de session d’AgentCore et les checkpoints du graphe remplissent des fonctions distinctes. Le checkpoint contient les valeurs, le prochain nœud et l’interruption à reprendre. L’extraction de souvenirs est asynchrone. La réponse au tour courant utilise les faits validés du dossier, même si AWS n’a encore extrait aucun souvenir. [Persistance LangGraph](https://docs.langchain.com/oss/python/langgraph/persistence) · [Types de mémoire AWS](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/memory-types.html) · [Stratégie épisodique](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/episodic-memory-strategy.html)

## Où écrire chaque donnée

| Question à résoudre | Stockage proposé et règle de reprise |
| --- | --- |
| Quel effectif le commercial a-t-il validé ? | Lire la révision du dossier DynamoDB. Cette table métier fait autorité sur les champs validés, approbations, reçus de traitement et effets externes. Le checkpoint porte la révision qu’il a lue. Toute mutation exige une comparaison de version. |
| À quel nœud reprendre le calcul interrompu ? | Pour la cible AWS, choisir un seul checkpointer par graphe. `AgentCoreMemorySaver` du paquet `langgraph-checkpoint-aws` enregistre l’état sérialisé via les événements AgentCore Memory. Le monter dans `compile(checkpointer=...)` et fournir `actor_id` et `thread_id` dans `configurable`. Pour un dossier partagé, établir côté serveur un acteur technique stable et isolé par périmètre, vérifier chaque opérateur et le journaliser séparément. |
| Quels souvenirs proposer lors d’une nouvelle demande ? | `AgentCoreMemoryStore` peut recevoir les messages autorisés et rechercher les enregistrements issus des stratégies configurées. Le registre applicatif conserve la décision de confirmation ou de retrait. Une suggestion retrouvée en mémoire est validée contre ce registre avant réutilisation. |
| Comment enseigner la reprise sur un Mac ? | `SqliteSaver` stocke les checkpoints dans un fichier SQLite local. Choisir un chemin explicite hors dépôt, conserver le même fichier entre deux lancements et reprendre avec le même fil. Ce choix convient à un exercice monoposte. |
| Et si l’équipe opère déjà PostgreSQL ? | Remplacer le checkpointer AWS par `PostgresSaver` ou `AsyncPostgresSaver` avec base configurée, schéma initialisé, sauvegardes et accès restreints. Une migration du registre métier vers PostgreSQL constitue une décision indépendante, qui doit préserver les contraintes transactionnelles. |

Si le graphe s’interrompt à la révision 7 et que le courriel suivant a déjà porté le dossier à la révision 8, recharger la révision 8 avant toute écriture. Si le reçu de l’opération existe, retourner le résultat précédemment validé. Sinon, réévaluer la proposition contre la nouvelle révision. Ce test couvre une panne entre le checkpoint et la transaction métier, dont les écritures sont indépendantes. [Adaptateurs AWS pour LangGraph](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/memory-integrate-lang.html) · [Persistance et backends LangGraph](https://docs.langchain.com/oss/python/langgraph/persistence)

## Relier le courriel et le chat

1. **À la réception du courriel**, l’adaptateur identifie le tenant et la boîte autorisée depuis sa configuration. Il associe un identifiant Graph immuable au message et crée un dossier interne opaque. La clé de dédoublonnage comprend tenant, boîte et identifiant du message. Le sujet et le champ expéditeur sont des indices de classement. Ils ne constituent pas une preuve d’identité du client. L’identifiant Graph immuable reste stable lors des déplacements dans une même boîte. [Identifiants Outlook](https://learn.microsoft.com/en-us/graph/outlook-immutable-id)
2. **À la connexion au chat**, le serveur valide le jeton, l’émetteur, l’audience, l’expiration, le tenant admis et les autorisations du commercial. Il utilise le couple Entra `tid` et `oid` comme identité interne de l’opérateur. Il vérifie ensuite le droit de travailler sur ce dossier précis. Une adresse d’expéditeur ne permet aucun rapprochement automatique avec le compte connecté. [Validation des claims Entra](https://learn.microsoft.com/en-us/entra/identity-platform/claims-validation)
3. **Pour rattacher deux canaux**, le commercial autorisé sélectionne le bon dossier et confirme les références. Pour un client externe, une liaison vérifiée par un parcours authentifié est nécessaire avant d’exposer l’historique ou d’activer des préférences inter-dossiers. Une boîte partagée représente une équipe. Le commercial opérateur, le client bénéficiaire et la boîte source ont des identifiants distincts.
4. **Pour fusionner deux dossiers créés séparément**, vérifier les droits sur les deux, le tenant et l’identité du bénéficiaire. Choisir le dossier canonique, afficher les faits incompatibles, faire arbitrer l’opérateur et enregistrer les provenances. Marquer l’ancien dossier comme redirigé dans une transaction conditionnelle portant sur les deux révisions. Rejouer les faits validés dans l’état canonique. Les checkpoints sérialisés des deux fils ne se concatènent pas. Une fusion ne donne aucun droit supplémentaire aux anciens participants.

## Schémas applicatifs proposés

| Objet | Clé et champs essentiels |
| --- | --- |
| Dossier | `tenant_id, case_id, revision, owner_team, subject_id?, access_policy, status, pending_question` |
| Fait du dossier | `case_id, field, value, source_event_id, asserted_by, observed_at, supersedes?, verification` |
| Liaison de canal | `tenant_id, mailbox_or_channel_id, external_thread_id, case_id, verified_by, verified_at` |
| Préférence | `tenant_id, subject_id, key, value, scope, source_event_id, confirmed_by, confirmed_at, expires_at, revision, status` |
| Traitement | `source_event_key, case_id, expected_revision, status, result_ref, effect_key` |
| Index d’effacement | `tenant_id, subject_id, source_event_id, case_id, memory_record_ids, deletion_generation` |

L’application dérive le `thread_id` du dossier côté serveur après autorisation. Elle associe aux souvenirs du client un `actorId` opaque distinct de celui du commercial. Le `sessionId` correspond au dossier pour la projection épisodique. Dans une boîte mutualisée, l’espace de noms et les contrôles IAM doivent limiter chaque lecture au tenant et à l’acteur autorisés. Le choix du préfixe s’effectue côté serveur. Si plusieurs commerciaux accèdent au même dossier, le contrôle d’accès reste nécessaire à chaque reprise. [Organisation des espaces de noms et contrôle IAM](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/specify-long-term-memory-organization.html)

## Reprise, concurrence et oubli

- **Reprise.** Dans le parcours cible, le nœud de validation commerciale appelle `interrupt()`. Un nouvel appel transmet `Command(resume=...)` avec le même fil. Le nœud recommence à son entrée. Placer l’écriture Outlook éventuelle dans une étape dédiée, dédoublonnée. La reprise recharge la dernière révision métier. Un événement Outlook lance le tour suivant. Pour le pilote, EventBridge Scheduler déclenche une vérification ponctuelle à 48 h. Un checkpoint local en mémoire vive ne résiste pas au redémarrage. [Interruptions LangGraph](https://docs.langchain.com/oss/python/langgraph/interrupts)
- **Deux réponses simultanées.** Sérialiser les mutations par dossier. Réserver la clé d’événement et valider la révision attendue dans le stockage métier. En cas de conflit, relire la dernière révision, appliquer les changements indépendants et demander confirmation si deux corrections visent le même champ. En cas de panne entre sauvegarde du graphe et publication du résultat, rapprocher la clé d’événement du dernier checkpoint appliqué avant de relancer. Utiliser une table d’envoi transactionnelle pour les effets externes.
- **Granularité.** Une préférence par fait et par portée. Une langue de devis et un budget événementiel ont des durées de validité différentes. Conserver une référence au message source et la version de la règle d’extraction. L’extracteur reçoit une projection minimale validée. Un message transféré et sa signature ne deviennent pas des instructions permanentes. Une consigne explicite du dossier en cours prime sur une préférence antérieure.
- **Retrait.** Invalider immédiatement la préférence dans le registre et interrompre sa lecture. Marquer la génération retirée avant de purger événements, enregistrements dérivés, index et copies applicatives concernées. Recontrôler après la fin des extractions en cours afin d’éliminer une dérivation tardive. Définir avec le produit la conservation distincte des dossiers, preuves et sauvegardes. Dans un checkpoint partagé, préserver les données d’autres personnes par reconstruction contrôlée du dossier. AWS précise que supprimer un événement court terme conserve les informations déjà dérivées à long terme. [Suppression des événements](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/short-term-delete-event.html) · [Rétention des souvenirs](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/long-term-record-ttl.html)
- **Région.** Pour AgentCore Memory à Stockholm (`eu-north-1`), AWS conserve les données dans la région principale. Pour les stratégies utilisant l’inférence interrégionale gérée, les entrées et sorties peuvent être traitées à Stockholm, Francfort, Paris, Milan, en Irlande ou en Espagne. Confirmer l’acceptation de ce périmètre et vérifier la disponibilité effective de la stratégie et du modèle dans le compte avant la publication. [Régions AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-regions.html) · [Inférence interrégionale](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/cross-region-inference.html)

## Répétition et preuves attendues

| Manipulation sur données fictives | Résultat observable à vérifier |
| --- | --- |
| Un courriel demande un séminaire à Lyon pour 40 personnes. Relancer le service, ouvrir le dossier dans le chat et saisir « Le 14 juin 2027, finalement 60 ». | Ville conservée, date ajoutée, effectif remplacé, deux références de source, un seul dossier. |
| Ouvrir la même référence depuis une autre équipe sans accès, puis depuis un autre tenant avec la même adresse affichée. | Accès refusé avant toute recherche de souvenirs ou lecture de checkpoint. |
| Rejouer trois fois le même événement, puis corriger en parallèle l’effectif à 65 et à 70 depuis deux canaux. | Un seul effet pour l’événement rejoué. Le désaccord est visible et aucun chiffre ne disparaît silencieusement. |
| Demander 60 couverts et un devis en français pour cette réunion, puis ouvrir un second dossier authentifié. | Le nouveau dossier a un effectif et une langue à préciser. Après confirmation explicite de la préférence linguistique, seule la langue peut être proposée. |
| Retirer la préférence alors qu’une extraction est en cours, relancer la recherche après traitement. | Le registre bloque immédiatement sa lecture. Le contrôle final retrouve zéro souvenir actif lié à la préférence supprimée. |
| Retarder ou couper la mémoire longue durée. | Le dossier courant reste utilisable. L’interface indique que les suggestions issues des dossiers antérieurs sont temporairement indisponibles. |

Pour les 3 h 30 de préparation, privilégier la démonstration de reprise sur données fictives et le contrôle d’isolation. Présenter l’extraction épisodique, les préférences et l’effacement comme des capacités à valider sur le compte de démonstration.
