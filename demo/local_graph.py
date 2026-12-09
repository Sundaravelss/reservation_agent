"""One local meetings case with typed state, real inventory and a commercial interrupt."""
from datetime import date, datetime, timedelta
import os
import re
from typing import TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from demo import agent, concierge_model
from meetings_agent.commercial_draft import booking_email
from meetings_agent.concierge import answer as concierge_answer, MONTHS as CONCIERGE_MONTHS, dates_in
from meetings_agent.inventory import search_rooms
from meetings_agent import guardrails
from meetings_agent.property_directory import find_property
from meetings_agent.availability_graph import build_availability_graph
from meetings_agent.language import LABELS, ambiguous_numeric_date
from meetings_agent.policy import decide

AUTH = dict(active=True, current_revision=True, automation_enabled=True, recipient_ok=True)
MONTHS = (
    "janvier january", "février february", "mars march", "avril april", "mai may",
    "juin june", "juillet july", "août august", "septembre september", "octobre october",
    "novembre november", "décembre december",
)
MONTH_NUM = {word: i for i, names in enumerate(MONTHS, 1) for word in names.split()}
MONTH_PATTERN = "|".join(MONTH_NUM | CONCIERGE_MONTHS)
RISK = re.compile(r"réserv|\bbook(?:ing)?\b|\breserv|remise|discount|négoci|negotiat|devis|quote|confirm|prix|price|tarif|acompte|deposit|annul|cancel|bloqu|\bblocage\b|\boption\b|\bblock\b|\bhold\b", re.I)


# Accept short standalone answers to qualification questions; unknown vocabulary
# in an out-of-scope turn goes to review instead of reusing a previous result.
FRAGMENT_WORDS = set("""
bonjour hello thanks thank you merci reply in english french réponds répondre répondez en anglais français oui yes pour for nous serons sommes il y aura à au de du la le les
en finalement plutôt correction corrigez rectification instead actually
please change to now it there will be we are expect expecting total personnes personne participant participants
invités invité attendees attendee guests guest people pax on from until between and at the sur avec with
horaires heures heure h noon midi théâtre theatre theater classroom classe disposition layout u shape shaped
projection projector visio video conferencing lyon paris lille nice bordeaux marseille strasbourg toulouse ou et mars le prochain next
""".split()) | set(MONTH_NUM | CONCIERGE_MONTHS)


def is_fact_fragment(text, changes):
    words = re.findall(r"[^\W\d_]+", text.casefold())
    return bool(changes and len(words) <= 35 and set(words) <= FRAGMENT_WORDS)


def missing_details(facts):
    missing = [key for key in ("ville", "date", "effectif", "disposition") if not facts.get(key)]
    if not (facts.get("debut") and facts.get("fin")):
        missing.append("horaires")
    return missing


class Case(TypedDict, total=False):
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
    suggestions_language: str | None
    entry: str
    mode: str
    review_team: str
    commercial_request: str
    discount_request: str
    unresolved_review: bool
    guardrail_scope: str
    moderation_status: str


