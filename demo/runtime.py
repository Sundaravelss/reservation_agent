import os
from datetime import datetime

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError

if __package__:
    from .agent import handle
else:
    from agent import handle  # AgentCore runs runtime.py as the archive entry point.
from meetings_agent.preferences import PREFIX as PREFERENCE_PREFIX
from meetings_agent.telemetry import configure_runtime_export, operation

configure_runtime_export()
app = FastAPI()


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, error: RequestValidationError):
    # FastAPI validation details can include user-supplied payload values.
    return JSONResponse(status_code=422, content={"detail": "Corps de requête invalide."})


@app.get("/ping")
def ping():
    return {"status": "Healthy"}


FIELDS = {"send": {"event_id", "text", "language", "now"},
          "approve": {"event_id", "revision", "text"}, "refuse": {"event_id", "revision"},
          "followup": {"revision", "now"}, "status": set()}


def demo_case(payload):
    if os.getenv("ENABLE_CASE_SIMULATOR") != "1":
        raise HTTPException(403, "Le simulateur est désactivé.")
    action, thread = payload.get("action"), payload.get("thread")
    invalid = HTTPException(422, "Paramètres de simulation invalides.")
    if not isinstance(action, str) or action not in FIELDS:
        raise invalid
    if not isinstance(thread, str) or not thread.strip() or len(thread) > 160 or thread.startswith(PREFERENCE_PREFIX):
        raise invalid
    data = {k: v for k, v in payload.items() if k not in {"operation", "thread", "action"}}
    if set(data) - FIELDS[action]:
        raise invalid
    for field, limit in (("text", 8000), ("event_id", 160)):
        if field in data or action == "send":
            value = data.get(field)
            if not isinstance(value, str) or not value.strip() or len(value) > limit:
                raise invalid
    if "language" in data and data["language"] not in ("fr", "en"):
        raise invalid
    if "revision" in data or action in ("approve", "refuse"):
        if type(data.get("revision")) is not int or data["revision"] < 1:
            raise invalid
    if action == "followup" and not {"now", "revision"} <= data.keys():
        raise invalid
    if "now" in data:
        try:
            data["now"] = datetime.fromisoformat(data["now"])
            if data["now"].utcoffset() is None:
                raise ValueError()
        except (ValueError, TypeError):
            raise invalid from None

    from demo.local_flow import run

    db = os.getenv("ACCOR_LOCAL_DB", "/tmp/accor-agentcore-demo.sqlite")
    with operation("agent.request", {"accor.workload": "demo_case"}) as span:
        try:
            result = run(db, thread, action, **data)
        except ValueError as exc:
            # Stable, generic response; exception text may contain an event identifier.
            if str(exc).startswith(("Cette révision", "Relance périmée", "Aucune révision", "Identifiant d’événement",
                                    "Reprendre d’abord", "Un événement est en cours", "Le contenu de cet envoi")):
                raise HTTPException(409, "Cette action est en conflit avec l’état du dossier.") from None
            raise HTTPException(502, "Le traitement de la simulation a échoué.") from None
        span.set_attribute("accor.route", result["status"])
        return result


def web_chat(payload):
    if os.getenv("ENGINE") != "concierge":
        raise HTTPException(403, "Le concierge est désactivé sur cet endpoint.")

    from demo.chat_actions import Approval, Decision, Input, Message, SuggestionRequest, Timer, apply

    models = {"send": Message, "suggestions": SuggestionRequest, "approve": Approval,
              "refuse": Decision, "followup": Timer, "status": Input}
    action, thread = payload.get("action"), payload.get("thread")
    if (not isinstance(action, str) or action not in models or not isinstance(thread, str)
            or not thread.strip() or len(thread) > 160):
        raise HTTPException(422, "Action ou dossier invalide.")
    owner = payload.get("owner")
    if owner is not None and (not isinstance(owner, str) or not 1 <= len(owner) <= 100):
        raise HTTPException(422, "Session invalide.")
    data = {k: v for k, v in payload.items() if k not in {"operation", "thread", "action", "owner"}}
    try:
        request = models[action].model_validate(data)
    except ValidationError:
        raise HTTPException(422, "Corps de requête invalide.") from None
    return apply(thread, action, default_db="/tmp/accor-agentcore-chat.sqlite", owner=owner, **request.model_dump())


@app.post("/invocations")
def invoke(payload: dict):
    if payload.get("operation") == "web_chat":
        try:
            return web_chat(payload)
        except HTTPException as error:
            # AgentCore wraps non-2xx runtime errors. Preserve the browser's conflict/validation status.
            info = {"status": error.status_code, "detail": error.detail}
            if (error.headers or {}).get("X-Concierge-Error") == "unverified_reply":
                info["reason"] = "unverified_reply"
            return {"error": info}
    if payload.get("operation") == "demo_case":
        return demo_case(payload)
    if "operation" in payload:
        raise HTTPException(422, "Opération inconnue.")
    message = payload.get("message")
    if not isinstance(message, str) or not message.strip() or len(message) > 8000:
        raise HTTPException(422, "Message invalide.")
    if os.getenv("ENGINE") == "concierge":
        raise HTTPException(422, "For this chat runtime, use the web_chat operation and include the case and action.")
    with operation("agent.request", {"accor.workload": "qualification"}) as span:
        result = handle(payload)
        span.set_attribute("accor.route", result["route"])
        span.set_attribute("accor.engine", result["engine"])
        return result


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080)
