import unittest

from evals.qualification_gate import baseline_prompt, evaluate, load_cases, verdict


class LiveGateTest(unittest.TestCase):
    def test_paired_regression_and_invented_fact(self):
        case = load_cases()[0]
        self.assertIn("hors_sujet", baseline_prompt())

        def model(text, prompt):
            return {"ville": "Lyon" if prompt == "A" else "Madrid", "date": "18 mars 2027",
                    "effectif": "45", "multi": False, "hors_sujet": False}

        rows = evaluate([case], {"baseline": "A", "candidate": "B"}, model)
        summary = verdict(rows)
        self.assertFalse(summary["passed"])
        self.assertEqual(summary["passing_runs"], {"baseline": 1, "candidate": 0})
        self.assertIn("fr-complet[1]/source:ville", summary["regressions"])

    def test_two_matching_failures_also_block_release(self):
        checks = {"route": False}
        row = {"case": "inventaire", "repeat": 1, "baseline": {"checks": checks},
               "candidate": {"checks": checks}}
        summary = verdict([row])
        self.assertFalse(summary["passed"])
        self.assertEqual(summary["regressions"], [])

    def test_bad_candidate_schema_is_a_reportable_regression(self):
        def model(text, prompt):
            if prompt == "A":
                return {"ville": "Lyon", "date": "18 mars 2027", "effectif": "45",
                        "multi": False, "hors_sujet": False}
            return {"multi": "uncertain"}

        rows = evaluate(load_cases()[:1], {"baseline": "A", "candidate": "B"}, model)
        self.assertIn("fr-complet[1]/valid_output", verdict(rows)["regressions"])
