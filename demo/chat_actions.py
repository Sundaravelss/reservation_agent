"""Shared request models and dossier operations for the browser and AgentCore."""
from hashlib import sha256
from pathlib import Path
import os
from typing import Literal

from fastapi import HTTPException
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from demo.local_flow import run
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
    revision: int = Field(ge=1, examples=[3], description="Révision affichée avec le brouillon en attente.")


class Approval(Decision):
    text: str | None = Field(default=None, min_length=1, max_length=8000,
                             description="Texte corrigé par le commercial. Omettre pour approuver le brouillon.")


class Timer(Decision):
    now: AwareDatetime = Field(examples=["2026-12-11T12:02:00+01:00"], description="Heure simulée avec fuseau, par exemple 2026-12-11T12:02:00+01:00.")


def apply(thread, action, *, default_db="reports/demo.sqlite", **payload):
    db = Path(os.environ.get("ACCOR_LOCAL_DB", default_db))
    try:
        if action == "status":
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
                        "offer_count": len(state.get("offers", [])), "outbox_count": len(state["mailbox"])})
                if span.get_span_context().is_valid:
                    state["trace_id"] = format(span.get_span_context().trace_id, "032x")
        selected = os.getenv("ENGINE", "simulation")
        return {**state, "engine": selected, "mode": state["mode"] or ("model" if selected == "concierge" else "offline"),
                "model": DEFAULT_ANTHROPIC_MODEL if selected in {"concierge", "anthropic"} else None}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
