"""Scripted offline simulator for repeatable demo scenarios."""
from datetime import date, datetime, timedelta
import re


from demo import agent, concierge_model
from meetings_agent.commercial_draft import booking_email
from meetings_agent.concierge import answer as concierge_answer, MONTHS as CONCIERGE_MONTHS, dates_in
from meetings_agent.inventory import search_rooms
from meetings_agent.property_directory import find_property
from meetings_agent.availability_graph import build_availability_graph
from meetings_agent.language import LABELS, ambiguous_numeric_date
from meetings_agent.policy import decide

from meetings_agent.config import AUTH, PORTFOLIO
MONTHS = (
    "janvier january", "février february", "mars march", "avril april", "mai may",
    "juin june", "juillet july", "août august", "septembre september", "octobre october",
    "novembre november", "décembre december",
)
MONTH_NUM = {word: i for i, names in enumerate(MONTHS, 1) for word in names.split()}
MONTH_PATTERN = "|".join(MONTH_NUM | CONCIERGE_MONTHS)
RISK = re.compile(r"réserv|\bbook(?:ing)?\b|\breserv|remise|discount|négoci|negotiat|devis|quote|confirm|prix|price|tarif|acompte|deposit|annul|cancel|bloqu|\bblocage\b|\boption\b|\bblock\b|\bhold\b", re.I)


MEETING_CITY = re.compile(r"\b(Lyon|Paris|Lille|Nice|Bordeaux|Marseille|Strasbourg|Toulouse)\b", re.I)
PRICE_OR_COMPARE = re.compile(r"compar|cheaper|cheapest|moins cher|diff[ée]ren|versus|\bvs\b|\bcost|how much|combien|prix|price|tarif|rates?\b", re.I)
# Remove a negated or hypothetical booking verb only. A discount, hold or quote in
# another clause still goes to sales.
NON_ACTION = re.compile(r"\b(?:not|never|don['’]t|without|before|if (?:we|I)|how (?:can|do) I)\s+(?:book(?:ing)?|reserv(?:e|ing))\b|\b(?:sans|avant de)\s+réserver\b", re.I)
SALES_ACTION = re.compile(r"\b(?:book(?:ing)?|reserv(?:e|ation)|réserv\w*|hold|block|bloqu\w*|blocage|poser une option|remise|discount|réduction|négoci\w*|negotiat\w*|devis|quote|acompte|deposit|annul\w*|cancel\w*|change (?:my|our|the) booking|confirm (?:with the hotel|the booking|my booking))\b", re.I)


def requested_room(text, availability):
    rooms = availability.get("rooms", [])
    numbered = re.search(r"\b(?:option|room|salle)\s*#?([0-9]+)\b|\b([0-9]+)(?:st|nd|rd|th|e|ème) (?:option|room|salle)", text, re.I)
    if numbered:
        position = int(numbered[1] or numbered[2])
        return rooms[position - 1]["id"] if 1 <= position <= len(rooms) else "unresolved"
    for index, pattern in enumerate((r"first|premi[èe]re?", r"second|deuxième", r"third|troisième")):
        if re.search(rf"\b(?:{pattern})\s+(?:one|room|option|venue|salle|hotel|hôtel)\b|\boption\s*#?{index + 1}\b", text, re.I):
            return rooms[index]["id"] if index < len(rooms) else "unresolved"
    named = [room for room in rooms if any(value and value.casefold() in text.casefold()
             for value in (room.get("name"), room.get("hotel")))]
    if len(named) == 1:
        return named[0]["id"]
    return None


