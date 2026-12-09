"""Write the editable email from the current revision's facts and indicative offers."""


def booking_email(state):
    fr = state["language"] == "fr"
    facts = state.get("facts", {})
    ctx = state.get("concierge_context", {})
    req = ctx.get("requirements", {})
    offer = state.get("selected_offer") or {}
    rows = []

    def add(en, french, value):
        if value is not None and value != "" and value != []:
            if isinstance(value, (tuple, list)):
                value = ", ".join(map(str, value))
            rows.append(f"• {french if fr else en}: {value}")

    add("Service", "Service", ctx.get("service"))
    add("Reference", "Référence", ctx.get("reference"))
    add("Destination", "Destination", ctx.get("city") or facts.get("ville"))
    add("Hotel", "Hôtel", offer.get("hotel"))
    add("Previously matched meeting rooms", "Salles proposées à titre indicatif",
        [room["name"] for room in state.get("availability", {}).get("rooms", [])])
    add("Date", "Date", ctx.get("date") or facts.get("date"))
    add("Departure", "Départ", ctx.get("departure"))
    add("Nights", "Nuits", ctx.get("nights"))
    add("Group size", "Effectif", ctx.get("guests") or facts.get("effectif"))
    times = [facts[k] for k in ("debut", "fin") if facts.get(k)]
    add("Time", "Horaires", ctx.get("time") or req.get("times") or times)
    add("Layout", "Disposition", facts.get("disposition") or req.get("layout"))
    add("Equipment", "Équipements", facts.get("equipements") or req.get("equipment"))
    add("Bedrooms", "Chambres", offer.get("rooms") or req.get("room_count"))
    add("Occupancy", "Occupation", req.get("occupancy"))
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
    if offer:
        add("Indicative lodging total", "Total indicatif hébergement", f"{offer['total_eur']} €")
    elif ctx.get("chosen_price_option"):
        add("Selected indicative option", "Option indicative retenue", ctx["chosen_price_option"])
    elif state.get("offers"):
        for item in state["offers"]:
            add("Indicative lodging option", "Option indicative hébergement",
                f"{item['hotel']} ({item['occupancy']}) — {item['total_eur']} €")
    else:
        add("Indicative options", "Options indicatives", ctx.get("price_options"))
    discount = state.get("discount_request")
    if discount:
        add("Discount requested, subject to hotel approval", "Remise demandée, sous réserve d’accord", discount)
    if state.get("commercial_request"):
        add("Your request", "Votre demande", state["commercial_request"])
    if offer or ctx.get("chosen_price_option"):
        question = ("Souhaitez-vous poursuivre sur la base de ce tarif indicatif, sous réserve de validation par l’hôtel ?"
                    if fr else "Would you like to proceed at the indicative price above, subject to hotel confirmation?")
    elif state.get("offers") or ctx.get("price_options"):
        question = ("Quelle option souhaitez-vous soumettre à l’hôtel pour confirmation du tarif et de la disponibilité ?"
                    if fr else "Which option would you like the hotel to check for final pricing and availability?")
    else:
        question = ("Ces détails vous conviennent-ils pour que l’hôtel vérifie la disponibilité et le tarif ?"
                    if fr else "Are these details correct for the hotel to check availability and pricing?")
    closing = ("Le tarif et la réservation restent à confirmer.\n\nL’équipe commerciale" if fr else
               "The hotel will need to confirm the final price and availability.\n\nThe sales team")
    return "\n\n".join(["Bonjour," if fr else "Hello,", "\n".join(rows), question, closing])
