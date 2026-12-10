"""Read-only meeting-room search against the synthetic, complete calendar fixture."""
import json
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, datetime, time, timedelta
from pathlib import Path

from .catalogue import folded

FIXTURE = Path(__file__).parent / "data" / "inventaire.json"


def search_rooms(query, *, allowed_hotels, now, synthetic_calendar=False, alternative_search_days=None):
    """allowed_hotels and now come from the trusted caller. Slots use venue local time."""
    catalog = json.loads(FIXTURE.read_text(encoding="utf-8"))
    observed = now if synthetic_calendar else datetime.fromisoformat(catalog["observe_a"])
    if now.utcoffset() is None:
        raise ValueError("Utiliser une horloge avec fuseau.")
    result = {"source": catalog["source"], "observed_at": observed.isoformat(),
              "zone": catalog["fuseau"], "status": "inconnu", "rooms": []}
    start, end = (time.fromisoformat(query[k]) for k in ("debut", "fin"))
    day = date.fromisoformat(query["date"]).isoformat()
    size = query["effectif"]
    if (type(size) is not int or size < 1 or start >= end or start.tzinfo or end.tzinfo
            or query["disposition"] not in {"theatre", "classe", "u"}):
        raise ValueError("Vérifier horaires locaux, effectif et disposition.")
    if not timedelta(0) <= now - observed <= timedelta(minutes=5):
        return {**result, "reason": "source_perimee"}
    opening, closing = map(time.fromisoformat, catalog["ouverture"])
    coverage = catalog["couverture"]
    covered = day >= now.date().isoformat() if synthetic_calendar else coverage["debut"] <= day <= coverage["fin"]
    if not covered or not opening <= start < end <= closing:
        return {**result, "reason": "hors_couverture", "opening_hours": catalog["ouverture"]}
    hotels = {h["id"]: h for h in catalog["hotels"]
              if h["id"] in allowed_hotels and h["ville"].casefold() == query["ville"].casefold()}
    if not hotels:
        return {**result, "reason": "hors_perimetre"}
    equipment = query.get("equipements", [])
    if not isinstance(equipment, list) or not all(isinstance(item, str) for item in equipment):
        raise ValueError("Liste d’équipements attendue.")
    busy = {b["salle"] for b in catalog["indisponibilites"]
            if b["date"] == day and start < time.fromisoformat(b["fin"])
            and time.fromisoformat(b["debut"]) < end}
    rooms = [room for room in catalog["salles"] if room["hotel"] in hotels]
    if names := query.get("room_names"):
        wanted = {folded(name.strip()) for name in names}
        rooms = [room for room in rooms if folded(room["nom"]) in wanted]
        if not rooms:
            return {**result, "reason": "room_name_unverified"}
    compatible = []
    for room in rooms:
        if (room["capacite"][query["disposition"]] >= size
                and set(equipment).issubset(room["equipements"])):
            compatible.append(room["id"])
            if room["id"] in busy:
                continue
            hotel = hotels[room["hotel"]]
            match = {"id": room["id"], "catalogue_property_id": hotel["id"], "name": room["nom"], "hotel": hotel["nom"], "city": hotel["ville"]}
            match.update(layout=query["disposition"], capacity=room["capacite"][query["disposition"]],
                         equipment=room["equipements"])
            rate = room.get("hourly_eur")
            if type(rate) is int and rate > 0:
                minutes = end.hour * 60 + end.minute - start.hour * 60 - start.minute
                total = (Decimal(rate * minutes) / 60).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                match.update(hourly_eur=rate, total_eur=float(total))
            result["rooms"].append(match)
    result["status"] = "disponible" if result["rooms"] else "aucune_salle_compatible"
    if alternative_search_days is not None and not result["rooms"]:
        if not compatible:
            result["reason"] = "capacity_or_equipment"
            return result
        result["reason"] = "calendar_conflict"
        duration = datetime.combine(date.min, end) - datetime.combine(date.min, start)
        requested_day = date.fromisoformat(day)
        candidate_starts = sorted({entry["fin"] for entry in catalog["indisponibilites"]
                                   if entry["date"] == day and entry["salle"] in compatible
                                   and entry["fin"] > query["debut"]})
        slots = [(day, candidate) for candidate in candidate_starts]
        slots.extend(((requested_day + timedelta(days=offset)).isoformat(), query["debut"])
                     for offset in range(1, alternative_search_days + 1) if requested_day.toordinal() + offset <= date.max.toordinal())
        for alt_day, alt_start in slots:
            # Work in minutes to avoid wrapping an overnight proposal around midnight.
            alt_clock = time.fromisoformat(alt_start)
            end_minutes = alt_clock.hour * 60 + alt_clock.minute + int(duration.total_seconds() // 60)
            if end_minutes > closing.hour * 60 + closing.minute:
                continue
            alt_end = f"{end_minutes // 60:02d}:{end_minutes % 60:02d}"
            alternative = search_rooms(dict(query, date=alt_day, debut=alt_start, fin=alt_end),
                                       allowed_hotels=allowed_hotels, now=now, synthetic_calendar=synthetic_calendar)
            if alternative["rooms"]:
                result["alternative"] = {"date": alt_day, "start": alt_start, "end": alt_end, "rooms": alternative["rooms"]}
                break
    return result
