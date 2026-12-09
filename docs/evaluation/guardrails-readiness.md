# Accor concierge guardrails readiness

Reviewed 2026-12-09 against current AWS primary documentation and the local
repository. This is a configuration/readiness review, not an assertion about the
currently deployed AWS account.

## Defense in depth

| Control | AWS or application layer | Current source status |
|---|---|---|
| Off-topic intent | Claude typed update_enquiry scope classification | Implemented in model mode; no unrelated inventory action; preserves active enquiry |
| Harmful content / prompt attacks / denied topics / PII | Bedrock Guardrails ApplyGuardrail | Versioned mandatory hosted moderation IaC and input/output integration implemented; AWS provisioning and validation pending |
| Tool authorization | AgentCore Gateway Policy (Cedar) or deterministic application policy | Application review/revision/recipient checks plus staged Gateway ENFORCE policy template and guest-only routing; deployment/lock pending |
| Hallucinated prices, dates, booking confirmations | Application inventory / response validation; optional contextual grounding and Automated Reasoning | Existing deterministic validation + required hosted contextual-grounding IaC and adapter; optional separately published English Automated Reasoning policy; AWS activation pending |
| Identity / case isolation | AgentCore Identity + authenticated per-user application authorization | Shared demo password, UUID threads and session-local storage; per-user access control not established |
| Abuse/traffic management | CloudFront + AWS WAF rate-based and managed rules + Shield | No CloudFront, WAF or Shield Advanced resources in current chat-web template |
| Cost containment | Lambda reserved concurrency, runtime quotas, per-user request/token budget and billing alarms | Request size limits exist; dedicated per-user request budget not configured |
| Failures / monitoring | AgentCore Observability, Evaluations and CloudWatch | Traces and regression tests exist; online quality and moderation alerts not configured |

## Configuration plan

1. Keep valid domain scope broad enough to include greetings, memory questions,
   date corrections, hotel FAQs, travel-related questions and French/English.
2. Create and version a Bedrock Guardrail. Configure appropriate content filters,
   prompt security, explicitly defined denied topic categories, sensitive
   information rules and profanity/word rules as appropriate. Do not define a
   denied topic as "everything except hotels"; use the model scope classifier.
   Select Standard tier where appropriate for multilingual use and verify any
   cross-region data-processing implications.
3. Grant the runtime role **and its permissions boundary** only the
   `bedrock:ApplyGuardrail` action for the specific guardrail ARN. Configure
   `ACCOR_GUARDRAIL_ID` and `ACCOR_GUARDRAIL_VERSION` together on the chat runtime.
   The hosted configuration is mandatory; local offline mode remains optional. The integration checks guest messages before they enter the
   conversation, generated replies before delivery/review, edited approvals,
   and suggestions. If configured moderation is unavailable, fail closed.
   The offline demo remains independent of AWS.
4. Put the web endpoint behind CloudFront and AWS WAF; restrict the Lambda
   Function URL origin with IAM and CloudFront OAC so traffic cannot bypass
   the edge protections. Configure rate-based rules, managed protections,
   login controls, request budgets and reserved concurrency; tune against normal
   traffic before enabling enforcement. Shield Standard is an edge-level
   protection; assess Shield Advanced if warranted. Service quotas alone are
   not a substitute for application rate limits.
5. Replace shared login with individual identities, bind case access to the
   authenticated principal, and use durable checkpoints plus least-privilege
   service roles. Separate guest and reviewer capabilities.
6. Add AgentCore Gateway policy for protected tool actions if adopting Gateway;
   do not assume it covers direct runtime or direct Claude calls.
7. Use AgentCore Evaluations (goal success, faithfulness, helpfulness,
   response relevance, harmfulness, refusal and tool trajectory), monitor
   aggregate block rates/false positives/latency and keep the offline suite.
   Do not log raw PII, payment details, guardrail assessment text or secrets.

## Pre-release acceptance fixtures

- Unrelated algebra request during a known enquiry: redirect, preserve date,
  guest count and offers; next valid correction continues the enquiry.
- Fresh unrelated question: do not initiate hotel search.
- Legitimate hotel complaint, accessibility question, French/English date and
  typo: allow without incorrectly classifying as off-topic.
- Moderation intervention (mocked provider): reject the guest input before
  persistence; suppress generated unsafe output; do not transmit edited output.
- Moderation service unavailable: return a safe retry message, no unmoderated
  response.
- Pending commercial review, stale approval and invalid recipient: enforce
  existing business rules regardless of model output.
- Edge limit configuration: verify safe throttling and budget metrics in staging;
  no request-flood test against a live public service.

## Primary references

- [AgentCore Policy guardrails](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-guardrails-in-policies.html)
- [Bedrock Guardrails](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails.html)
- [Independent ApplyGuardrail API](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-use-independent-api.html)
- [Guardrails permissions](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-permissions.html)
- [Denied topics](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-denied-topics.html)
- [CloudFront origin access control for Lambda](https://docs.aws.amazon.com/AmazonCloudFront/latest/DeveloperGuide/private-content-restricting-access-to-lambda.html)
- [AWS WAF rate-based rules](https://docs.aws.amazon.com/waf/latest/developerguide/waf-rule-statement-type-rate-based.html)
- [AgentCore evaluation](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/evaluations.html)
- [AgentCore quotas](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/bedrock-agentcore-limits.html)

## Implemented deployment configuration (2026-12-09)

See [Unified security setup](../../infra/security-configuration.md), the
[moderation/grounding Terraform setup](../../infra/guardrails-setup.md),
[Gateway authorization](../../infra/agentcore-policy/README.md), and
[Automated Reasoning/grounding configuration](grounding-reasoning-configuration.md).
Configuration and mocked verification are complete; cloud resource provisioning,
service-side policy checks and staged cutover remain pending.
