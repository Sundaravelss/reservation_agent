import pytest

from meetings_agent.commercial_draft import booking_email


def test_prebooking_uses_selected_room_and_slot_rate():
    rooms = [{"name": "Salon A", "hotel": "Hotel One", "city": "Lyon", "total_eur": 213},
             {"name": "Salon B", "hotel": "Hotel Two", "city": "Paris", "total_eur": 357}]
    state = {"language": "en", "facts": {"date": "2027-03-18", "debut": "09:00", "fin": "12:00", "effectif": 45},
             "availability": {"rooms": rooms, "selected_room": rooms[1]}, "commercial_request": "Please book the second option."}
    draft = booking_email(state)
    assert draft.startswith("Subject: Please confirm your booking details\n\nHello,")
    for detail in ("Hotel Two", "Salon B", "Paris", "357 €", "room hire", "2027-03-18", "09:00", "12:00", "45", "proceed"):
        assert detail in draft
    assert "Salon A" not in draft and "213 €" not in draft


def test_missing_rate_is_never_replaced_by_budget_or_a_stale_room():
    state = {"language": "en", "commercial_request": "Book this room.",
             "availability": {"rooms": [{"name": "New Room"}], "selected_room": {"name": "Old Room", "total_eur": 123}},
             "concierge_context": {"budget_eur": 456}}
    draft = booking_email(state)
    assert "Old Room" not in draft and "123" not in draft
    assert "Budget: 456 €" in draft and "check availability and pricing" in draft


@pytest.mark.parametrize(("language", "service", "guest_request", "subject", "next_step"), [
    ("en", "modify", "Change my booking", "Booking amendment", "price difference"),
    ("fr", "cancel", "Annuler ma réservation", "Demande d’annulation", "frais éventuels"),
    ("en", "stay", "Please hold the rooms until Friday", "provisional hold", "expire"),
    ("fr", "stay", "Envoyez un devis", "Demande de devis", "suppléments"),
])
def test_action_has_specific_subject_and_next_step(language, service, guest_request, subject, next_step):
    ctx = {"service": service, "reference": "DEMO-123", "change": "Move arrival to 18 March"}
    draft = booking_email({"language": language, "commercial_request": guest_request, "concierge_context": ctx})
    assert subject in draft.splitlines()[0] and next_step in draft
    assert "DEMO-123" in draft and "indicative price shown above" not in draft


def test_discount_requests_hotel_decision_without_applying_reduction():
    draft = booking_email({"language": "en", "commercial_request": "Can you ask for a discount?",
                           "discount_request": "10%", "selected_offer": {"hotel": "Hotel L", "total_eur": 500}})
    assert "Hello hotel team" in draft and "10%" in draft and "500 €" in draft
    assert "450" not in draft and "whether you can offer this discount" in draft
