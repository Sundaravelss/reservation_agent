# Dashboard natif Langfuse pour les demandes événementielles

Le tableau vit dans **Dashboards** du projet Langfuse. Les utilisateurs habilités peuvent déplacer les widgets, changer la période ou modifier les filtres dans l’application. La console AgentCore conserve ses vues intégrées pour diagnostiquer le runtime AWS. La documentation AWS décrit les onglets Overview, Sessions, Traces et Spans ; la composition d’un tableau d’indicateurs métier est une fonctionnalité documentée de Langfuse. [Langfuse Custom Dashboards](https://langfuse.com/docs/metrics/features/custom-dashboards) · [Vues AgentCore](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/observability-view.html)

## Voir le chat en direct

Lancer `./scripts/chat` avec les trois paramètres Langfuse du projet dans `.env` et le moteur Claude. Dans **Tracing**, actualiser puis ouvrir **concierge.send**. Un tour avec une recherche de salle contient **inventory.search** et **policy.decide**. Dans **Preview**, les entrées et sorties affichent les critères structurés, les salles et la décision. Les corps de courriels restent locaux pour la télémétrie. Les appels Claude sont chronométrés sous **anthropic.messages**. Une approbation produit **concierge.approve** dans la même session. Le moteur `ENGINE=simulation` conserve le fonctionnement hors ligne.

## Mettre en place le dashboard

Utiliser un projet Langfuse de démonstration dédié. Les filtres de nom d’observation et de score s’appliquent à l’échelle du projet. Dans **Settings → API Keys**, créer ou sélectionner les clés du projet. Configurer localement `LANGFUSE_BASE_URL` (origine de l’instance, par exemple `https://cloud.langfuse.com` pour l’UE), `LANGFUSE_PUBLIC_KEY` et `LANGFUSE_SECRET_KEY`. Le fichier local `.env` est ignoré par Git. Depuis la racine du projet :

```sh
uv sync --locked --extra ci --python 3.12
uv run --env-file .env --no-sync python -m observability.langfuse --install
uv run --env-file .env --no-sync python -m observability.capture --langfuse
```

La première commande Python crée les widgets puis le tableau, et relit sa composition depuis l’API du projet. Si le titre existe déjà, elle préserve les modifications de l’équipe. L’autre voie consiste à ouvrir **Dashboards** dans Langfuse et à déposer [la définition native](../../observability/langfuse-dashboard.json) sur un dashboard ouvert pour importer les widgets. L’import/export et les API de gestion de dashboards dépendent de la version de Langfuse ; les endpoints publics `/api/public/unstable` sont explicitement versionnés comme instables. [Documentation de l’import et des API](https://langfuse.com/docs/metrics/features/custom-dashboards)

La seconde commande Python exécute les cas synthétiques et envoie leurs spans par OTLP/HTTP. Elle écrit les scores associés par l’API Langfuse. Les clés restent dans l’environnement du processus. Chaque exécution du banc représente un nouvel essai. Après ingestion, choisir la période de l’essai dans Langfuse et retrouver les observations `agent.request`, `inventory.search` et `review.audit` dans **Tracing**. Un cas incomplet est exclu des scores de trajectoire. Les widgets de requêtes comptent initialement les tours des deux graphes. Pour examiner la latence des demandes de salle, filtrer les observations racines sur la métadonnée `workload = inventory_eval`. La valeur `review_fixture` isole les exécutions du réviseur. Les moyennes des scores 0/1 sont des fractions de 0 à 1. Le score de mémoire est la fraction de lectures conformes pour chaque trajectoire applicable. Un transfert vers le commercial mesure une décision de routage ; le temps réellement travaillé exige un événement métier supplémentaire.

## Alimenter le tableau depuis le runtime

Pour les appels Bedrock ou Anthropic du runtime, configurer le collecteur OTel du déploiement avec une destination traces `<origine Langfuse>/api/public/otel/v1/traces`, une authentification Basic construite depuis les clés du projet et l’en-tête `x-langfuse-ingestion-version: 4` sur les installations compatibles. Le runtime Python prend en charge les variables standard `OTEL_EXPORTER_OTLP_TRACES_ENDPOINT` et `OTEL_EXPORTER_OTLP_TRACES_HEADERS` lorsqu’il initialise lui-même son exporteur. Avec un provider ADOT déjà initialisé, configurer l’export dans ce provider ou son collecteur. Garder les secrets côté serveur. Les attributs OpenTelemetry de génération portent le modèle et les jetons connus. Le coût affiché dépend du renseignement du tarif du modèle par Langfuse ou de l’ingestion d’un coût explicite. La démo locale n’effectue aucune inférence Bedrock ; elle alimente les mesures de décision et d’évaluation uniquement pour les appels observés. [OTLP Langfuse](https://langfuse.com/integrations/native/opentelemetry)

Les appels directs à Claude produisent des observations de génération nommées `anthropic.messages`, avec le modèle et les jetons fournis par Anthropic. Les widgets existants portant le nom « Bedrock » filtrent `bedrock.converse`. Dans Langfuse, le filtre du nom d’observation permet de suivre le fournisseur direct, ou de composer un widget sur les générations des deux fournisseurs.

### Export depuis le runtime conteneur

Optionnel : créer dans le compte et la région de déploiement un secret dédié contenant les champs JSON `base_url`, `public_key`, `secret_key`. Définir uniquement son ARN dans la variable Terraform `langfuse_secret_arn` pour l’amorçage et le module applicatif, et la variable GitHub `LANGFUSE_SECRET_ARN`. Les valeurs ne passent ni par Terraform ni par les couches Docker. Le runtime charge le secret au démarrage et configure un export OTLP par lots ; un provider SDK AWS existant conserve ses processeurs. Si le secret ou l’export est indisponible, le traitement du dossier continue. Ne pas associer un second exporteur au même endpoint via les variables OTEL standard.

Les spans du modèle incluent désormais la taille du payload sérialisé, le budget de sortie et les compteurs de jetons réellement retournés. Aucun corps de message ou clé API n’est ajouté à ces attributs. Les rapports de `python -m evals.conversation_gate --live` distinguent latence de la réponse et durée cumulée des appels au modèle ; les compteurs non retournés restent inconnus.
