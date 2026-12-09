# Grounding and Automated Reasoning configuration

## Enforcement architecture

1. The model produces a candidate answer. It does not authorize tools or bookings.
2. The application's deterministic checks reject false completed-action claims,
   known-field repetition, mismatched date/city/headcount/property, unsupported
   prices and unlisted amenities.
3. The configured contextual-grounding guardrail checks the candidate against
   the current deterministic enquiry and tool result with separate reference,
   query and response qualifiers.
4. Optional English Automated Reasoning checks the candidate against a separately
   compiled policy; all findings must be valid and translated. It is a second
   check on the answer, not the tool permission system.
5. A failed semantic check triggers one regenerated candidate, then a trusted
   application summary/handoff if both candidates fail. Configured AWS
   unavailability, malformed response or missing expected assessments raises
   a safety-check error rather than passing unverified generated text. Input and
   final output moderation still run in their own layer.
6. The application and AgentCore authorization policy remain responsible for
   action authorization, inventory lookup and human review. A guardrail never
   authorizes an external action.

## Runtime settings

Infrastructure sets these separately from the content-moderation guardrail:

| Environment variable | Description |
|---|---|
| `ACCOR_GROUNDING_REQUIRED` | `1` for a hosted runtime; otherwise explicitly optional local demo |
| `ACCOR_GROUNDING_GUARDRAIL_ID` | Contextual-grounding guardrail ARN or ID |
| `ACCOR_GROUNDING_GUARDRAIL_VERSION` | Immutable numeric published version |
| `ACCOR_GROUNDING_REGION` | Optional explicit region (derived if ARN supplied) |
| `ACCOR_REASONING_GUARDRAIL_ID` | Optional versioned-policy guardrail ARN or ID |
| `ACCOR_REASONING_GUARDRAIL_VERSION` | Immutable numeric published guardrail version |
| `ACCOR_REASONING_REGION` | AR-supported region; optional when inferred from ARN |

A partial pair, `DRAFT`, mismatched ARN region, or missing required grounding
configuration is rejected. `grounding.configuration_status()` reports only
the configuration flags, with no AWS calls or ARNs. A configured flag verifies
local settings, not resource effectiveness; run a staging request before use.

## Contextual grounding

Use a dedicated guardrail with contextual grounding and relevance filters,
each threshold **0.70** as a starting point. Adjust after labelled French and
English staging results; inspect false refusals and misses. Treat a filtering
decision as a signal, not a proof of factual truth.

The adapter calls `bedrock-runtime:ApplyGuardrail` at `source=OUTPUT`.
The three content blocks have qualifiers `grounding_source`, `query`,
and `guard_content`. The source comprises selected current enquiry fields,
actual offers, selected property, availability, workflow status, and the
deterministic tool summary. It omits prior assistant messages, raw date
evidence, and the full static hotel catalogue. The latest message is shared with
this service only as the query; content moderation must separately screen it.
Grounding and relevance assessments must each appear, have valid scores and
thresholds, and not indicate detection/blocking. An action of `NONE` alone
is insufficient if there is no evidence that these filters actually ran.

Contextual grounding is distinct from provider content moderation. Maintain
separate guardrail resources: the moderation input does not provide grounding
qualifiers, and neither policy should be unintentionally disabled.

AWS source: [contextual grounding checks](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-contextual-grounding-check.html).

## Automated Reasoning — optional separate AWS resource

AWS currently documents Automated Reasoning as English (US) only and
available in Europe in Frankfurt, Paris and Ireland, not Stockholm. The
adapter explicitly checks the configured region and runs AR only for
English responses. Deterministic business rules and grounding apply for both
English and French. Do not translate through a model merely to claim that
French was formally verified.

An administrator provisions and tests the AR policy separately:

1. In a supported region (such as `eu-west-3`), create and compile a policy
   from [the reviewed source rules](automated-reasoning-policy-source.md), or use
   [the hand-authored draft definition](automated-reasoning-policy-draft.json)
   as a starting point. It is locally API-shape-validated but **not** AWS-compiled,
   translated, policy-tested or approved. An administrator can create a DRAFT
   in an authorized staging account using (not run by this workstream):

   ```sh
   aws bedrock create-automated-reasoning-policy --region eu-west-3 \
     --name accor-demo-policy-draft \
     --description "Accor demonstration commercial constraints" \
     --policy-definition file://docs/evaluation/automated-reasoning-policy-draft.json
   ```
2. Validate translation mappings and both positive and negative policy tests.
   Review the source rules and compiled logic before promotion.
3. Save an immutable policy version and export the tested policy definition.
4. Create a separate Bedrock guardrail referencing that exact versioned
   policy ARN. Configure the required EU cross-region guardrail inference
   profile and publish an immutable guardrail version. Keep the published
   policy/guardrail ARN versions in infrastructure configuration, not in prompts.
5. Enable the runtime configuration above only after successful
   staging tests of the exact version. A tested policy version is not a
   prerequisite for enabling contextual grounding, but is mandatory for AR.

The current Terraform AWS provider schema does not expose the AR policy or
guardrail AR configuration; see the bootstrap/app configuration for exact
externally provisioned ARN inputs. Do not claim that a policy was compiled or
deployed solely because an environment variable exists.

The AR role requires scoped `bedrock:InvokeAutomatedReasoningPolicy` on the
versioned policy ARN in addition to scoped `bedrock:ApplyGuardrail` and the
required regional guardrail-profile permissions, including the execution
permissions boundary.

At runtime, `ApplyGuardrail` sends policy context as query and the candidate
as a claim block. A response with `action=NONE` can still contain invalid AR
findings. This adapter rejects non-valid, ambiguous, satisfiable-only, impossible,
too-complex, missing translation and untranslated claims. It does not send
finding content or raw policy input to logs or back to the model. A candidate
regeneration receives only a generic correction instruction.

AWS references: [AR availability](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrails-automated-reasoning-checks.html),
[policy deployment](https://docs.aws.amazon.com/bedrock/latest/userguide/deploy-automated-reasoning-policy.html),
[runtime findings](https://docs.aws.amazon.com/bedrock/latest/userguide/integrate-automated-reasoning-checks.html),
[AR permissions](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrail-automated-reasoning-permissions.html),
[cross-region guardrail permissions](https://docs.aws.amazon.com/bedrock/latest/userguide/guardrail-profiles-permissions.html).

## Evaluation and readiness

The mocked unit suite `tests/unit/test_grounding.py` verifies qualifier shape,
immutable configuration, grounding score/intervention, missing assessment,
dependency failure, AR findings, untranslated claims, supported region,
French behavior, bounded regeneration/fallback and deterministic rejection
before a cloud call. It never invokes AWS or incurs charges.

Before enabling live traffic, validate representative FR/EN availability and
price answers, greetings, clarifications, alternatives, group cases and
commercial handoffs. Track false blocking, false acceptance, grounding and
relevance scores, retry frequency, fallback frequency and latency. AR must
have a separately tested rule/translation suite. The published resource is
not active or proven in the hosted environment until this staging gate passes.
