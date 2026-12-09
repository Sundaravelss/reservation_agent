import unittest

from meetings_agent.policy import decide


class PolicyTest(unittest.TestCase):
    def decision(self, action, **overrides):
        params = dict(recipient_ok=True, current_revision=True, active=True, automation_enabled=True)
        return decide(action, **(params | overrides))

    def test_clarify_only_approved_fields(self):
        self.assertEqual(self.decision("clarifier", missing=["effectif"])["decision"], "automatique")
        self.assertEqual(self.decision("clarifier", missing=["numéro de carte"])["decision"], "commercial")

    def test_escalation_has_no_automatic_text(self):
        for action in ("tarif_negocie", "reserver", "action_inconnue"):
            self.assertNotIn("text", self.decision(action))
        self.assertNotIn("text", self.decision("clarifier", missing=["date"], sensitive=True))
        self.assertNotIn("text", self.decision("clarifier", missing=["date"], conflict=True))

    def test_one_reminder_on_active_case(self):
        self.assertEqual(self.decision("relancer", reminder_due=True)["decision"], "automatique")
        self.assertEqual(self.decision("relancer", reminder_due=True, reminders=1)["decision"], "bloquer")
        self.assertEqual(self.decision("relancer", reminder_due=False)["decision"], "bloquer")
        self.assertEqual(self.decision("relancer", reminder_due=True, active=False)["decision"], "bloquer")
