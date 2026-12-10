# Accor Bedrock guardrail configuration

This configuration is implemented in Terraform and the runtime adapters. It
has not been applied to AWS. The local demo still works offline without AWS.
A hosted Anthropic concierge deployment now requires the two pinned policies
below; missing configuration fails Terraform preconditions rather than silently
disabling the safeguards.

## Policy settings

| Safeguard | Policy and initial setting |
|---|---|
| Harmful text | Standard-tier Bedrock content filters: hate, sexual content, violence and misconduct HIGH on input/output; insults MEDIUM input, HIGH output; block detections |
| Injection, jailbreak and prompt extraction requests | STANDARD tier PROMPT_ATTACK input HIGH/BLOCK; includes prompt leakage detection (attempts to get hidden instructions). It is not a guarantee that every leaked instruction will be identified. |
| Denied topics | Individual investment recommendations, personalized medical/medication advice, personalized legal advice and unauthorized disclosure of internal secrets; DENY. General unrelated questions use the agent's separate domain-scope classifier. |
| PII | Block person names, addresses, email, phone, passwords/PINs, AWS keys, payment-card fields, bank identifiers and listed identity/health/tax identifiers on input/output. The demo does not need customers to disclose personal identifiers. |
| Profanity | Managed PROFANITY list, block input/output. |
| Grounding | A separate Classic-tier guardrail sets the POC GROUNDING threshold to 0.01 and RELEVANCE to 0.70; application supplies the trusted tool results, question and answer separately. |
| Automated Reasoning | Optional exact policy/guardrail version provisioned separately, per instructions below. Application business checks remain authoritative and reasoner failure is not permission. |

The Terraform provider currently pinned by the repository (6.75) exposes
Standard-tier settings for content and denied topics, but only Classic for
contextual grounding (AWS supports English/French/Spanish on Classic) and does not expose Automated Reasoning policy configuration.
The policies are kept separate because the context-free moderation API call
does not have the question/grounding-source qualifiers required by grounding.
Prompt-attack moderation checks guest prompts, not the developer prompt.
Output moderation and application checks provide separate protections.
The application blocks protected content rather than relying on AWS's
replacement text or anonymization.

**Initial thresholds require a labelled staging evaluation.** Include benign
French/English event requests, named public hotels, accessibility needs, dietary
needs, meeting agendas and time/date changes to measure false blocks. Some public
hotel names or addresses may look like personal identifiers; adjust the PII
policy only after deliberate privacy review, rather than silently treating
detections as acceptable. This list covers the configured AWS-supported PII
entities, not every country's identifiers or every form of secret.

## Administrative bootstrap (after an authorized change review)

The guardrails are managed in [bootstrap/guardrails.tf](bootstrap/guardrails.tf),
with the independent runtime permissions boundary updated in
[bootstrap/main.tf](bootstrap/main.tf). Use the existing protected bootstrap
state. Do not initialize a new unrelated state or use production credentials
in automated offline tests.

The moderation guardrail uses `eu.guardrail.v1:0` as required by Standard tier.
For Stockholm, the documented possible destinations are Stockholm, Frankfurt,
Ireland and Paris. Prompts and results may be evaluated in these other EU
regions; confirm the organization's data-residency policy first.

From the repository root, with the authorized existing administrative account
and bootstrap variables configured:

```sh
export AWS_REGION=eu-north-1
export AWS_DEFAULT_REGION="$AWS_REGION"
aws sts get-caller-identity
terraform -chdir=infra/bootstrap init -lockfile=readonly
terraform -chdir=infra/bootstrap plan -out=bootstrap.tfplan
# Review both guardrail resources, their numeric versions, and permission boundary.
terraform -chdir=infra/bootstrap apply bootstrap.tfplan
terraform -chdir=infra/bootstrap output -json chat_guardrails
```

The output contains the identifiers (not credentials). Save the exact ARN and
immutable numeric version for each guardrail. The guardrails are protected
from accidental Terraform destruction. Policy changes create new published
versions; previous versions are retained for controlled rollback. Never deploy
`DRAFT`. AWS charges for guardrail evaluation, including test calls.

## Application configuration / CI

Use the output values to supply the following **repository variables** in
the existing GitHub infrastructure workflow. Local Terraform can receive the
corresponding `TF_VAR_...` values instead.

| GitHub repository variable | Terraform input | Runtime environment |
|---|---|---|
| MODERATION_GUARDRAIL_ARN | moderation_guardrail_arn | ACCOR_GUARDRAIL_ID |
| MODERATION_GUARDRAIL_VERSION | moderation_guardrail_version | ACCOR_GUARDRAIL_VERSION |
| GROUNDING_GUARDRAIL_ARN | grounding_guardrail_arn | ACCOR_GROUNDING_GUARDRAIL_ID |
| GROUNDING_GUARDRAIL_VERSION | grounding_guardrail_version | ACCOR_GROUNDING_GUARDRAIL_VERSION |
| REASONING_GUARDRAIL_ARN (optional) | reasoning_guardrail_arn | ACCOR_REASONING_GUARDRAIL_ID |
| REASONING_GUARDRAIL_VERSION (optional) | reasoning_guardrail_version | ACCOR_REASONING_GUARDRAIL_VERSION |
| REASONING_POLICY_ARN (optional) | reasoning_policy_arn | IAM only |

