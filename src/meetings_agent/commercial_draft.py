"""Editable EN/FR commercial emails assembled from the current enquiry and offers."""
import re


# Each template has a subject and an action for its recipient. Only the booking
# email goes to the organiser; the other templates request terms from the hotel.
TEMPLATES = {
    "book": (
        ("Please confirm your booking details", "Please review the details below before we request a booking."),
        ("Votre accord avant réservation", "Merci de vérifier les détails ci-dessous avant la demande de réservation."),
    ),
    "discount": (
        ("Discount request for review", "Could you consider the organiser’s requested discount for the enquiry below?"),
        ("Demande de remise à étudier", "Pourriez-vous étudier la remise demandée par l’organisateur pour le dossier ci-dessous ?"),
    ),
    "hold": (
        ("Request for a provisional hold", "Could you place a provisional hold for the enquiry below?"),
        ("Demande de mise en option", "Pourriez-vous poser une option pour la demande ci-dessous ?"),
    ),
    "quote": (
        ("Request for a formal quote", "Could you prepare an itemised quote for the enquiry below?"),
        ("Demande de devis", "Pourriez-vous établir un devis détaillé pour la demande ci-dessous ?"),
    ),
    "modify": (
        ("Booking amendment request", "Could you review the requested change to the following booking?"),
        ("Demande de modification de réservation", "Pourriez-vous étudier la modification demandée pour la réservation ci-dessous ?"),
    ),
    "cancel": (
        ("Booking cancellation request", "Could you check the cancellation terms for the following booking?"),
        ("Demande d’annulation de réservation", "Pourriez-vous vérifier les conditions d’annulation de la réservation ci-dessous ?"),
    ),
    "review": (
        ("Enquiry for hotel review", "Could you review the following enquiry and advise on the next step?"),
        ("Demande à étudier par l’hôtel", "Pourriez-vous étudier cette demande et nous indiquer la suite à donner ?"),
    ),
}


def _purpose(state):
    if state.get("commercial_action") in TEMPLATES:
        return state["commercial_action"]
    service = state.get("concierge_context", {}).get("service")
    if service in {"cancel", "modify"}:
        return service
    if state.get("discount_request"):
        return "discount"
    request = state.get("commercial_request") or state.get("event", {}).get("text", "")
    for name, pattern in (
        ("cancel", r"\b(?:cancel|annul)"),
        ("modify", r"\b(?:amend|reschedul|modif|change (?:my|our|the) (?:booking|reservation))"),
        ("discount", r"\b(?:discount|remise|réduction|négoci|negotia)"),
        ("quote", r"\b(?:quote|quotation|devis)\b"),
        ("hold", r"\b(?:hold|bloqu|blocage|poser une option|mettre en option|mise en option)"),
        ("book", r"\b(?:book|reserv|réserv|confirm)"),
    ):
        if re.search(pattern, request, re.I):
            return name
    return "review"


