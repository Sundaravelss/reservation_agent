# Hosted chat demo

The Lambda Function URL serves the chat page, static assets and case API over HTTPS.
The image-based function uses authenticated per-browser sessions and a dedicated
AgentCore runtime. Hosted case snapshots and ownership are durable in DynamoDB.

## Deploy

Provision the ECR repositories and permissions with the administrator bootstrap first.
Use the GitHub **Deploy AWS infrastructure**, **Release the meetings qualification
runtime**, and **Deploy hosted meetings chat** workflows in the authorized account
and Stockholm region. The chat workflow builds the locked ARM64 AgentCore Python
3.12 image and Lambda Python 3.13 image, pushes both to ECR, deploys by digest,
and tests login, a conversation and isolation between two browser sessions.
Set `CHAT_ROLE_ARN`, `CHAT_RUNTIME_ID` and the guardrail configuration according
to the infrastructure guide. Do not copy secrets into the image.

For a new installation, `KeepLegacyZip=false` creates only the image-based web
function `accor-meetings-chat-web-image`. Read its Function URL from the stack
output after successful deployment:

```bash
aws cloudformation describe-stacks --stack-name accor-meetings-chat-web \
  --query 'Stacks[0].Outputs[?OutputKey==`WebURL`].OutputValue' --output text
```

AWS does not permit changing an existing ZIP Lambda to image packaging in place.
For an existing stack, set repository variable `KEEP_LEGACY_WEB=true` and supply
`LEGACY_WEB_CODE_BUCKET` and `LEGACY_WEB_CODE_KEY` from its previous packaged
CloudFormation template. The stack keeps the legacy URL and old code while
creating the new function. Preserve both previous AgentCore runtime version and
legacy code object as a paired rollback target. The legacy URL is not an
equivalent browser-owned state interface: do not route new users there. A
login/new case is needed at the new URL. Do not enable two competing consumers:
if Graph intake is enabled, the existing mapping stays on the legacy function
until `USE_IMAGE_MAIL_CONSUMER=true` is explicitly selected after verification.
The same queue and failed-mail queue are retained. Move the Graph subscription
after the new URL and consumer are verified; the migration must not lose
accepted messages. Pipes remains a separate, deferred phase.

The runtime smoke failure restores the prior artifact and environment as a
new version; named qualification endpoints use the existing staged rollback.
Record/review the image digests and previous version before manually switching
a legacy URL or mailbox subscription. CloudFormation rolls back its failed stack
update, but this does not automatically revert a separate AgentCore update:
restore the paired runtime release before routing to legacy.

## Optional Outlook delivery

For an owner-operated Outlook.com address, follow the [personal Outlook setup](personal-outlook.md). The steps below cover an organizational Exchange mailbox using application permissions.

The default demo keeps email inside the simulated outbox. To enable the **Send email** action for designated test recipients, configure Microsoft Graph and AWS in the same deployment region.

1. Provision an Exchange test mailbox and a dedicated Microsoft Entra application. Scope the Exchange Online application role `Application Mail.Send` to that mailbox. Verify the app is in scope for the test mailbox and out of scope for another mailbox. An additional tenant-wide Entra grant would expand access. [Exchange application RBAC](https://learn.microsoft.com/en-us/exchange/permissions-exo/application-rbac)
2. Store the JSON fields `tenant_id`, `client_id`, `client_secret`, and `mailbox` in one AWS Secrets Manager secret using the AWS-managed key. Keep its values in Secrets Manager. The existing `GRAPH_SECRET_ARN` belongs to the separate read-only ingestion worker.
3. Apply `infra/bootstrap` with its existing settings and the additional Terraform variable `graph_send_secret_arn` set to the exact secret ARN. Configure GitHub repository variables `GRAPH_SEND_SECRET_ARN` with the same ARN and `GRAPH_ALLOWED_RECIPIENTS` with a JSON array of approved test addresses, for example `["reviewer@example.test"]`.
4. Run **Deploy AWS infrastructure**, then **Deploy hosted meetings chat**. Infrastructure provisions a chat-only execution role and a deletion-protected, on-demand DynamoDB table keyed by `delivery_id`. Terraform passes the comma-separated recipients and table name to the dedicated chat runtime. Chat code releases preserve its mailbox configuration. The release smoke checks login, an enquiry and isolation without sending email.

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

### Outlook entry point for the same demo

The Function URL serves the browser and receives basic Microsoft Graph change notifications at `POST /graph/notifications`. To enable inbound mail, supply both stack parameters: GraphReadSecretArn (the existing mailbox reader) and GraphIntakeSecretArn (JSON containing tenant_id, mailbox_id as the mailbox user GUID, and a random client_state of at least 32 bytes). Both secrets must refer to the same test mailbox and tenant. Register a Graph subscription for created messages in that mailbox’s Inbox with the full HTTPS notification URL and matching clientState. Renew the subscription before expiry. Use an authorised test mailbox whose contents may be processed by the configured model.

A successful Graph validation echoes the challenge. A notification receives HTTP 202 after SQS accepts its reference. Two concurrent queue workers at most fetch messages and submit the same send operation as browser chat. Conversation IDs determine the case and repeated message IDs reuse the event ID. Hosted case state is durable in DynamoDB; the inlet and SQS mapping shown here are the legacy path, not the deferred EventBridge Pipes path. Failed messages reach the dead-letter queue after three receives. Queue concurrency bounds parallel operations; a token/spend quota and queue-age alarm remain production work.

For the GitHub release, configure GRAPH_SECRET_ARN (also applied to bootstrap as graph_secret_arn) and GRAPH_INTAKE_SECRET_ARN. The bootstrap boundary scopes the intake secret to /accor/meetings/chat-web/graph-intake. Apply the updated bootstrap before enabling the queue in the chat stack.
