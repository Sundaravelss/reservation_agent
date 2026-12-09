"""Offline concierge for a fictional hotel portfolio. No outbound integrations."""
from datetime import date, timedelta
from importlib.resources import files
from .language import ambiguous_numeric_date
import json
import re
import unicodedata


CATALOG = json.loads(files("meetings_agent").joinpath("data/concierge.json").read_text(encoding="utf-8"))
PROPERTIES = CATALOG["properties"]
CITIES = sorted({p["city"] for p in PROPERTIES})
SERVICES = {
    "restaurant": r"restaurants?|dinner|lunch|dining|tables?|diner|dejeuner|brunch|souper|eat",
    "spa": r"spas?|massages?|wellness|treatments?|soin|sauna",
    "stay": r"stay|staying|hotels?|overnight|accommodation|bedrooms?|rooms?|suites?|sejours?|logement|chambres?|hebergement|nuits?|nights?",
}
MONTHS = dict((word, i) for i, words in enumerate(
    ("january janvier", "february fevrier", "march mars", "april avril", "may mai", "june juin",
     "july juillet", "august aout", "september septembre", "october octobre", "november novembre",
     "december decembre"), 1) for word in words.split())
MONTHS.update({word: month for month, words in enumerate(
    ("jan janv", "feb fev fevr", "mar", "apr avr", "", "jun", "jul juil", "aug",
     "sep sept", "oct", "nov", "dec"), 1) for word in words.split()})
MONTH = "(?:" + "|".join(MONTHS) + ")"
NUMBER_WORDS = dict((word, i) for i, words in enumerate(
    ("one un une", "two deux", "three trois", "four quatre", "five cinq", "six", "seven sept",
     "eight huit", "nine neuf", "ten dix"), 1) for word in words.split())
QUESTIONS = {
    "service": ("Are you looking for a hotel stay, a restaurant or a spa treatment?", "Souhaitez-vous un séjour, une table au restaurant ou un soin au spa ?"),
    "city": ("Which city would you like to explore? " + ", ".join(CITIES) + ".",
             "Quelle ville souhaitez-vous explorer ? " + ", ".join(CITIES) + "."),
    "date": ("Which date do you have in mind?", "Quelle date avez-vous en tête ?"),
    "nights": ("How many nights would you like to stay?", "Combien de nuits souhaitez-vous rester ?"),
    "guests": ("How many people should I look for?", "Pour combien de personnes souhaitez-vous faire la recherche ?"),
    "time": ("What time would suit you?", "Quel horaire vous conviendrait ?"),
    "reference": ("What is the fictional booking reference? You can use DEMO-1042.", "Quelle est la référence fictive du dossier ? Vous pouvez utiliser DEMO-1042."),
    "change": ("What would you like the team to change?", "Que souhaitez-vous faire modifier par l’équipe ?"),
}


