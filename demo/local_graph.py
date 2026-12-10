"""Persistent LangGraph case for model-led chat and the explicit offline simulator."""
from datetime import datetime
import os
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from demo import concierge_model
from demo.semantic_turn import guest_turn, saved_brief
from meetings_agent import guardrails
from meetings_agent.config import AUTH, CATALOGUE_PORTFOLIO


class Case(TypedDict, total=False):
    guest_reply: str
    effective_brief: dict
    semantic_brief: dict
    tool_results: dict
    ordered_options: list
    selected_option: dict | None
    offered_draft_action: str
    commercial_action: str
    preference_updates: dict
    case_preferences: dict
    event: dict
    revision: int
    language: str
    facts: dict
    availability: dict
    status: str
    draft: str
    kind: str
    concierge_context: dict
    offers: list[dict]
    selected_offer: dict | None
    history: list
    suggestions: list[str]
    suggestions_checked_at: str
    suggestions_language: str | None
    entry: str
    mode: str
    review_team: str
    booking_choice_pending: bool
    commercial_request: str
    discount_request: str
    unresolved_review: bool
    guardrail_scope: str
    moderation_status: str


def card_data(s):
    """Use one checkpointed enquiry for interpretation, replies and suggested next turns."""
    return {"context": s.get("concierge_context") or s.get("facts", {}),
            "offers": s.get("offers", []), "selected_offer": s.get("selected_offer"),
            "status": s.get("status", "empty"), "grounding": "" if s.get("status") == "refused" else s.get("draft", ""),
            "review_team": s.get("review_team"), "availability": s.get("availability", {}),
            "ordered_options": s.get("ordered_options", []), "selected_option": s.get("selected_option"),
            "preferences": s.get("case_preferences", {}), "effective_brief": s.get("effective_brief", {}),
            "suggested_guest_messages": s.get("suggestions", [])}


def build_case(saver, deliver):
    live = os.getenv("ENGINE") == "concierge"
    if live:
        def qualify(s):
            return guest_turn(s, CATALOGUE_PORTFOLIO)
    else:
        from demo import simulation_turn
        qualify = simulation_turn.simulate_turn

    def moderate(s):
        if guardrails.allows(s["draft"], source="OUTPUT"):
            if s.get("guest_reply"):
                if not guardrails.allows(s["guest_reply"], source="OUTPUT"):
                    return {"guest_reply": "", "moderation_status": "blocked"}
                deliver(s["revision"], "concierge", s["guest_reply"])
            return {"moderation_status": "allowed" if guardrails.status()["enabled"] else "not_configured"}
        return {"draft": ("I cannot share that response. Please rephrase your hotel enquiry."
                          if s["language"] == "en" else
                          "Je ne peux pas transmettre cette réponse. Veuillez reformuler votre demande hôtelière."),
                "suggestions": [], "status": "answered", "kind": "concierge", "guest_reply": "",
                "moderation_status": "blocked"}

    def review(s):
        response = interrupt({"revision": s["revision"], "draft": s["draft"], "kind": "commercial_review"})
        if response["action"] == "send":
            history = s.get("history", []) + [{"role": "user", "content": s["event"]["text"]}]
            if s.get("guest_reply"):
                history.append({"role": "assistant", "content": s["guest_reply"]})
            return {"history": history[-16:], "event": response["event"], "status": "new_message", "unresolved_review": True}
        if response["revision"] != s["revision"]:
            raise ValueError("La révision commerciale a changé.")
        if response["action"] == "approve":
            return {"status": "approved", "suggestions": [], "draft": response.get("text") or s["draft"], "unresolved_review": False}
        return {"status": "refused", "suggestions": [], "draft": "", "guest_reply": "",
                "commercial_action": "none", "unresolved_review": False}

    def dispatch(s):
        deliver(s["revision"], s["kind"], s["draft"])
        history = s.get("history", []) + [{"role": "user", "content": s["event"]["text"]},
                   {"role": "assistant", "content": s["draft"]}]
        return {"history": history[-16:], "guest_reply": ""}

    def suggest(s):
        language = s.get("suggestions_language") if s.get("entry") == "suggest" else s.get("language")
        language = language or "en"
        # Older checkpoints already have the guest's brief. Reprice that search
        # without rewriting its delivered response or creating a new guest turn.
        refreshed = {}
        context = s.get("concierge_context", {})
        facts = card_data(s)
        if not live and "offers" not in s and context.get("service") == "stay" and all(
                context.get(key) for key in ("city", "date", "guests", "nights")):
            as_of = datetime.fromisoformat(s["event"]["at"]).date()
            result = simulation_turn.concierge_answer("Show matching rooms", language, context, today=as_of)
            if result:
                refreshed = {"offers": result.get("offers", []), "concierge_context": result["context"]}
                facts.update(offers=refreshed["offers"], context=result["context"], grounding=result["reply"])
        suggestions = []
        if live and s.get("mode") != "offline" and s.get("moderation_status") != "blocked":
            try:
                suggestions = concierge_model.suggest(history=s.get("history", []), language=language,
                    facts=facts, capabilities=concierge_model.suggestion_capabilities(s.get("effective_brief", saved_brief(s)), language,
                        now=datetime.fromisoformat(s["suggestions_checked_at"]), portfolio=CATALOGUE_PORTFOLIO))
            except concierge_model.ConciergeUnavailable:
                pass
        suggestions = [item for item in suggestions if guardrails.allows(item, source="OUTPUT")]
        return {"offers": s.get("offers", []), **refreshed, "suggestions": suggestions,
                "suggestions_language": language, "entry": "message"}

    g = StateGraph(Case)
    for name, fn in (("qualify", qualify), ("moderate", moderate), ("review", review), ("dispatch", dispatch), ("suggest", suggest)):
        g.add_node(name, fn)
    g.add_conditional_edges(START, lambda s: "suggest" if s.get("entry") == "suggest" else "qualify",
                            ["suggest", "qualify"])
    if live:
        g.add_edge("qualify", "moderate")
    else:
        g.add_node("assess", simulation_turn.assess)
        g.add_node("compose", simulation_turn.compose)
        g.add_edge("qualify", "assess")
        g.add_edge("assess", "compose")
        g.add_edge("compose", "moderate")
    g.add_conditional_edges("moderate", lambda s: "review" if s["status"] == "awaiting_approval" else "dispatch",
                            ["review", "dispatch"])
    g.add_conditional_edges("review", lambda s: {"new_message": "qualify", "approved": "dispatch",
                                                 "refused": END}[s["status"]], ["qualify", "dispatch", END])
    # The optional suggestions are requested separately after the main answer.
    g.add_edge("dispatch", END)
    g.add_edge("suggest", END)
    return g.compile(checkpointer=saver)
