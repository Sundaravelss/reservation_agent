# Accor AgentCore Gateway authorization

This is an **opt-in, staged configuration** for the dedicated synthetic chat runtime. It has not been provisioned in AWS. The original Lambda-to-Runtime path does not traverse AgentCore Gateway, so the presence of this template alone does not enforce Gateway Policy.

## Authorization setup

The standalone [CloudFormation template](template.json) creates a policy engine and an IAM-authenticated HTTP Gateway, attaches the policy engine in `ENFORCE` mode, and registers the existing chat runtime as a single HTTP target named `AccorConcierge`. An inline OpenAPI schema exposes the real `/invocations` request fields for Cedar decisions. The policy engine denies unmatched calls.

| IAM caller | Allowed `operation=web_chat` actions | Explicit constraints |
|---|---|---|
| GuestRoleName (browser proxy and queued mailbox intake) | `send`, `status`, `suggestions` | Send requires event ID + text; suggestions require language; no recipient/confirm_send arguments |
| ReviewerRoleName (optional separate trusted reviewer workload) | `status`, `approve`, `refuse`, `followup` | Positive revision; followup requires time; confirmed email approval requires recipient + text, with no recipient/confirmation on other actions |
| ReleaseRoleName (optional CI role) | `status`, `send` | Send requires event ID + text; no recipient/confirm_send arguments |
| All other callers/actions | None | Default deny |

The public proxy has an explicit forbid over actions outside its own allowlist. All policies are `ACTIVE`, use `FAIL_ON_ANY_FINDINGS`, and bind the actual gateway ARN, target and IAM role. Example rendered guest permit:

```cedar
permit(
  principal == AgentCore::IamEntity::"arn:aws:sts::123456789012:assumed-role/GuestProxyRole",
  action == AgentCore::Action::"AccorConcierge___POST:/invocations",
  resource == AgentCore::Gateway::"arn:aws:bedrock-agentcore:eu-north-1:123456789012:gateway/accor-meetings-chat-policy-abcdefghij"
)
when {
  context.input.operation == "web_chat" &&
  ((context.input.action == "send" &&
     context.input has event_id && context.input has text) ||
   context.input.action == "status" ||
   (context.input.action == "suggestions" && context.input has language)) &&
  !(context.input has recipient) &&
  !(context.input has confirm_send)
};
```

The Gateway execution role has scoped permissions to invoke the dedicated runtime/DEFAULT endpoint and evaluate its own policy engine. Its initial trust is bound to the account, region and Gateway name prefix; a subsequent update binds its trust and evaluation permissions to **the exact generated Gateway ARN**. The optional runtime resource policy allows the Gateway role and explicitly denies runtime invocation by every other principal, including callers with identity-based invocation permissions.

> **Scope:** This Gateway authorizes the outer HTTP invocation and its action field. It does not intercept the agent's in-process Python inventory searches, memory updates or commercial policy functions, which remain controlled by the application's validation and human approval. Externally managed per-tool authorization would require exposing those tools as separate Gateway targets and routing all such calls through the Gateway.

## Safe staged cutover

Only an authorized AWS administrator should apply these changes. Use an isolated synthetic staging chat runtime first. The stack's default `LockRuntime=false` ensures that creating the Gateway does not cut off the current deployed demo or CI workflow.

1. Confirm the target runtime uses default IAM (SigV4) inbound authorization, is the dedicated `accor_meetings_chat_image-...` runtime, and that the gateway, runtime, roles and policy engine are in the same AWS account and Region. Stockholm is listed in the [supported AgentCore Regions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/agentcore-regions.html). Identify the existing Lambda proxy role name and CI release role name. Do not set reviewer/guest/release to the same IAM role. Create the reviewer workload and separately authenticated entrypoint first if real reviewer actions are required; leave the reviewer parameter empty otherwise.
2. Validate the CloudFormation template and review a no-execute change set with the authorized admin role. Review the exact account, Region, existing roles and resource names. Example, substituting administrator-verified values:

   ```sh
   aws cloudformation validate-template \
     --template-body file://infra/agentcore-policy/template.json

   aws cloudformation deploy \
     --template-file infra/agentcore-policy/template.json \
     --stack-name accor-meetings-chat-policy \
     --capabilities CAPABILITY_IAM --no-execute-changeset \
     --parameter-overrides RuntimeArn="$CHAT_RUNTIME_ARN" \
       GuestRoleName="$GUEST_PROXY_ROLE_NAME" ReleaseRoleName="$CHAT_RELEASE_ROLE_NAME" \
       LockRuntime=false
   ```

   Optionally add `ReviewerRoleName="$REVIEWER_ROLE_NAME"` only for the trusted reviewer workload, and `GatewayRoleBoundaryArn` if your administrator requires a permissions boundary. Do not grant unverified browser users the reviewer role. After approval, execute the reviewed change set.
