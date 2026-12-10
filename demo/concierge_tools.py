"""Read-only catalogue tools for structured enquiry plans. All calendars are simulated."""
from datetime import date, time, timedelta
from math import isfinite

from meetings_agent.catalogue import CATALOG, CITIES, PROPERTIES, blocked, group_offer, minutes, room_stock
from meetings_agent.inventory import search_rooms
from meetings_agent.property_directory import DIRECTORY, WORLD_DIRECTORY


TOOL_DESCRIPTIONS = {
    "local_event_calendars": "Find official city event calendars for public events near a hotel. Use even when the location is missing. Provides calendar links, without live listings, dates, distances or ticket availability.",
    "discover_hotels": "Compare properties, meeting/dining capacities and hotel facilities by city, without dates. Set include_rates only for an explicit starting bedroom-rate enquiry. No availability check.",
    "search_meetings": "Check event-room availability and indicative interval pricing for each city, date, start, end, guests, layout and equipment. Budget is not an hourly rate.",
    "search_stays": "Check overnight inventory and full-stay totals for cities, date, nights and guests. Supports group room blocks, occupancy, occupancy comparisons and per-room nightly budget.",
    "search_dining": "Check tables, opening times, blackouts and indicative menu price per person with cities, date, time and guests.",
    "search_spa": "Check treatments, opening times, blackouts and per-person price with cities, date, time and guests.",
    "hotel_policies": "Read verified general hotel policy facts. Use only the policies relevant to this enquiry.",
    "lookup_reservation": "Verify an existing booking by its exact supplied reference in the public fictional reservation catalogue. A missing or unverified reference calls for clarification, not a cancellation or a negative claim.",
    "lookup_property": "Look up a public Accor property by exact property_id. Official links identify the property only.",
}

REQUIRED = {
    "local_event_calendars": ("cities",),
    "discover_hotels": ("cities",),
    "search_meetings": ("cities", "date", "start", "end", "guests", "layout"),
    "search_stays": ("cities", "date", "nights", "guests"),
    "search_dining": ("cities", "date", "time", "guests"),
    "search_spa": ("cities", "date", "time", "guests"),
    "hotel_policies": (),
    "lookup_property": ("property_id",),
    "lookup_reservation": ("reference",),
}

OCCUPANCIES = {"single", "double", "mixed", "flexible"}
PROPERTIES_BY_ID = {prop["id"]: prop for prop in PROPERTIES}
PROPERTY_IDS_BY_NAME = {name: prop["id"] for prop in PROPERTIES
                        for name in (prop["name"], prop.get("legacy_meeting_name")) if name}


def option_property_id(option):
    """Resolve current and pre-migration verified option records, without parsing guest text."""
    if not option:
        return None
    key = option.get("catalogue_property_id")
    if key is not None:
        return key if key in PROPERTIES_BY_ID else None
    return PROPERTY_IDS_BY_NAME.get(option.get("hotel") or option.get("id"))



