"""Reply-language policy. Inputs are normalized signals from the host."""
import re

LABELS = {
    "fr": {"date": "la date complète", "effectif": "le nombre de participants",
           "horaires": "les horaires", "disposition": "la disposition de la salle"},
    "en": {"date": "the full event date", "effectif": "the number of attendees",
           "horaires": "the start and end times", "disposition": "the room layout"},
}

COPY = {
    "fr": {
        "clarifier": "Bonjour, pourriez-vous préciser {fields} ?",
        "date_ambigue": "Bonjour, pourriez-vous écrire la date en toutes lettres, avec le mois et l’année ?",
        "disponibilite": "Pour le créneau demandé, notre planning indique : {rooms}. "
                        "Cette indication est sous réserve de disponibilité au moment de la réservation.",
        "relancer": "Bonjour, souhaitez-vous poursuivre votre demande de salle ?",
    },
    "en": {
        "clarifier": "Hello, could you confirm {fields}?",
        "date_ambigue": "Hello, could you spell out the month and include the day and year of your event?",
        "disponibilite": "Our calendar shows these rooms for the requested time slot: {rooms}. "
                        "Availability is subject to change until the booking is confirmed.",
        "relancer": "Hello, would you like to continue with your meeting room enquiry?",
    },
}


def reply_language(*, explicit=None, preference=None, context=None, fallback="fr"):
    """Return a supported language or a reason for human review.

    None means absent. 'und', 'mul' and disagreeing detections must reach
    the boundary as uncertain so that the fallback cannot hide uncertainty.
    """
    for signal in (explicit, preference, context, fallback):
        if signal is None:
            continue
        if not isinstance(signal, str):
            return None, "langue_incertaine"
        tag = signal.strip().lower()
        if tag in {"", "und", "mul"} or not re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*", tag):
            return None, "langue_incertaine"
        base = tag.split("-")[0]
        return (base, None) if base in COPY else (None, "langue_non_prise_en_charge")
    return None, "langue_incertaine"


def ambiguous_numeric_date(raw):
    """Recognize day/month reversals before an inventory query is normalized."""
    if not isinstance(raw, str):
        return False
    match = re.fullmatch(r"\s*(\d{1,2})([/.-])(\d{1,2})\2(\d{2}|\d{4})\s*", raw)
    if not match:
        return False
    a, b = int(match[1]), int(match[3])
    return len(match[4]) == 2 or (1 <= a <= 12 and 1 <= b <= 12 and a != b)
