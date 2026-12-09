# Hotel meetings and events enquiry agent

The agent qualifies hotel event enquiries, checks meeting-room availability and answers routine questions in English or French. A booking, hold or discount pauses the case for a sales representative. The local walkthrough records replies in a simulated mailbox.

**English** · [Engineering guide and architecture diagrams](https://sundaravelss.github.io/reservation_agent/) · [Setup, simulation and interview handbook](docs/preparation/ENGINEERING-GUIDE.en.md)

**Français** · [Fonctionnement et schémas d’architecture](https://sundaravelss.github.io/reservation_agent/fr.html) · [Configuration, simulation et préparation à l’entretien](docs/preparation/ENGINEERING-GUIDE.fr.md)

## Déploiement AWS

[Amorcer Terraform et déployer par GitHub Actions](infra/README.md). Le parcours de vérification envoie une demande de réunion à Step Functions, puis contrôle la réponse de Lambda et du point de terminaison AgentCore LIVE.

## Architecture à présenter en entretien

Les trois schémas décrivent la carte des composants, les décisions de l’agent et la boucle d’évaluation. Chaque composant indique son état et les preuves correspondantes dans le dépôt. [Vue interactive](https://sundaravelss.github.io/reservation_agent/fr.html#runtime) · [PDF des trois schémas](docs/architecture/architecture-agent.pdf)

## Démarrer la démonstration

Depuis la racine du dépôt, ces commandes préparent l’environnement et jouent la demande de séminaire jusqu’à la revue commerciale.

```sh
uv sync --locked --extra ci --python 3.12
ENGINE=simulation .venv/bin/python -m demo.scenario
```

Ouvrir le guide pour reprendre la conversation, approuver ou refuser la réponse et consulter la boîte de sortie simulée. [Scénario de démonstration](docs/simulation/DEMONSTRATION.md)

## Observabilité du produit dans Langfuse

Le [dashboard natif Langfuse](observability/langfuse-dashboard.json) est modifiable dans **Dashboards**. Une commande installe les widgets dans le projet choisi. Un essai synthétique alimente les traces OpenTelemetry et les scores métier. [Configuration Langfuse](docs/observabilite/LANGFUSE.md)

## Diagnostic du runtime dans la console AWS

Dans la région Irlande, ouvrir **AgentCore → Observability → Overview**, choisir le runtime, puis ouvrir **Traces** pour examiner une invocation. Les vues **Sessions** et **Spans** permettent de retrouver les tours liés et les opérations individuelles. [Console AgentCore](https://console.aws.amazon.com/bedrock-agentcore/observability?region=eu-west-1) · [Configuration et vérification](docs/observabilite/AWS.md)

Les essais locaux et la CI conservent les preuves dans `spans.jsonl` et `metrics.csv`. Pour les régénérer, lancer `.venv/bin/python -m observability.capture`. [Catalogue des indicateurs](observability/metrics_catalog.csv) · [Formules et sources](docs/observabilite/METRIQUES.md)

## Vérifier un changement avant livraison

Depuis la racine du dépôt, exécuter `./scripts/check` avec uv installé. Cette commande prépare Python 3.12 et l’environnement verrouillé, puis lance pytest comme dans GitHub Actions. Le rapport par scénario est disponible dans `reports/offline.xml`. Une publication manuelle depuis `main` ajoute la comparaison réelle de prompts auprès du fournisseur sélectionné avant de déposer la version dans AgentCore. [Guide CI/CD, choix des frameworks et configuration](docs/exploitation/CI_CD.md) · [CI de pull request](.github/workflows/ci.yml) · [Publication](.github/workflows/release.yml)

## Guides

| Objectif | Documents |
|---|---|
| Préparer l’entretien en français | [Plan, déroulé et questions](docs/preparation/PLAN.md) · [Langue du client](docs/conception/LANGUES.md) |
| Expliquer l’architecture | [Services AWS](docs/conception/PLATEFORME.md) · [Mémoire et identité](docs/conception/MEMOIRE.md) |
| Évaluer l’agent | [Non-régression des instructions](docs/evaluation/QUALITE.md) · [Revue des trajectoires et feedback](docs/evaluation/AMELIORATION.md) |
| Configurer le bac à sable | [AgentCore, Claude et Microsoft Graph](docs/exploitation/CONFIGURATION.md) |
