# AWS demo — revised implementation proposal (review before coding)

**Routing decision confirmed.** This supersedes the proposed implementation sequence in the original handoff, not the running architecture. No runtime or deployment change is authorized by this review.

## Why change the demo?

The mission asks for LangGraph on AgentCore, Step Functions/Lambda orchestration and Microsoft Graph integration. It does not require putting interactive chat behind an email backlog, a shared FIFO queue, or a fixed concurrency of two. Demonstrate the same conversational agent for both channels and Express orchestration for Outlook; use different ingress semantics where they benefit the user.

## Evidence from the checkout

- Browser calls AgentCore directly via web_proxy.invoke_case; Outlook currently uses a standard SQS queue and invokes the same path after downloading mail. Express currently performs separate one-off qualification.
- local_flow.run holds an exclusive file lock throughout graph execution, including model calls. AgentCore stores SQLite in /tmp. Neither guarantees durable multi-session recovery.
- local_graph runs interpret → assess → compose → moderate → dispatch → suggest on ordinary non-review turns. Suggest may call the model twice and moderate every suggestion. Compose can also retry. Thus optional suggestions delay the actual answer.
- anthropic_messages constructs a new HTTPS connection and fetches the secret on each call when configured. The prompts contain repeated static rules, up to 16 history messages and structured facts. Measure bytes, input/output tokens and per-call duration before truncating context.
- Browser already generates event IDs and persists outgoing messages in sessionStorage. Extend rather than replace this mechanism.
- Existing login cookie signs an expiry, not a distinct browser principal. Shared credentials alone do not establish case ownership. Preserve the Gateway guest/reviewer permissions and response filtering when routing changes.
- Recorded candidate conversation report: 22 turns, zero reported failures, median 7.228 s, nearest-rank p95 12.187 s, max 24.289 s. Earlier full report: 4 failures in 22 turns. These are historical conversation evaluation timings, not deployed browser latency or evidence that today's checkout passes live tests.
- Current offline suite: 218 passed, 5 subtests passed, one localhost telemetry test unable to bind under the sandbox. Retest in a permitted environment.

## Recommended architecture

- Chat: authenticated Lambda → shared conversational handler on AgentCore → persist result → response. Existing pending indicator and retry identity stay. Do not place chat in the Outlook backlog by default.
- Outlook: validated Graph webhook → SQS FIFO → EventBridge Pipes → synchronous Express → shared AgentCore handler → persist result for the authorised hotelier. Challenge remains synchronous. Keep one-off qualification contract compatible.
- Durable per-case state, event identity and versioned result are required independently of queue choice. Use a durable LangGraph-compatible checkpoint mechanism preserving interrupts and resume semantics; verify feasibility before selecting a storage adapter. Keep existing delivery ledger separate. Do not simply serialize the visible UI response and treat it as the checkpoint.
- Preserve review policy and existing authorised send controls; no automatic external mail. Do not allow guest callers to read internal drafts or act as reviewers via the orchestration worker.

- For a burst of 10,000 chat sends, enforce measured per-user and shared model capacity at admission. Return 429 with retry guidance on saturation. Separate the simulated chat burst from the asynchronous email backlog test and verify session isolation and bounded retries.

## Release packaging decision — Amazon ECR

The target release uses private ECR images for the AgentCore conversational runtime and the web Lambda. Build separate images for their respective runtime contracts and CPU architecture, tag with the source commit, and record and deploy each image by digest. The existing ZIP/S3 path is the migration baseline. AWS resources that still use the bucket must be inventoried before any retirement.

In CI, build and test each image, push to a same-region repository and verify pull permissions and the deployed digests. Update the AgentCore deployment to use its container configuration. Create a replacement image-based web Lambda alongside the ZIP function, preserve the current demo URL until cutover is coordinated, and smoke-test its authenticated URL, Graph callback and agent invocation. If the Function URL changes, update the demo link and Graph subscription, validate delivery and retain the prior function and runtime for rollback. Test a rollback before retiring the legacy release path. Capture the two digests and the verified endpoint in the release evidence.

