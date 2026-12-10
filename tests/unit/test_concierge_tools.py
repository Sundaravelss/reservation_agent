from datetime import datetime

import pytest

from demo.concierge_tools import run_tool


NOW = datetime.fromisoformat("2026-12-10T12:00:00+01:00")


def lookup(name, **brief):
    return run_tool(name, brief, now=NOW, allowed_hotels=["PA1", "LY1", "LY2", "NI1"])


def test_discovery_compares_facilities_without_pricing_or_dates():
    result = lookup("discover_hotels", cities=["Paris", "Nice", "Rome", "PARIS"])
    assert {city: item["status"] for city, item in result["city_results"].items()} == {
        "Paris": "ok", "Nice": "ok", "Rome": "outside_catalogue"}
    assert "Nice" in result["city_results"]["Rome"]["covered_cities"]
    venues = {row["hotel"]: row for row in result["options"]}
    assert len(venues) == 4
    assert venues["Hôtel des Oliviers"]["group_facilities"]["meeting"] == {"name": "Salon Baie", "capacity": 75}
    assert all("nightly_eur" not in room for venue in venues.values() for room in venue["bedrooms"])
    rates = lookup("discover_hotels", cities=["Paris", "Nice"], include_rates=True)
    assert min(room["nightly_eur"] for option in rates["options"] for room in option["bedrooms"]) == 165


def test_meetings_price_real_slot_and_respect_coverage():
    brief = dict(cities=["Lyon", "Paris", "Rome"], date="2027-03-18", start="09:00", end="12:00", guests=45, layout="theatre")
    assert lookup("search_meetings", cities=["Paris"])["missing"] == ["date", "start", "end", "guests", "layout"]
    result = lookup("search_meetings", **brief)
    assert [(r["id"], r["total_eur"]) for r in result["options"]] == [("LY2-A", 450), ("PA1-B", 540)]
    assert result["city_results"]["Rome"]["reason"] == "hors_perimetre"
    assert run_tool("search_meetings", brief, now=NOW, allowed_hotels=[])["status"] == "unknown"


def test_stay_group_rooming_comparison_does_not_change_requested_block():
    brief = dict(cities=["Lyon"], date="2027-03-17", nights=2, guests=100, room_count=50,
                 occupancies=["double", "single"])
    result = lookup("search_stays", **brief)
    scenarios = {o["occupancy"]: o for o in result["options"] if o["hotel"] == "Hôtel du Parc Lumière"}
    assert scenarios["single"]["total_eur"] == 31600
    assert scenarios["single"]["rooms"] == 100
    assert scenarios["double"]["rooms"] == 50
    assert brief["room_count"] == 50


def test_lodging_stock_and_budget_are_checked_over_entire_stay():
    result = lookup("search_stays", cities=["Paris"], date="2027-03-19", guests=4, nights=2)
    assert result["status"] == "no_matches"
    assert not result["options"]
    assert result["alternatives_on_other_dates"][0]["arrival"] == "2027-03-21"
    matches = lookup("search_stays", cities=["Paris"], date="2027-03-21", guests=4, nights=2)["options"]
    assert [(room["name"], room["total_eur"]) for room in matches] == [("Suite Atelier", 590)]


def test_spa_and_restaurant_calendar_and_price_units():
    blocked = lookup("search_spa", cities=["Nice"], date="2027-03-18", guests=2, time="15:30")
    assert not blocked["options"]
    assert blocked["alternatives_on_other_dates"][0]["date"] == "2027-03-19"
    treatment, = lookup("search_spa", cities=["Nice"], date="2027-03-18", guests=2, time="16:30")["options"]
    assert treatment["per_person_eur"] == 95
    menus = lookup("search_dining", cities=["Lyon"], date="2027-03-18", guests=8, time="12:00")["options"]
    assert menus and all(m["name"] != "Table des Rives" for m in menus)


def test_property_directory_policy_and_missing_catalogue_do_not_imply_availability():
    hit = lookup("lookup_property", property_id="0336")["options"][0]
    assert hit["availability"] == "unknown" and "0336" in hit["url"]
    assert lookup("lookup_property", property_id="unknown")["status"] == "unknown"
    assert lookup("discover_hotels", cities=["Oslo"])["status"] == "unknown"
    assert any("breakfast" in row["en"] for row in lookup("hotel_policies")["options"])


