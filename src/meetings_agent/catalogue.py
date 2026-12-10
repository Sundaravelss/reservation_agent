"""Fictional hotel catalogue, blackout dates and room-block pricing shared by tools and simulation."""
from datetime import date, timedelta
from importlib.resources import files
import json
import unicodedata


CATALOG = json.loads(files("meetings_agent").joinpath("data/concierge.json").read_text(encoding="utf-8"))
PROPERTIES = CATALOG["properties"]
CITIES = sorted({p["city"] for p in PROPERTIES})


def folded(text):
    return "".join(c for c in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(c))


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