def normalize(text, extracted, old):
    """Merge explicit supported facts. An omitted or unparseable date cannot reuse an old date."""
    facts = old.copy()
    if extracted.get("ville"):
        facts["ville"] = extracted["ville"]
    city = re.search(r"\b(Lyon|Paris|Lille|Nice|Bordeaux|Marseille|Strasbourg|Toulouse)\b", text, re.I)
    if city and not extracted.get("ville"):
        facts["ville"] = city[0].title()
    size = re.search(r"\b(\d+)\s+(?:personnes?|participants?|invités?|people|attendees?|guests?)\b", text, re.I)
    if size:
        facts["effectif"] = int(size[1])
    raw = re.search(r"\b\d{1,2}([/.-])\d{1,2}\1(?:\d{4}|\d{2})\b", text)
    iso = re.search(r"\b\d{4}-\d{2}-\d{2}\b", text)
    dm = re.search(rf"\b(\d{{1,2}})\s+({MONTH_PATTERN})\s+(\d{{4}})\b", text, re.I)
    md = re.search(rf"\b({MONTH_PATTERN})\s+(\d{{1,2}})(?:st|nd|rd|th)?[,]?\s+(\d{{4}})\b", text, re.I)
    if raw or iso or dm or md or extracted.get("date") or re.search(rf"\b({MONTH_PATTERN})\b", text, re.I):
        facts.pop("date", None)
        try:
            if iso:
                facts["date"] = date.fromisoformat(iso[0]).isoformat()
            elif dm or md:
                m = dm or md
                day, month = (m[1], m[2]) if dm else (m[2], m[1])
                facts["date"] = date(int(m[3]), (MONTH_NUM | CONCIERGE_MONTHS)[month.lower()], int(day)).isoformat()
            elif raw and not ambiguous_numeric_date(raw[0]):
                a, b, year = map(int, re.split(r"[/.-]", raw[0]))
                month, day = (b, a) if a > 12 else (a, b)
                facts["date"] = date(year, month, day).isoformat()
        except ValueError:
            pass
    time_text = re.sub(r"\b(midi|noon)\b", "12:00", text, flags=re.I)
    times = re.findall(r"\b(\d{1,2})(?::([0-5]\d)|\s*h\s*([0-5]\d)?)(?!\d)", time_text, re.I)
    if times:
        facts.pop("debut", None)
        facts.pop("fin", None)
        if len(times) == 2:
            slots = [f"{int(h):02d}:{a or b or '00'}" for h, a, b in times]
            if slots[0] < slots[1] < "24:00":
                facts["debut"], facts["fin"] = slots
    layout = re.search(r"\b(th[ée][aâ]tre|theater|classroom|classe|en u|u-shape[d]?)\b", text, re.I)
    if layout:
        key = layout[0].lower()
        facts["disposition"] = "classe" if key.startswith("class") else "u" if "u" in key else "theatre"
    for word, tag in (("projection|projector", "projection"), ("visio|video conferencing", "visio")):
        if re.search(word, text, re.I):
            facts["equipements"] = sorted(set(facts.get("equipements", [])) | {tag})
    return facts


def card_data(s):
    """Use one checkpointed enquiry for interpretation, replies and suggested next turns."""
    return {"context": s.get("concierge_context") or s.get("facts", {}),
            "offers": s.get("offers", []), "selected_offer": s.get("selected_offer"),
            "status": s.get("status", "empty"), "grounding": s.get("draft", ""),
            "review_team": s.get("review_team"), "availability": s.get("availability", {}),
            "suggested_guest_messages": s.get("suggestions", [])}