def folded(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


def dates_in(text, today):
    text = folded(text)
    text = re.sub(rf"\b({MONTH})\.(?=\s)", r"\1", text)
    # Convert unambiguous numeric dates; never guess day/month order.
    numeric = r"\b(\d{1,2})([/.-])(\d{1,2})\2(\d{4}|\d{2})\b"
    for token in re.finditer(numeric, text):
        if ambiguous_numeric_date(token[0]):
            return []
        a, b, year = int(token[1]), int(token[3]), int(token[4])
        month, day = (b, a) if a > 12 else (a, b)
        try:
            text = text.replace(token[0], date(year, month, day).isoformat(), 1)
        except ValueError:
            return []
    found = []
    # Expand compact ranges before parsing the two dates independently.
    text = re.sub(rf"\b(\d{{1,2}})\s*(?:to|au|[-–])\s*(\d{{1,2}})\s+({MONTH})(?:\s+(20\d\d))?",
                  lambda m: f"{m[1]} {m[3]} {m[4] or ''} / {m[2]} {m[3]} {m[4] or ''}", text)
    text = re.sub(rf"\b({MONTH})\s+(\d{{1,2}})\s*(?:to|[-–])\s*(\d{{1,2}})(?:,?\s+(20\d\d))?",
                  lambda m: f"{m[1]} {m[2]} {m[4] or ''} / {m[1]} {m[3]} {m[4] or ''}", text)
    for m in re.finditer(rf"\b(?:(\d{{4}}-\d\d-\d\d)|(\d{{1,2}})(?:er|st|nd|rd|th)?\s+({MONTH})|({MONTH})\s+(\d{{1,2}})(?:st|nd|rd|th)?)(?:,?\s+(20\d\d))?\b", text):
        try:
            if m[1]:
                d = date.fromisoformat(m[1])
            else:
                d = date(int(m[6] or today.year), MONTHS[m[3] or m[4]], int(m[2] or m[5]))
                if not m[6] and d < today:
                    d = d.replace(year=d.year + 1)
            found.append(d)
        except ValueError:
            return []
    if not found:
        if re.search(r"\b(tomorrow|demain)\b", text):
            found.append(today + timedelta(days=1))
        elif re.search(r"\b(today|tonight|ce soir|aujourd.hui)\b", text):
            found.append(today)
    if not found:
        weekdays = ("monday lundi", "tuesday mardi", "wednesday mercredi", "thursday jeudi",
                    "friday vendredi", "saturday samedi", "sunday dimanche")
        for day, labels in enumerate(weekdays):
            if re.search(r"\b(?:" + "|".join(labels.split()) + r")\b", text):
                found.append(today + timedelta(days=(day - today.weekday()) % 7 or 7))
                break
    return found


def clock_time(text, asked):
    match = re.search(r"\b(\d{1,2})(?::([0-5]\d)|\s*h(?:\s*([0-5]\d))?|(?=\s*[ap]\.?m))(?:\s*([ap])\.?m)?\b", text)
    if not match and (asked == "time" or re.search(r"\b(at|vers|a) \d", text)):
        match = re.fullmatch(r"(?:at |vers |a )?(\d{1,2})", text.strip(" .!?"))
    if match:
        hour = int(match[1])
        minute, french, ampm = (match.groups()[1:] or (None, None, None))
        if ampm and not 1 <= hour <= 12:
            return None
        if ampm:
            hour = hour % 12 + 12 * (ampm == "p")
        if hour < 24:
            return f"{hour:02}:{minute or french or '00'}"
    if re.search(r"\b(noon|midi)\b", text):
        return "12:00"
    return None


def minutes(clock):
    hour, minute = map(int, clock.split(":"))
    return hour * 60 + minute


def blocked(name, day, *, nights=None, time=None, duration=None):
    """Sample intervals use exclusive end dates/times, including check-out day."""
    for blackout in CATALOG["blackouts"]:
        if blackout["name"] != name:
            continue
        if nights is not None:
            arrival = date.fromisoformat(day)
            if day < blackout["until"] and (date.fromisoformat(blackout["from"]) - arrival).days < nights:
                return True
        elif blackout["date"] == day:
            start = minutes(time)
            if start < minutes(blackout["end"]) and minutes(blackout["start"]) < start + duration:
                return True
    return False


def room_stock(prop, name, arrival, nights):
    """Minimum remaining rooms across the stay; departure is excluded."""
    if blocked(name, arrival, nights=nights):
        return 0
    stock = prop["room_stock"][name]
    start = date.fromisoformat(arrival).toordinal()
    for day, exceptions in CATALOG["remaining_by_night"].items():
        if start <= date.fromisoformat(day).toordinal() < start + nights:
            stock = min(stock, exceptions.get(name, stock))
    return stock


def group_requirements(ctx, source, rooming):
    """Keep commercial preferences separate from the number of overnight guests."""
    requirements = dict(ctx.get("requirements", {}))
    if re.search(r"single(?:s| occupancy| rooms?)?\b|chambres? individuelles?|one (?:person|guest) per room|1 (?:person|guest) per room|chacun sa chambre", rooming):
        requirements["occupancy"] = "single"
    if re.search(r"twins?\b|double(?:s| occupancy| rooms?)?\b|shared rooms?|two (?:people|guests) per room|2 (?:people|guests) per room|chambres? partagees?", rooming):
        requirements["occupancy"] = "double"
    if re.search(r"any room mix|flexible occupancy|partage flexible", rooming):
        requirements["occupancy"] = "flexible"
    if requirements.get("occupancy") != ctx.get("occupancy"):
        requirements.pop("room_count", None)
    requested = re.search(r"\b(\d{1,4})\s+(?:(?:single|double|twin|guest|bed)\s*)?(?:rooms?|chambres?)\b", rooming)
    if requested:
        requirements["room_count"] = int(requested[1])
    singles = re.search(r"\b(\d{1,4})\s+(?:singles?\b|chambres? individuelles?)", rooming)
    doubles = re.search(r"\b(\d{1,4})\s+(?:(?:twins?|doubles?)\b|chambres? doubles?)", rooming)
    if singles and doubles:
        requirements.update(occupancy="mixed", singles=int(singles[1]), doubles=int(doubles[1]),
                            room_count=int(singles[1]) + int(doubles[1]))
    elif requirements.get("occupancy") != "mixed":
        requirements.pop("singles", None)
        requirements.pop("doubles", None)
    for key, pattern in (("meeting", r"meeting(?: room| space)?|conference|reunion|seminaire|salle de reunion"),
                         ("dining", r"banquet|dining|dinners?|lunch|meals?|catering|repas|restauration|dejeuner|diner")):
        if re.search(r"\b(?:no|without|sans|pas de)\s+(?:" + pattern + r")\b", source):
            requirements[key] = False
        elif re.search(r"\b(?:" + pattern + r")\b", source):
            count = re.search(r"\b(?:" + pattern + r")\s+(?:for|pour)\s+(\d{1,4})\b", source)
            requirements[key] = int(count[1]) if count else True
    layout = re.search(r"\b(theat(?:er|re)|classe|classroom|boardroom|u-shape[d]?)\b", source)
    if layout:
        requirements["layout"] = layout[1]
    equipment = set(requirements.get("equipment", []))
    for label, pattern in (("projector", r"projector|projection|projecteur"), ("microphone", r"micro(?:phone)?"),
                           ("video conferencing", r"video conferenc|visio")):
        if re.search(pattern, source):
            equipment.add(label)
    if equipment:
        requirements["equipment"] = sorted(equipment)
    times = re.findall(r"\b(?:[01]?\d|2[0-3])(?::[0-5]\d|h[0-5]\d)\b", source)
    if times:
        requirements["times"] = list(dict.fromkeys(t.replace("h", ":") for t in times))
    diet = re.findall(r"\b(vegetarian|vegan|vegetariens?|veganes?|gluten.free|sans gluten|halal|kosher|casher)\b", source)
    if diet:
        requirements["dietary"] = sorted(set(requirements.get("dietary", [])) | set(diet))
    ctx["requirements"] = requirements
    if requirements.get("occupancy"):
        ctx["occupancy"] = requirements["occupancy"]


def group_offer(prop, ctx):
    requirements = ctx["requirements"]
    guests, nights = ctx["guests"], ctx["nights"]
    arrival = ctx["date"]
    occupancy = ctx.get("occupancy", "double")
    maximum_per_room = {"single": 1, "double": 2, "mixed": 2, "flexible": 100}[occupancy]
    services = {}
    for key in ("meeting", "dining"):
        wanted = requirements.get(key)
        if wanted:
            facility = prop.get("group_facilities", {}).get(key)
            count = guests if wanted is True else wanted
            if not facility or facility["capacity"] < count:
                return None
            services[key] = {**facility, "guests": count, "status": "needs_confirmation"}
    stock = []
    for name, capacity, rate in sorted(prop["rooms"], key=lambda room: room[2]):
        count = room_stock(prop, name, arrival, nights)
        if count and rate <= ctx.get("budget_eur", rate):
            stock.append((name, capacity, rate, count))
    # For single or double occupancy every category has the same effective capacity.
    # Take the least expensive available categories first, honoring an explicit block size.
    requested_rooms = requirements.get("room_count")
    if occupancy == "mixed" and requirements["singles"] + 2 * requirements["doubles"] < guests:
        return None
    if occupancy != "flexible":
        if any(capacity < maximum_per_room for _, capacity, _, _ in stock):
            return None
        needed = (guests + maximum_per_room - 1) // maximum_per_room
        if requested_rooms is not None and not needed <= requested_rooms <= guests:
            return None
        remaining = requested_rooms or needed
        allocation = []
        for name, capacity, rate, count in stock:
            used = min(remaining, count)
            if used:
                allocation.append({"room_type": name, "rooms": used, "capacity": capacity, "nightly_eur": rate})
            remaining -= used
            if not remaining:
                break
        if remaining:
            return None
    else:
        # A bounded search compares valid room mixes at this property only.
        if guests > sum(count * capacity for _, capacity, _, count in stock):
            return None
        mixes = {(0, 0): (0, [])}
        for name, capacity, rate, count in stock:
            next_mixes = {}
            for (seats, rooms), (cost, choices) in mixes.items():
                limit = min(count, (requested_rooms or guests) - rooms)
                if requested_rooms is None:
                    limit = min(limit, max(0, (guests - seats + capacity - 1) // capacity))
                for used in range(limit + 1):
                    key = min(guests, seats + used * capacity), rooms + used if requested_rooms else 0
                    total = cost + rate * used
                    if key not in next_mixes or total < next_mixes[key][0]:
                        next_mixes[key] = total, choices + [used]
            mixes = next_mixes
        best = mixes.get((guests, requested_rooms or 0))
        if not best:
            return None
        allocation = [{"room_type": name, "rooms": used, "capacity": capacity, "nightly_eur": rate}
                      for (name, capacity, rate, _), used in zip(stock, best[1]) if used]
    total = sum(row["rooms"] * row["nightly_eur"] * nights for row in allocation)
    return {"hotel": prop["name"], "city": prop["city"], "arrival": arrival,
            "departure": (date.fromisoformat(arrival) + timedelta(days=nights)).isoformat(),
            "nights": nights, "guests": guests, "rooms": sum(row["rooms"] for row in allocation),
            "total_eur": total, "allocation": allocation, "occupancy": occupancy, "services": services}


def group_reply(ctx, fr, intake, compare=False, question=""):
    scenarios = [ctx]
    if compare:
        # Reprice both hypothetical room blocks without mutating the saved rooming plan.
        requirements = {k: v for k, v in ctx["requirements"].items()
                        if k not in {"occupancy", "room_count", "singles", "doubles"}}
        scenarios = [dict(ctx, occupancy=mode, requirements=requirements) for mode in ("double", "single")]
    offers = [offer for scenario in scenarios for prop in PROPERTIES if prop["city"] == ctx["city"]
              if (offer := group_offer(prop, scenario))]
    offers.sort(key=lambda offer: offer["total_eur"])
    ctx["offered"] = bool(offers)
    ctx["group"] = True
    departure = (date.fromisoformat(ctx["date"]) + timedelta(days=ctx["nights"])).isoformat()
    title = (f"{ctx['guests']} personnes à {ctx['city']}, du {ctx['date']} au {departure}."
             if fr else f"{ctx['guests']} guests in {ctx['city']}, {ctx['date']} to {departure}.")
    lines = [title]
    for offer in offers:
        mix = ", ".join(f"{r['rooms']} × {r['room_type']}" for r in offer["allocation"])
        label = ""
        if compare:
            labels = {"single": ("single occupancy", "occupation individuelle"),
                      "double": ("shared occupancy", "occupation double")}
            label = labels[offer["occupancy"]][int(fr)] + f", {offer['rooms']} " + ("chambres" if fr else "rooms") + " · "
        lines.append(f"• {label}{offer['hotel']} — {offer['total_eur']} € ({mix})")
    if not compare and len(offers) > 1 and re.search(
            r"compar|difference|cheaper|expensive|cost more|ecart|plus cher|moins cher|versus| vs ", question):
        def mentioned(offer):
            short = re.sub(r"^(?:hotel|maison) (?:de la |du |des |de l.)?", "", folded(offer["hotel"]))
            return short.replace("’", "'") in question.replace("’", "'")
        named = [o for o in offers if mentioned(o)]
        # For a single named property, use the lowest-priced alternative as the baseline.
        if len(named) == 1:
            named.append(next(o for o in offers if o != named[0]))
        compared = sorted(named or offers, key=lambda o: o["total_eur"])
        base = compared[0]
        for other in compared[1:]:
            delta = other["total_eur"] - base["total_eur"]
            lines.append(f"{other['hotel']} coûte {delta} € de plus que {base['hotel']} sur le séjour."
                         if fr else f"{other['hotel']} costs {delta} € more than {base['hotel']} for the full stay.")
    if compare:
        for mode, en, french in (("single", "single occupancy", "occupation individuelle"),
                                 ("double", "shared occupancy", "occupation double")):
            if not any(o["occupancy"] == mode for o in offers):
                lines.append(f"Aucun établissement pour cette configuration : {french}." if fr else
                             f"No hotel in this search has enough rooms for {en}.")
        lines.append("Les totaux indicatifs couvrent l’hébergement pour tout le séjour."
                     if fr else "Indicative lodging totals cover the full stay.")
    elif offers:
        policy = {"single": ("single occupancy", "occupation individuelle"),
                  "double": ("up to two guests per room", "jusqu’à deux personnes par chambre"),
                  "mixed": ("your requested mix of single and shared rooms", "votre répartition en chambres individuelles et partagées"),
                  "flexible": ("flexible room sharing", "partage flexible")}[offers[0]["occupancy"]]
        lines.append((f"Totaux indicatifs pour l’hébergement, avec {policy[1]}."
                      if fr else f"Indicative lodging totals cover the full stay, with {policy[0]}."))
        if any(offer["services"] for offer in offers):
            lines.append("Les tarifs et créneaux des prestations événementielles restent à confirmer."
                         if fr else "The team still needs to confirm event space, catering times and any additional charges.")
    else:
        lines.append("Aucun établissement du catalogue ne répond à l’ensemble de ces critères pour toutes les nuits."
                     if fr else "No single property in the demo catalogue fits these requirements across every night.")
    if not offers and not compare:
        # Try nearby dates with exactly the same guest count and requirements.
        arrival = date.fromisoformat(ctx["date"])
        for offset in range(1, 15):
            shifted = dict(ctx, date=(arrival + timedelta(days=offset)).isoformat())
            alternatives = [offer for prop in PROPERTIES if prop["city"] == ctx["city"]
                            if (offer := group_offer(prop, shifted))]
            if alternatives:
                best = min(alternatives, key=lambda offer: offer["total_eur"])
                lines.append((f"Alternative indicative : {best['arrival']} – {best['departure']}, {best['hotel']} — {best['total_eur']} € (hébergement)."
                              if fr else f"Indicative alternative: {best['arrival']} – {best['departure']}, {best['hotel']} — €{best['total_eur']} (lodging)."))
                break
    if intake:
        ctx["intake"] = True
    if not compare and (ctx.get("intake") or not offers):
        if not ctx.get("occupancy"):
            prompt = ("Quelle répartition souhaitez-vous entre chambres individuelles et chambres partagées ?"
                      if fr else "What rooming arrangement should I give the team: single occupancy or shared rooms?")
        elif not all(key in ctx["requirements"] for key in ("meeting", "dining")):
            prompt = ("Avez-vous besoin d’une salle de réunion ou de repas de groupe ? Pour combien de personnes ?"
                      if fr else "Will you need meeting space or meals together, and how many people should each accommodate?")
        else:
            prompt = ("Quels horaires, besoins alimentaires ou équipements souhaitez-vous préciser pour l’équipe ?"
                      if fr else "What meeting times, dietary requirements or equipment should the team check?")
        lines.append(prompt)
    held = ctx.pop("requested", False)
    if held:
        lines.append("L’équipe doit vérifier le dossier. Aucune réservation n’a été effectuée."
                     if fr else "The team must review this request. No booking has been made.")
    return {"reply": "\n".join(lines), "context": ctx, "offers": offers,
            "status": "awaiting_approval" if held else "indicative_sent"}


def answer(text: str, language: str, context: dict | None = None, *, today: date | None = None, guest_text: str | None = None, normalized: dict | None = None):
    """Return a reply, checkpointable context and routing status, or defer to meetings."""
    ctx = dict(context or {})
    for key in (normalized or {}).get("invalid_fields", []):
        if key in {"guests", "nights", "time", "city"}:
            ctx.pop(key, None)
            ctx.pop("offered", None)
        if key == "nights":
            ctx.pop("departure", None)
    plain = folded(text.strip())
    fr = language == "fr"
    today = today or date.today()

    def reply(en, french, status="indicative_sent"):
        return {"reply": french if fr else en, "context": ctx, "status": status}

    def ask(key):
        ctx["asked"] = key
        return reply(*QUESTIONS[key], "awaiting_details")

    current = folded(guest_text or text)
    source = plain + " " + current if current != plain else plain
    compare = bool(re.search(r"compar|differen|versus|\bvs\b|ecart", current)
                   and re.search(r"single|individuel", current)
                   and re.search(r"twin|double|shared|partag", current))
    rooming = "" if compare else current
    intake = bool(re.search(r"gather(?:ing)? requirements|group brief|group requirements|besoins du groupe|cahier des charges|recueillir les besoins", source))
    large_count = re.search(r"\b(\d{1,5})\s+(?:guests?|people|persons?|personnes?|attendees?|participants?|adultes?)\b", source)
    if not large_count:
        large_count = re.search(r"\b(?:group of|groupe de|party of|nous serons)\s+(\d{1,5})\b", source)
    large = bool(large_count and int(large_count[1]) >= 7 or (normalized or {}).get("guests", 0) >= 7)
    overnight = re.search(r"overnight|residentiel|residential|\bstay\b|lodging|accommodation|bedrooms?|room block|sleeping rooms?|hebergement|chambres?|sejour|nuits?|nights?", source)
    meeting = re.search(r"\b(meetings?|seminars?|seminaires?|reunions?|conference|salle|banquet|event space|for our event|pour notre evenement)\b", plain)
    group = bool(ctx.get("group") or intake or large or re.search(r"room block|group stay|group lodging|sejour de groupe|bloc de chambres", source))
    lodging_requested = group and (overnight or ctx.get("service") == "stay" or (normalized or {}).get("service") == "stay")
    # A residential group needs accommodation even when the model classified
    # the attached meeting-room requirement as the primary service.
    if ((normalized or {}).get("service") == "meeting" or meeting) and not lodging_requested:
        return None
    explicit = next((name for name, pattern in SERVICES.items() if re.search(rf"\b(?:{pattern})\b", plain)), None)
    if group and (overnight or intake or ctx.get("service") == "stay" or not explicit and not meeting and (ctx.get("city") or
            re.search(r"\b(group|groupe|guests|block)\b", source) and dates_in(source, today))):
        explicit = "stay"
    if normalized and normalized.get("service") in SERVICES:
        explicit = normalized["service"]
    if re.search(r"what can you do|how can you help|que (?:pouvez|peux).{0,6}faire", current):
        return reply("I can compare hotel stays and group room blocks, find meeting spaces, restaurants or spa treatments, and help prepare a request for the hotel team. Which city or service do you have in mind?",
                     "Je peux comparer des séjours et des blocs de chambres, rechercher des salles, restaurants ou spas et préparer votre demande pour l’équipe. Quelle ville ou prestation vous intéresse ?")
    if not explicit and re.search(r"reservation|booking|disponibilite", plain):
        named_city = next((c for c in CITIES if re.search(rf"\b{c.casefold()}\b", source)), None)
        if named_city and not re.search(r"cancel|annul|modif|change|reference", plain):
            ctx["city"] = named_city
            if not ctx.get("service"):
                ctx["asked"] = "service"
                return reply(f"For {named_city}, are you looking for a hotel stay, a meeting space, dining or a spa appointment?",
                             f"À {named_city}, cherchez-vous un séjour, une salle de réunion, une table ou un rendez-vous au spa ?", "awaiting_details")
    if re.search(r"\b(cancel(?:lation|led)? (?:policy|terms|fees?)|(?:can|may) i cancel|free cancellation|conditions d.annulation|politique d.annulation|puis.je annuler|frais d.annulation|annulation gratuite)\b", plain):
        return reply("Cancellation terms depend on the selected rate. The demo team can review a fictional booking reference.",
                     "Les conditions d’annulation dépendent du tarif choisi. L’équipe de démonstration peut étudier une référence fictive.")
    # Normalized stay searches often label a date "check-in" or include past
    # amenity preferences. Only the guest's current question should trigger an FAQ.
    faq_text = folded(guest_text) if guest_text is not None else plain
    dated_stay = re.search(r"\b(?:check[ -]?(?:in|out)|arrival|arrivee)\s*(?:date|on|le|:)?\s*\d", faq_text)
    for item in CATALOG["faq"]:
        if not group and not dated_stay and re.search(r"\b(?:" + item["terms"] + r")", faq_text):
            return reply(item["en"], item["fr"])

    action = None
    if re.search(r"\b(cancel|annuler|annule|annulation)\b", plain):
        action = "cancel"
    elif re.search(r"(?:change|amend|modify|reschedule|modifi\w*|decaler)\s+(?:(?:my|our|an existing|the|ma|mon|notre|la)\s+)?(?:existing |hotel )?(?:booking|reservation|sejour)", plain):
        action = "modify"
    if action or ctx.get("service") in {"cancel", "modify"} and not explicit:
        if action and action != ctx.get("service"):
            ctx = {"service": action}
        ref = re.search(r"\bDEMO-[A-Z0-9]{2,12}\b", text.upper())
        if ref:
            ctx["reference"] = ref[0]
        if not ctx.get("reference"):
            return ask("reference")
        if ctx["service"] == "modify":
            if action and re.search(r"\b(?:to|au|vers|pour)\b", plain):
                ctx["change"] = text.strip()
            elif ctx.get("asked") == "change" and not ref:
                ctx["change"] = text.strip()
            if not ctx.get("change"):
                return ask("change")
        ctx.pop("asked", None)
        requested = "cancellation" if ctx["service"] == "cancel" else "change"
        demande = "d’annulation" if ctx["service"] == "cancel" else "de modification"
        detail = " — " + ctx["change"] if ctx.get("change") else ""
        return reply(f"The team can review the {requested} request for {ctx['reference']}{detail}. The booking remains unchanged.",
                     f"L’équipe peut étudier la demande {demande} du dossier {ctx['reference']}{detail}. La réservation reste inchangée.", "awaiting_approval")

    previous_options = ctx.pop("price_options", [])
    previous_choice = ctx.pop("chosen_price_option", None)
    previous = ctx.get("service")
    if explicit and explicit != previous:
        ctx = {"service": explicit}
        if context and context.get("city"):
            ctx["city"] = context["city"]
    service = ctx.get("service")
    if group and service == "stay":
        ctx["group"] = True
        if intake:
            ctx["intake"] = True
        group_requirements(ctx, source, rooming)
        if normalized is None and large_count and (not ctx.get("guests") or not meeting and not re.search(r"dinner|dining|repas|meal", current)):
            ctx["guests"] = int(large_count[1])
    if service not in SERVICES:
        if re.search(r"\b(hello|hi|bonjour|salut|help|aide|reservation|book|reserver|services|concierge)\b", plain):
            return ask("service")
        return None

    commitment = re.search(r"\b(book|reserve|reserver|reservez|confirmez|confirm|je confirme)\b", plain)
    if commitment and not re.search(r"\b(?:how|can i|comment|puis.je|don.t|do not|ne pas|sans)\b", plain):
        ctx["requested"] = True
    if re.search(r"\b(just (?:looking|browsing)|only search|juste regarder|sans reserver)\b", plain):
        ctx.pop("requested", None)
    for word, value in NUMBER_WORDS.items():
        plain = re.sub(rf"\b{word}\b", str(value), plain)
    asked = ctx.get("asked")
    cities = [c for c in CITIES if re.search(rf"\b{c.casefold()}\b", plain)]
    comparisons = ctx.get("compare", [])
    if len(cities) > 1:
        comparisons = cities
    elif cities:
        comparisons = []
        ctx.pop("compare", None)
    if comparisons and service == "stay":
        ctx["compare"] = comparisons
        ctx.pop("city", None)
        comparable = []
        for c in comparisons:
            rooms = [(rate, prop["name"], name) for prop in PROPERTIES if prop["city"] == c
                     for name, capacity, rate in prop["rooms"] if capacity >= ctx.get("guests", 1)]
            if rooms:
                rate, hotel, name = min(rooms)
                comparable.append((rate, c, hotel, name))
        lines = [f"• {c} · {hotel} · {name} — {rate} €" for rate, c, hotel, name in sorted(comparable)]
        ctx["asked"] = "city"
        return reply("Indicative nightly starting rates:\n" + "\n".join(lines) + "\nWhich city should I check?",
                     "Tarifs indicatifs par nuit, à partir de :\n" + "\n".join(lines) + "\nQuelle ville souhaitez-vous explorer ?", "awaiting_details")
    city = (normalized or {}).get("city") or (cities[-1] if cities else None)
    if city:
        ctx["city"] = city
    elif asked == "city" or re.search(r"\b(?:london|rome|berlin|madrid|new york|londres)\b", plain):
        ctx.pop("city", None)
        return ask("city")
    properties = [p for p in PROPERTIES if p["city"] == ctx.get("city")]
    if service != "stay" and properties and not any(p.get(service) for p in properties):
        alternatives = ", ".join(sorted({p["city"] for p in PROPERTIES if p.get(service)}))
        ctx.pop("offered", None)
        return reply(f"Our demo catalogue has no {service} in {ctx['city']}. You can explore {alternatives}.",
                     f"Notre catalogue de démonstration ne propose pas de {service} à {ctx['city']}. Vous pouvez explorer {alternatives}.")
    browsing = re.search(r"\b(show|list|compare|which|recommend|browse|options|what hotels|quels?|quelles?|comparer|recommandez|montr\w*)\b", plain)
    if browsing and not ctx.get("requested") and properties and not re.search(r"\b\d", plain) and not ctx.get("date"):
        listings = []
        for prop in properties:
            if service == "stay":
                rate = min(room[2] for room in prop["rooms"])
                listings.append(f"{prop['name']} — " + (f"dès {rate} € par nuit" if fr else f"from €{rate} per night"))
            elif prop.get(service):
                name, seats, start, end, rate = prop[service]
                listings.append(f"{name} · {prop['name']} — {start}–{end}, {rate} €")
        ctx["asked"] = "date"
        places = "\n".join("• " + listing for listing in listings)
        return reply(f"In our demo catalogue for {ctx['city']}:\n{places}\nWhat date would suit you?",
                     f"Dans notre catalogue de démonstration à {ctx['city']} :\n{places}\nQuelle date vous conviendrait ?", "awaiting_details")
    if normalized is not None:
        # The agent's typed memory update is authoritative; only ISO dates
        # and validated bounds cross this boundary. No natural-language parse.
        if normalized.get("date_status") == "uncertain":
            for key in ("date", "nights", "departure", "date_evidence"):
                ctx.pop(key, None)
        if normalized.get("date_status") == "set":
            ctx["date"] = normalized["date"]
            if normalized.get("date_evidence"):
                ctx["date_evidence"] = normalized["date_evidence"]
            if "nights" in normalized:
                ctx["nights"] = normalized["nights"]
    else:
        # The guest's explicit dates take precedence over model paraphrases.
        date_pattern = rf"\b{MONTH}\b|\b\d{{1,4}}[/.-]\d{{1,2}}[/.-]\d{{1,4}}\b"
        original_dates = dates_in(current, today)
        dates = original_dates if original_dates or re.search(date_pattern, current) else dates_in(plain, today)
        if dates and (dates[0] < today or len(dates) > 2 or len(dates) == 2 and dates[1] <= dates[0]):
            for key in ("date", "nights", "departure", "date_evidence"):
                ctx.pop(key, None)
            return ask("date")
        if dates:
            ctx["date"] = dates[0].isoformat()
            if service == "stay" and len(dates) > 1:
                ctx["nights"] = (dates[-1] - dates[0]).days
        elif re.search(date_pattern, source):
            for key in ("date", "nights", "departure", "date_evidence"):
                ctx.pop(key, None)
            return ask("date")
    # "Up to six guests" is a capacity requirement. Only monetary amounts are budgets.
    budget = re.search(r"\b(?:under|below|up to|max(?:imum)?|budget(?: of| de)?|moins de|jusqu.a)\s*"
                       r"(?:€\s*(\d{1,7})\b|(\d{1,7})\s*(?:€|eur(?:os?)?\b))", plain)
    if budget:
        ctx["budget_eur"] = int(budget[1] or budget[2])
    if normalized is None:
        guests = re.search(r"\b(\d+)\s+(?:people|persons?|personnes?|guests?|adults?|adultes?|convives?|couverts?)\b", plain)
        if not guests:
            guests = re.search(r"\b(?:for|pour|party of|table of|table de) (\d+)\b(?!\s*(?:nights?|nuits?|jours?|days?|[:h]|am|pm|p\.?m|a\.?m))", plain)
        adults = re.search(r"\b(\d+)\s+(?:adults?|adultes?)\b", plain)
        children = re.search(r"\b(\d+)\s+(?:kids?|children|child|enfants?)\b", plain)
        if not guests:
            guests = re.search(r"\b(\d+)\s+(?:of us|d.entre nous)\b", plain)
        nights = re.search(r"\b(\d+)\s*(?:nights?|nuits?)\b", plain)
        if guests and not (ctx.get("group") and ctx.get("guests") and
                           re.search(r"(?:(?:meeting|dinner|lunch|repas|reunion) (?:space )?(?:for|pour))", plain)):
            ctx["guests"] = int(guests[1])
        if adults and children:
            ctx["guests"] = int(adults[1]) + int(children[1])
        if nights:
            ctx["nights"] = int(nights[1])
        if asked in {"nights", "guests"} and plain.strip(". !").isdigit():
            ctx[asked] = int(plain.strip(". !"))
        time = clock_time(plain, asked)
        if time:
            ctx["time"] = time
    else:
        for key in ("guests", "nights", "time"):
            if key in normalized:
                ctx[key] = normalized[key]
    for field in ("city", "date", "nights" if service == "stay" else "time", "guests"):
        if not ctx.get(field) or field == "nights" and not 1 <= ctx[field] <= 365:
            return ask(field)
    ctx.pop("asked", None)
    if service == "stay":
        ctx["departure"] = (date.fromisoformat(ctx["date"]) + timedelta(days=ctx["nights"])).isoformat()
    if service == "stay" and (ctx.get("group") or ctx["guests"] >= 7):
        group_requirements(ctx, source, rooming)
        return group_reply(ctx, fr, intake, compare, current)
    def matching_options(ctx):
        options = []
        for prop in PROPERTIES:
            if prop["city"] != ctx["city"]:
                continue
            if service == "stay":
                for name, capacity, rate in prop["rooms"]:
                    if (capacity >= ctx["guests"] and rate <= ctx.get("budget_eur", rate)
                            and room_stock(prop, name, ctx["date"], ctx["nights"]) > 0):
                        total = rate * ctx["nights"]
                        options.append(f"{prop['name']} · {name} — {total} €")
            else:
                offering = prop.get(service)
                if offering:
                    name, seats, start, end, rate = offering
                    if seats >= ctx["guests"] and start <= ctx["time"] < end and rate <= ctx.get("budget_eur", rate):
                        unit = ("menu indicatif" if fr else "sample menu") if service == "restaurant" else ("soin de 60 min" if fr else "60-minute treatment")
                        duration = 60 if service == "spa" else 90
                        if (minutes(ctx["time"]) + duration > minutes(end)
                                or blocked(name, ctx["date"], time=ctx["time"], duration=duration)):
                            continue
                        options.append(f"{name} · {prop['name']} — {unit} {rate} €")
        return options

    options = matching_options(ctx)
    if not options:
        ctx.pop("offered", None)
        en = "The demo catalogue has no matching option for the requested date and criteria."
        french = "Le catalogue de démonstration ne propose pas d’option correspondante pour cette date et ces critères."
        arrival = date.fromisoformat(ctx["date"])
        for offset in range(1, 15):
            alternate = dict(ctx, date=(arrival + timedelta(days=offset)).isoformat())
            if matches := matching_options(alternate):
                en += f" Indicative alternative: {alternate['date']} — {matches[0]}."
                french += f" Alternative indicative : {alternate['date']} — {matches[0]}."
                break
        return reply(en + " Would you like to change the date, time, party size or city?",
                     french + " Souhaitez-vous changer de date, d’horaire, d’effectif ou de ville ?")
    ctx["price_options"] = options
    if previous_choice in options:
        ctx["chosen_price_option"] = previous_choice
    if len(options) == 1:
        ctx["chosen_price_option"] = options[0]
    elif previous_options and re.search(r"\b(book|choose|take|select|reserve|réservez|choisis|prends)\b", guest_text or text, re.I):
        for i, ordinal in enumerate((r"first|premi[eè]re?", r"second|deuxième", r"third|troisième")):
            if re.search(rf"\b(?:{ordinal})\b", guest_text or text, re.I) and i < len(previous_options):
                if previous_options[i] in options:
                    ctx["chosen_price_option"] = previous_options[i]
                break
    if ctx.pop("requested", False):
        ctx["offered"] = True
        return reply(f"The team can review your {service} request for {ctx['guests']} in {ctx['city']} on {ctx['date']}. No reservation has been made.",
                     f"L’équipe peut étudier votre demande à {ctx['city']} le {ctx['date']}. Aucune réservation n’a été effectuée.", "awaiting_approval")
    ctx["offered"] = True
    when = ctx["date"] + (" · " + ctx["time"] if service != "stay" else "")
    duration = ""
    if service == "stay":
        night = "nuit" if fr else "night"
        duration = f" · {ctx['nights']} {night}{'s' if ctx['nights'] != 1 else ''}"
    terms = ("Tarif indicatif pour le séjour" if fr else "Indicative total for the stay") if service == "stay" else ("Tarif indicatif par personne" if fr else "Indicative price per person")
    guest = "personne" if fr else "guest"
    summary = f"{ctx['city']} · {when}{duration} · {ctx['guests']} {guest}{'s' if ctx['guests'] != 1 else ''}"
    result = summary + "\n" + "\n".join("• " + opt for opt in options) + "\n" + terms
    return reply(result + ". The team can check availability before booking.", result + ". L’équipe peut vérifier la disponibilité avant réservation.")