## Implementation gates

1. **Measure baseline and stabilize the current demo.** Freeze a candidate revision without overwriting concurrent edits. Add timing around browser, Lambda, Express, runtime startup, each model invocation, guardrail, checkpoint and payload serialization. Record model token counts, payload bytes, cold/warm timings, and correctness per turn. Run current tests and qualification/conversation gates.
2. **Optimize critical path first.** Move suggestion generation after the main reply; initially invoke the existing suggestions endpoint only on demand and when the current revision/language still matches. Ensure it cannot hold a shared lock or mutate a newer case. Test failed or stale suggestions do not delay or alter the answer. Cache provider credentials with bounded TTL and refresh on rotation/auth failure; reuse connections safely. Remove redundant prompt/history fields only after checking memory/correction cases. Keep typed extraction and grounded response checks; do not merge dependent calls or disable moderation just to improve p95. Consider deterministic existing clarification wording for unambiguous missing fields only after bilingual acceptance evals.
3. **Make state durable and isolate cases.** Prove restart/resume (including pending human review), conditional per-case writes and completed-event replay before replacing SQLite in cloud runtime. Use event ID plus payload fingerprint, expected revision and recoverable claims. No global lock across independent cases. Persist results before acknowledging processing. Crash between agent and persistence must not create a duplicate logical turn/delivery; repeated provider calls across crashes may remain possible and must be measured, not promised away.
4. **Route Outlook through Express and preserve direct chat.** Use a minimal claim/resolve/run/save boundary appropriate to durable checkpoint semantics. Carry opaque IDs and compact input/result references, not full histories or raw email in logs. Keep guest and reviewer authorization enforced at the actual handler. Check Express execution status rather than HTTP success alone. Bound retries and align timeouts; retry a transient read/save without unnecessarily rerunning the model. Avoid holding Express open for human review.
5. **Outlook ordering.** Resolve immutable message identity and conversation mapping once; basic notifications carry message references rather than conversation IDs. If FIFO is needed, stage notifications durably and resolve conversation before assigning the per-case group; do not do slow Graph lookup before acknowledging webhook acceptance. FIFO ordering begins at enqueue, not necessarily at sender chronology. Keep sequence/reconciliation policy explicit. Terminal failures produce observable status and do not silently let dependent corrections overtake an unresolved event.
6. **Deploy only after acceptance.** Verify packaging, infra ownership/IAM, rollback revision, live mailbox subscription and runtime identity. Test real browser and authorised Outlook with synthetic messages and sending disabled. Update bilingual diagrams only to reflect the deployed path, not aspirational design.

## ECR migration (required by the latest handoff)

Containerize the actual deployment, not just the architecture diagram. ECR makes the runtime environment reproducible and the deployed artifact identifiable by immutable digest; it is not in the per-turn inference path and is not an automatic latency optimization.