Terraform sets `ACCOR_GUARDRAIL_REQUIRED=1` and
`ACCOR_GROUNDING_REQUIRED=1` automatically. If reasoning is configured, it
also derives `ACCOR_REASONING_REGION` from the exact guardrail ARN.
The two base guardrails must be distinct and reside in the account and region
of the chat runtime. The separate reasoning guardrail must be in the same
account and a supported EU region.

The application policy permits only the exact guardrail ARNs and exact EU
guardrail profile ARNs. The bootstrap permissions boundary imposes the same
ceiling for the runtime roles. The application/CI identity is not granted
permission to create, modify, or delete the guardrails.

For a local administrator-controlled application plan, obtain the nonsecret
values from bootstrap and set the required existing S3 backend/model variables:

```sh
config="$(terraform -chdir=infra/bootstrap output -json chat_guardrails)"
export TF_VAR_moderation_guardrail_arn="$(printf '%s' "$config" | jq -r .moderation_guardrail_arn)"
export TF_VAR_moderation_guardrail_version="$(printf '%s' "$config" | jq -r .moderation_guardrail_version)"
export TF_VAR_grounding_guardrail_arn="$(printf '%s' "$config" | jq -r .grounding_guardrail_arn)"
export TF_VAR_grounding_guardrail_version="$(printf '%s' "$config" | jq -r .grounding_guardrail_version)"
export TF_VAR_reasoning_guardrail_arn="$(printf '%s' "$config" | jq -r .reasoning_guardrail_arn)"
export TF_VAR_reasoning_guardrail_version="$(printf '%s' "$config" | jq -r .reasoning_guardrail_version)"
export TF_VAR_reasoning_policy_arn="$(printf '%s' "$config" | jq -r .reasoning_policy_arn)"
unset config
```

Follow the existing [infrastructure deployment runbook](README.md), apply the
reviewed application plan, then release the guardrail-enabled chat artifact.
Do not invite guests to an older runtime version solely because its environment
contains the guardrail settings.

## Optional AWS Automated Reasoning

As documented by AWS, the service currently supports English (US) and selected
regions; Stockholm is not a source region for Automated Reasoning. Provision
and test the business-rule policy in an approved supported EU region
(Frankfurt, Ireland or Paris), review its inferred variables/rules against
deterministic policy, publish the policy version, create a **separate**
guardrail containing that exact versioned policy ARN and EU cross-region
profile, and publish its immutable numeric version.

Supply `TF_VAR_reasoning_policy_arn` (ending in :number),
`TF_VAR_reasoning_guardrail_arn`, and `TF_VAR_reasoning_guardrail_version`
to both administrative bootstrap and application Terraform / CI. The boundary
and role policy authorize `bedrock:InvokeAutomatedReasoningPolicy` only on the
exact versioned policy. The application will use the guardrail's Region.
Do not mark Automated Reasoning active before independently evaluating the
deployed AWS policy; the deterministic application checks are always needed.
French is not silently treated as verified by an English-only reasoner.

## Verification checklist

- `terraform validate` and mocked `terraform test` for bootstrap/application;
  these validate schema and authorization shape, not real AWS behavior.
- Inspect Bedrock Guardrails console policy/version and EU guardrail profile.
- Validate both INPUT and OUTPUT calls against allowed and synthetic blocked
  fixtures on staging; confirm a blocked input is never persisted and blocked
  output is never sent or shown in offers or suggestion chips.
- Verify configured service errors/timeouts fail closed; record aggregate
  decisions and latency without assessment text or PII.
- Verify trusted grounding for priced/availability answers and handling of
  hypothetical, contradictory or missing tool evidence. Measure false-block
  and missed-block rates before tuning.
- Run the full live conversation corpus after deployment, plus a held-out
  moderation/evidence suite. Do not send real customer data in evaluation.

## Official AWS references

- [Guardrail safeguard tiers](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-tiers.html)
- [Prompt attack detection](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-prompt-attack.html)
- [Supported cross-region profiles](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-cross-region-support.html)
- [Cross-region permissions](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrail-profiles-permissions.html)
- [PII entity types](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_GuardrailPiiEntityConfig.html)
- [Contextual grounding](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-contextual-grounding-check.html)
- [Deploy Automated Reasoning](https://docs.aws.amazon.com/bedrock/latest/userguide/deploy-automated-reasoning-policy.html)
- [Automated Reasoning IAM](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrail-automated-reasoning-permissions.html)
