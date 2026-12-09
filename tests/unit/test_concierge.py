from datetime import date

import pytest

from meetings_agent.concierge import CATALOG, answer

TODAY = date(2026, 12, 9)


def turn(text, prior=None, lang="en"):
    return answer(text, lang, prior and prior["context"], today=TODAY)


def test_partial_stay_then_family_corrections_and_review():
    start = turn("I’m looking for a hotel")
    assert start["context"]["asked"] == "city"
    details = turn("Nice, March 18–20, 2027", start)
    assert details["context"]["asked"] == "guests"
    family = turn("2 adults and two kids", details)
    assert "Suite Riviera — 540 €" in family["reply"]
    revised = turn("Actually, 6 guests", family)
    assert "Suite Riviera" not in revised["reply"]
    assert "Appartement des Oliviers — 690 €" in revised["reply"]
    assert family["context"]["guests"] == 4
    held = turn("Book it please", revised)
    assert held["status"] == "awaiting_approval"
    assert "No reservation has been made" in held["reply"]


def test_french_table_then_switch_service_and_ask_a_policy_question():
    first = turn("On cherche une table à Toulouse demain pour trois personnes", lang="fr")
    assert first["context"]["asked"] == "time"
    dinner = turn("19 h 30", first, "fr")
    assert "La Cour Rose" in dinner["reply"]
    assert dinner["context"]["time"] == "19:30"
    faq = turn("et pour les allergies ?", dinner, "fr")
    assert "chef" in faq["reply"]
    assert faq["context"] == dinner["context"]
    spa = turn("Et le spa ?", faq, "fr")
    assert "ne propose pas de spa à Toulouse" in spa["reply"]
    lyon = turn("Alors à Lyon", spa, "fr")
    assert lyon["context"]["asked"] == "date"


def test_spa_end_time_party_size_and_fresh_offer():
    late = turn("Spa for two in Marseille tomorrow at 7 pm")
    assert "no matching option" in late["reply"]
    revised = turn("Make it 6:30 pm", late)
    assert "Les Bains du Port" in revised["reply"]
    group = turn("Actually five guests", revised)
    assert "no matching option" in group["reply"]
    assert not group["context"].get("offered")


def test_change_cancel_and_faq_do_not_change_any_booking():
    faq = turn("Can I cancel a booking for free?")
    assert "depend on the selected rate" in faq["reply"]
    cancel = turn("Cancel my reservation")
    assert cancel["context"]["asked"] == "reference"
    held = turn("DEMO-1042", cancel)
    assert held["status"] == "awaiting_approval" and "remains unchanged" in held["reply"]
    change = turn("Modifier ma réservation DEMO-1042", lang="fr")
    assert change["context"]["asked"] == "change"
    held = turn("Arriver vendredi au lieu de jeudi", change, "fr")
    assert held["status"] == "awaiting_approval" and "vendredi" in held["reply"]


def test_budget_unsupported_destination_invalid_date_and_closed_service():
    start = turn("A hotel in London for two nights")
    assert start["context"]["asked"] == "city"
    rooms = turn("Lyon on 2027-03-19 for two nights, two guests, under €130", start)
    assert "Chambre Soie — 250 €" in rooms["reply"]
    assert "Deux Rives" not in rooms["reply"]
    invalid = turn("Actually February 31 2027", rooms)
    assert invalid["context"]["asked"] == "date" and "date" not in invalid["context"]
    closed = turn("Is there a restaurant in Strasbourg?")
    assert "no restaurant" in closed["reply"]
    assert len({p["city"] for p in CATALOG["properties"]}) == 8


@pytest.mark.parametrize("text", ["Plan a meeting at a hotel in Nice", "Une salle à Lyon",
    "Please reserve the room for our event", "45 participants", "Où est ma valise perdue ?"])
def test_defer_to_existing_meeting_and_review_graph(text):
    assert turn(text) is None


def test_browsing_is_useful_before_dates_are_known():
    browse = turn("Which hotels do you recommend in Lyon?")
    assert "Hôtel des Deux Rives" in browse["reply"] and "Hôtel des Canuts" in browse["reply"]
    assert "per night" in browse["reply"] and browse["context"]["asked"] == "date"


def test_explicit_reservation_is_held_even_if_details_arrive_later():
    start = turn("Please book a table for 3 people in Toulouse tomorrow")
    assert start["context"]["asked"] == "time"
    held = turn("At 8 pm.", start)
    assert held["status"] == "awaiting_approval"
    assert "No reservation has been made" in held["reply"]


def test_sold_out_room_checks_every_night_but_not_checkout_date():
    first = turn("A hotel in Paris on March 18, 2027 for 4 guests for one night")
    assert "Suite Atelier" in first["reply"]
    longer = turn("Make it 2 nights", first)
    assert "no matching option" in longer["reply"]
    past = turn("Actually March 18, 2025", first)
    assert past["context"]["asked"] == "date" and "date" not in past["context"]