1. Inspect and preserve the locked Python dependencies and ARM64 architecture in scripts/package_runtime.sh and scripts/package_web.sh. Build two distinct single-platform Linux ARM64 images: AgentCore Python 3.12 with runtime.py, /ping and /invocations on port 8080; web Lambda Python 3.13 with web_proxy.handler, static assets and Graph intake. Reuse locked dependencies; no secrets in layers. Test imports, health, request contracts and image startup locally.
2. Provision private ECR repositories in Stockholm via Terraform/bootstrap; scope image publishing and pulls with IAM, enable scanning and immutable release tags, retain the rollback digests. Publish by commit and record image digests. Use CI-built images, not locally built untracked artifacts.
3. Replace AgentCore code_configuration/S3 artifact references with container_configuration in infra/main.tf and infra/chat.tf. Update both release_runtime.py and release_chat.py to deploy the verified image reference, retaining existing staged qualification, promotion and rollback checks. Verify whether the service/provider supports changing artifact types in place before committing a migration; if not, create a parallel runtime and switch only after tests.
4. Lambda cannot change ZIP/Image package type in place. Create a parallel image-based web function (PackageType Image, Code.ImageUri, no ZIP Runtime/Handler properties), preserving auth secret references, permissions and environment. Verify its new Function URL, browser authentication, isolated cases, and webhook validation. Migrate Graph subscription and demo link deliberately, keep the old function/URL and queue available until reconciled. Do not drop accepted email events during the transition.
5. Update CI, infrastructure, release and chat workflows and tests that assume runtime.zip or web.zip. Keep the small worker Lambda ZIP initially because the updated handoff requires two images; containerize it later only if needed. Keep S3 for Terraform state and any remaining deployment archives; do not delete versioned rollback artifacts.
6. Record deployed image digests, runtime endpoint versions, Lambda configuration, release commit and rollback target. Compare image cold/warm startup and end-to-end latency with the ZIP baseline. Update bilingual diagrams after verification: ECR stores deployment images; S3 remains labeled only for actual residual uses.

AWS references: [Lambda deployment package restriction](https://docs.aws.amazon.com/lambda/latest/dg/configuration-function-zip.html), [AgentCore HTTP contract](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/runtime-http-protocol-contract.html), [Pipes error handling](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-pipes-error-troubleshooting.html).

## Additional acceptance requirements for the updated handoff

- Pipes uses synchronous Express, batch size one and the old queue remains independently drained. Inject a terminal workflow failure and confirm real SQS redelivery/DLQ behavior before relying on managed retries.
- Prove Bob/Paris/50 and Alex/Rome/80 overlap and retain independent follow-up memory even when completion order reverses. Use distinct authenticated principals and test cross-case denial.
- Show approved current-revision mail submission exactly once to an explicitly authorized test recipient; stale or declined revisions send nothing. Keep sending disabled outside that controlled test.
- Validate CloudWatch, AgentCore observability and Langfuse correlated redacted traces, including exporter outage without blocking the response.
- Separate 10,000 chat offered/admitted/throttled requests from 10,000 queued email events in stub load tests. Control model capacity at the shared invocation boundary, not by assuming Pipes has a two-slot limit.

## Latency and quality gates (proposed, confirm after baseline)

- Measure receipt separately from first validated answer and final UI display; a fast acknowledgement is not a fast answer. Report median, p95, maximum, sample size, cost and model call count.
- Aim for no more than one extraction and one composition model call on the ordinary path; optional suggestions outside the answer critical path. Retain bounded correction attempts when required for safety/correctness.
- Provisional targets: warm single-user median ≤5 s, p95 ≤10 s (subject to actual provider latency); orchestration overhead p95 ≤0.5 s excluding model work; asynchronous receipt ≤1 s warm if used. Do not claim targets achieved without measurement.
- Compare identical cases and model settings, with warm/cold and concurrency 1, 2, 4, 6. Tune capacity from measured latency and quotas rather than fixed two. At two slots and nine simultaneous 7.2 s turns, a rough idealized last completion is 36 s even before orchestration overhead.
- Run offline deterministic and repeated live qualification/conversation gates. Require no known correctness regressions, no lost accepted events, no duplicate logical turn or external delivery, no stale approval, and no cross-session case exposure. Include provider outage/fallback, refresh during processing, duplicate notification, same-case correction, restart during review, and mixed workload backlog.
- Report simulated 10,000-event capacity separately from live tests. Never spend on 10,000 live model requests for the demonstration.
- If deployed chat or Outlook cannot be verified, label the channel unverified and do not describe it as operational in the public guides.

## Approval point

Recommend implementing the baseline/critical-path improvements first, then durable state, bounded direct chat admission and the Outlook-only queued Express path. No additional queue, WebSocket, streaming protocol, provisioned capacity or model substitution until the measurements justify it.
