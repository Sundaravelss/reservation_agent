"""Local-only operator console, using the same SQLite dossier as the walkthrough.

From project/accor: ENGINE=simulation .venv/bin/python -m demo.local_api
Open http://127.0.0.1:8081/ for chat or /docs for individual API operations.
ACCOR_LOCAL_DB overrides reports/demo.sqlite. Every outbound message is simulated.
"""
from pathlib import Path
import os
from typing import Annotated

from fastapi import FastAPI, Path as URLPath
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from demo.chat_actions import Approval, Decision, Message, SuggestionRequest, Timer, apply
from meetings_agent.config import DEFAULT_ANTHROPIC_MODEL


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
                 "Le chat en mode concierge utilise la date actuelle à Paris. "
                 "Le simulateur utilise le 9 décembre 2026 à 12 h 01."),
    version="1.0", redoc_url=None,
)

web = Path(__file__).with_name("web")
app.mount("/static", StaticFiles(directory=web), name="chat_assets")


@app.get("/", include_in_schema=False)
def chat():
    return FileResponse(web / "index.html")


@app.post("/cases/{thread}/messages", summary="Recevoir un courriel / Receive a message")
def receive(thread: Thread, message: Message):
    return apply(thread, "send", **message.model_dump())


@app.get("/cases/{thread}", summary="Consulter le dossier et les envois simulés")
def status(thread: Thread):
    return apply(thread, "status")


@app.post("/cases/{thread}/suggestions", summary="Get conversation suggestions from the agent")
def suggestions(thread: Thread, request: SuggestionRequest):
    return apply(thread, "suggestions", language=request.language)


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