def meeting_options(graph, facts, cities, lang):
    """Run each city through the same scoped availability and freshness policy."""
    french = lang == "fr"
    lines, rooms, results = [], [], []
    for city in cities:
        result = graph.invoke({"request": {"query": dict(facts, ville=city), "action": "disponibilite"}})
        availability = result["availability"]
        results.append(availability)
        if result["outcome"]["decision"] == "automatique":
            for room in availability["rooms"]:
                rooms.append(room)
                price = ("tarif à vérifier" if french else "rate unavailable")
                if "total_eur" in room:
                    price = f"{room['total_eur']:g} € ({room['hourly_eur']} €/h)"
                lines.append(f"{len(rooms)}. {city} · {room['hotel']} · {room['name']} — {price}")
        elif len(cities) > 1:
            if availability["status"] == "aucune_salle_compatible":
                msg = "aucune salle compatible pour ce créneau" if french else "no matching room for this slot"
            else:
                msg = "disponibilité inconnue" if french else "availability unknown"
            lines.append(f"{city} — {msg}")
    combined = dict(results[0], rooms=rooms)
    if len(results) > 1:
        combined.update(status="disponible" if rooms else "inconnu", city_results=dict(zip(cities, results)))
        combined.pop("reason", None)
    if lines:
        slot = f"{facts['date']}, {facts['debut']}–{facts['fin']}"
        heading = f"Location indicative de salle pour le {slot}" if french else f"Our calendar for {slot} · indicative room hire"
        return combined, heading + ":\n" + "\n".join(lines)
    return combined, ""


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


