"""Read-only meeting-room search against the synthetic, complete calendar fixture."""
import json
from decimal import Decimal, ROUND_HALF_UP
from datetime import date, datetime, time, timedelta
from pathlib import Path

FIXTURE = Path(__file__).parent / "data" / "inventaire.json"


def search_rooms(query, *, allowed_hotels, now, synthetic_calendar=False):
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
        return {**result, "reason": "hors_couverture"}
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
    for room in catalog["salles"]:
        if (room["hotel"] in hotels and room["id"] not in busy
                and room["capacite"][query["disposition"]] >= size
                and set(equipment).issubset(room["equipements"])):
            hotel = hotels[room["hotel"]]
            match = {"id": room["id"], "name": room["nom"], "hotel": hotel["nom"], "city": hotel["ville"]}
            rate = room.get("hourly_eur")
            if type(rate) is int and rate > 0:
                minutes = end.hour * 60 + end.minute - start.hour * 60 - start.minute
                total = (Decimal(rate * minutes) / 60).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
                match.update(hourly_eur=rate, total_eur=float(total))
            result["rooms"].append(match)
    result["status"] = "disponible" if result["rooms"] else "aucune_salle_compatible"
    return result