3. Read the stack outputs: `GatewayArn`, `GatewayId`, `GatewayEndpoint`, `GatewayRoleArn`, `PolicyEngineArn`, `CallerIdentityPolicy`. Confirm Gateway and target status ready, policy engine active, and all configured Cedar policies active. Update the same stack with `TrustedGatewayArn` set to its own exact `GatewayArn` output, keeping `LockRuntime=false`; this narrows the role trust and permissions to a single Gateway instance. A different ARN is a misconfiguration; do not proceed.
4. Grant each approved workload role identity-based `bedrock-agentcore:InvokeGateway` permission on the exact Gateway ARN (the stack outputs the policy). The existing project's bootstrap variable `chat_gateway_arn` must be set to that exact ARN via the administrator-managed bootstrap configuration, so the proxy boundary and CI role accept the IAM action. The chat workflow variables `CHAT_GATEWAY_ARN` and `ACCOR_GATEWAY_ENDPOINT` must be configured together, using the stack outputs. The chat-web CloudFormation parameters `GatewayArn` and `GatewayEndpoint` switch the proxy IAM policy and endpoint; the CI release verifier also accepts `ACCOR_GATEWAY_ENDPOINT`.
5. Deploy the reviewed chat code with the staged gateway settings. The guest proxy knows only `send`, `status`, and `suggestions` in Gateway mode and returns 403 for privileged actions. It removes commercial email recipients, delivery/review metadata, trace ID and pending draft from guest-facing responses and disables reviewer controls. Queued mail intake also uses this Gateway route. There is no fall back to direct Runtime invocation when a configured Gateway is unavailable.

## Invocation contract

The caller uses the existing AWS SDK invocation and dedicated thread session ID, but with a Gateway target endpoint override:

```python
runtime = boto3.client(
    "bedrock-agentcore",
    endpoint_url=GATEWAY_ENDPOINT,  # https://<gateway-id>.gateway.bedrock-agentcore.eu-north-1.amazonaws.com/AccorConcierge
    region_name="eu-north-1",
)
runtime.invoke_agent_runtime(
    agentRuntimeArn=CHAT_RUNTIME_ARN,
    qualifier="DEFAULT",
    runtimeSessionId=THREAD_ID,
    contentType="application/json",
    accept="application/json",
    payload=json.dumps({
        "operation": "web_chat", "thread": THREAD_ID, "action": "status"
    }).encode(),
)
```

The authenticated IAM principal comes from SigV4, not from a field the user or model can supply. The browser has no AWS credentials. It calls the Lambda proxy; the commercial reviewer must use a separate authenticated workload principal. The runtime still validates payload fields, current revisions, approval status and allowed recipients. A status role permission is not ownership of any requested conversation: keep synthetic data only until individual identities, principal-bound dossier access and durable checkpoints exist.

## Verify before removing direct access

Use a disposable synthetic enquiry and the actual deployed version. Confirm all checks, not just successful stack creation; capture only policy decision categories and test outcomes, not message text or PII.

| Check | Expected result |
|---|---|
| Guest identity → staged Gateway, fresh status/send/suggestions | Allowed, moderated, grounded response |
| Guest browser → protected commercial review endpoint | HTTP 403, no action |
| Gateway authorization policy evaluation for guest commercial operations | Deny |
| Release CI role → fresh status + benign send smoke | Allowed; current deployment checks moderation/grounding |
| Reviewer workload → synthetic pending revision | Status/review allowed; stale revision/invalid recipient still rejected by app |
| Runtime response awaiting reviewer → public proxy | No pending draft, email recipient list or reviewer controls |
| Unauthorized principals, unsupported action or non-web_chat operation | Denied |
| Gateway endpoint unavailable | Safe service error; no direct-path fallback |
| Existing notifications/mail intake (if enabled) | Staged synthetic notification enters guest send route |

After all known callers use Gateway, inspect and back up any preexisting runtime resource policy. **Do not overwrite an existing independently managed policy**; merge/review with the owner instead. Verify `TrustedGatewayArn` is the exact Gateway ARN, then stage a second change set with `LockRuntime=true`. It adds the resource policy only for the dedicated chat runtime. Re-run guest and CI smoke through Gateway and confirm the authorized old direct IAM callers no longer have Runtime invocation permission, even if their old identity policy remains. No live send/booking or external emails are needed for these checks. Disable the lock via a reviewed change set before tearing down or replacing the Gateway; have an authorized resource-policy recovery administrator ready in case of deployment failure.

A policy engine in `LOG_ONLY`, a policy in `LOG_ONLY`, an unconfigured proxy, or an unblocked direct Runtime path is **not** enforced protection. Do not expose this demo as production until those checks are complete, the public login is replaced by individual identity, case ownership is enforced, and real commercial reviewer access is separated from guest access.

## Local verification and limitations

```sh
.venv/bin/python -m pytest -q tests/unit/test_agentcore_gateway_policy.py tests/contract/test_web_proxy.py
```

The tests inspect the configuration template, validate equivalent request shapes with the installed botocore control-plane service model without network calls, and mock the Gateway routing and guest denial. They do not evaluate Cedar policies with AWS or prove a deployed IAM setup. Local AWS CLI, cfn-lint, and Cedar CLI tools are unavailable in this environment; service-side template/policy validation and staging cutover are still necessary.

## Official AWS documentation

- [IAM inbound Gateway authorization](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-inbound-auth.html).
- [HTTP Runtime targets, schema and endpoint override](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway-target-http-runtime.html).
- [IAM principal matching and input conditions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-conditions.html).
- [Runtime resource policy to enforce Gateway-only traffic](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-oauth.html).
- [Gateway Policy engine permissions](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-permissions.html).
- [CloudFormation Gateway](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-bedrockagentcore-gateway.html), [GatewayTarget](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-bedrockagentcore-gatewaytarget.html), [PolicyEngine](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-bedrockagentcore-policyengine.html), [Policy](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-bedrockagentcore-policy.html), [ResourcePolicy](https://docs.aws.amazon.com/AWSCloudFormation/latest/TemplateReference/aws-resource-bedrockagentcore-resourcepolicy.html).
