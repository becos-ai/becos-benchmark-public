"""Free preparation/accounting tests only; no live API calls or paid launch."""
from decimal import Decimal
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pilot10_prepare import prepare, protocol, verify
from pilot10_metrics import RequestBudget, call_usage, task_context


class PilotPreparationTests(unittest.TestCase):
    def test_confirmed_treatment_and_limits(self):
        data = protocol()
        self.assertEqual(data['requirements'], list(range(1, 11)))
        self.assertEqual(data['limits']['task_seconds'], 5400)
        self.assertEqual(data['limits']['task_usd'], '5.00')
        self.assertFalse(data['arms']['arm-1']['memory'])
        self.assertEqual(data['arms']['arm-2']['session_policy'], 'one-session-for-ten-tasks')
        self.assertTrue(data['arms']['arm-3']['handoff'])
        self.assertFalse(data['paid_runs_authorized'])

    def test_package_is_private_allowlisted_and_not_launch_ready(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / 'package'
            manifest = prepare(target)
            self.assertFalse(manifest['ready_to_run'])
            self.assertFalse(manifest['paid_runs_authorized'])
            self.assertEqual(len(manifest['files']), 52)  # seed + 40 public files + 11 private grader files
            self.assertEqual(verify(target), manifest)
            first = json.loads((target / 'host-only/tasks/R01/api-contract.json').read_text())
            self.assertEqual({row['path'] for row in first['http']}, {'/health/live', '/health/ready'})
            self.assertNotIn('Schedule', first['$defs'])
            self.assertFalse((target / 'host-only/tasks/R11').exists())
            with self.assertRaises(ValueError):
                prepare(target)
            (target / 'host-only/tasks/R01/request.md').write_text('altered')
            with self.assertRaises(ValueError):
                verify(target)

    def test_unsealed_extra_files_are_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            target = Path(temporary) / 'package'
            prepare(target)
            (target / 'unexpected.txt').write_text('not allowlisted')
            with self.assertRaises(ValueError):
                verify(target)


class PilotAccountingTests(unittest.TestCase):
    def test_reserve_before_call_and_account_outstanding_work(self):
        budget = RequestBudget('5.00')
        self.assertTrue(budget.reserve('call-1', 204800, 131072, '0.55', '2.20'))
        self.assertEqual(budget.reserved['call-1'], Decimal('0.400999'))
        self.assertTrue(budget.settle('call-1', '0.02'))
        self.assertEqual(budget.spent, Decimal('0.02'))
        with self.assertRaises(ValueError):
            budget.reserve('call-1', 1, 1, '0.55', '2.20')
        small = RequestBudget('0.50')
        self.assertTrue(small.reserve('coding', 204800, 131072, '0.55', '2.20'))
        self.assertFalse(small.reserve('handoff', 204800, 131072, '0.55', '2.20'))

    def test_missing_billing_is_not_free_and_breach_is_fatal(self):
        budget = RequestBudget()
        budget.reserve('call', 1000, 1000, '0.55', '2.20')
        self.assertFalse(budget.settle('call', None))
        self.assertIn('call', budget.reserved)
        with self.assertRaises(ValueError):
            budget.settle('call', '1.00')
        self.assertIn('call', budget.reserved)

    def test_provider_context_semantics_do_not_double_count_cache_or_reasoning(self):
        row = call_usage('call', 'R01', {'prompt_tokens': 1000, 'completion_tokens': 200,
                        'prompt_tokens_details': {'cached_tokens': 800},
                        'completion_tokens_details': {'reasoning_tokens': 150}, 'cost': 0.001})
        self.assertEqual(row['context_input_tokens'], 1000)
        self.assertEqual(row['completion_tokens'], 200)
        self.assertEqual(row['cached_tokens_subset'], 800)
        self.assertEqual(row['reasoning_tokens_subset'], 150)
        self.assertEqual(row['context_capacity_tokens'], 204800)

    def test_context_growth_and_compaction_reduction(self):
        rows = [call_usage(str(i), 'R01', {'prompt_tokens': n, 'completion_tokens': 20},
                           phase='compaction' if i == 2 else 'coding') for i, n in enumerate([1000, 4000, 4500, 2000])]
        self.assertEqual(task_context(rows), {'calls': 4, 'start': 1000, 'end': 2000, 'peak': 4500})
        self.assertIsNone(rows[0]['provider_billed_usd'])
        self.assertEqual(task_context([]), {'calls': 0, 'start': None, 'end': None, 'peak': None})

    def test_invalid_usage_is_not_fabricated_as_zero(self):
        for usage in ({}, {'prompt_tokens': True, 'completion_tokens': 0},
                      {'prompt_tokens': 1, 'completion_tokens': 1, 'prompt_tokens_details': {'cached_tokens': 2}}):
            with self.assertRaises(ValueError):
                call_usage('bad', 'R01', usage)


if __name__ == '__main__':
    unittest.main()