def build_case(saver, deliver):
    def qualify(s):
        event, text = s["event"], s["event"]["text"]
        engine = os.getenv("ENGINE", "simulation")
        original = text
        french = re.search(r"\b(je|nous|vous|bonjour|salut|pour|une|deux|quels?|quelle|chambre|séjour|réunion|séminaire|combien|voudrais|souhaite|demain|réserver|avec|personnes)\b|[àçœ]", original, re.I)
        english = re.search(r"\b(I|my|can|what|do|is|need|please|for|in|tonight|night|hello|hi|meeting|seminar|attendees|guests)\b", original, re.I)
        detected = "fr" if french else "en" if english else None
        lang = event["language"] or detected or s.get("language") or "en"
        if re.search(r"reply in english|répond(?:re|ez) en anglais", original, re.I):
            lang = "en"
        elif re.search(r"reply in french|répond(?:re|ez) en français", original, re.I):
            lang = "fr"
        mode = "model" if engine == "concierge" else "offline"
        now = datetime.fromisoformat(event["at"]).date()
        normalized = None
        if mode == "model":
            try:
                interpretation = concierge_model.interpret(
                    text, history=s.get("history", []), language=lang,
                    facts={**card_data(s), "selected_suggestion": event.get("selected_suggestion")}, today=now.isoformat())
                if isinstance(interpretation, dict):
                    text, normalized = interpretation["query"], interpretation["updates"]
                else:
                    text = interpretation
            except concierge_model.ConciergeUnavailable:
                mode = "offline"
        turn = {"review_team": "hotel", "revision": event["revision"], "language": lang, "mode": mode,
                "availability": {}, "offers": [], "selected_offer": None, "kind": "", "draft": "", "guardrail_scope": "in_scope", "moderation_status": "pending",
                "suggestions": [], "suggestions_language": None}
        context = s.get("concierge_context", {})
        previous_draft = s.get("draft", "")
        affirmative = re.fullmatch(r"(?:yes|yeah|yep|sure|ok(?:ay)?|oui|d’accord|d'accord)[.! ]*", original.strip(), re.I)
        legacy_handoff = previous_draft in concierge_model.HANDOFF.values() or previous_draft.endswith((
            "Would you like help preparing the details?", "Souhaitez-vous préparer les détails ensemble ?"))
        commitment = re.search(
            r"\b(?:book it|book (?:the|this|that|my|our)|please book|go ahead and book|reserve (?:it|the)|"
            r"confirm with the hotel|réservez|veuillez réserver|discount|remise|réduction)\b", original, re.I)
        if re.search(r"\b(?:do not|don't|don’t|how (?:can|do) I) book\b|sans réserver", original, re.I):
            commitment = None
        prior_request = s.get("commercial_request", "") if s.get("unresolved_review") else ""
        turn["commercial_request"] = original if commitment else prior_request
        turn["discount_request"] = s.get("discount_request", "") if s.get("unresolved_review") else ""
        if re.search(r"discount|remise|réduction", original, re.I):
            rate = re.search(r"\b\d+(?:[.,]\d+)?\s*%", original)
            turn["discount_request"] = rate[0] if rate else ("à étudier" if lang == "fr" else "for consideration")
        if affirmative and (s.get("unresolved_review") or legacy_handoff):
            if legacy_handoff:
                turn["commercial_request"] = prior_request or ("Préparer la demande" if lang == "fr" else "Prepare the booking enquiry")
            return {**turn, "review_team": s.get("review_team", "hotel"), "status": "awaiting_approval",
                    "kind": "approved", "offers": s.get("offers", []), "availability": s.get("availability", {}),
                    "selected_offer": s.get("selected_offer"), "draft": previous_draft}
        if (normalized or {}).get("scope") == "off_topic":
            redirect = ("I can help with hotel stays, dining, spa services, meetings and events. What would you like to arrange?"
                        if lang == "en" else
                        "Je peux vous aider pour un séjour, un restaurant, un spa, une réunion ou un événement. Que souhaitez-vous organiser ?")
            return {**turn, "guardrail_scope": "off_topic", "facts": s.get("facts", {}),
                    "concierge_context": context, "availability": s.get("availability", {}),
                    "offers": s.get("offers", []), "selected_offer": s.get("selected_offer"),
                    "status": "awaiting_approval" if s.get("unresolved_review") else "answered",
                    "kind": "concierge", "draft": redirect}
        # Keep a meeting-room follow-up on the meeting workflow. A new named
        # service (for example dinner after a meeting) can still switch topics.
        # A suggestion was generated against this precise card, and its revision
        # was validated before the turn. Apply its wording to the saved group
        # enquiry, so model paraphrasing cannot silently replace the party or dates.
        query = original if event.get("selected_suggestion") and s.get("offers") else text
        if normalized is None and context.get("asked") == "date" and dates_in(original, now):
            query = original
        date_reference = re.search(r"\b(?:date[s]?|dates?)\b", original, re.I) and re.search(
            r"\b(?:gave|given|sent|previous|already|above|donne|donné|envoyé|précédent|déjà)\b", original, re.I)
        memory_question = re.search(r"\b(?:memory|remember|mémoire|souviens|souvenez)\b", original, re.I)
        if date_reference:
            # A reference to supplied facts is not a new booking instruction.
            query = original
        if normalized is None and (date_reference or memory_question) and context.get("asked") == "date" and not dates_in(original, now):
            for message in reversed(s.get("history", [])):
                if message["role"] != "user":
                    continue
                prior_dates = dates_in(message["content"], now)
                if prior_dates:
                    query = " to ".join(d.isoformat() for d in prior_dates)
                    break
        if memory_question and not context.get("date") and ((normalized or {}).get("date_status") == "set"
                or query != original and dates_in(query, now)):
            recovered = concierge_answer(query, lang, context, today=now, normalized=normalized)
            if recovered:
                context = recovered["context"]
                s = dict(s, offers=recovered.get("offers", []), status=recovered["status"])
        if memory_question and not dates_in(original, now) and not RISK.search(original):
            # A meta-question is not a new search. Preserve the card and let the model explain it.
            draft = ("I remember the details in this conversation." if lang == "en"
                     else "Je conserve les informations de cette conversation.")
            if context.get("date"):
                draft += (f" Your saved arrival date is {context['date']}." if lang == "en"
                          else f" Votre date d’arrivée enregistrée est le {context['date']}.")
            elif context.get("asked") == "date":
                draft += (" I have not yet validated the dates you supplied." if lang == "en"
                          else " Je n’ai pas encore validé les dates que vous avez indiquées.")
            if context.get("city") and context.get("guests"):
                draft += (f" I have saved {context['guests']} guests in {context['city']}." if lang == "en"
                          else f" J’ai enregistré {context['guests']} personnes à {context['city']}.")
            return {**turn, "facts": s.get("facts", {}), "concierge_context": context,
                    "offers": s.get("offers", []), "selected_offer": s.get("selected_offer"),
                    "status": "awaiting_approval" if s.get("unresolved_review") else s.get("status", "answered"),
                    "kind": "concierge", "draft": draft}
        if property_ref := find_property(original):
            draft = (f"Official Accor property {property_ref['id']}: {property_ref['url']}. "
                     "Live availability, rates and capacity are not connected." if lang == "en" else
                     f"Établissement Accor {property_ref['id']} : {property_ref['url']}. "
                     "Les disponibilités, tarifs et capacités réels ne sont pas connectés.")
            return {**turn, "facts": s.get("facts", {}), "concierge_context": context,
                    "offers": s.get("offers", []), "selected_offer": s.get("selected_offer"),
                    "status": "awaiting_approval" if s.get("unresolved_review") or RISK.search(original) else "answered",
                    "kind": "concierge", "draft": draft}
        service = concierge_answer(query, lang, context, today=now, guest_text=original, normalized=normalized)
        meeting_followup = (s.get("facts") and not context and
                            not re.search(r"bedroom|guest room|overnight|stay|night|chambre|nuit|dinner|dîner|spa|table", original, re.I)
                            and RISK.search(original))
        if service and not meeting_followup:
            direct_action = re.search(
                r"\b(book it|reserve it|go ahead and book|book (?:me|us|that|the)|reserve (?:me|us|that|the)|"
                r"réservez|confirmez la réservation|je confirme|annulez)\b", original, re.I)
            held = (s.get("unresolved_review") or commitment or service["status"] == "awaiting_approval"
                    or direct_action and service["context"].get("offered")
                    and service["status"] != "awaiting_details")
            status = "awaiting_approval" if held else service["status"]
            offers = service.get("offers", [])
            # FAQ and intake follow-ups can keep the card when its search constraints still match.
            if "offers" not in service and all(context.get(k) == service["context"].get(k)
                    for k in ("service", "city", "date", "nights", "guests", "budget_eur", "occupancy")):
                offers = s.get("offers", [])
            selected = s.get("selected_offer") if s.get("selected_offer") in offers else None
            if re.search(r"\b(choose|select|prefer|go with|pick|book|reserve|focus on|let.s take|"
                         r"je prends|choisi[rs]|préfère|réserver|retenir)\b", original, re.I):
                # Resolve a choice against the options the guest actually saw,
                # before a fresh search can reorder or remove any cards.
                previous_offers = s.get("offers", [])
                named = [o for o in previous_offers if o["hotel"].casefold() in original.casefold()]
                for position, pattern in enumerate((r"first|premi[èe]re?", r"second|deuxième", r"third|troisième"), 1):
                    if re.search(rf"\b(?:{pattern})\s+(?:hotel|hôtel|offer|option|one|offre)\b|"
                                 rf"\b(?:option|offre)\s*#?{position}\b", original, re.I):
                        named = previous_offers[position-1:position]
                        break
                if len(named) > 1:
                    if re.search(r"single|individuel", original, re.I):
                        named = [o for o in named if o.get("occupancy") == "single"]
                    elif re.search(r"double|shared|twin|partag", original, re.I):
                        named = [o for o in named if o.get("occupancy") == "double"]
                if len(named) == 1 and named[0] in offers:
                    selected = named[0]
            if held and not turn["commercial_request"] and service["context"].get("service") not in {"modify", "cancel"} and (direct_action or service["status"] == "awaiting_approval"):
                turn["commercial_request"] = original
            return {**turn, "offers": offers, "selected_offer": selected,
                    "facts": {}, "concierge_context": service["context"],
                    "status": status, "kind": "approved" if held else "concierge",
                    "draft": service["reply"]}
        if commitment and context and not service:
            return {**turn, "kind": "approved", "status": "awaiting_approval", "offers": s.get("offers", []),
                    "selected_offer": s.get("selected_offer"), "draft": ""}
        previous = s.get("facts", {})
        extracted = (agent.simulate(text) if engine == "concierge"
                     else agent.handle({"message": text})["facts"])
        count_reply = (s.get("status") == "awaiting_details" and missing_details(previous)[:1] == ["effectif"]
                       and re.fullmatch(r"[0-9]{1,6}", text.strip()))
        interpreted = normalize(text, extracted, previous)
        # A new turn must establish its own relation to the case. Inherited facts
        # can complete a valid fragment but cannot turn unrelated mail into a lookup.
        updates = normalize(text, extracted, {})
        if normalized is not None:
            # Core meeting fields come from the typed tool, not query reparsing.
            # Equipment extraction remains a separate legacy field until migrated.
            interpreted = dict(previous)
            updates = {k: v for k, v in updates.items() if k == "equipements"}
            if "equipements" in updates:
                interpreted["equipements"] = sorted(set(previous.get("equipements", [])) | set(updates["equipements"]))
            for target, key in (("ville", "city"), ("effectif", "guests"), ("debut", "start"), ("fin", "end"), ("disposition", "layout")):
                if key in normalized:
                    interpreted[target] = updates[target] = normalized[key]
                elif key in normalized.get("invalid_fields", []):
                    interpreted.pop(target, None)
            if normalized.get("date_status") == "set":
                interpreted["date"] = updates["date"] = normalized["date"]
            elif normalized.get("date_status") == "uncertain":
                interpreted.pop("date", None)
                updates.pop("date", None)
        if count_reply and normalized is None:
            updates["effectif"] = interpreted["effectif"] = int(text)
        changes = any(previous.get(k) != v for k, v in updates.items())
        domain = re.search(r"\b(séminaire|réunion|conférence|événement|congrès|salle|meeting|seminar|conference|event)\b", text, re.I)
        clarification_fragment = is_fact_fragment(text, changes)
        off_topic = extracted["hors_sujet"] and not domain and not clarification_fragment
        multi_site = extracted["multi"] or agent.simulate(original)["multi"]
        if multi_site or (s.get("unresolved_review") and s.get("review_team") == "central"):
            turn["review_team"] = "central"
        sensitive = s.get("unresolved_review") or multi_site or RISK.search(text) or RISK.search(original)
        if off_topic and mode == "model" and not sensitive:
            return {**turn, "facts": previous, "concierge_context": context, "status": "answered",
                    "kind": "concierge", "draft": ""}
        if (commitment or s.get("unresolved_review")) and interpreted == previous:
            turn["availability"] = s.get("availability", {})
        return {**turn, "facts": interpreted, "concierge_context": {},
                "status": "needs_review" if (sensitive or interpreted.get("effectif") == 0
                      or off_topic) else "qualified"}

    def assess(s):
        lang, facts = s["language"], s["facts"]
        now = datetime.fromisoformat(s["event"]["at"])
        if s["kind"]:
            return {}
        if s["status"] == "qualified":
            # Tool fields are individually typed, but the complete interval must
            # be valid before it reaches the inventory service.
            if facts.get("debut") and facts.get("fin") and not facts["debut"] < facts["fin"]:
                facts = {k: v for k, v in facts.items() if k not in {"debut", "fin"}}
            if facts.get("date") and date.fromisoformat(facts["date"]) < now.date():
                facts = {k: v for k, v in facts.items() if k != "date"}
            missing = missing_details(facts)
            if missing:
                field = missing[0]
                city = facts.get("ville")
                if lang == "en":
                    opening = "I can help you find a meeting room" + (f" in {city}." if city else ".")
                    question = ("Which city are you considering?" if field == "ville"
                                else f"Could you confirm {LABELS[lang][field]}?")
                else:
                    opening = "Je peux vous aider à trouver une salle" + (f" à {city}." if city else ".")
                    question = ("Dans quelle ville souhaitez-vous organiser cet événement ?" if field == "ville"
                                else f"Pourriez-vous préciser {LABELS[lang][field]} ?")
                draft = question if s.get("history") else f"{opening} {question}"
                return {"status": "awaiting_details", "kind": "clarification", "draft": draft, "facts": facts}
            graph = build_availability_graph(allowed_hotels=["LY1", "LY2", "PA1", "LI1", "NI1", "BO1", "MA1", "ST1", "TO1"], clock=lambda: now,
                                             authorization=AUTH | {"language": {"explicit": lang}}, synthetic_calendar=True)
            result = graph.invoke({"request": {"query": facts, "action": "disponibilite"}})
            if result["outcome"]["decision"] == "automatique":
                return {"status": "indicative_sent", "availability": result["availability"],
                        "kind": "availability", "draft": result["outcome"]["text"]}
            availability = result.get("availability", {})
        else:
            availability = s.get("availability", {})
        draft = ("Our sales team will review your request. No booking or price has been confirmed."
                 if lang == "en" else "Notre équipe commerciale étudiera votre demande. "
                 "Le tarif et la réservation restent à confirmer.")
        if s.get("review_team") == "central":
            draft = ("Our central events sales team will compare the requested locations and review the group terms before confirming a venue."
                     if lang == "en" else "Notre équipe commerciale centrale étudiera les sites demandés et les conditions du groupe avant de confirmer un lieu.")
        if availability.get("status") == "aucune_salle_compatible":
            draft = ("I couldn’t find a meeting room matching that combination. Could you change the time or layout?"
                     if lang == "en" else "Aucune salle ne correspond à ces critères. Pourriez-vous ajuster l’horaire ou la disposition ?")
            for offset in range(1, 15):
                alternate = dict(facts, date=(date.fromisoformat(facts["date"]) + timedelta(days=offset)).isoformat())
                candidate = search_rooms(alternate, allowed_hotels=["LY1", "LY2", "PA1", "LI1", "NI1", "BO1", "MA1", "ST1", "TO1"],
                                         now=now, synthetic_calendar=True)
                if candidate["rooms"]:
                    availability = dict(availability, alternatives=[{"date": alternate["date"], "rooms": candidate["rooms"]}])
                    names = ", ".join(room["name"] for room in candidate["rooms"])
                    draft += (f" Alternative indicative : {alternate['date']} — {names}." if lang == "fr"
                              else f" Indicative alternative: {alternate['date']} — {names}.")
                    break
        elif availability.get("reason") in {"hors_couverture", "hors_perimetre"}:
            draft = ("That search falls outside the demo calendar or locations. Which other city or date would work?"
                     if lang == "en" else "Cette recherche dépasse les dates ou les villes du catalogue. Quelle autre ville ou date vous conviendrait ?")
        return {"status": "awaiting_approval", "kind": "approved", "draft": draft,
                "availability": availability}

    def compose(s):
        if s["status"] == "awaiting_approval" and s.get("commercial_request"):
            return {"draft": booking_email(s), "kind": "approved"}
        if s.get("mode") != "model" or s.get("guardrail_scope") == "off_topic":
            # The bilingual redirect is already composed by the scope classifier branch.
            return {}
        try:
            facts = card_data(s)
            message = s["event"]["text"]
            history = s.get("history", [])
            for attempt in range(2):
                draft = concierge_model.reply(message, history=history,
                    language=s["language"], facts=facts)
                if isinstance(draft, concierge_model.StaffReview) or draft in concierge_model.HANDOFF.values():
                    return {"draft": booking_email(dict(s, commercial_request=message)), "kind": "approved",
                            "status": "awaiting_approval", "commercial_request": message}
                if not concierge_model.repeats_known_date(draft, facts, message=s["event"]["text"]):
                    return {"draft": draft}
                facts = dict(facts, correction="The date is already known. Answer the actual question using the saved dates; do not ask for them again.")
            return {"draft": s["draft"]}
        except concierge_model.ConciergeUnavailable:
            fallback = ("What would you like to arrange, and in which city?" if s["language"] == "en"
                        else "Que souhaitez-vous organiser et dans quelle ville ?")
            return {"draft": s["draft"] or fallback, "mode": "offline"}

    def moderate(s):
        if guardrails.allows(s["draft"], source="OUTPUT"):
            return {"moderation_status": "allowed" if guardrails.status()["enabled"] else "not_configured"}
        return {"draft": ("I cannot share that response. Please rephrase your hotel enquiry."
                          if s["language"] == "en" else
                          "Je ne peux pas transmettre cette réponse. Veuillez reformuler votre demande hôtelière."),
                "suggestions": [], "moderation_status": "blocked"}

    def review(s):
        response = interrupt({"revision": s["revision"], "draft": s["draft"], "kind": "commercial_review"})
        if response["action"] == "send":
            return {"event": response["event"], "status": "new_message", "unresolved_review": True}
        if response["revision"] != s["revision"]:
            raise ValueError("La révision commerciale a changé.")
        if response["action"] == "approve":
            return {"status": "approved", "suggestions": [], "draft": response.get("text") or s["draft"], "unresolved_review": False}
        return {"status": "refused", "suggestions": [], "unresolved_review": False}

    def dispatch(s):
        deliver(s["revision"], s["kind"], s["draft"])
        history = s.get("history", []) + [{"role": "user", "content": s["event"]["text"]},
                   {"role": "assistant", "content": s["draft"]}]
        return {"history": history[-16:]}

    def suggest(s):
        language = s.get("suggestions_language") if s.get("entry") == "suggest" else s.get("language")
        language = language or "en"
        # Older checkpoints already have the guest's brief. Reprice that search
        # without rewriting its delivered response or creating a new guest turn.
        refreshed = {}
        context = s.get("concierge_context", {})
        facts = card_data(s)
        if "offers" not in s and context.get("service") == "stay" and all(
                context.get(key) for key in ("city", "date", "guests", "nights")):
            as_of = datetime.fromisoformat(s["event"]["at"]).date()
            result = concierge_answer("Show matching rooms", language, context, today=as_of)
            if result:
                refreshed = {"offers": result.get("offers", []), "concierge_context": result["context"]}
                facts.update(offers=refreshed["offers"], context=result["context"], grounding=result["reply"])
        suggestions = []
        if os.getenv("ENGINE") == "concierge" and s.get("mode") != "offline" and s.get("moderation_status") != "blocked":
            try:
                suggestions = concierge_model.suggest(history=s.get("history", []), language=language,
                    facts=facts)
            except concierge_model.ConciergeUnavailable:
                pass
        suggestions = [item for item in suggestions if guardrails.allows(item, source="OUTPUT")]
        return {"offers": s.get("offers", []), **refreshed, "suggestions": suggestions,
                "suggestions_language": language, "entry": "message"}

    g = StateGraph(Case)
    for name, fn in (("qualify", qualify), ("assess", assess), ("compose", compose), ("moderate", moderate), ("review", review), ("dispatch", dispatch), ("suggest", suggest)):
        g.add_node(name, fn)
    g.add_conditional_edges(START, lambda s: "suggest" if s.get("entry") == "suggest" else "qualify",
                            ["suggest", "qualify"])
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