@pytest.mark.parametrize(("tool", "brief", "field"), [
    ("search_meetings", dict(cities=["Paris"], date="2027-01-03", start="12:00", end="09:00", guests=20, layout="u"), "end"),
    ("search_stays", dict(cities=["Lyon"], date="2027-01-03", nights=1, guests=20, occupancy="mixed"), "singles"),
    ("search_stays", dict(cities=["Lyon"], date="2020-01-03", nights=1, guests=2), "date"),
    ("search_spa", dict(cities=["Lyon"], date="2027-01-03", guests=2, time="tomorrow"), "time"),
])
def test_invalid_arguments_request_clarification(tool, brief, field):
    result = lookup(tool, **brief)
    assert result["status"] == "needs_details" and field in result["missing"]


def test_tool_specific_guest_counts_share_one_brief_without_overwriting_event_attendance():
    brief = dict(cities=["Nice"], date="2027-03-19", guests=90, nights=2, stay_guests=20,
                 meeting_guests=65, dining=True, dining_guests=80, occupancy="single", start="09:00", end="12:00",
                 layout="theatre")
    group, = lookup("search_stays", **brief)["options"]
    assert group["guests"] == group["rooms"] == 20
    assert group["services"]["dining"]["guests"] == 80
    assert group["services"]["meeting"]["guests"] == 65
    room, = lookup("search_meetings", **brief)["options"]
    assert room["name"] == "Salon Baie"
    assert brief["guests"] == 90


def test_public_reservation_lookup_distinguishes_example_mismatch_and_unverified():
    missing = lookup("lookup_reservation")
    assert missing["example_demo_reference"] == "DEMO-1042"
    assert missing["missing"] == ["reference"] and "reservation" not in missing
    found = lookup("lookup_reservation", reference=" demo-1042 ", cities=["Lyon"])
    assert found["reservation"]["date"] == "2027-03-19" and found["reservation"]["status"] == "confirmed"
    assert found["field_conflicts"] == {"cities": {"requested": ["Lyon"], "recorded": "Paris"}}
    assert found["options"] == []
    unknown = lookup("lookup_reservation", reference="DEMO-unseeded")
    assert unknown["status"] == "unverified" and "reservation" not in unknown and unknown["options"] == []
    assert lookup("lookup_reservation", reference="DEMO-520")["reservation"]["status"] == "on_hold"
    assert lookup("lookup_reservation", reference="DEMO-600")["reservation"]["status"] == "cancelled"


def test_meeting_time_conflict_has_a_checked_alternative_and_capacity_conflict_does_not_invent_one():
    brief = dict(cities=["Nice"], date="2027-04-10", start="10:00", end="12:00", guests=65, layout="theatre")
    blocked = lookup("search_meetings", **brief)
    assert blocked["status"] == "no_matches" and blocked["options"] == []
    conflict = blocked["city_results"]["Nice"]
    alt = conflict["alternative"]
    assert conflict["reason"] == "calendar_conflict"
    assert (alt["date"], alt["start"], alt["end"]) == ("2027-04-10", "13:00", "15:00")
    assert alt["rooms"] == lookup("search_meetings", **{**brief, "start": alt["start"], "end": alt["end"]})["options"]
    impossible = lookup("search_meetings", **{**brief, "guests": 1000})["city_results"]["Nice"]
    assert impossible["reason"] == "capacity_or_equipment" and "alternative" not in impossible


def test_lodging_rooming_is_a_choice_when_party_exceeds_largest_bedroom():
    result = lookup("search_stays", cities=["Paris"], date="2027-03-18", nights=1, guests=6)
    assert {o["occupancy"] for o in result["options"]} == {"single", "double"}
    assert {o["rooms"] for o in result["options"]} == {3, 6}
    assert len({o["id"] for o in result["options"]}) == len(result["options"])


def test_every_discoverable_meeting_venue_can_be_checked_in_the_live_calendar():
    from meetings_agent.catalogue import CITIES
    from meetings_agent.config import CATALOGUE_PORTFOLIO

    cities = list(CITIES)
    discovery = run_tool("discover_hotels", {"cities": cities}, now=NOW, allowed_hotels=CATALOGUE_PORTFOLIO)
    rooms = run_tool("search_meetings", {"cities": cities, "date": "2027-03-22", "guests": 1,
                     "start": "09:00", "end": "10:00", "layout": "theatre"}, now=NOW, allowed_hotels=CATALOGUE_PORTFOLIO)
    offered = {(p["city"], p["group_facilities"]["meeting"]["name"]) for p in discovery["options"]
               if p["group_facilities"].get("meeting")}
    checked = {(r["city"], r["name"]) for r in rooms["options"] if r.get("hourly_eur", 0) > 0}
    assert offered <= checked
    assert len(offered) == 13
    narrow = lookup("search_meetings", cities=["Paris"], date="2027-03-22", guests=110,
                    start="09:00", end="10:00", layout="theatre")
    assert not narrow["options"]