def _invalid(brief, required, today):
    """Report invalid tool parameters as clarification fields instead of starting a search."""
    invalid = []
    cities = brief.get("cities")
    if "cities" in required and (not isinstance(cities, list) or len(cities) > 24 or
                                 any(not isinstance(city, str) or not city.strip() for city in cities)):
        invalid.append("cities")
    if "date" in required:
        try:
            arrival = date.fromisoformat(brief["date"])
            if arrival < today or arrival > date.max - timedelta(days=365 + CATALOG["alternative_search_days"]):
                invalid.append("date")
        except (ValueError, TypeError):
            invalid.append("date")
    for key in ("start", "end", "time"):
        if key in required:
            try:
                clock = time.fromisoformat(brief[key])
                if clock.isoformat(timespec="minutes") != brief[key]:
                    invalid.append(key)
            except (TypeError, ValueError):
                invalid.append(key)
    if "end" in required and not invalid and brief["start"] >= brief["end"]:
        invalid.append("end")
    for key, limit in (("guests", 10000), ("nights", 365)):
        if key in required and (type(brief[key]) is not int or not 1 <= brief[key] <= limit):
            invalid.append(key)
    if "layout" in required and brief["layout"] not in ("classe", "theatre", "u"):
        invalid.append("layout")
    if "reference" in required and (not isinstance(brief["reference"], str) or not brief["reference"].strip()):
        invalid.append("reference")
    if "property_id" in required and not isinstance(brief["property_id"], str):
        invalid.append("property_id")
    if "layout" in required and "equipment" in brief:
        equipment = brief["equipment"]
        if not isinstance(equipment, list) or not all(isinstance(item, str) for item in equipment):
            invalid.append("equipment")
    if "layout" in required and "room_names" in brief:
        names = brief["room_names"]
        if not isinstance(names, list) or not all(isinstance(item, str) and item.strip() for item in names):
            invalid.append("room_names")
    if "budget_eur" in brief:
        budget = brief["budget_eur"]
        if type(budget) not in (int, float) or not 0 <= budget <= 1e12 or not isfinite(budget):
            invalid.append("budget_eur")
    if "nights" in required:
        modes = brief.get("occupancies", [brief.get("occupancy", "double")])
        if not isinstance(modes, list) or not modes or not all(isinstance(m, str) and m in OCCUPANCIES for m in modes):
            invalid.append("occupancy")
        else:
            for field in ("singles", "doubles", "room_count"):
                value = brief.get(field)
                if value is not None and (type(value) is not int or not 0 <= value <= 10000):
                    invalid.append(field)
            if "mixed" in modes:
                for field in ("singles", "doubles"):
                    if brief.get(field) is None:
                        invalid.append(field)
            if brief.get("room_count") == 0:
                invalid.append("room_count")
        for field in ("meeting", "dining"):
            if field in brief and (type(brief[field]) not in (bool, int) or not 0 <= brief[field] <= 10000):
                invalid.append(field)
    return list(dict.fromkeys(invalid))


def _discover(prop, brief):
    option = {"id": prop["name"], "hotel": prop["name"], "city": prop["city"],
              "group_facilities": prop["group_facilities"],
              "bedrooms": [{"name": room, "capacity": size} for room, size, _ in prop["rooms"]]}
    for service in ("restaurant", "spa"):
        if prop.get(service):
            name, capacity, start, end, _ = prop[service]
            option[service] = {"name": name, "capacity": capacity, "opens": start, "closes": end}
    if brief.get("include_rates") is True:
        for bedroom, (_, _, rate) in zip(option["bedrooms"], prop["rooms"]):
            bedroom["nightly_eur"] = rate
    return [option]


def _stays(prop, brief):
    if (brief.get("group") or
            any(k in brief for k in ("room_count", "occupancy", "occupancies", "singles", "doubles", "meeting", "dining"))):
        options = []
        modes = brief.get("occupancies", [brief.get("occupancy", "double")])
        for mode in dict.fromkeys(modes):
            requirements = {k: brief[k] for k in ("room_count", "meeting", "dining") if k in brief}
            if len(modes) > 1:
                requirements.pop("room_count", None)
            if mode == "mixed":
                requirements.update(singles=brief["singles"], doubles=brief["doubles"],
                                    room_count=brief["singles"] + brief["doubles"])
            offer = group_offer(prop, dict(brief, occupancy=mode, requirements=requirements))
            if offer:
                options.append(dict(offer, id=f"{prop['name']} / {mode}", name=prop["name"]))
        return options
    arrival, nights = brief["date"], brief["nights"]
    return [{"id": f"{prop['name']} / {room}", "name": room, "hotel": prop["name"], "city": prop["city"],
             "arrival": arrival, "departure": (date.fromisoformat(arrival) + timedelta(days=nights)).isoformat(),
             "guests": brief["guests"], "rooms": 1, "nights": nights, "nightly_eur": rate, "total_eur": rate * nights}
            for room, capacity, rate in prop["rooms"]
            if brief["guests"] <= capacity and rate <= brief.get("budget_eur", rate) and room_stock(prop, room, arrival, nights)]