def booking_email(state):
    """Use only the current room matches, selected offer and verified enquiry facts."""
    fr = state["language"] == "fr"
    facts = state.get("facts", {})
    ctx = state.get("concierge_context", {})
    req = ctx.get("requirements", {})
    offer = state.get("selected_offer") or {}
    availability = state.get("availability") or {}
    rooms = availability.get("rooms", [])
    selected_room = availability.get("selected_room")
    if selected_room not in rooms:
        selected_room = None
    purpose = _purpose(state)
    subject, intro = TEMPLATES[purpose][fr]
    rows = []

    def add(en, french, value):
        if value is not None and value != "" and value != []:
            if isinstance(value, (tuple, list)):
                value = ", ".join(map(str, value))
            rows.append(f"• {french if fr else en}: {value}")

    service_names = {"stay": ("Lodging", "Hébergement"), "restaurant": ("Dining", "Restauration"),
                     "spa": ("Spa", "Spa"), "meeting": ("Meeting", "Réunion")}
    if ctx.get("service") in service_names:
        add("Service", "Prestation", service_names[ctx["service"]][fr])
    add("Event format", "Format de l’événement", ctx.get("event_format"))
    add("Other requirements", "Autres besoins", state.get("semantic_brief", {}).get("requirements"))
    add("Reference", "Référence", ctx.get("reference"))
    record = state.get("existing_reservation", {})
    if record:
        add("Current booking", "Réservation actuelle", [record[k] for k in ("city", "hotel", "name", "date", "departure", "start", "end") if record.get(k)])
        add("Guests currently booked", "Effectif réservé", record.get("guests"))
    add("Requested change", "Modification souhaitée", ctx.get("change"))
    add("Destination", "Destination", (selected_room or {}).get("city") or ctx.get("city")
        or offer.get("city") or facts.get("comparison_cities") or facts.get("ville"))
    service_option = state.get("selected_option") or {}
    add("Hotel", "Hôtel", offer.get("hotel") or service_option.get("hotel"))
    if service_option.get("per_person_eur") is not None:
        add("Selected service", "Prestation choisie", service_option.get("name"))
        add("Indicative price per person", "Tarif indicatif par personne", f"{service_option['per_person_eur']} €")
    add("Date", "Date", ctx.get("date") or offer.get("arrival") or facts.get("date"))
    add("Departure", "Départ", ctx.get("departure") or offer.get("departure"))
    add("Nights", "Nuits", ctx.get("nights") or offer.get("nights"))
    add("Group size", "Effectif", ctx.get("guests") or offer.get("guests") or facts.get("effectif"))
    times = [facts[k] for k in ("debut", "fin") if facts.get(k)]
    add("Time", "Horaires", ctx.get("time") or req.get("times") or times)
    add("Layout", "Disposition", facts.get("disposition") or req.get("layout"))
    add("Equipment", "Équipements", facts.get("equipements") or req.get("equipment"))
    add("Bedrooms", "Chambres", offer.get("rooms") or req.get("room_count"))
    add("Occupancy", "Occupation", offer.get("occupancy") or req.get("occupancy"))
    add("Dietary requirements", "Régimes alimentaires", req.get("dietary"))
    for key, en, french in (("meeting", "Meeting space", "Salle de réunion"), ("dining", "Group dining", "Repas de groupe")):
        if key in req:
            value = req[key]
            if isinstance(value, bool):
                value = ("oui" if fr else "yes") if value else ("non" if fr else "no")
            add(en, french, value)
    if ctx.get("budget_eur"):
        add("Budget", "Budget", f"{ctx['budget_eur']} €")
    for room in offer.get("allocation", []):
        add("Room allocation", "Répartition", f"{room['rooms']} × {room['room_type']}")
    for room in ([selected_room] if selected_room else rooms):
        description = " · ".join(filter(None, (room.get("hotel"), room.get("name"))))
        if room.get("total_eur") is not None:
            basis = "location de salle pour le créneau demandé" if fr else "room hire for the requested time"
            price = f"{room['total_eur']:.2f}".rstrip("0").rstrip(".")
            description += f" — {price.replace('.', ',') if fr else price} € ({basis})"
        add("Indicative venue", "Salle proposée à titre indicatif", description)
    if offer.get("total_eur") is not None:
        add("Indicative lodging total", "Total indicatif hébergement", f"{offer['total_eur']} €")
    elif ctx.get("chosen_price_option"):
        add("Selected indicative option", "Option indicative retenue", ctx["chosen_price_option"])
    elif state.get("offers"):
        for item in state["offers"]:
            add("Indicative lodging option", "Option indicative hébergement",
                f"{item['hotel']} · {item.get('occupancy') or item.get('name') or ''} — {item['total_eur']} €")
    else:
        add("Indicative options", "Options indicatives", ctx.get("price_options"))
    add("Discount requested", "Remise demandée", state.get("discount_request"))
    if purpose in {"quote", "hold", "review"} and state.get("commercial_request"):
        # Keep a requested hold deadline or quote condition visible; long quoted mail
        # can otherwise exceed the review form's limit or duplicate the entire thread.
        request = " ".join(state["commercial_request"].split())
        add("Organiser’s wording", "Message de l’organisateur", request if len(request) <= 500 else request[:499] + "…")

    if purpose == "book":
        room = selected_room or (rooms[0] if len(rooms) == 1 else {})
        priced_choice = service_option.get("per_person_eur") is not None or offer.get("total_eur") is not None or room.get("total_eur") is not None or ctx.get("chosen_price_option")
        if priced_choice:
            next_step = ("Souhaitez-vous que nous demandions la réservation aux conditions indicatives ci-dessus ?"
                         if fr else "Would you like us to proceed with a booking request at the indicative price shown above?")
        elif len(rooms) > 1 or state.get("offers") or ctx.get("price_options"):
            next_step = ("Quelle option souhaitez-vous soumettre à l’hôtel pour confirmation du tarif et de la disponibilité ?"
                         if fr else "Which option would you like the hotel to check for final pricing and availability?")
        else:
            next_step = ("Ces détails vous conviennent-ils pour que l’hôtel vérifie la disponibilité et le tarif ?"
                         if fr else "Are these details correct for the hotel to check availability and pricing?")
        next_step += (" Le tarif et la réservation restent à confirmer." if fr else " The hotel must confirm the final price and availability.")
    else:
        next_step = {
            "discount": ("Please confirm whether you can offer this discount, the resulting total and any conditions.",
                         "Le tarif et la réservation restent à confirmer. Merci de préciser si la remise est possible, le total proposé et les conditions."),
            "hold": ("Please confirm availability, when the hold would expire and any deposit required.",
                     "Merci de préciser la disponibilité, la date d’expiration de l’option et tout acompte requis."),
            "quote": ("Please include the total, what is included, any additional charges and how long the quote is valid.",
                      "Merci de préciser le montant total, les prestations incluses, les suppléments et la durée de validité du devis."),
            "modify": ("Please confirm whether the change is possible and specify any price difference before applying it.",
                       "Merci de préciser la faisabilité de la modification et tout écart tarifaire avant de l’appliquer."),
            "cancel": ("Please advise on the deadline, any fees and the authorisation needed before cancelling.",
                       "Merci d’indiquer le délai, les frais éventuels et l’accord requis avant toute annulation."),
            "review": ("Please let us know which requirements can be met and which details still need confirmation.",
                       "Merci de préciser les besoins que vous pouvez satisfaire et les points restant à valider."),
        }[purpose][fr]
    heading = ("Objet : " if fr else "Subject: ") + subject
    greeting = "Bonjour," if fr else ("Hello," if purpose == "book" else "Hello hotel team,")
    signoff = "Bien cordialement,\nL’équipe commerciale" if fr else "Kind regards,\nThe sales team"
    return "\n\n".join(filter(None, (heading, greeting, intro, "\n".join(rows), next_step, signoff)))