@pytest.mark.parametrize(("query", "before", "conflict", "after", "name"), [
    ("Spa in Nice March 18 2027 for two guests", "14:00", "14:30", "16:30", "Cabine Azur"),
    ("Dinner in Toulouse March 19 2027 for two guests", "16:30", "17:00", "18:00", None),
])
def test_service_duration_checks_blocked_slots(query, before, conflict, after, name):
    first = turn(query)
    possible = turn(before, first)
    assert "no matching option" not in possible["reply"]
    unavailable = turn(conflict, possible)
    assert "no matching option" in unavailable["reply"]
    result = turn(after, unavailable)
    assert name in result["reply"] if name else "no matching option" in result["reply"]


def test_compare_destinations_then_choose():
    first = turn("Compare hotels in Nice and Toulouse")
    assert "Nice" in first["reply"] and "Toulouse" in first["reply"]
    assert first["reply"].index("120 €") < first["reply"].index("165 €")
    second = turn("How about Toulouse?", first)
    assert second["context"]["city"] == "Toulouse" and second["context"]["asked"] == "date"


def test_model_added_date_labels_do_not_turn_rate_search_into_faq():
    from meetings_agent.concierge import answer
    result = answer("hotel stay in Bordeaux check-in 2027-04-09 for 2 guests for 2 nights",
                    "en", today=date(2026, 12, 9), guest_text="A weekend away in Bordeaux. How much?")
    assert "270 €" in result["reply"]
    assert result["context"]["city"] == "Bordeaux"


def test_capacity_correction_does_not_set_a_six_euro_budget():
    start = turn("I am looking for a family hotel in Nice on March 18, 2027 for two nights, with two adults and two kids.")
    for correction in ("Actually, there will be six of us. Which option still fits everyone?",
                       "Stay in Nice 2027-03-18 for 2 nights. Which option can accommodate up to 6 guests?"):
        result = turn(correction, start)
        assert result["context"]["guests"] == 6 and "budget_eur" not in result["context"]
        assert "Appartement des Oliviers — 690 €" in result["reply"] and "Suite Riviera" not in result["reply"]


def test_actual_lyon_group_conversation_and_group_brief():
    welcome = turn("what can you do")
    lyon = turn("i want to check the reservation for lyon", welcome)
    group = turn("I'm looking at March 17 to 19, 2027 for 100 guests.", lyon)
    assert [(o["rooms"], o["total_eur"]) for o in group["offers"]] == [(50, 13060), (50, 14360), (50, 15500)]
    for o in group["offers"]:
        assert (o["arrival"], o["departure"], o["nights"], o["guests"]) == ("2027-03-17", "2027-03-19", 2, 100)
        assert sum(a["rooms"] for a in o["allocation"]) == o["rooms"]
        assert sum(a["rooms"] * a["nightly_eur"] * o["nights"] for a in o["allocation"]) == o["total_eur"]
    same = turn("I'm organizing a large group of 100 and need help gathering requirements for the team.", group)
    assert same["context"]["intake"] and same["offers"] == group["offers"]
    assert "single occupancy or shared rooms" in same["reply"]
    narrowed = turn("Single rooms, a meeting for 100 and dinner for 90 people, please.", same)
    assert len(narrowed["offers"]) == 1
    offer = narrowed["offers"][0]
    assert (offer["hotel"], offer["guests"], offer["rooms"], offer["total_eur"]) == ("Hôtel du Parc Lumière", 100, 100, 31600)
    assert offer["services"]["dining"]["guests"] == 90
    assert offer["services"]["meeting"]["status"] == "needs_confirmation"
    technical = turn("We need a projector from 09:00 to 12:00; vegetarian catering.", narrowed)
    facts = technical["context"]["requirements"]
    assert (facts["equipment"], facts["times"], facts["dietary"]) == (["projector"], ["09:00", "12:00"], ["vegetarian"])


def test_combined_group_stay_and_meeting_in_french():
    group = turn("Séjour de groupe à Lyon du 17 au 19 mars 2027 pour 100 personnes, avec réunion et dîner.", lang="fr")
    assert group["context"]["guests"] == 100
    assert {o["hotel"] for o in group["offers"]} == {"Hôtel du Parc Lumière", "Hôtel de la Presqu’île"}
    assert all(set(o["services"]) == {"meeting", "dining"} for o in group["offers"])
    mixed = turn("60 chambres individuelles et 20 chambres doubles", group, "fr")
    assert mixed["context"]["occupancy"] == "mixed"
    assert all(o["rooms"] == 80 for o in mixed["offers"])
    assert "100 personnes" in mixed["reply"]


def test_block_stock_uses_night_with_fewest_rooms_and_excludes_checkout():
    from meetings_agent.concierge import PROPERTIES, room_stock
    canuts = next(p for p in PROPERTIES if p["name"] == "Hôtel des Canuts")
    assert room_stock(canuts, "Chambre Soie", "2027-03-17", 1) == 70
    assert room_stock(canuts, "Chambre Soie", "2027-03-17", 2) == 46
    parc = next(p for p in PROPERTIES if p["name"] == "Hôtel du Parc Lumière")
    assert room_stock(parc, "Chambre Parc", "2027-03-18", 1) == 93
    assert room_stock(parc, "Chambre Parc", "2027-03-18", 2) == 0
    none = turn("We need a hotel stay in Lyon for 5000 guests from March 17 to 19, 2027")
    assert none["offers"] == [] and none["context"]["guests"] == 5000


