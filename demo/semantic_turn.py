"""Model-directed guest turns. All tool execution and commercial effects stay in the host."""
from datetime import datetime

from demo import concierge_planner, concierge_tools
from meetings_agent.commercial_draft import booking_email


FACT_KEYS = {"date": "date", "guests": "effectif", "layout": "disposition",
             "start": "debut", "end": "fin", "equipment": "equipements"}


def saved_brief(state):
    if "semantic_brief" in state:
        return state["semantic_brief"]
    # Typed facts in checkpoints created before the semantic planner was installed.
    ctx = state.get("concierge_context", {})
    facts = state.get("facts", {})
    brief = {key: facts[field] for key, field in FACT_KEYS.items() if field in facts}
    for key in ("service", "guests", "date", "departure", "nights", "time", "budget_eur",
                "occupancy", "group", "reference", "change"):
        if key in ctx:
            brief[key] = ctx[key]
    city = ctx.get("city") or facts.get("ville")
    cities = ctx.get("compare") or facts.get("comparison_cities") or ([city] if city else [])
    if cities:
        brief["cities"] = cities
    brief.update({k: v for k, v in ctx.get("requirements", {}).items()
                  if k in {"meeting", "dining", "room_count", "layout", "equipment", "singles", "doubles"}})
    return brief


