# Meetings & Events Concierge

Cet agent bilingue accompagne les équipes hôtelières qui traitent les demandes de réunions et d’événements. Il demande à l’organisateur les précisions manquantes, consulte le planning des salles et répond en français ou en anglais. Si le client souhaite poser une option, négocier un tarif ou comparer plusieurs établissements, le commercial de l’hôtel ou l’équipe centrale reprend le dossier avec l’historique et un brouillon de réponse.

Ce prototype indépendant illustre le cas d’usage Accor Meetings & Events. La démonstration locale utilise un inventaire fictif et une boîte de sortie simulée.

[English version](../README.md) · [Guide technique interactif](https://sundaravelss.github.io/reservation_agent/fr.html) · [Architecture AWS](https://sundaravelss.github.io/reservation_agent/fr.html#aws-architecture) · [Résultats de l’intégration continue](https://github.com/Sundaravelss/reservation_agent/actions/workflows/ci.yml)

![Conversation locale sur un séminaire à Lyon avec les commandes de validation commerciale](assets/concierge-demo.png)

*Simulation locale. Photographie de la salle par Rose Abrams, recadrée pour l’interface.* [Photographie originale](https://commons.wikimedia.org/wiki/File:Rustic_conference_room.jpg) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Lancer la démonstration

Avec Python 3.12 et `uv`, exécuter les commandes suivantes. Le lanceur installe les dépendances aux versions prévues lors du premier démarrage. La simulation fonctionne sans clé de modèle.

```sh
git clone https://github.com/Sundaravelss/reservation_agent.git
cd reservation_agent
ENGINE=simulation ./scripts/chat
```

Ouvrir le chat et envoyer les trois messages dans la même conversation. [Chat local](http://127.0.0.1:8095/) · [Scénario détaillé](simulation/DEMONSTRATION.md)

| Message de l’organisateur | Ce que montre la démonstration |
| --- | --- |
| « Bonjour, nous organisons un séminaire à Lyon le 18 mars 2027 de 09:00 à 12:00. Nous souhaitons une salle en théâtre avec projection. » | L’agent retient la date, le créneau et la disposition, puis demande l’effectif. |
| « Nous serons 45 participants. » | Le salon Confluence répond aux critères. L’agent indique sa disponibilité à titre indicatif. |
| « Pour ce même séminaire, pouvez-vous comparer Lyon et Paris et préparer un devis groupe avant de réserver ? » | Le dossier passe à l’équipe commerciale centrale. Le commercial peut modifier et approuver le brouillon ou le refuser. L’approbation ajoute sa réponse à la boîte de sortie simulée. |

Le concierge peut aussi comparer des séjours de groupe selon l’occupation des chambres et répondre à des questions sur les restaurants ou les spas du catalogue. Pour essayer Claude, renseigner `ANTHROPIC_API_KEY` dans le fichier local `.env`, ignoré par Git, puis lancer `./scripts/chat`. Dans ce mode, Anthropic reçoit le texte et le contexte récent de la conversation. [Configuration du modèle](../src/meetings_agent/config.py)

## Architecture et état de réalisation

| Parcours | Fonctionnement |
| --- | --- |
| **Conversation locale** | FastAPI sert l’interface. LangGraph conserve les points de reprise du dossier dans SQLite et reprend la révision relue par le commercial. Répéter une approbation produit une seule réponse simulée. Un dossier éligible resté sans réponse peut recevoir une relance après 48 heures simulées. |
| **Qualification sur AWS** | Terraform définit à Stockholm un workflow Step Functions Express. Une fonction Lambda reçoit le texte ou lit, en option, un courriel Outlook via Microsoft Graph, puis invoque l’endpoint AgentCore `LIVE`. Le runtime renvoie les faits extraits, l’orientation du dossier et un brouillon. La configuration du projet appelle Claude via l’API Anthropic. Amazon Bedrock Converse est également pris en charge. [Déploiement](../infra/README.md) · [Exécutions du workflow d’infrastructure](https://github.com/Sundaravelss/reservation_agent/actions/workflows/infrastructure.yml) |
| **Pilote Outlook proposé** | Un abonnement Graph déclencherait le traitement des courriels entrants. Un stockage partagé conserverait les points de reprise et les décisions. Avant l’envoi, un connecteur limité à la boîte autorisée vérifierait la révision et le destinataire. EventBridge Scheduler déclencherait le contrôle d’éligibilité à la relance. [Schéma du pilote](https://sundaravelss.github.io/reservation_agent/fr.html#aws-pilot) |

[![Qualification à Stockholm avec Step Functions Express, Lambda, AgentCore, les fournisseurs de modèles et la lecture Outlook facultative](architecture/aws.svg)](https://sundaravelss.github.io/reservation_agent/fr.html#aws-architecture)

## Évaluer une modification

Depuis la racine du dépôt, exécuter la suite de tests, rejouer la validation commerciale et examiner un exemple de trace erronée.

```sh
./scripts/check
ENGINE=simulation .venv/bin/python -m demo.scenario --approve
.venv/bin/python -m evals.review_turn --case en-mixed-failure
```

- **Comportement du produit.** Les tests vérifient les contraintes des salles, les changements de langue, les décisions sur une révision périmée, les événements reçus en double et l’éligibilité à la relance. [Tests de contrat](../tests/contract/) · [Cas d’inventaire](../evals/inventory_cases.json)
- **Non-régression des instructions.** Avant la publication en préproduction, le workflow compare les instructions candidates à une référence figée sur les mêmes cas annotés. Il vérifie les éléments du message qui étayent les faits extraits, l’orientation du dossier et le brouillon. [Critères de validation](../evals/qualification_gate.py) · [Workflow de publication](../.github/workflows/release.yml)
- **Traces et retours.** Un second agent LangGraph examine des traces expurgées pour contrôler l’ordre des appels, l’usage de la mémoire et le passage au commercial. Il propose une correction et un cas de test à faire valider. OpenTelemetry instrumente les opérations. Langfuse présente les comportements et leurs scores, et AgentCore Observability permet de diagnostiquer le runtime une fois la collecte configurée. [Agent de revue](../src/meetings_agent/reviewer.py) · [Tableau de bord Langfuse](observabilite/LANGFUSE.md) · [Diagnostic AWS](observabilite/AWS.md)

## Se repérer dans le dépôt

| Sujet | Points d’entrée |
| --- | --- |
| Conversation, décisions et salles | [Graphe du dossier](../demo/local_graph.py) · [Règles commerciales](../src/meetings_agent/policy.py) · [Données hôtelières fictives](../src/meetings_agent/data/) |
| API et connecteurs | [API locale](../demo/local_api.py) · [Point d’entrée AgentCore](../demo/runtime.py) · [Lecture Microsoft Graph](../demo/worker.py) |
| Évaluation et exploitation | [Jeux d’évaluation](../evals/) · [Catalogue des indicateurs](../observability/metrics_catalog.csv) · [Workflows GitHub Actions](../.github/workflows/) |
| Configuration et préparation à l’entretien | [Manuel français](preparation/ENGINEERING-GUIDE.fr.md) · [English handbook](preparation/ENGINEERING-GUIDE.en.md) |
