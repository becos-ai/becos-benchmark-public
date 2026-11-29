"""Observation verdicts must never count missing/errored tests as feature failures."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from reference_validate import REFERENCE_SUITE_TIMEOUT_SECONDS, valid_result


class ReferenceResultTests(unittest.TestCase):
    def test_private_reference_suite_timeout_is_operator_approved_value(self):
        self.assertEqual(REFERENCE_SUITE_TIMEOUT_SECONDS, 600)

    def test_success_requires_nonempty_complete_suite(self):
        for kind in ('gold', 'regression'):
            self.assertTrue(valid_result(kind, 0, ['a', 'b'], [], 0, 0, []))
            self.assertFalse(valid_result(kind, 0, [], [], 0, 0, []))
            self.assertFalse(valid_result(kind, 0, ['a', 'a'], [], 0, 0, []))

    def test_negative_controls_require_exact_observed_failures(self):
        for kind in ('predecessor', 'mutation'):
            self.assertTrue(valid_result(kind, 1, ['a', 'b'], ['a'], 0, 0, ['a']))
            self.assertFalse(valid_result(kind, 1, ['a', 'b'], ['a', 'b'], 0, 0, ['a']))
            self.assertFalse(valid_result(kind, 0, ['a', 'b'], [], 0, 0, ['a']))
            self.assertFalse(valid_result(kind, 1, ['a', 'b'], ['a'], 0, 0, ['a', 'a']))

    def test_fixture_errors_and_skips_never_pass(self):
        for kind, code, failures in (('gold', 0, []), ('mutation', 1, ['a'])):
            self.assertFalse(valid_result(kind, code, ['a', 'b'], failures, 1, 0, ['a']))
            self.assertFalse(valid_result(kind, code, ['a', 'b'], failures, 0, 1, ['a']))

    def test_non_test_process_exits_are_not_validation(self):
        for code in (2, 75, -15):
            self.assertFalse(valid_result('gold', code, ['a'], [], 0, 0, []))
            self.assertFalse(valid_result('mutation', code, ['a'], ['a'], 0, 0, ['a']))

    def test_unknown_kind_or_failure_outside_test_set_is_rejected(self):
        self.assertFalse(valid_result('invented', 1, ['a'], ['a'], 0, 0, ['a']))
        self.assertFalse(valid_result('mutation', 1, ['a'], ['missing'], 0, 0, ['missing']))


if __name__ == '__main__':
    unittest.main()
