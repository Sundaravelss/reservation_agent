"""Shared request models and dossier operations for the browser and AgentCore."""
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import os
import time
from typing import Literal
from zoneinfo import ZoneInfo

from botocore.exceptions import BotoCoreError, ClientError
from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from demo.concierge_model import ConciergeUnavailable
from demo.local_flow import run
from meetings_agent import email_delivery, guardrails, grounding, preferences
from meetings_agent.case_state import CaseForbidden, case_db
from meetings_agent.config import DEFAULT_ANTHROPIC_MODEL
from meetings_agent.telemetry import operation, preview


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class SuggestionSelection(Input):
    revision: int = Field(ge=0, strict=True)
    text: str = Field(min_length=1, max_length=8000)


class Message(Input):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "event_id": "courriel-1",
        "text": "Séminaire à Lyon le 18 mars 2027 de 9 h à midi en théâtre avec projection.",
        "language": "fr",
    }]})
    event_id: str = Field(min_length=1, max_length=160, description="Identifiant unique du courriel reçu.")
    text: str = Field(min_length=1, max_length=8000, description="Texte synthétique du client.")
    language: Literal["fr", "en"] | None = None
    suggestion: SuggestionSelection | None = None


class SuggestionRequest(Input):
    language: Literal["fr", "en"]


class Decision(Input):
    revision: int = Field(ge=1, strict=True, examples=[3], description="Révision affichée avec le brouillon en attente.")


class Approval(Decision):
    recipient: str | None = Field(default=None, min_length=3, max_length=254)
    confirm_send: bool = Field(default=False, strict=True)
    text: str | None = Field(default=None, min_length=1, max_length=8000,
                             description="Texte corrigé par le commercial. Omettre pour approuver le brouillon.")


class Timer(Decision):
    now: AwareDatetime = Field(examples=["2026-12-11T12:02:00+01:00"], description="Heure simulée avec fuseau, par exemple 2026-12-11T12:02:00+01:00.")


def apply(thread, action, *, default_db="reports/demo.sqlite", owner=None, **payload):
    if thread.startswith(preferences.PREFIX):
        raise HTTPException(422, "Invalid case identifier.")
    db = Path(os.environ.get("ACCOR_LOCAL_DB", default_db))
    if owner is not None and not os.getenv("ACCOR_CASE_TABLE"):
        raise HTTPException(503, "Hosted case storage is not configured.")
    session_id = "accor-" + sha256(thread.encode()).hexdigest()[:20]
    event_id = payload.get("event_id") or f"{action}-{payload.get('revision', '')}"
    correlation = sha256(f"{thread}:{event_id}".encode()).hexdigest()[:20]
    try:
        with operation("concierge.request", {"session.id": session_id, "accor.event_id": correlation,
                       "accor.action": action}) as span:
            with case_db(thread, db, owner=owner, write=action != "status",
                         optimistic=action == "suggestions") as (path, persist):
                # Hosted and loopback live chat use the venue calendar. The
                # scripted simulator and explicit replay clocks stay reproducible.
                if action == "send" and os.getenv("ENGINE") == "concierge" and "now" not in payload:
                    payload["now"] = datetime.now(ZoneInfo("Europe/Paris"))
                if owner and action == "send" and os.getenv("ENGINE") == "concierge":
                    payload["preferences"] = preferences.profile(owner, db)
                    payload["preference_stamp"] = time.time_ns()
                state = _apply(path, thread, action, persist, **payload)
            changes = state.pop("preference_updates", {})
            stamp = state.pop("preference_stamp", 0)
            if owner and action == "send" and changes and stamp:
                preferences.profile(owner, db, changes=changes, stamp=stamp)
            span.set_attribute("accor.revision", state["revision"])
            if span.get_span_context().is_valid and action != "status":
                state["trace_id"] = format(span.get_span_context().trace_id, "032x")
            return state
    except CaseForbidden:
        raise HTTPException(403, "This case belongs to a different session.") from None
    except (ClientError, BotoCoreError):
        raise HTTPException(503, "Case storage is temporarily unavailable. Refresh before retrying.") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


