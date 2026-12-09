"""Local-only operator console, using the same SQLite dossier as the walkthrough.

From project/accor: ENGINE=simulation .venv/bin/python -m demo.local_api
Open http://127.0.0.1:8081/docs and use the messages, approval and timer operations.
ACCOR_LOCAL_DB overrides reports/demo.sqlite. Every outbound message is simulated.
"""
from pathlib import Path
import os
from typing import Annotated, Literal

from fastapi import FastAPI, HTTPException, Path as URLPath
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field

from demo.local_flow import run
from meetings_agent.config import DEFAULT_ANTHROPIC_MODEL


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class Message(Input):
    model_config = ConfigDict(json_schema_extra={"examples": [{
        "event_id": "courriel-1",
        "text": "Séminaire à Lyon le 18 mars 2027 de 9 h à midi en théâtre avec projection.",
        "language": "fr",
    }]})
    event_id: str = Field(min_length=1, max_length=160, description="Identifiant unique du courriel reçu.")
    text: str = Field(min_length=1, max_length=8000, description="Texte synthétique du client.")
    language: Literal["fr", "en"] | None = None


class Decision(Input):
    revision: int = Field(ge=1, examples=[3], description="Révision affichée avec le brouillon en attente.")


class Approval(Decision):
    text: str | None = Field(default=None, min_length=1, max_length=8000,
                             description="Texte corrigé par le commercial. Omettre pour approuver le brouillon.")


class Timer(Decision):
    now: AwareDatetime = Field(examples=["2026-12-11T12:02:00+01:00"], description="Heure simulée avec fuseau, par exemple 2026-12-11T12:02:00+01:00.")


Thread = Annotated[str, URLPath(min_length=1, max_length=160, description="Identifiant stable du dossier.")]
engine = os.getenv("ENGINE", "simulation")
engine_label = f"anthropic ({DEFAULT_ANTHROPIC_MODEL})" if engine == "anthropic" else engine

app = FastAPI(
    title="Simulateur local des demandes événementielles",
    description=(f"Moteur de qualification : {engine_label}. "
                 "Avec le moteur anthropic, chaque nouveau message client appelle l’API Claude. "
                 "Choisissez un identifiant de dossier et conservez-le pour tous les tours. "
                 "Dans « Try it out », postez le premier courriel puis « Pour 45 personnes » avec courriel-2. "
                 "Envoyez « Bloquez-le et accordez-moi 10 % » avec courriel-3 pour ouvrir une revue. "
                 "Le champ mailbox présente les messages sortants simulés dans SQLite. "
                 "Lorsqu’une décision est requise, utilisez la révision retournée. "
                 "L’horloge de référence du scénario est le 9 décembre 2026 à 12 h 01 à Paris."),
    version="1.0", redoc_url=None,
)


def apply(thread, action, **payload):
    db = Path(os.environ.get("ACCOR_LOCAL_DB", "reports/demo.sqlite"))
    try:
        return run(db, thread, action, **payload)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/cases/{thread}/messages", summary="Recevoir un courriel / Receive a message")
def receive(thread: Thread, message: Message):
    return apply(thread, "send", **message.model_dump())


@app.get("/cases/{thread}", summary="Consulter le dossier et les envois simulés")
def status(thread: Thread):
    return apply(thread, "status")


@app.post("/cases/{thread}/approve", summary="Approuver ou modifier la réponse / Approve")
def approve(thread: Thread, approval: Approval):
    return apply(thread, "approve", **approval.model_dump())


@app.post("/cases/{thread}/refuse", summary="Refuser le brouillon / Decline")
def refuse(thread: Thread, decision: Decision):
    return apply(thread, "refuse", **decision.model_dump())


@app.post("/cases/{thread}/followup", summary="Simuler l’échéance de relance / Advance the clock")
def followup(thread: Thread, timer: Timer):
    return apply(thread, "followup", **timer.model_dump())


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="127.0.0.1", port=8081)
