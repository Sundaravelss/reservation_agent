# Building and explaining a meetings and events agent

Use one enquiry to answer three questions. What may the assistant decide? What evidence supports its reply? What happens when the customer changes the request during commercial review? The prototype answers all three locally with a real LangGraph workflow, synthetic hotel calendars and a simulated mailbox. The cloud qualification path and the multi-turn simulator have separate entry points.

## Rehearse the local walkthrough

From the repository root, install uv and Python 3.12, then run:

```sh
uv sync --locked --extra ci --python 3.12
ENGINE=simulation .venv/bin/python -m demo.scenario
ENGINE=simulation .venv/bin/python -m demo.local_api
```

Open [the local operator interface](http://127.0.0.1:8081/docs). The scenario prints a case ID. The server and scenario share the SQLite file in `reports/demo.sqlite`. Look up that case using `GET /cases/{thread}`. Use synthetic inputs throughout.

| Customer turn | Evidence to show |
|---|---|
| A seminar in Lyon on 18 March 2027, from 9 am to noon, theatre layout with projection | The first outgoing message asks for headcount. The stored facts already contain venue, date and hours. |
| “45 people” | Salon Confluence satisfies the layout, equipment and calendar constraints. The reply qualifies the availability. No reservation is created. |
| “Can you hold it and offer a discount?” | The graph exposes a pending interrupt and a revision. The simulated outbox count stays constant. |
| “Actually, 50 people” while the draft is pending | A new revision retains the commercial review. Attempting to approve the previous revision fails. |
| Approve the current draft with edited text, or refuse a separate run | Approval adds the reviewed text once. Refusal adds no message. Restart the service and reopen the same case to inspect the outcome. |

For a reminder, open a fresh case and leave its clarification unanswered. Call the local follow-up operation with that revision and a timezone-aware timestamp at least 48 hours after the last incoming event. The fixed demonstration clock starts at noon plus one minute on 9 December 2026 in Paris. Replaying a due timer produces one reminder for that revision. The calendar fixture covers only 18 and 19 March 2027. [Scenario](../../demo/scenario.py) · [Local conversation](../../demo/local_flow.py) · [HTTP contract tests](../../tests/contract/test_local_conversation.py)

## Understand the decision and state

The input adapter associates each event with one thread. The qualification layer extracts facts from the message. The case graph merges explicit updates into the current revision and checks whether a lookup is possible. The inventory reads configured hotels, venue-local times, layout-specific capacity, equipment and overlapping unavailable intervals. The policy checks eligibility, inventory freshness and reply language before permitting automatic text. The five-minute freshness window is a demonstration assumption.

A LangGraph checkpoint holds the next node and the current state. Commercial review raises an interrupt. Resume uses the same thread and approved revision. The node that raised an interrupt may restart, so simulated delivery is a separate step with a unique outbox key. This gives a concrete test for failure recovery: approve from a new process and replay the same approval. An external email service will also need reconciliation after an uncertain network response. [Case graph](../../demo/local_graph.py) · [Policy](../../src/meetings_agent/policy.py) · [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts)

Reply language follows explicit request, confirmed preference, known conversation language and configured default where those signals are supplied. Indeterminate and unsupported structured signals require review. The free-text simulator recognises a limited set of phrases. A date such as “03/04/2027” needs clarification before a room lookup. Keep venue timezone, currency and customer language separate. [Language policy](../conception/LANGUES.md)

## Choose the integration to exercise

| Path | Prerequisites | Verification |
|---|---|---|
| Offline case | Python 3.12, uv, locked dependencies and fixture data | Inspect the clarification, indicative reply, interruption and simulated outbox. |
| Real model, synthetic data | For Bedrock, use an AWS profile with inference access and a supported model in-region. For the direct Anthropic API, set `ANTHROPIC_API_KEY` in the ignored local `.env`. The [project configuration](../../src/meetings_agent/config.py) selects `claude-sonnet-5-5`. | Select the engine server-side, submit one synthetic case and verify its facts and route. Model calls incur usage. |
| AWS qualification | AWS CLI, Terraform 1.14.8 for the documented deployment, account access, a role permitted to provision the stack and a model that can actually serve an inference request | Invoke Step Functions Express with synthetic text. Lambda calls the runtime endpoint qualified as LIVE. Verify the response content and engine. |
| Microsoft Graph intake | Microsoft 365 test tenant and mailbox, Entra app identity, Exchange access limited to the mailbox, and a secret in Secrets Manager | Submit a known synthetic message ID and verify extracted subject/body facts. Verify another mailbox is outside scope. |
| Multi-turn on AgentCore | Package the simulator modules, enable the simulator explicitly and use a runtime session supporting local writes | Invoke the demo case operation on the same thread and runtime session each turn. Replacing the runtime instance can discard its SQLite file. |

For AWS, authenticate with the appropriate local CLI profile, select Stockholm (`eu-north-1`) for this stack, and confirm the account with `aws sts get-caller-identity`. The project calls Claude through the Anthropic API. Verify access to its Secrets Manager credential. When selecting the alternative Bedrock backend, verify the inference profile and backing model ARNs. Follow the [infrastructure runbook](../../infra/README.md) to bootstrap protected state and GitHub OIDC, configure scoped staging and production roles, package the ARM runtime and worker, review the plan, and run a post-deployment smoke test. Keep secrets in the approved secret store. The GitHub Pages guide is static documentation.

The Express choice state accepts `message` or `message_id`. With a configured Graph secret, the message-ID branch reads the selected message, then qualifies the resulting text. Without the connector, it fails explicitly. Lambda starts a new AgentCore session for each qualification call. The case simulator instead takes `operation=demo_case` and reuses a single session. Read-only Graph intake is implemented. An Outlook sender, commercial identity verification and a shared cross-instance checkpoint backend are additional pilot work. [Workflow definition](../../infra/flow.tf) · [Worker](../../demo/worker.py) · [Runtime API](../../demo/runtime.py) · [Detailed setup](../exploitation/CONFIGURATION.md)

## Design for identity, tools and memory

A caller’s identity, the customer represented in an enquiry and the mailbox receiving a message can be three different principals. For the pilot, verify the authenticated operator, tenant, intended audience, role and case entitlement at every read or action. Link channels through a verified case binding. Require a second entitlement check before merging two cases. Version the case and compare expected revisions on updates. A shared email address alone cannot establish cross-channel identity.

Store event-specific facts and their source references in the case. A reusable preference needs a verified customer, scope, confirmation, origin and expiry. AgentCore Memory could extract episodes asynchronously. A revoked preference should become unreadable at once, followed by removal of source and derived records and a check for late extraction. Keep the current case usable while long-term memory is unavailable. [Memory design and tests](../conception/MEMOIRE.md)

If several agents need common tools, AgentCore Gateway could expose individual capabilities such as scoped inventory lookup. The server would bind the hotel and mailbox scope from authenticated context. Bedrock Guardrails could evaluate selected model content. Tool argument validation, effect deduplication and commercial authorisation remain explicit application controls. [Gateway, Guardrails and service boundaries](../conception/PLATEFORME.md)

## Evaluate a change to the instructions

```sh
./scripts/check
.venv/bin/python -m evals.run_inventory
.venv/bin/python -m evals.review_turn --case en-mixed-failure
.venv/bin/python -m evals.review_turn --case fr-handoff-ok
.venv/bin/python -m observability.capture
```

The inventory suite has twelve cases including insufficient capacity, an unsuitable layout, overlapping maintenance, a stale snapshot and a firm reservation request. The paired qualification suite has six labelled cases with eight evaluations per prompt after repeats. Use the same model, corpus and settings for baseline and candidate. Inspect schema validity, source-backed values, route and expected draft content for each repetition. A simulated model supports control-flow testing. A live-model assessment additionally requires an actual provider run.

The second graph checks annotated trajectories and causal links. It can detect an unsupported room claim, an irrelevant memory, the wrong language, a missing handoff or an unauthorised send. It returns findings and a proposed regression case. Incomplete evidence must stay outside the accuracy denominator. A person reviews changes to instructions or policy. For free-text quality, calibrate an independent judge against bilingual human labels and measure false passes before setting a release threshold. [Evaluation protocol](../evaluation/QUALITE.md) · [CI/CD and evaluator comparison](../exploitation/CI_CD.md) · [Coverage and reviewer](../evaluation/AMELIORATION.md)

| Measure | Numerator or calculation | Interpretation |
|---|---|---|
| Routing accuracy | Correct decisions divided by decisions with a reference | Separate hotel, central sales and human-review cases. |
| Grounded room claims | Room claims supported by a fresh lookup for the same query divided by verifiable claims | One unsupported booking commitment blocks promotion under the proposed critical-error policy. |
| P95 request latency | Sort completed root-span durations and take rank ceiling(0.95 × N) | Report the number of cases. Twelve local timings do not establish production P95. |
| Model usage and cost | Use reported input/output counts, model, region and applicable dated prices | Missing usage stays unknown. Include retries and service costs when reporting cost per completed task. |
| Human intervention | Distinct cases with an actual operator action divided by eligible cases | A route-to-sales decision alone cannot measure staff time or avoided workload. |

The offline capture writes `spans.jsonl` and `metrics.csv`. Use the native Langfuse dashboard to inspect model behaviour across traces. Trace `agent.request` to `inventory.search` and `policy.decide`. Model calls emit `bedrock.converse` or `anthropic.messages` where exercised. Langfuse can receive synthetic OTel traces and linked scores. On a configured AWS deployment, correlate AgentCore Observability sessions, traces and spans with the worker and workflow records. Keep message bodies and secrets out of telemetry. [Metric definitions](../observabilite/METRIQUES.md) · [Langfuse setup](../observabilite/LANGFUSE.md) · [AWS diagnostics](../observabilite/AWS.md)

## Promote, observe and recover

A pull request runs the offline checks and retains per-case results. The manual release workflow runs on the main branch. It gates the candidate on the paired real-provider evaluation, stages an immutable version, tests STAGING and promotes that version to LIVE. After promotion it exercises the runtime and the Express path. The release tooling can restore the prior endpoint version after a failed smoke test. Review the saved evidence for an actual deployment before making claims about its environment. In a pilot, pause automatic effects on a critical incident and reconcile any external sends separately after rollback. [Release workflow](../../.github/workflows/release.yml) · [Smoke test](../../scripts/smoke_flow.py)

## Practise the engineering discussion

| Interview question | Answer to rehearse |
|---|---|
| Where does a human wait? | LangGraph stores a case interrupt with its revision. An Express invocation can finish while the operator is thinking. A later event resumes the same case through the application. |
| What if the customer and representative act simultaneously? | Serialise updates per case or apply a conditional write on the expected revision. If the customer changed the case first, the operator sees an updated draft. Test both arrival orders. |
| How do you know the agent chose the correct room? | Show the inventory snapshot and the query, then check hotel scope, local time, effective capacity, equipment and conflicts. The final message must cite a room in that result. |
| Would ECS help? | Lambda handles short intake and adapter calls. ECS/Fargate is an option for a long-running worker requiring container-level control. Start from processing duration, concurrency, scaling and operating cost. |
| How do you use coding assistants? | Split work by interface, keep changes reviewable and run integration tests across those interfaces. Review permissions, revisions and side effects manually. Mention only practices and results you can demonstrate. |
| What outcome would justify expanding the pilot? | Compare time to the first useful reply, corrections and avoidable handovers for comparable hotel and central-sales cases. Review critical failures individually and verify that the improvement survives peak load. |
