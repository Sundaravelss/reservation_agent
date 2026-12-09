# Connect a personal Outlook mailbox

The mailbox owner grants the dedicated chat runtime permission to send approved replies from their personal Outlook.com mailbox. The owner performs setup in a private terminal and signs in on Microsoft’s website. The hosted chat provides the separate review-and-send controls for allowlisted recipients.

## Register the Microsoft app

1. Use a Microsoft Entra directory in an active Azure subscription with permission to register applications (for example, Application Developer), or ask its application administrator to register one. In the Entra admin center, open **Entra ID → App registrations → New registration**. Name the app clearly, such as **Meetings demo personal mail sender**. Under **Supported account types**, select **Personal accounts only**. Leave the redirect URI blank. Copy the **Application (client) ID** from **Overview**. The registration directory and the consenting Outlook mailbox can have different owners. [Microsoft app registration](https://learn.microsoft.com/en-us/entra/identity-platform/quickstart-register-app)
2. Open **Authentication → Advanced settings**, set **Allow public client flows** to **Yes**, and save. This CLI uses the device authorization flow with the `consumers` authority. It uses neither a web callback nor a client secret. [Public client configuration](https://learn.microsoft.com/en-us/entra/identity-platform/scenario-desktop-app-configuration#enable-public-client-flow) · [Device authorization for personal accounts](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-device-code)
3. Under **API permissions → Add a permission → Microsoft Graph → Delegated permissions**, select **Mail.Send** and **User.Read**. Keep an existing delegated `User.Read` if present. The operator consents to sending and reading their basic profile. MSAL requests offline access for background token renewal. The CLI uses Graph’s `/me` endpoint to check the signed-in mailbox. [Graph permissions](https://learn.microsoft.com/en-us/graph/permissions-reference) · [Read the signed-in profile](https://learn.microsoft.com/en-us/graph/api/user-get?view=graph-rest-1.0)

## Connect and verify

Use the intended AWS profile and region from a private terminal in the project root. Provide the primary Outlook mailbox address and the public application ID. Run the secret creation command once. Reuse its full ARN for later checks or reauthorization.

```bash
export AWS_REGION=eu-north-1
aws sts get-caller-identity
export GRAPH_SEND_SECRET_ARN="$(aws secretsmanager create-secret \
  --name /accor/meetings/outlook-personal-sender \
  --secret-string '{}' --query ARN --output text)"
export OUTLOOK_CLIENT_ID='YOUR-APPLICATION-CLIENT-ID'
export OUTLOOK_MAILBOX='YOUR-PRIMARY-OUTLOOK-ADDRESS'

uv run --locked --extra runtime python scripts/connect_outlook.py \
  --secret-arn "$GRAPH_SEND_SECRET_ARN" --client-id "$OUTLOOK_CLIENT_ID" \
  --expected-mailbox "$OUTLOOK_MAILBOX"
```

Open the Microsoft verification URL printed by the CLI and enter the code from your own terminal. Check the application name and mailbox before consenting. Keep the one-time code and token cache private. The CLI verifies the profile before storing the account binding and refreshable MSAL cache in this owner-specific secret. Only the operator and the dedicated chat runtime need access to its contents.

Run the account check to verify the configured connection without sending a message.

```bash
uv run --locked --extra runtime python scripts/connect_outlook.py \
  --secret-arn "$GRAPH_SEND_SECRET_ARN" --client-id "$OUTLOOK_CLIENT_ID" \
  --expected-mailbox "$OUTLOOK_MAILBOX" --check
```

## Enable delivery in the chat

Configure `graph_send_auth_mode=delegated` and the full `graph_send_secret_arn` in the bootstrap and application Terraform configurations. The dedicated chat runtime is provisioned with the application’s existing `engine=anthropic` configuration. Set `graph_allowed_recipients` in the application configuration. An empty list keeps real sends disabled while retaining the configured delivery ledger. The corresponding GitHub repository variables are `GRAPH_SEND_AUTH_MODE`, `GRAPH_SEND_SECRET_ARN`, and `GRAPH_ALLOWED_RECIPIENTS` (a JSON array of approved addresses). Use a dedicated owner secret with the AWS-managed Secrets Manager encryption key. Give the setup operator and the dedicated chat runtime the Secrets Manager actions `GetSecretValue`, `PutSecretValue`, and `UpdateSecretVersionStage` on this exact secret so refreshed credentials can be saved. Secret creation also requires `CreateSecret` for the provisioning identity. The separate `GRAPH_SECRET_ARN` belongs to mailbox ingestion.

Apply the reviewed bootstrap and application changes and release the dedicated chat runtime. To send a real email, the reviewer selects a permitted recipient, reviews the draft and revision, confirms the destination, and chooses **Approve and send email** or **Send approved email**. **Approve in chat** records the approval inside the demo. Graph acceptance records that Microsoft accepted the request for processing. The recipient’s inbox provides delivery confirmation. [Microsoft Graph sendMail](https://learn.microsoft.com/en-us/graph/api/user-sendmail?view=graph-rest-1.0)

If Microsoft requires interactive consent again, rerun the connect command on the operator’s private terminal using the same secret, client ID and mailbox. To replace the sender, create and authorize a distinct secret and update the reviewed deployment configuration. To remove access, disable delivery in the deployment and revoke the application’s permission in the owner’s Microsoft account.