def _apply(db, thread, action, persist, **payload):
    destinations = email_delivery.recipients()
    recipient = payload.pop("recipient", None)
    confirm_send = payload.pop("confirm_send", False)
    if recipient is not None or confirm_send:
        if (action != "approve" or confirm_send is not True or recipient not in destinations
                or not payload.get("text")):
            raise HTTPException(409, "Confirm the reviewed reply and an allowed email recipient.")
    try:
        guardrail_config = guardrails.status()
        grounding_config = grounding.configuration_status()
        if action == "send" and not guardrails.allows(payload["text"], source="INPUT"):
            detail = ("Je n’ai pas pu traiter ce message. Pouvez-vous le reformuler dans le contexte de votre demande ?"
                      if payload.get("language") == "fr" else
                      "I couldn’t process this message. Could you rephrase it in the context of your enquiry?")
            raise HTTPException(403, detail)
        if action == "approve":
            # Unedited drafts may predate activation; recheck them before approval.
            candidate = payload.get("text")
            if candidate is None and guardrail_config["enabled"]:
                prior = run(db, thread, "status", include_messages=True)
                if prior["revision"] != payload["revision"]:
                    raise HTTPException(409, "This revision is no longer current.")
                candidate = prior["draft"]
            if candidate and not guardrails.allows(candidate, source="OUTPUT"):
                raise HTTPException(403, "The response did not pass moderation.")
        if confirm_send:
            previous = run(db, thread, "status", include_messages=True)
            if previous["revision"] != payload["revision"]:
                raise HTTPException(409, "This revision is no longer current.")
            if previous["status"] == "approved":
                if previous["draft"] != payload["text"]:
                    raise HTTPException(409, "This revision has a different approved reply.")
                # A previous approval may have omitted text to accept its unedited draft.
                # It is already frozen. Reuse it for an explicit later send.
                state = previous
            else:
                state = run(db, thread, "approve", include_messages=True, **payload)
            if state["status"] != "approved" or state["draft"] != payload["text"]:
                raise HTTPException(409, "An approved reply is required.")
            with operation("concierge.approval.persist", {"accor.revision": state["revision"]}):
                persist()  # Freeze and durably commit the reviewed revision before any external side effect.
            with operation("concierge.email_delivery", {"accor.revision": state["revision"]}) as span:
                delivery = email_delivery.submit(thread, state["revision"], recipient, state["draft"])
                span.set_attribute("accor.delivery_status", delivery["status"])
        elif action == "status":
            state = run(db, thread, action, include_messages=True, **payload)
        else:
            session_id = "accor-" + sha256(thread.encode()).hexdigest()[:20]
            with operation("concierge." + action, {"session.id": session_id,
                           "accor.workload": "live_chat", "langfuse.observation.type": "agent"}) as span:
                preview(span, "input", {"action": action, "language": payload.get("language"),
                                        "review_revision": payload.get("revision")})
                state = run(db, thread, action, include_messages=True, **payload)
                preview(span, "output", {"status": state["status"], "revision": state["revision"],
                        "awaiting_review": state["pending"], "review_team": state.get("review_team"),
                        "guardrail_scope": state.get("guardrail_scope"),
                        "moderation_status": state.get("moderation_status"),
                        "offer_count": len(state.get("offers", [])), "outbox_count": len(state["mailbox"])})
                if span.get_span_context().is_valid:
                    state["trace_id"] = format(span.get_span_context().trace_id, "032x")
        if not confirm_send:
            delivery = email_delivery.lookup(thread, state["revision"]) if destinations and state["status"] == "approved" else None
        state.update(email_enabled=bool(destinations), email_recipients=destinations, email_delivery=delivery)
        selected = os.getenv("ENGINE", "simulation")
        return {**state, "guardrails": guardrail_config, "grounding": grounding_config, "engine": selected, "mode": state["mode"] or ("model" if selected == "concierge" else "offline"),
                "model": DEFAULT_ANTHROPIC_MODEL if selected in {"concierge", "anthropic"} else None}
    except ConciergeUnavailable as exc:
        from meetings_agent.anthropic_messages import InvalidModelOutput
        if action == "send" and isinstance(exc.__cause__, InvalidModelOutput):
            raise HTTPException(503, "I couldn’t verify an answer to that message. You can edit it or send it again.",
                                headers={"X-Concierge-Error": "unverified_reply"}) from None
        raise HTTPException(503, "The concierge is temporarily unavailable.") from None
    except guardrails.GuardrailUnavailable:
        raise HTTPException(503, "Safety checks are temporarily unavailable. Please retry later.") from None
    except (ClientError, BotoCoreError):
        raise HTTPException(503, "Email delivery status is temporarily unavailable. Refresh before retrying.") from None
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