def simulate_turn(s):
    event, text = s["event"], s["event"]["text"]
    original = text
    french = re.search(r"\b(je|nous|vous|bonjour|salut|pour|une|deux|quels?|quelle|chambre|séjour|réunion|séminaire|combien|voudrais|souhaite|demain|réserver|avec|personnes)\b|[àçœ]", original, re.I)
    english = re.search(r"\b(I|my|can|what|do|is|need|please|for|in|tonight|night|hello|hi|meeting|seminar|attendees|guests)\b", original, re.I)
    detected = "fr" if french else "en" if english else None
    lang = event["language"] or detected or s.get("language") or "en"
    if re.search(r"reply in english|répond(?:re|ez) en anglais", original, re.I):
        lang = "en"
    elif re.search(r"reply in french|répond(?:re|ez) en français", original, re.I):
        lang = "fr"
    now = datetime.fromisoformat(event["at"]).date()
    turn = {"booking_choice_pending": False, "review_team": "hotel", "revision": event["revision"], "language": lang, "mode": "offline",
            "availability": {}, "offers": [], "selected_offer": None, "kind": "", "draft": "", "guardrail_scope": "in_scope", "moderation_status": "pending",
            "suggestions": [], "suggestions_language": None}
    context = s.get("concierge_context", {})
    previous_draft = s.get("draft", "")
    affirmative = re.fullmatch(r"(?:yes|yeah|yep|sure|ok(?:ay)?|oui|d’accord|d'accord)[.! ]*", original.strip(), re.I)
    legacy_handoff = previous_draft in concierge_model.LEGACY_HANDOFF.values() or previous_draft.endswith((
        "Would you like help preparing the details?", "Souhaitez-vous préparer les détails ensemble ?"))
    commitment = re.search(
        r"\b(?:book it|book (?:the|this|that|my|our)|please book|go ahead and book|reserve (?:it|the)|"
        r"confirm with the hotel|réservez|veuillez réserver|discount|remise|réduction)\b", original, re.I)
    actionable = NON_ACTION.sub("", original)
    if PRICE_OR_COMPARE.search(original):
        actionable = re.sub(
            r"\b(?:cost|costs|price|rate)s?\s+(?:to|of|for)\s+(?:a\s+)?(?:book(?:ing)?|reservation)\b"
            r"|\b(?:coût|prix|tarif)\s+(?:pour|de|d.une)\s*(?:réserver|réservation)\b",
            "", actionable, flags=re.I)
    if not SALES_ACTION.search(actionable):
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
    acknowledgement = re.fullmatch(r"(?:right|got it|thanks|thank you|merci|compris|très bien)[.! ]*", original.strip(), re.I)
    if ((affirmative or acknowledgement) and not s.get("unresolved_review") and
            s.get("status") in {"indicative_sent", "awaiting_details", "answered"}):
        fr = lang == "fr"
        rooms = s.get("availability", {}).get("rooms", [])
        if rooms:
            draft = ("D’accord. Indiquez la salle souhaitée pour préparer une demande à l’hôtel."
                     if fr else "Understood. Tell me which room you prefer when you’re ready to prepare the request.")
        else:
            draft = ("D’accord, je conserve les détails de votre demande."
                     if fr else "Understood. I’ll keep the details you’ve shared for your next step.")
        return {**turn, "kind": "acknowledgement", "status": s["status"], "draft": draft,
                "offers": s.get("offers", []), "availability": s.get("availability", {}),
                "selected_offer": s.get("selected_offer"), "booking_choice_pending": s.get("booking_choice_pending", False),
                "commercial_request": s.get("commercial_request", "") if s.get("booking_choice_pending") else ""}
    query = original if event.get("selected_suggestion") and s.get("offers") else text
    if context.get("asked") == "date" and dates_in(original, now):
        query = original
    date_reference = re.search(r"\b(?:date[s]?|dates?)\b", original, re.I) and re.search(
        r"\b(?:gave|given|sent|previous|already|above|donne|donné|envoyé|précédent|déjà)\b", original, re.I)
    memory_question = re.search(r"\b(?:memory|remember|mémoire|souviens|souvenez)\b", original, re.I)
    if date_reference:
        # A reference to supplied facts is not a new booking instruction.
        query = original
    if (date_reference or memory_question) and context.get("asked") == "date" and not dates_in(original, now):
        for message in reversed(s.get("history", [])):
            if message["role"] != "user":
                continue
            prior_dates = dates_in(message["content"], now)
            if prior_dates:
                query = " to ".join(d.isoformat() for d in prior_dates)
                break
    if memory_question and not context.get("date") and query != original and dates_in(query, now):
        recovered = concierge_answer(query, lang, context, today=now)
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
                "status": "awaiting_approval" if s.get("unresolved_review") or SALES_ACTION.search(actionable) else "answered",
                "kind": "concierge", "draft": draft}
    if re.search(r"\b(?:hotel|hôtel|property)\s+(?:id|code)\s*[:#]?\s*[a-z0-9]+|all\.accor\.com/hotel/", original, re.I):
        draft = ("Je ne trouve pas cet identifiant dans l’annuaire. Pouvez-vous vérifier le code de l’hôtel ?"
                 if lang == "fr" else "I couldn’t match that property ID. Could you check the hotel code?")
        return {**turn, "facts": s.get("facts", {}), "concierge_context": context,
                "offers": s.get("offers", []), "selected_offer": s.get("selected_offer"),
                "availability": s.get("availability", {}), "kind": "clarification", "draft": draft,
                "status": "awaiting_approval" if s.get("unresolved_review") else "awaiting_details"}
    service = concierge_answer(query, lang, context, today=now, guest_text=original)
    meeting_followup = (s.get("facts") and not context and
                        not re.search(r"bedroom|guest room|overnight|stay|night|chambre|nuit|dinner|dîner|spa|table", original, re.I)
                        and RISK.search(original))
    if not context and re.search(r"theat(?:re|er)|théâtre|en classe|classroom|meeting|réunion", original, re.I) and not re.search(
            r"overnight|residential|résidentiel|stay|lodging|nights?|nuits?|chambres?|bedrooms?", original, re.I):
        meeting_followup = True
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
    extracted = agent.handle({"message": text})["facts"]
    count_reply = (s.get("status") == "awaiting_details" and missing_details(previous)[:1] == ["effectif"]
                   and re.fullmatch(r"[0-9]{1,6}", text.strip()))
    interpreted = normalize(text, extracted, previous)
    # A new turn must establish its own relation to the case. Inherited facts
    # can complete a valid fragment but cannot turn unrelated mail into a lookup.
    updates = normalize(text, extracted, {})
    if count_reply:
        updates["effectif"] = interpreted["effectif"] = int(text)
    changes = any(previous.get(k) != v for k, v in updates.items())
    domain = re.search(r"\b(séminaire|réunion|conférence|événement|congrès|salle|meeting|seminar|conference|event)\b", text, re.I)
    clarification_fragment = is_fact_fragment(text, changes)
    off_topic = extracted["hors_sujet"] and not domain and not clarification_fragment
    multi_site = extracted["multi"] or agent.simulate(original)["multi"]
    sales = SALES_ACTION.search(actionable)
    cities = list(dict.fromkeys(city.title() for city in MEETING_CITY.findall(original)))
    # Retain explicitly paired destinations even when only one is covered by the fixture.
    city_word = r"[A-ZÀ-Þ][a-zà-ÿA-Z-]+(?: [A-ZÀ-Þ][a-zà-ÿA-Z-]+)?"
    pair = re.search(rf"\b({city_word}) (?i:and|et|versus|vs\.?|with|ou|or) ({city_word})\b", original)
    if (pair and PRICE_OR_COMPARE.search(original) and any(city in cities for city in pair.groups())
            and pair[1].casefold() not in {"compare", "comparer", "comparez", "prices", "meeting", "rooms"}):
        cities = list(dict.fromkeys([*pair.groups(), *cities]))
    # Short follow-ups must not inherit a prior covered city for an unlisted destination.
    destination = re.fullmatch(rf"(?i:what about|how about|et pour|et à|et) ({city_word})[?.! ]*", original.strip())
    if destination and previous:
        cities = [destination[1]]
        updates["ville"] = interpreted["ville"] = cities[0]
        domain = True
        off_topic = False
    if len(cities) > 1 and (multi_site or PRICE_OR_COMPARE.search(original)):
        interpreted["comparison_cities"] = cities
        interpreted["ville"] = cities[0]
    elif len(cities) == 1 and PRICE_OR_COMPARE.search(original) and previous.get("ville") and previous["ville"] != cities[0]:
        interpreted["comparison_cities"] = [previous["ville"], cities[0]]
    elif cities and not sales:
        interpreted.pop("comparison_cities", None)
    chosen_id = requested_room(original, s.get("availability", {}))
    if s.get("booking_choice_pending") and not chosen_id and len(cities) == 1:
        candidates = [r for r in s.get("availability", {}).get("rooms", []) if r.get("city") == cities[0]]
        if len(candidates) == 1:
            chosen_id = candidates[0]["id"]
    if s.get("booking_choice_pending") and chosen_id:
        sales = True
        turn["commercial_request"] = s["commercial_request"]
    if chosen_id:
        interpreted["room_id"] = chosen_id
    if interpreted.get("comparison_cities"):
        interpreted["ville"] = interpreted["comparison_cities"][0]
    price_query = PRICE_OR_COMPARE.search(original) and (domain or previous or cities)
    if price_query or multi_site or chosen_id:
        off_topic = False
    if multi_site or (s.get("unresolved_review") and s.get("review_team") == "central"):
        turn["review_team"] = "central"
    if sales and not turn["commercial_request"]:
        turn["commercial_request"] = original
    sensitive = s.get("unresolved_review") or sales
    if (commitment or s.get("unresolved_review")) and interpreted == previous:
        turn["availability"] = s.get("availability", {})
    if interpreted.get("effectif") == 0:
        interpreted.pop("effectif")
    return {**turn, "facts": interpreted, "concierge_context": {},
            "status": "needs_review" if (sensitive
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
        graph = build_availability_graph(allowed_hotels=PORTFOLIO, clock=lambda: now,
                                         authorization=AUTH | {"language": {"explicit": lang}}, synthetic_calendar=True)
        availability, reply = meeting_options(graph, facts, facts.get("comparison_cities") or [facts["ville"]], lang)
        if reply:
            if re.search(r"cheapest|least expensive|most affordable|moins ch[èe]r", s["event"]["text"], re.I):
                priced = [r for r in availability["rooms"] if "total_eur" in r]
                if priced:
                    minimum = min(r["total_eur"] for r in priced)
                    names = ", ".join(r["name"] for r in priced if r["total_eur"] == minimum)
                    reply += (f"\nTarif indicatif publié le plus bas : {names} ({minimum:g} €)." if lang == "fr"
                              else f"\nLowest listed indicative price: {names} ({minimum:g} €).")
            if len(facts.get("comparison_cities", [])) > 1 or PRICE_OR_COMPARE.search(s["event"]["text"]):
                kind = "meeting_prices"
            else:
                kind = "availability"
            return {"status": "indicative_sent", "availability": availability, "kind": kind, "draft": reply}
    else:
        availability = s.get("availability", {})
        if s.get("commercial_request") and not missing_details(facts):
            cities = facts.get("comparison_cities") or [facts["ville"]]
            graph = build_availability_graph(allowed_hotels=PORTFOLIO, clock=lambda: now,
                                             authorization=AUTH | {"language": {"explicit": lang}}, synthetic_calendar=True)
            availability, options = meeting_options(graph, facts, cities, lang)
            rooms = availability["rooms"]
            selected = next((room for room in rooms if room["id"] == facts.get("room_id")), None)
            if selected or len(rooms) == 1 and not facts.get("room_id"):
                availability["selected_room"] = selected or rooms[0]
            elif (len(rooms) > 1 or facts.get("room_id")) and re.search(r"\b(?:book|reserve|réserver|réservez)\b", s["commercial_request"], re.I):
                question = "Quelle salle souhaitez-vous réserver ?" if lang == "fr" else "Which room would you like to book?"
                return {"status": "awaiting_details", "availability": availability, "kind": "meeting_prices",
                        "draft": options + "\n" + question, "booking_choice_pending": True}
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
            candidate = search_rooms(alternate, allowed_hotels=PORTFOLIO,
                                     now=now, synthetic_calendar=True)
            if candidate["rooms"]:
                availability = dict(availability, alternatives=[{"date": alternate["date"], "rooms": candidate["rooms"]}])
                names = ", ".join(room["name"] for room in candidate["rooms"])
                draft += (f" Alternative indicative : {alternate['date']} — {names}." if lang == "fr"
                          else f" Indicative alternative: {alternate['date']} — {names}.")
                break
    elif availability.get("reason") == "hors_perimetre" and s["status"] == "qualified":
        city = facts["ville"]
        draft = (f"Je ne dispose pas d’un inventaire pour {city}. Quelle autre destination souhaitez-vous comparer ?"
                 if lang == "fr" else f"I don’t have meeting inventory for {city}. Which other destination would you like to compare?")
    elif availability.get("reason") in {"hors_couverture", "hors_perimetre"}:
        draft = ("That search falls outside the demo calendar or locations. Which other city or date would work?"
                 if lang == "en" else "Cette recherche dépasse les dates ou les villes du catalogue. Quelle autre ville ou date vous conviendrait ?")
    if s["status"] == "qualified" and availability.get("status") in {"aucune_salle_compatible", "inconnu"}:
        return {"status": "awaiting_details", "kind": "meeting_prices", "draft": draft, "availability": availability}
    return {"status": "awaiting_approval", "kind": "approved", "draft": draft,
            "availability": availability}

def compose(s):
    context = s.get("concierge_context", {})
    if s["status"] == "awaiting_approval" and (s.get("commercial_request") or
            context.get("service") in {"modify", "cancel"}):
        return {"draft": booking_email(s), "kind": "approved"}
    return {}
