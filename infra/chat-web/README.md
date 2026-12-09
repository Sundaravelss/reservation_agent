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

## Sign in

Sign in with username `demo`. An authorized operator can retrieve the generated password from Secrets Manager at `/accor/meetings/chat-web/basic-auth` in the deployment region. To save the login to a private temporary file:

```bash
login_file="$(mktemp)" && chmod 600 "$login_file"
aws secretsmanager get-secret-value --secret-id /accor/meetings/chat-web/basic-auth \
  --query SecretString --output text > "$login_file"
```

On password rotation keep the same JSON keys, `username` and `password`. Warm Lambda instances refresh cached authentication within one minute.
