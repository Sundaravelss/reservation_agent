import unittest
from datetime import datetime
from unittest.mock import patch

from meetings_agent.availability_graph import build_availability_graph
from meetings_agent.language import ambiguous_numeric_date, reply_language
from meetings_agent.policy import decide

AUTH = dict(active=True, recipient_ok=True, current_revision=True, automation_enabled=True)
NOW = datetime.fromisoformat("2026-12-09T12:01:00+01:00")


class LanguageTest(unittest.TestCase):
    def test_priority_and_variants(self):
        for signals, expected in [
            ({}, "fr"), ({"fallback": "en-GB"}, "en"), ({"context": "EN-gb"}, "en"),
            ({"preference": "fr-CA", "context": "en"}, "fr"),
            ({"explicit": "en", "preference": "fr"}, "en"),
        ]:
            with self.subTest(signals=signals):
                self.assertEqual(reply_language(**signals), (expected, None))

    def test_uncertain_or_unsupported_needs_review(self):
        for signal, reason in [("mul", "langue_incertaine"), ("und", "langue_incertaine"),
                               ("de-DE", "langue_non_prise_en_charge")]:
            result = decide("relancer", **AUTH, reminder_due=True,
                            language={"explicit": signal, "fallback": "en"})
            self.assertEqual(result, {"decision": "commercial", "reason": reason})

    def test_existing_french_copy(self):
        ask = decide("clarifier", **AUTH, missing=["effectif"])
        self.assertEqual(ask["text"], "Bonjour, pourriez-vous préciser le nombre de participants ?")
        reminder = decide("relancer", **AUTH, reminder_due=True)
        self.assertEqual(reminder["text"], "Bonjour, souhaitez-vous poursuivre votre demande de salle ?")

    def test_templates_and_permission(self):
        av = {"status": "disponible", "observed_at": NOW.isoformat(), "rooms": [{"name": "Rhône"}]}
        result = decide("disponibilite", **AUTH, language={"context": "en-US"}, availability=av, now=NOW)
        self.assertIn("Rhône", result["text"])
        self.assertIn("subject to change", result["text"])
        ask = decide("clarifier", **AUTH, missing=["effectif"], language={"preference": "en"})
        self.assertEqual(ask["text"], "Hello, could you confirm the number of attendees?")
        reminder = decide("relancer", **AUTH, reminder_due=True, language={"explicit": "en"})
        self.assertTrue(reminder["text"].startswith("Hello,"))
        for action in ["reserver", "tarif_negocie"]:
            self.assertNotIn("text", decide(action, **AUTH, language={"context": "en"}, date_ambiguous=True))

    def test_date_uncertainty_before_lookup(self):
        g = build_availability_graph(allowed_hotels=[], clock=lambda: NOW,
                                     authorization=AUTH | {"language": {"explicit": "en-GB"}})
        with patch("meetings_agent.availability_graph.search_rooms", side_effect=AssertionError):
            result = g.invoke({"request": {"action": "disponibilite", "query": {"date": "03/04/2027"}}})
        self.assertNotIn("availability", result)
        self.assertIn("spell out the month", result["outcome"]["text"])

    def test_dates(self):
        for raw in ["03/04/2027", "3.4.27", "16-03-27"]:
            self.assertTrue(ambiguous_numeric_date(raw))
        for raw in ["2027-03-04", "18/03/2027", "03/03/2027"]:
            self.assertFalse(ambiguous_numeric_date(raw))
