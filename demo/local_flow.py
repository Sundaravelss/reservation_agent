"""Run a persistent local LangGraph case. Every outbound message is simulated."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
import fcntl
import re
import json
from pathlib import Path
import sqlite3

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.types import Command

from demo.local_graph import AUTH, build_case
from meetings_agent.policy import decide

DEMO_CLOCK = datetime.fromisoformat("2026-12-09T12:01:00+01:00")


def suggestion_label(text):
    return re.sub(r"\s+", " ", re.sub(r"&(?:amp;)?(?:#x20|#32|nbsp);", " ", text, flags=re.I)).strip()


def run(db, thread, action, *, event_id=None, text=None, language=None, revision=None, now=None, suggestion=None,
        include_messages=False, preferences=None, preference_stamp=0):
    """Single-machine demo, with local operator access and one writer across processes."""
    path = Path(db)
    if not thread or not isinstance(thread, str) or len(thread) > 160:
        raise ValueError("Identifiant de dossier invalide.")
    if action not in {"send", "approve", "refuse", "followup", "status", "suggestions"}:
        raise ValueError("Action inconnue.")
    if language not in (None, "en", "fr"):
        raise ValueError("Sélectionnez le français ou l’anglais.")
    if action == "send" and (not isinstance(text, str) or not text.strip() or len(text) > 8000 or not event_id):
        raise ValueError("Fournissez un identifiant et un message de 1 à 8 000 caractères.")
    if action == "approve" and text is not None and (
        not isinstance(text, str) or not text.strip() or len(text) > 8000
    ):
        raise ValueError("Le texte approuvé doit contenir de 1 à 8 000 caractères.")
    now = now or DEMO_CLOCK
    if isinstance(now, str):
        now = datetime.fromisoformat(now)
    if now.utcoffset() is None:
        raise ValueError("Le fuseau de l’horloge est obligatoire.")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_name(path.name + ".lock").open("a") as lock, closing(
        sqlite3.connect(path, check_same_thread=False)
    ) as conn, closing(sqlite3.connect(path, check_same_thread=False)) as checkpoints:
        fcntl.flock(lock, fcntl.LOCK_EX)
        conn.executescript("""
            CREATE TABLE IF NOT EXISTS demo_events (
                thread TEXT, event TEXT, payload TEXT NOT NULL, revision INTEGER NOT NULL,
                recorded_at TEXT NOT NULL, done INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(thread,event));
            CREATE TABLE IF NOT EXISTS demo_outbox (
                thread TEXT, revision INTEGER, kind TEXT, text TEXT NOT NULL,
                UNIQUE(thread,revision,kind));
        """)

        def deliver(rev, kind, body):
            with conn:
                conn.execute("INSERT INTO demo_outbox VALUES (?,?,?,?) ON CONFLICT DO NOTHING",
                             (thread, rev, kind, body))
                existing = conn.execute("SELECT text FROM demo_outbox WHERE thread=? AND revision=? AND kind=?",
                                        (thread, rev, kind)).fetchone()
                if existing[0] != body:
                    raise ValueError("Le contenu de cet envoi a déjà été figé.")

        graph = build_case(SqliteSaver(checkpoints), deliver)
        config = {"configurable": {"thread_id": thread}}

        def view():
            snapshot = graph.get_state(config)
            s = snapshot.values
            mail = conn.execute("SELECT revision,kind,text FROM demo_outbox WHERE thread=? ORDER BY rowid", (thread,))
            result = {"thread": thread, "revision": s.get("revision", 0), "status": s.get("status", "empty"),
                      "facts": s.get("facts", {}), "availability": s.get("availability", {}),
                      "pending": bool(snapshot.interrupts), "draft": s.get("draft", ""),
                      "language": s.get("language"), "mailbox": [dict(zip(("revision", "kind", "text"), m)) for m in mail]}
            if include_messages:
                if action == "send" and s.get("event", {}).get("id") == event_id:
                    result["preference_updates"] = s.get("preference_updates", {})
                    result["preference_stamp"] = s["event"].get("preference_stamp", 0)
                result["review_team"] = s.get("review_team") if snapshot.interrupts else None
                result["offers"] = s.get("offers", [])
                result["selected_offer"] = s.get("selected_offer")
                result["suggestions"] = [] if snapshot.interrupts or not s.get("suggestions_checked_at") else [suggestion_label(item) for item in s.get("suggestions", [])]
                result["suggestions_language"] = s.get("suggestions_language") if s.get("suggestions_checked_at") else None
                result["mode"] = s.get("mode")
                result["guardrail_scope"] = s.get("guardrail_scope", "in_scope")
                result["moderation_status"] = s.get("moderation_status", "not_checked")
                result["concierge_context"] = s.get("concierge_context", {})
                events = conn.execute("SELECT event,revision,payload FROM demo_events "
                                      "WHERE thread=? AND done=1 ORDER BY revision,rowid", (thread,))
                result["messages"] = []
                for recorded_id, revision, payload in events:
                    recorded_action, text = json.loads(payload)[:2]
                    if recorded_action == "send":
                        result["messages"].append({"event_id": recorded_id, "revision": revision, "text": text})
            return result

        if action == "status":
            return view()
        snap = graph.get_state(config)
        state = snap.values
        current = state.get("revision", 0)

        if action == "suggestions":
            lang = language or state.get("language") or "en"
            # Preserve interruptions and unfinished writes; suggestions never resume a review.
            if not snap.next and (state.get("suggestions_language") != lang or not state.get("suggestions_checked_at")):
                graph.invoke({"entry": "suggest", "suggestions_language": lang, "suggestions_checked_at": now.isoformat()}, config)
            return view()

        if action == "followup":
            if conn.execute("SELECT 1 FROM demo_events WHERE thread=? AND done=0", (thread,)).fetchone():
                raise ValueError("Un événement est en cours de traitement.")
            if revision is not None and revision != current:
                raise ValueError("Relance périmée.")
            if state.get("status") in {"awaiting_details", "indicative_sent"}:
                prior = conn.execute("SELECT 1 FROM demo_outbox WHERE thread=? AND revision=? AND kind='reminder'",
                                     (thread, current)).fetchone()
                last = datetime.fromisoformat(state["event"]["at"])
                result = decide("relancer", **AUTH, language={"explicit": state["language"]},
                                reminder_due=now >= last + timedelta(hours=48), reminders=int(bool(prior)))
                if result["decision"] == "automatique":
                    deliver(current, "reminder", result["text"])
            return view()

        if action in {"approve", "refuse"}:
            if type(revision) is not int or revision != current:
                raise ValueError("Cette révision n’est plus celle du dossier.")
            event_id = event_id or f"{action}-{revision}"
        fields = [action, text, language, revision]
        if suggestion is not None:
            fields.append(suggestion)
        payload = json.dumps(fields, ensure_ascii=False)
        row = conn.execute("SELECT payload,revision,recorded_at,done FROM demo_events WHERE thread=? AND event=?",
                           (thread, event_id)).fetchone()
        if row and row[0] != payload:
            raise ValueError("Identifiant d’événement déjà utilisé pour un autre contenu.")
        if row and row[3]:
            return view()
        pending = conn.execute("SELECT event FROM demo_events WHERE thread=? AND done=0", (thread,)).fetchone()
        if pending and pending[0] != event_id:
            raise ValueError(f"Reprendre d’abord l’événement {pending[0]}.")
        if action in {"approve", "refuse"} and not snap.interrupts and not row:
            raise ValueError("Aucune révision en attente de validation.")
        if not row and suggestion is not None:
            choices = [suggestion_label(item) for item in state.get("suggestions", [])]
            if (action != "send" or snap.interrupts or not state.get("suggestions_checked_at") or suggestion.get("revision") != current
                    or suggestion.get("text") not in choices or text != suggestion["text"]):
                raise ValueError("This suggestion has changed. Refresh the enquiry and choose again.")
        if not row:
            target = current + 1 if action == "send" else current
            at = now.isoformat()
            with conn:
                conn.execute("INSERT INTO demo_events VALUES (?,?,?,?,?,0)", (thread, event_id, payload, target, at))
        else:
            _, target, at, _ = row
        event = {"id": event_id, "text": text, "language": language, "revision": target, "at": at}
        if preferences is not None:
            event.update(preferences=preferences, preference_stamp=preference_stamp)
        if suggestion is not None:
            event["selected_suggestion"] = suggestion["text"]
        # A previous process may have stopped after a checkpoint or a simulated delivery.
        in_progress = state.get("event", {}).get("id") == event_id if action == "send" else (
            not snap.interrupts and state.get("status") in {"approved", "refused"})
        if row and in_progress:
            if snap.next and not snap.interrupts:
                graph.invoke(None, config)
        elif action == "send" and not snap.interrupts:
            graph.invoke({"event": event}, config)
        else:
            graph.invoke(Command(resume={"action": action, "revision": revision, "event": event, "text": text}), config)
        with conn:
            conn.execute("UPDATE demo_events SET done=1 WHERE thread=? AND event=?", (thread, event_id))
        return view()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--thread", required=True)
    actions = parser.add_subparsers(dest="action", required=True)
    send = actions.add_parser("send")
    send.add_argument("--id", dest="event_id", required=True)
    send.add_argument("--text", required=True)
    send.add_argument("--language", choices=["fr", "en"])
    for kind in ("approve", "refuse"):
        review = actions.add_parser(kind)
        review.add_argument("--revision", type=int, required=True)
        if kind == "approve":
            review.add_argument("--text", help="Texte commercial relu pour cette révision.")
    followup = actions.add_parser("followup")
    followup.add_argument("--at", dest="now", type=datetime.fromisoformat, required=True)
    followup.add_argument("--revision", type=int)
    actions.add_parser("status")
    args = vars(parser.parse_args())
    try:
        result = run(**args)
    except ValueError as exc:
        parser.exit(2, f"{exc}\n")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
