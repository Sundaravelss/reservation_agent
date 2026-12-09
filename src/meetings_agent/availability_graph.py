"""Runnable LangGraph slice for structured room enquiries in the offline demo."""
from typing import TypedDict

from langgraph.graph import END, START, StateGraph

from .inventory import search_rooms
from .language import ambiguous_numeric_date
from .policy import decide
from .telemetry import operation, preview


class Enquiry(TypedDict, total=False):
    request: dict
    availability: dict
    outcome: dict


def build_availability_graph(*, allowed_hotels, clock, authorization, synthetic_calendar=False):
    """The host binds scope and workflow policy inputs independently of the query."""
    def needs_date(state):
        return authorization.get("date_ambiguous", False) or ambiguous_numeric_date(
            state["request"].get("query", {}).get("date"))

    def lookup(state):
        with operation("inventory.search") as span:
            query = state["request"]["query"]
            preview(span, "input", {k: query[k] for k in ("ville", "date", "debut", "fin", "effectif", "disposition") if k in query})
            result = search_rooms(state["request"]["query"], now=clock(), allowed_hotels=allowed_hotels, synthetic_calendar=synthetic_calendar)
            span.set_attribute("accor.inventory.status", result["status"])
            span.set_attribute("accor.inventory.matches", len(result["rooms"]))
            preview(span, "output", {"status": result["status"], "rooms": [room["name"] for room in result["rooms"]]})
            return {"availability": result}

    def route(state):
        with operation("policy.decide") as span:
            preview(span, "input", {"action": state["request"]["action"], "availability": state.get("availability", {}).get("status")})
            decision = decide(state["request"]["action"], availability=state.get("availability"),
                              now=clock(), **(authorization | {"date_ambiguous": needs_date(state)}))
            span.set_attribute("accor.route", decision["decision"])
            preview(span, "output", {"decision": decision["decision"], "reason": decision.get("reason")})
            return {"outcome": decision}

    graph = StateGraph(Enquiry)
    graph.add_node("consulter_inventaire", lookup)
    graph.add_node("appliquer_regles", route)
    graph.add_conditional_edges(
        START, lambda state: "appliquer_regles" if needs_date(state) else "consulter_inventaire",
        ["appliquer_regles", "consulter_inventaire"],
    )
    graph.add_edge("consulter_inventaire", "appliquer_regles")
    graph.add_edge("appliquer_regles", END)
    return graph.compile()