def test_rooming_corrections_and_flexible_mix():
    original = turn("100 guests in Lyon March 17–19, 2027, in 50 twin rooms")
    assert all(o["rooms"] == 50 for o in original["offers"])
    singles = turn("Actually, single occupancy please", original)
    assert singles["offers"] and all(o["rooms"] == 100 for o in singles["offers"])
    flexible = turn("Could we look at flexible occupancy?", singles)
    assert flexible["offers"] and all(o["occupancy"] == "flexible" for o in flexible["offers"])
    for o in flexible["offers"]:
        assert sum(a["rooms"] * a["capacity"] for a in o["allocation"]) >= 100


def test_compare_twin_and_single_is_a_quote_not_a_rooming_preference():
    group = turn("100 guests in Lyon March 17–19, 2027 for a group stay.")
    compare = turn("How do twin and single occupancy compare for this group?", group)
    quotes = {(o["hotel"], o["occupancy"]): o for o in compare["offers"]}
    hotel = "Hôtel du Parc Lumière"
    assert (quotes[hotel, "double"]["rooms"], quotes[hotel, "double"]["total_eur"]) == (50, 15500)
    assert (quotes[hotel, "single"]["rooms"], quotes[hotel, "single"]["total_eur"]) == (100, 31600)
    assert "single occupancy" in compare["reply"] and "shared occupancy" in compare["reply"]
    assert compare["context"].get("occupancy") is None
    singles = turn("Could we have single rooms instead?", compare)
    assert singles["context"]["occupancy"] == "single"
    assert singles["offers"] == [quotes[hotel, "single"]]
    french = turn("Quelle différence entre les chambres doubles et individuelles ?", singles, "fr")
    assert french["context"]["occupancy"] == "single"
    assert french["context"]["requirements"] == singles["context"]["requirements"]
    assert singles["offers"][0] in french["offers"]


def test_compare_two_named_group_cards_prices_the_exact_gap():
    group = turn("Group stay in Lyon March 17 to 19, 2027 for 100 guests")
    compared = turn("Can you compare Hôtel des Canuts and Hôtel de la Presqu’île?", group)
    assert "1300 € more than Hôtel des Canuts" in compared["reply"]
    assert compared["offers"] == group["offers"]


@pytest.mark.parametrize("dates", ["dec 25 2026 - dec 27 2026", "25–27 déc. 2026",
    "2026-12-25 to 2026-12-27", "25/12/2026 - 27/12/2026"])
def test_residential_date_followup(dates):
    first = turn("Un événement résidentiel pour 30 personnes à Lyon avec une salle de réunion", lang="fr")
    assert first["context"]["asked"] == "date"
    result = turn(dates, first, "fr")
    assert result["status"] == "indicative_sent"
    assert result["offers"]
    assert all((o["arrival"], o["departure"], o["guests"]) == ("2026-12-25", "2026-12-27", 30)
               for o in result["offers"])


@pytest.mark.parametrize("dates", ["02/03/2027", "Feb 30 2027", "Dec 27 2026 - Dec 25 2026"])
def test_invalid_date_correction_clears_old_range(dates):
    first = turn("Group stay in Lyon Dec 25–27 2026 for 30 guests")
    result = turn(dates, first)
    assert result["context"]["asked"] == "date"
    assert "date" not in result["context"] and "nights" not in result["context"]


def test_conflict_suggests_actual_available_future_date_without_changing_request():
    result = turn("Spa in Nice March 18 2027 at 15:00 for two guests")
    assert "Indicative alternative: 2027-03-19" in result["reply"]
    assert result["context"]["date"] == "2027-03-18"
    assert not result["context"].get("offered")


def test_invalid_typed_correction_does_not_reuse_previous_count():
    prior = answer("Group stay in Lyon Dec 25–27 2026 for 30 guests", "en", today=TODAY)
    result = answer("Actually -3 guests", "en", prior["context"], today=TODAY,
                    normalized={"invalid_fields": ["guests"]})
    assert result["status"] == "awaiting_details"
    assert result["context"]["asked"] == "guests"
    assert "guests" not in result["context"]


def test_residential_event_preserves_lodging_if_tool_selects_meeting():
    result = answer("Recherche d'un événement résidentiel pour 30 personnes à Lyon avec une salle de réunion",
        "fr", today=TODAY, normalized={"service":"meeting", "city":"Lyon", "guests":30})
    assert result["context"]["service"] == "stay"
    assert result["context"]["guests"] == 30
    assert result["context"]["requirements"]["meeting"] is True
    assert result["context"]["asked"] == "date"
