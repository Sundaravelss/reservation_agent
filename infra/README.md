# Déployer l’agent sur AWS

Le chemin de qualification reçoit une demande synthétique dans Step Functions Express. Lambda appelle le point de terminaison AgentCore `LIVE`. Le projet utilise l’API Claude directe. Le runtime lit sa clé dans AWS Secrets Manager. Le connecteur Microsoft Graph reste facultatif et nécessite un secret existant pour lire les messages. Les appels au workflow et au runtime utilisent IAM.

## Amorçage du compte

Utiliser Terraform 1.14.8, Docker, uv et Python 3.12 depuis la racine du dépôt. Sélectionner un compte de déploiement autorisé et sa région. Le projet AWS utilise sa région assignée, Stockholm (`eu-north-1`). Une identité doit pouvoir provisionner ECR, S3, DynamoDB, IAM, Lambda, Step Functions, CloudWatch Logs et AgentCore. Le secret `accor-meetings/anthropic` doit contenir un document JSON avec la clé `ANTHROPIC_API_KEY`.

```bash
export AWS_REGION=eu-north-1
export AWS_DEFAULT_REGION="$AWS_REGION"
aws sts get-caller-identity
export TF_VAR_engine=anthropic
export TF_VAR_anthropic_secret_arn="$(aws secretsmanager describe-secret \
  --secret-id accor-meetings/anthropic --query ARN --output text)"
```

Pour le premier runtime du compte, vérifier la présence du rôle AWS partagé, puis le créer si IAM renvoie `NoSuchEntity`. L’administrateur exécute cette étape une seule fois.

```bash
aws iam get-role --role-name AWSServiceRoleForBedrockAgentCoreRuntimeIdentity
# Si le rôle est absent
aws iam create-service-linked-role --aws-service-name runtime-identity.bedrock-agentcore.amazonaws.com
```

Configurer `TF_VAR_github_oidc_repo_subject` avec le préfixe exact du sujet OIDC du dépôt. GitHub utilise notamment le format `repo:OWNER@OWNER_ID/REPO@REPO_ID` pour les nouveaux dépôts à identifiants immuables. Si le fournisseur OIDC GitHub existe déjà dans le compte, fournir son ARN dans `TF_VAR_existing_oidc_provider_arn`. [Sujets OIDC GitHub](https://docs.github.com/en/actions/reference/security/oidc)

```bash
export TF_VAR_github_oidc_repo_subject="$(gh api repos/Sundaravelss/reservation_agent/actions/oidc/customization/sub --jq .sub_claim_prefix)"
test -n "$TF_VAR_github_oidc_repo_subject"
terraform -chdir=infra/bootstrap init -lockfile=readonly
terraform -chdir=infra/bootstrap plan -out=bootstrap.tfplan
terraform -chdir=infra/bootstrap apply bootstrap.tfplan
terraform -chdir=infra/bootstrap output
```

Conserver l’état de l’amorçage dans un emplacement administratif protégé et sauvegardé. Le module applicatif dispose ensuite de son propre état S3 versionné avec verrouillage. Le rôle GitHub d’infrastructure est limité aux ressources de l’application. Les rôles d’exécution sont soumis à une limite de permissions administrée par l’amorçage. Actualiser cette limite avant de changer de modèle ou de secret.

## Configurer les garde-fous du concierge web

Le déploiement de chat Anthropic exige désormais deux garde-fous Bedrock
distincts et versionnés. Le module d'amorçage administratif crée la modération
Standard (contenu, injections, tentatives d'extraction des instructions, PII et
sujets interdits) et la vérification d'ancrage contextuel. Consulter
[la configuration des garde-fous et le guide d'activation](guardrails-setup.md)
pour les paramètres du dépôt, les contrôles IAM et la procédure de validation
avant publication.

## Lancer les workflows

1. Dans les variables du dépôt, saisir `AWS_REGION`, `TF_STATE_BUCKET` (sortie `state_bucket`), `INFRA_ROLE_ARN` (sortie `github_roles.infrastructure`), `ENGINE=anthropic` et `ANTHROPIC_SECRET_ARN` (ARN du secret utilisé pour l’amorçage).
2. Depuis `main`, lancer **Deploy AWS infrastructure**. Le workflow construit et publie l’image runtime ARM64 dans ECR, enregistre son digest, construit l’archive du worker, applique le plan enregistré puis vérifie la route et les faits extraits à travers Express, Lambda et AgentCore. Les sorties Terraform fournissent `runtime_id`, `artifact_bucket` et `flow_arn`.
3. Restreindre les environnements GitHub `staging` et `production` à `main`. Dans chacun, saisir `AWS_ROLE_ARN` avec le rôle correspondant de `github_roles`. Configurer `AGENTCORE_RUNTIME_ID` pour les deux et `FLOW_ARN` pour production. Les dépôts ECR privés sont créés par l’amorçage et les images sont référencées par digest SHA-256. Configurer une revue indépendante en production.
4. Lancer **Release the meetings qualification runtime** depuis `main`. Le workflow évalue les prompts sur les cas synthétiques, vérifie la version dans `STAGING`, puis promeut cette version vers `LIVE`. Un échec du test du runtime ou du parcours Express après promotion déclenche la restauration de la version précédente.

Le premier amorçage crée les deux points de terminaison sur la version initiale. Garder les consommateurs de production déconnectés jusqu’à la première publication validée. Les invocations du modèle, l’exécution des services et le stockage des journaux et archives sont facturables.

## Conteneurs et migration

`infra/bootstrap/ecr.tf` crée les deux dépôts privés `accor-meetings-runtime` et
`accor-meetings-chat-web`. Les tags sont immuables et le scan est activé à
l'envoi. Les workflows utilisent le digest, pas un tag mutable. Les anciennes
archives S3 ne sont pas supprimées; elles sont réservées au retour arrière.
Le worker Step Functions reste en ZIP. L'état Terraform reste dans S3.

Vérifier localement les images (Docker Linux ARM64 ou émulation ARM64) :

```bash
uv sync --locked --extra runtime
bash scripts/build_images.sh both
bash scripts/smoke_images.sh
```

Le premier déploiement d'un compte exige l'installation de l'amorçage
administratif dans **le même compte** que le rôle GitHub OIDC. Ne pas utiliser
un autre compte enregistré sur le poste. Définir ensuite les ARN des garde-fous
versionnés, `CHAT_RUNTIME_ID` et `CHAT_ROLE_ARN` depuis les sorties Terraform,
puis exécuter le workflow de chat. Voir le
[guide du proxy chat](chat-web/README.md) pour la migration de l'URL.

## Compétences et ressources AWS

| Travail | Ressource officielle |
|---|---|
| Préparer un runtime AgentCore, versionner l’artefact et restaurer un point de terminaison | [AWS agents-deploy](https://github.com/aws/agent-toolkit-for-aws/blob/main/plugins/aws-agents/skills/agents-deploy/SKILL.md) |
| Déployer Lambda et orchestrer les tâches avec Step Functions | [AWS aws-serverless](https://github.com/aws/agent-toolkit-for-aws/blob/main/plugins/aws-core/skills/aws-serverless/SKILL.md) |
| Configurer l’inférence et diagnostiquer les accès au modèle | [AWS amazon-bedrock](https://github.com/aws/agent-toolkit-for-aws/blob/main/plugins/aws-core/skills/amazon-bedrock/SKILL.md) |
