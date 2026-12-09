# Hosted chat demo

The Lambda Function URL serves the chat page, its local assets and the case API over HTTPS. Every request requires the shared demo login. The Lambda execution role invokes the dedicated AgentCore chat runtime's `DEFAULT` endpoint. The case UUID doubles as the AgentCore session ID, so a conversation stays on the same runtime session. The underlying demonstration stores cases on that session's temporary disk.

## Deploy

Use the AWS CLI with the intended account and region. Supply an existing deployment bucket in the same region and the dedicated chat runtime ARN. The runtime package must support the `web_chat` operation.

```bash
bash scripts/package_web.sh
aws cloudformation package --template-file infra/chat-web/template.yaml \
  --s3-bucket "$ARTIFACT_BUCKET" --s3-prefix chat-web \
  --output-template-file dist/chat-web.packaged.yaml
aws cloudformation deploy --template-file dist/chat-web.packaged.yaml \
  --stack-name accor-meetings-chat-web --capabilities CAPABILITY_IAM \
  --parameter-overrides RuntimeArn="$RUNTIME_ARN" --tags Project=accor-meetings
aws cloudformation describe-stacks --stack-name accor-meetings-chat-web \
  --query 'Stacks[0].Outputs[?OutputKey==`WebURL`].OutputValue' --output text
```

## Optional Outlook delivery

For an owner-operated Outlook.com address, follow the [personal Outlook setup](personal-outlook.md). The steps below cover an organizational Exchange mailbox using application permissions.

The default demo keeps email inside the simulated outbox. To enable the **Send email** action for designated test recipients, configure Microsoft Graph and AWS in the same deployment region.

1. Provision an Exchange test mailbox and a dedicated Microsoft Entra application. Scope the Exchange Online application role `Application Mail.Send` to that mailbox. Verify the app is in scope for the test mailbox and out of scope for another mailbox. An additional tenant-wide Entra grant would expand access. [Exchange application RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac)
2. Store the JSON fields `tenant_id`, `client_id`, `client_secret`, and `mailbox` in one AWS Secrets Manager secret using the AWS-managed key. Keep its values in Secrets Manager. The existing `GRAPH_SECRET_ARN` belongs to the separate read-only ingestion worker.
3. Apply `infra/bootstrap` with its existing settings and the additional Terraform variable `graph_send_secret_arn` set to the exact secret ARN. Configure GitHub repository variables `GRAPH_SEND_SECRET_ARN` with the same ARN and `GRAPH_ALLOWED_RECIPIENTS` with a JSON array of approved test addresses, for example `["reviewer@example.test"]`.
4. Run **Deploy AWS infrastructure**, then **Deploy hosted meetings chat**. Infrastructure provisions a chat-only execution role and a deletion-protected, on-demand DynamoDB table keyed by `delivery_id`. Terraform passes the comma-separated recipients and table name to the dedicated chat runtime. Chat code releases preserve its mailbox configuration. The release smoke check opens an empty conversation without sending email.

To pause delivery, set `GRAPH_ALLOWED_RECIPIENTS` to `[]` and apply the infrastructure workflow. Keep the secret ARN configured so the ledger continues to protect against duplicate delivery after re-enabling.

## Sign in

Sign in with username `demo`. An authorized operator can retrieve the generated password from Secrets Manager at `/accor/meetings/chat-web/basic-auth` in the deployment region. To save the login to a private temporary file:

```bash
login_file="$(mktemp)" && chmod 600 "$login_file"
aws secretsmanager get-secret-value --secret-id /accor/meetings/chat-web/basic-auth \
  --query SecretString --output text > "$login_file"
```

On password rotation keep the same JSON keys, `username` and `password`. Warm Lambda instances refresh cached authentication within one minute.

## Visual identity

The login page identifies this project as an independent interview demo. The gold monogram beside the chat wordmark uses the original emblem path and gradient from [Accor’s corporate website logo](https://images.group.accor.com/yrj0orc8tx24/7AvkRurt3J3B5kzDA6r9SS/0979bd2c6c093a3fd4dfc33c3dd8ca8a/logo.svg).
