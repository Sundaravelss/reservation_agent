# Meetings & Events Concierge

A bilingual LangGraph agent for hotel meeting enquiries. It asks an organiser for missing details, checks which rooms fit, and gives an indicative answer in French or English. Organisers can compare venues and indicative room-hire prices in chat. A request to book, hold a room, negotiate a rate or obtain a formal quote goes to sales with an editable email draft.

An independent engineering prototype for the Accor Meetings & Events use case. The local demo uses fictional hotel inventory and a simulated mailbox.

[Lire en français](docs/README.fr.md) · [Interactive engineering guide](https://sundaravelss.github.io/reservation_agent/) · [AWS architecture](https://sundaravelss.github.io/reservation_agent/#aws-architecture) · [CI results](https://github.com/Sundaravelss/reservation_agent/actions/workflows/ci.yml)

![The concierge finds Salon Confluence for 45 guests in Lyon and holds a Lyon–Paris group quote for central sales approval](docs/assets/concierge-demo.png)

*Local simulation. Meeting-room photograph by Rose Abrams, cropped for the interface.* [Original photograph](https://commons.wikimedia.org/wiki/File:Rustic_conference_room.jpg) · [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)

## Run the demo

[Open the hosted chat in AWS](https://cld2k57mxeif6m5omeyrhjiede0pkvxi.lambda-url.eu-north-1.on.aws/). Use the shared demo login. The web server signs each request to the dedicated AgentCore chat runtime in Stockholm. With a Microsoft 365 sender configured, a reviewer can choose an allowed recipient, review the exact reply, and confirm the email. Approval alone keeps the reply in the demo. [Hosted chat deployment and access](infra/chat-web/README.md)

From a fresh checkout, use Python 3.12 and `uv`. The launcher installs the locked dependencies on first use. Simulation runs without provider credentials.

```sh
git clone https://github.com/Sundaravelss/reservation_agent.git
cd reservation_agent
ENGINE=simulation ./scripts/chat
```

Open [the local chat](http://127.0.0.1:8095/). Keep the same conversation for all three messages. The French walkthrough uses the same inventory and decisions. [Déroulé en français](docs/simulation/DEMONSTRATION.md)

| Send this as the organiser | What to look for |
| --- | --- |
| “We need a meeting room in Lyon on 18 March 2027 from 09:00 to 12:00, in theatre layout with a projector.” | The agent asks how many people will attend. |
| “There will be 45 participants.” | It names Salon Confluence and qualifies the availability. The organiser can continue without sales approval. |
| “Could you compare Lyon and Paris and prepare a group quote for the same meeting?” | The case pauses for central sales. Edit and approve the draft or decline it. Only approval adds the commercial reply to the simulated outbox. |

The concierge can also compare group stays by room occupancy and answer dining or spa enquiries from its catalogue. To try the model-backed chat, set `ANTHROPIC_API_KEY` in the local, Git-ignored `.env` and run `./scripts/chat`. This mode sends conversation context to Anthropic. Model selection lives in [project configuration](src/meetings_agent/config.py).

Each structured model call allows three total attempts by default. Set `ACCOR_MODEL_MAX_ATTEMPTS` to `1`, `2`, or `3` to change the limit. The default alternate is `claude-haiku-5-5`. It runs on the final attempt, or immediately if the primary model is unavailable (HTTP 404). Set `ACCOR_FALLBACK_MODEL` to another model enabled in the same workspace to override it, or to `none` to disable switching. An explicitly empty environment value also disables switching locally. Both settings can be supplied as environment variables locally or repository variables for the hosted chat release. Retries cover transient provider errors and unusable structured output. An explicit provider refusal or an authentication error ends the call. These settings apply to model inference only.

In model-backed chat, LangGraph gives the planner the latest message, recent conversation, saved event brief, displayed options and pending commercial draft. The planner selects read-only catalogue tools and records evidenced changes. The reply writer uses the resulting facts. An authenticated browser principal can explicitly remember or forget language, layout, occupancy and comparison preferences across its chats. A new login creates a new principal in this demo. Commercial approval applies to the displayed revision. If both models fail to produce a validated answer, the guest can retry the same message. The scripted offline simulator is a separate entry path.

For a first-turn lookup in the live demo, try “Could you check my booking DEMO-1042?” The fictional record is a four-guest stay at Hôtel des Ateliers in Paris. “Please cancel my Lyon booking DEMO-1042” exercises a city conflict and should prompt clarification. “Can you check booking DEMO-99999?” exercises an unverified reference. All three are read-only until an explicit, verified commercial request reaches review. The catalogue also includes a provisional hold (DEMO-520) and an already cancelled stay (DEMO-600).

To exercise the real-model comparison and consent scenarios with synthetic messages and a configured provider key, run `.venv/bin/python -m evals.semantic_gate` from the repository root.

## Architecture and delivery status

| Path | What the repository provides |
| --- | --- |
| Local multi-turn chat | FastAPI serves the browser interface. LangGraph checkpoints each case in SQLite and resumes the reviewed revision. Replaying a completed approval produces one simulated reply. An eligible unanswered case can receive one reminder after 48 simulated hours. |
| AWS qualification | Terraform defines a short Step Functions Express workflow in Stockholm. A Lambda accepts text or optionally reads an Outlook message through Microsoft Graph, then invokes the AgentCore `LIVE` endpoint. The runtime returns extracted facts, a route and a draft. The stack supports direct Claude inference or Bedrock Converse. [Deployment runbook](infra/README.md) · [Infrastructure runs](https://github.com/Sundaravelss/reservation_agent/actions/workflows/infrastructure.yml) |
| Outlook approvals and follow-up | The hosted chat can send an approved message to a configured recipient through Microsoft Graph. The local demo checks whether a reminder is due after 48 hours. Scheduled follow-up on AWS requires an EventBridge Scheduler integration. [Outlook and follow-up](https://sundaravelss.github.io/reservation_agent/#aws-pilot) |

[![AWS qualification architecture in Stockholm, showing Express, Lambda, AgentCore, model providers and the optional Graph reader](docs/architecture/aws-en.svg)](https://sundaravelss.github.io/reservation_agent/#aws-architecture)

## Evaluate a change

```sh
./scripts/check
ENGINE=simulation .venv/bin/python -m demo.scenario --approve
.venv/bin/python -m evals.review_turn --case en-mixed-failure
```

- **Commercial scenarios.** Replay priced comparisons, booking proposals, exceptions, and the approval boundary with `.venv/bin/python -m pytest -q tests/regression/test_commercial_scenarios.py`. Each scenario specifies what the guest should see and when the case should pause. [Evaluation dataset](evals/commercial_scenarios.json)
- **Behaviour.** Pytest covers inventory constraints, language changes, stale approvals, duplicate events and follow-up eligibility. The scripted scenario takes a Lyon enquiry through central sales approval. [Contract tests](tests/contract/) · [Inventory cases](evals/inventory_cases.json)
- **Prompt regression.** The release workflow compares a candidate prompt with a frozen baseline on the same labelled cases. It checks the source evidence, route and draft before staging a runtime version. [Evaluation gate](evals/qualification_gate.py) · [Release workflow](.github/workflows/release.yml)
- **Feedback and traces.** A second LangGraph agent inspects redacted traces for tool order, memory use and sales handoff. Its output proposes a change and a regression case for human review. OpenTelemetry captures execution spans. Langfuse provides a native dashboard for behaviour and scores, while AgentCore Observability supports runtime diagnosis when configured. [Reviewer](src/meetings_agent/reviewer.py) · [Langfuse dashboard setup](docs/observabilite/LANGFUSE.md) · [AWS tracing](docs/observabilite/AWS.md)

## Explore the repository

| Area | Start here |
| --- | --- |
| Conversation, decisions and inventory | [Case graph](demo/local_graph.py) · [Commercial policy](src/meetings_agent/policy.py) · [Hotel fixtures](src/meetings_agent/data/) |
| API and connectors | [Local case API](demo/local_api.py) · [AgentCore entry point](demo/runtime.py) · [Microsoft Graph reader](demo/worker.py) |
| Evaluations and operations | [Evaluation datasets](evals/) · [Metrics catalogue](observability/metrics_catalog.csv) · [CI and release workflows](.github/workflows/) |
| Setup and interview preparation | [English handbook](docs/preparation/ENGINEERING-GUIDE.en.md) · [Manuel français](docs/preparation/ENGINEERING-GUIDE.fr.md) |