def _services(prop, brief, service):
    offering = prop.get(service)
    if not offering:
        return []
    name, seats, start, end, rate = offering
    duration = prop.get("duration_minutes", {}).get(service, CATALOG["service_duration_minutes"][service])
    if (brief["guests"] > seats or brief["time"] < start or minutes(brief["time"]) + duration > minutes(end)
            or rate > brief.get("budget_eur", rate)
            or blocked(name, brief["date"], time=brief["time"], duration=duration)):
        return []
    return [{"id": f"{prop['name']} / {name}", "name": name, "hotel": prop["name"], "city": prop["city"],
             "date": brief["date"], "time": brief["time"], "guests": brief["guests"], "duration_minutes": duration,
             "per_person_eur": rate, "service": service}]


def run_tool(name, brief, *, now, allowed_hotels):
    """Read verified facts. Only the host supplies the clock and authorised meeting portfolio."""
    if name not in TOOL_DESCRIPTIONS:
        raise ValueError(f"Unknown catalogue tool: {name}")
    source = {"search_meetings": "inventaire-fictif-v2", "lookup_property": DIRECTORY["source"]}.get(name, CATALOG["source"])
    overrides = {"search_stays": "stay_guests", "search_meetings": "meeting_guests",
                 "search_dining": "dining_guests", "search_spa": "spa_guests"}
    override = overrides.get(name)
    if override and brief.get(override) is not None:
        brief = dict(brief, guests=brief[override])
    if name == "search_stays":
        brief = dict(brief)
        for service in ("meeting", "dining"):
            if brief.get(service) is not False and brief.get(f"{service}_guests") is not None:
                brief[service] = brief[f"{service}_guests"]
    required = REQUIRED[name]
    missing = [key for key in required if brief.get(key) in (None, "", [])]
    if missing:
        result = {"source": source, "status": "needs_details", "missing": missing, "options": []}
        if name == "local_event_calendars":
            result.update(source="official-calendar-directory", coverage="calendar_links_only")
        if name == "lookup_reservation":
            result["example_demo_reference"] = next(iter(CATALOG["demo_reservations"]))
        return result
    invalid = _invalid(brief, required, now.date())
    if invalid:
        return {"source": source, "status": "needs_details", "missing": invalid, "options": []}

    if name == "local_event_calendars":
        directory = CATALOG["event_calendars"]
        requested = {city.strip().casefold() for city in brief["cities"]}
        calendars = {city: url for city, url in directory.items() if city.casefold() in requested}
        return {"source": "official-calendar-directory", "coverage": "calendar_links_only",
                "status": "ok" if calendars else "unknown", "calendars": calendars, "options": []}
    if name == "lookup_reservation":
        reference = brief["reference"].strip().upper()
        record = CATALOG["demo_reservations"].get(reference)
        result = {"source": source, "status": "unverified", "reason": "reference_outside_demo_catalogue", "options": []}
        if not record:
            return result
        property_id = PROPERTY_IDS_BY_NAME[record["hotel"]]
        result = {"source": source, "status": "ok", "options": [], "reservation": dict(
            record, hotel=PROPERTIES_BY_ID[property_id]["name"], reference=reference, catalogue_property_id=property_id)}
        cities = brief.get("cities") or []
        if cities and all(record["city"].casefold() != city.casefold().strip() for city in cities):
            result["field_conflicts"] = {"cities": {"requested": cities, "recorded": record["city"]}}
        return result

    if name == "hotel_policies":
        return {"source": source, "status": "ok", "options": [{lang: item[lang] for lang in ("fr", "en")}
                                                               for item in CATALOG["faq"]]}
    if name == "lookup_property":
        code = brief["property_id"].strip().upper()
        options = ([{"id": code, "url": f"https://all.accor.com/hotel/{code}/index.en.shtml",
                     "availability": "unknown"}] if code in DIRECTORY["properties"] else [])
        return {"source": source, "status": "ok" if options else "unknown", "options": options,
                "directory_url": WORLD_DIRECTORY}

    options, alternatives, city_results = [], [], {}
    for value in brief["cities"]:
        city = next((c for c in CITIES if c.casefold() == value.strip().casefold()), value.strip())
        if city in city_results:
            continue
        if name == "search_meetings":
            result = search_rooms({"ville": city, "date": brief["date"], "debut": brief["start"], "fin": brief["end"],
                                   "effectif": brief["guests"], "disposition": brief["layout"],
                                   "room_names": brief.get("room_names", []), "equipements": brief.get("equipment", [])},
                                  allowed_hotels=allowed_hotels, now=now, synthetic_calendar=True,
                                  alternative_search_days=CATALOG["alternative_search_days"])
            source = result["source"]
            for room in result["rooms"] + result.get("alternative", {}).get("rooms", []):
                room["hotel"] = PROPERTIES_BY_ID[room["catalogue_property_id"]]["name"]
            city_results[city] = {k: v for k, v in result.items() if k != "rooms"}
            options.extend(result["rooms"])
            continue
        properties = [p for p in PROPERTIES if p["city"] == city]
        service = {"search_spa": "spa", "search_dining": "restaurant"}.get(name)
        if properties and service and not any(p.get(service) for p in properties):
            city_results[city] = {"status": "service_not_listed",
                                 "covered_cities": sorted({p["city"] for p in PROPERTIES if p.get(service)})}
            continue
        query = brief
        if name == "search_stays" and properties and not any(k in brief for k in ("room_count", "occupancy", "occupancies", "singles", "doubles")):
            largest_bedroom = max(capacity for prop in properties for _, capacity, _ in prop["rooms"])
            if brief["guests"] > largest_bedroom:
                # Present separately costed rooming possibilities; the organiser chooses.
                query = dict(brief, occupancies=["single", "double"])
        def matches_on_date(query):
            matches = []
            for prop in properties:
                if name == "discover_hotels":
                    at_property = _discover(prop, query)
                elif name == "search_stays":
                    at_property = _stays(prop, query)
                else:
                    at_property = _services(prop, query, "restaurant" if name == "search_dining" else "spa")
                matches.extend(dict(option, catalogue_property_id=prop["id"]) for option in at_property)
            return matches

        matches = matches_on_date(query)
        if properties and not matches and name != "discover_hotels":
            arrival = date.fromisoformat(brief["date"])
            for offset in range(1, CATALOG["alternative_search_days"] + 1):
                alternate = matches_on_date(dict(query, date=(arrival + timedelta(days=offset)).isoformat()))
                if alternate:
                    alternatives.append(min(alternate, key=lambda opt: opt.get("total_eur", opt.get("per_person_eur"))))
                    break
        city_results[city] = {"status": "ok" if matches else ("no_matches" if properties else "outside_catalogue")}
        if not properties:
            city_results[city]["covered_cities"] = CITIES
        elif not matches and name == "search_dining":
            group_spaces = [{"hotel": p["name"], **p["group_facilities"]["dining"], "status": "needs_confirmation"}
                            for p in properties if p["group_facilities"].get("dining", {}).get("capacity", 0) >= brief["guests"]]
            if group_spaces:
                city_results[city]["group_dining_enquiry_options"] = group_spaces
        options.extend(matches)
    if name == "search_stays":
        options.sort(key=lambda option: option["total_eur"])
    status = "ok" if options else "no_matches"
    if not options and all(item["status"] in ("outside_catalogue", "inconnu", "service_not_listed") for item in city_results.values()):
        status = "unknown"
    return {"source": source, "status": status, "options": options, "city_results": city_results,
            "alternatives_on_other_dates": alternatives}
