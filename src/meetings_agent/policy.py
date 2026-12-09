"""Deterministic sandbox policy. Returns a decision and, for automation, exact copy."""
from datetime import timedelta, datetime

from .language import COPY, LABELS, reply_language


def decide(action, *, recipient_ok, current_revision, active, automation_enabled,
           conflict=False, sensitive=False, missing=(), availability=None,
           now=None, reminder_due=False, reminders=0, language=None, date_ambiguous=False):
    """The workflow supplies trusted policy inputs; the LLM cannot grant permission."""
    if not active or not recipient_ok or not current_revision:
        return {"decision": "bloquer", "reason": "dossier_ou_destinataire_ineligible"}
    if not automation_enabled or conflict or sensitive:
        return {"decision": "commercial", "reason": "revue_requise"}
    if action == "relancer" and (not reminder_due or reminders):
        return {"decision": "bloquer", "reason": "relance_ineligible"}
    lang, reason = reply_language(**(language or {}))
    if reason:
        return {"decision": "commercial", "reason": reason}
    copy = COPY[lang]
    if date_ambiguous and action in {"clarifier", "disponibilite"}:
        return {"decision": "automatique", "text": copy["date_ambigue"]}
    if action == "clarifier":
        labels = LABELS[lang]
        if missing and all(key in labels for key in missing):
            fields = ", ".join(labels[key] for key in dict.fromkeys(missing))
            return {"decision": "automatique", "text": copy["clarifier"].format(fields=fields)}
    if action == "disponibilite" and availability and availability.get("status") == "disponible":
        if now and timedelta(0) <= now - datetime.fromisoformat(availability["observed_at"]) <= timedelta(minutes=5):
            rooms = ", ".join(r["name"] for r in availability["rooms"])
            if rooms:
                return {"decision": "automatique", "text": copy["disponibilite"].format(rooms=rooms)}
    if action == "relancer":
        return {"decision": "automatique", "text": copy["relancer"]}
    return {"decision": "commercial", "reason": "action_a_examiner"}
