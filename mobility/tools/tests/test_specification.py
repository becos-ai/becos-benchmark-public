import copy
import json
import sys
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from generate import ROOT, expected_files
from validate import validate_catalogue, check_generated, freeze_issues
from export_request import public_files


class SpecificationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalogue = json.loads((ROOT / "catalogue.json").read_text())

    def test_complete_ordered_catalogue(self):
        self.assertEqual(validate_catalogue(self.catalogue), [])

    def test_generated_packages_match(self):
        self.assertEqual(check_generated(ROOT, self.catalogue), [])

    def test_future_dependency_is_rejected(self):
        bad = copy.deepcopy(self.catalogue)
        bad[0]["dependencies"] = [2]
        self.assertTrue(validate_catalogue(bad))

    def test_missing_requirement_is_rejected(self):
        self.assertTrue(validate_catalogue(self.catalogue[:-1]))

    def test_duplicate_cases_are_rejected(self):
        bad = copy.deepcopy(self.catalogue)
        bad[0]["cases"][1][0] = bad[0]["cases"][0][0]
        self.assertTrue(validate_catalogue(bad))

    def test_artificial_prompt_pointer_is_rejected(self):
        bad = copy.deepcopy(self.catalogue)
        bad[2]["request"] += " Refer to R01."
        self.assertTrue(validate_catalogue(bad))

    def test_two_public_two_hidden_and_explicit_coverage(self):
        files = expected_files(self.catalogue)
        ids = set()
        for number in range(1, 51):
            rid = f"R{number:02}"
            design = json.loads(files[f"requirements/{rid}/test-design.json"])
            self.assertEqual([c["visibility"] for c in design["cases"]], ["public", "public", "hidden", "hidden"])
            self.assertEqual({v for c in design["cases"] for v in c["covers"]}, {f"{rid}-AC{n:02}" for n in range(1, 5)})
            for case in design["cases"]:
                self.assertNotIn(case["id"], ids)
                ids.add(case["id"])
                self.assertEqual(case["execution_status"], "design-only")
        self.assertEqual(len(ids), 200)

    def test_export_is_allowlisted_and_has_no_private_metadata(self):
        for number in (1, 10, 25, 50):
            files = public_files(number)
            self.assertEqual(set(files), {"request.md", "examples.json", "api-contract.json", "adapter-contract.json"})
            self.assertNotIn('"visibility": "hidden"', files["examples.json"])
        with self.assertRaises(ValueError):
            public_files(51)

    def test_freeze_fails_closed_on_pending_evidence(self):
        protocol = json.loads((ROOT / "protocol.json").read_text())
        issues = freeze_issues(ROOT, protocol)
        self.assertFalse(protocol["frozen"])
        self.assertFalse(protocol["paid_runs_authorized"])
        self.assertTrue(any("design-only" in item for item in issues))
        self.assertTrue(any("reference checkpoint" in item for item in issues))

    def test_pilot_and_calibration_are_separate(self):
        protocol = json.loads((ROOT / "protocol.json").read_text())
        self.assertEqual(protocol["pilot"]["coding_sessions"], 5 * 2 * 2)
        self.assertEqual(protocol["pilot"]["initial_checkpoint"], "G10")
        self.assertEqual(protocol["calibration"]["requirements"], [10, 18, 24, 35, 48])
        self.assertFalse(protocol["length_exclusion"])


if __name__ == "__main__":
    unittest.main()