def test_seeded_booking_records_reference_documented_property_services():
    from meetings_agent.catalogue import PROPERTIES, CATALOG
    from meetings_agent.config import CATALOGUE_PORTFOLIO
    from meetings_agent.inventory import FIXTURE
    import json

    inventory = json.loads(FIXTURE.read_text())
    hotels = {row["id"]: row for row in inventory["hotels"] if row["id"] in CATALOGUE_PORTFOLIO}
    rooms = {(hotels[r["hotel"]]["ville"], hotels[r["hotel"]]["nom"], r["nom"])
             for r in inventory["salles"] if r["hotel"] in hotels}
    for ref, r in CATALOG["demo_reservations"].items():
        assert lookup("lookup_reservation", reference=ref)["reservation"]["name"] == r["name"]
        if r["service"] == "meeting":
            assert (r["city"], r["hotel"], r["name"]) in rooms
        else:
            prop = next(p for p in PROPERTIES if p["name"] == r["hotel"] and p["city"] == r["city"])
            names = [name for name, _, _ in prop["rooms"]] if r["service"] == "stay" else [prop[r["service"]][0]]
            assert r["name"] in names


def test_cross_service_options_share_property_identity_and_accept_legacy_verified_names():
    from demo.concierge_tools import option_property_id

    city = ["Nice"]
    facilities = lookup("discover_hotels", cities=city)["options"]
    old_property = {"id": "Hôtel des Oliviers"}
    old_room = {"id":"NI1-A", "hotel":"Hôtel fictif des Oliviers"}
    for record in (old_property, old_room, *[o for o in facilities if o["hotel"] == "Hôtel des Oliviers"]):
        assert option_property_id(record) == "NI1"
    for tool, kwargs in (("search_meetings", {"start":"09:00", "end":"10:00", "layout":"u"}),
                         ("search_stays", {"nights":1}), ("search_dining", {"time":"12:30"}),
                         ("search_spa", {"time":"11:00"})):
        records = lookup(tool, cities=city, date="2027-03-19", guests=2, **kwargs)["options"]
        assert any(o["catalogue_property_id"] == "NI1" and o["hotel"] == "Hôtel des Oliviers" for o in records)
    assert option_property_id({"hotel": "Unlisted"}) is None


def test_unknown_service_or_large_dining_party_has_a_grounded_next_step():
    spa = lookup("search_spa", cities=["Toulouse"], date="2027-03-19", guests=2, time="15:00")
    assert spa["status"] == "unknown" and spa["options"] == []
    coverage = spa["city_results"]["Toulouse"]
    assert coverage["status"] == "service_not_listed" and "Nice" in coverage["covered_cities"]
    group = lookup("search_dining", cities=["Paris"], date="2027-03-19", guests=100, time="19:00")
    assert group["options"] == []
    spaces = group["city_results"]["Paris"]["group_dining_enquiry_options"]
    assert spaces and all(p["status"] == "needs_confirmation" and p["capacity"] >= 100 for p in spaces)


def test_named_room_search_preserves_scope_across_cities():
    brief = dict(cities=["Lyon", "Paris"], date="2027-03-22", start="09:00", end="12:00",
                 guests=5, layout="theatre", room_names=["salon confluence", "Salon Cuivre"])
    result = lookup("search_meetings", **brief)
    assert [(r["name"], r["total_eur"]) for r in result["options"]] == [
        ("Salon Confluence", 450), ("Salon Cuivre", 540)]
    unknown = lookup("search_meetings", **dict(brief, room_names=["Other Salon"]))
    assert not unknown["options"]
    assert all(row["reason"] == "room_name_unverified" for row in unknown["city_results"].values())


def test_local_event_calendar_directory_and_missing_location():
    from meetings_agent.catalogue import CITIES
    assert lookup("local_event_calendars")["missing"] == ["cities"]
    data = lookup("local_event_calendars", cities=CITIES)
    assert set(data["calendars"]) == set(CITIES)
    assert data["options"] == [] and data["coverage"] == "calendar_links_only"
    assert lookup("local_event_calendars", cities=["Rome"])["status"] == "unknown"
