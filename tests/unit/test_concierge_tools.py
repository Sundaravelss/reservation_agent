from datetime import datetime

import pytest

from demo.concierge_tools import run_tool


NOW = datetime.fromisoformat("2026-12-10T12:00:00+01:00")


def lookup(name, **brief):
    return run_tool(name, brief, now=NOW, allowed_hotels=["PA1", "LY1", "LY2", "NI1"])


def test_discovery_compares_facilities_without_pricing_or_dates():
    result = lookup("discover_hotels", cities=["Paris", "Nice", "Rome", "PARIS"])
    assert result["city_results"] == {"Paris": {"status": "ok"}, "Nice": {"status": "ok"},
                                      "Rome": {"status": "outside_catalogue"}}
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