def guest_turn(state, portfolio):
    event = state["event"]
    now = datetime.fromisoformat(event["at"])
    message = event["text"]
    lang = event.get("language") or state.get("language") or "en"
    history = state.get("history", [])
    previous = saved_brief(state)
    prior_results = state.get("tool_results", {})
    previous_options = state.get("ordered_options", state.get("offers") or state.get("availability", {}).get("rooms", []))
    held = bool(state.get("unresolved_review"))
    pending = {"last_reply": None if state.get("status") == "refused" else state.get("guest_reply") or state.get("draft"), "status": state.get("status"), "review_pending": held,
               "offered_draft_action": state.get("offered_draft_action"),
               "action": state.get("commercial_action") or "none", "options": previous_options,
               "selected_option": state.get("selected_option"), "offers": state.get("offers", []),
               "suggested_guest_messages": state.get("suggestions", []),
               "selected_suggestion": event.get("selected_suggestion")}
    if held:
        pending["review_draft"] = state.get("draft")
    preferences = event.get("preferences", state.get("case_preferences", {}))
    plan = concierge_planner.plan_turn(message, history=history, brief=previous, language=lang,
                                       today=now.date().isoformat(), preferences=preferences, pending=pending)
    brief = plan["brief"]
    lang = event.get("language") or plan["language"]
    plan = dict(plan, language=lang, pending={key: pending[key] for key in ("review_pending", "review_draft", "action") if key in pending})
    action = plan["action"]
    tools = list(plan["tools"])
    commercial = plan["intent"] == "commercial" and action != "none"
    effective = plan.get("tool_brief", brief)
    results = {}
    for name in tools:
        for attempt in range(3):
            try:
                results[name] = concierge_tools.run_tool(name, effective, now=now, allowed_hotels=portfolio)
                break
            except (TimeoutError, ConnectionError):
                if attempt == 2:
                    results[name] = {"status": "unavailable", "options": [], "source": name}
    unchanged = previous == brief and effective == state.get("effective_brief", previous)
    current = prior_results if unchanged and not tools and not commercial else results
    options = [opt for result in current.values() for opt in result["options"] if "id" in opt]
    prior_selection = state.get("selected_option") if unchanged else None
    position = plan.get("selection")
    if position is not None:
        prior_selection = previous_options[position - 1] if 1 <= position <= len(previous_options) else None
    selected = next((opt for opt in options if prior_selection and opt["id"] == prior_selection.get("id")), None)
    # Only current, date-specific matches can support a booking draft.
    bookable = [option for name, result in results.items() if name.startswith("search_")
                for option in result["options"]]
    if commercial and prior_selection and "group_facilities" in prior_selection:
        property_id = concierge_tools.option_property_id(prior_selection)
        matches = [option for option in bookable if property_id and concierge_tools.option_property_id(option) == property_id]
        selected = matches[0] if len(matches) == 1 else None
    if commercial and action == "book" and selected not in bookable:
        selected = bookable[0] if not position and not prior_selection and len(bookable) == 1 else None
    meeting = current.get("search_meetings", {})
    offers = current.get("search_stays", {}).get("options", [])
    availability = {"rooms": meeting["options"], "city_results": meeting.get("city_results", {}),
                    "status": meeting["status"]} if meeting else {}
    if selected and selected in availability.get("rooms", []):
        availability["selected_room"] = selected
    facts = {field: brief[key] for key, field in FACT_KEYS.items() if key in brief}
    cities = brief.get("cities", [])
    if cities:
        facts.update(ville=cities[0], comparison_cities=cities)
    requirements = {k: brief[k] for k in ("room_count", "occupancy", "meeting", "dining", "equipment", "layout") if k in brief}
    ctx = dict(brief, requirements=requirements)
    if len(cities) == 1:
        ctx["city"] = cities[0]
    updates = plan.get("preference_updates", {})
    case_preferences = {**preferences, **updates}
    turn = dict(revision=event["revision"], language=lang, mode="model", suggestions=[], suggestions_language=None,
                preference_updates=updates, case_preferences={k: v for k, v in case_preferences.items() if v is not None},
                semantic_brief=brief, effective_brief=effective, tool_results=current, ordered_options=options, selected_option=selected,
                facts=facts, concierge_context=ctx, availability=availability, offers=offers,
                selected_offer=selected if selected in offers else None,
                offered_draft_action="none", commercial_action=action, commercial_request=message if commercial else "",
                discount_request=(f"{brief['discount_percent']:g}%" if action == "discount" and brief.get("discount_percent") is not None else ""),
                guest_reply="", moderation_status="pending", guardrail_scope="off_topic" if plan["intent"] == "off_topic" else "in_scope",
                review_team="commercial",
                kind="concierge", unresolved_review=False, booking_choice_pending=False)
    if held and plan.get("review") != "replace" and plan.get("review") != "withdraw":
        # A question during commercial review gets its own guest-facing answer.
        # The approval button must still refer to the exact pending email.
        guest_reply = concierge_planner.write_reply(message, history=history, plan=plan, results=current,
                                                     today=now.date().isoformat(), preferences=preferences)
        return dict(turn, status="awaiting_approval", kind="approved", draft=state["draft"], guest_reply=guest_reply,
                    commercial_action=state.get("commercial_action"), review_team=state.get("review_team") or "commercial")
    needs_selection = commercial and action == "book" and not selected
    if commercial and position and not selected:
        needs_selection = True
    missing_commercial_detail = None
    if commercial and action in {"modify", "cancel"} and not brief.get("reference"):
        missing_commercial_detail = "reference"
    elif action == "modify" and not brief.get("change"):
        missing_commercial_detail = "change"
    lookup = results.get("lookup_reservation", {})
    record = lookup.get("reservation") or {}
    existing_action = commercial and action in {"cancel", "modify"}
    if existing_action and brief.get("reference"):
        if lookup.get("status") != "ok":
            missing_commercial_detail = "Verify the supplied reference or ask how to contact the property."
        elif lookup.get("field_conflicts"):
            missing_commercial_detail = "Clarify the difference between the supplied and recorded booking details."
        elif record.get("status") == "cancelled":
            missing_commercial_detail = "Explain the existing cancelled status and ask what the organiser needs next."
    if commercial and not needs_selection and not missing_commercial_detail:
        return dict(turn, draft=booking_email({**turn, "event": event, "existing_reservation": record if existing_action else {}}), status="awaiting_approval", kind="approved")
    if needs_selection or missing_commercial_detail:
        plan["required_clarification"] = missing_commercial_detail or "Select a current matching option or clarify the missing search details."
    response = concierge_planner.write_reply(message, history=history, plan=plan, results=current,
                                            today=now.date().isoformat(), preferences=preferences, include_options=True)
    by_id = {option["id"]: option for option in options}
    shown = [by_id[key] for key in response["option_ids"]]
    if offers:
        # Keep numbered lodging cards in the same order as the written comparison.
        turn["offers"] = [option for option in shown if option in offers] + [o for o in offers if o not in shown]
        shown.extend(o for o in turn["offers"] if o not in shown)
    if shown or tools or not unchanged:
        turn["ordered_options"] = shown
    else:
        turn["ordered_options"] = previous_options
    reply = response["text"]
    needs_details = needs_selection or missing_commercial_detail or plan["intent"] == "clarify" or any(
        item["status"] == "needs_details" for item in results.values())
    status = "answered"
    if needs_details:
        status = "awaiting_details"
    elif options and plan["intent"] not in {"off_topic", "acknowledge"}:
        status = "indicative_sent"
    return dict(turn, draft=reply, offered_draft_action=response.get("offered_draft_action", "none"), status=status)
