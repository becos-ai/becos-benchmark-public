import copy
import hashlib
import json
import math
import subprocess
import sys
import tempfile
import unittest
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(TOOLS))
from generate import ROOT
from activation import build_activation, active_assertions
from api_contract import build_contract, contract_issues, project, project_adapter
from evidence import read_artifact, verify_result, verify_commit, evidence_issues
from generate import expected_files


class ContractTests(unittest.TestCase):
    def test_api_contract_is_nonempty_closed_and_resolves_refs(self):
        contract = build_contract()
        self.assertEqual(contract_issues(contract), [])
        self.assertGreater(len(contract['http']), 50)
        self.assertTrue(all(s.get('additionalProperties') is False for s in contract['$defs'].values() if s.get('type') == 'object'))

    def test_projection_resolves_every_reference_at_every_checkpoint(self):
        def visit(value, defs):
            if isinstance(value, dict):
                if '$ref' in value:
                    self.assertIn(value['$ref'].removeprefix('#/$defs/'), defs)
                for child in value.values():
                    visit(child, defs)
            elif isinstance(value, list):
                for child in value:
                    visit(child, defs)
        for phase in range(1, 51):
            current = project(build_contract(), phase)
            visit(current, current['$defs'])
            self.assertNotIn('x-since', json.dumps(current))
            self.assertNotIn('x-enum-since', json.dumps(current))

    def test_early_export_does_not_leak_future_endpoints_or_fields(self):
        first = project(build_contract(), 1)
        self.assertEqual({r['path'] for r in first['http']}, {'/health/live', '/health/ready'})
        self.assertEqual(set(first['$defs']['Ready']['properties']), {'status'})
        self.assertEqual(set(first['$defs']['Settings']['properties']), {'host', 'port'})
        self.assertNotIn('TokenInput', first['$defs'])
        self.assertNotIn('PolicySettings', first['$defs'])
        self.assertNotIn('config', first['cli_rules']['common_options']['properties'])

    def test_authentication_and_vehicle_enum_activation(self):
        early = project(build_contract(), 5)
        later = project(build_contract(), 6)
        self.assertTrue(all(r['auth'] == 'public' for r in early['http']))
        profile = next(r for r in later['http'] if r['id'] == 'get-riders')
        self.assertIn('Authorization', profile['headers']['required'])
        self.assertEqual(early['$defs']['Vehicle']['properties']['category']['enum'], ['basic'])

    def test_schedule_quote_required_only_after_guarantee(self):
        before = project(build_contract(), 26)['$defs']['ScheduleInput']
        after = project(build_contract(), 32)['$defs']['ScheduleInput']
        self.assertNotIn('quote_id', before['required'])
        self.assertIn('quote_id', after['required'])

    def test_schedule_route_fields_are_exposed_at_introduction(self):
        before = project(build_contract(), 25)
        current = project(build_contract(), 26)
        self.assertNotIn('Schedule', before['$defs'])
        for field in ('pickup', 'dropoff'):
            self.assertIn(field, current['$defs']['Schedule']['required'])
            self.assertEqual(current['$defs']['Schedule']['properties'][field], {'$ref': '#/$defs/Coordinate'})

    def test_payment_funding_breakdown_activates_with_credits(self):
        before = project(build_contract(), 33)['$defs']['Payment']
        after = project(build_contract(), 34)['$defs']['Payment']
        for field in ('credit_authorized_cents', 'provider_authorized_cents',
                      'credit_captured_cents', 'provider_captured_cents'):
            self.assertNotIn(field, before['properties'])
            self.assertIn(field, after['required'])

    def test_cancellation_metadata_activates_only_at_phase_15(self):
        before = project(build_contract(), 14)['$defs']['Trip']
        after = project(build_contract(), 15)['$defs']['Trip']
        for field in ('cancellation_actor_id', 'cancellation_rule'):
            self.assertNotIn(field, before['properties'])
            self.assertIn(field, after['required'])
        self.assertEqual(after['properties']['cancellation_rule']['enum'],
                         [None, 'requested_free', 'rider_before_grace', 'rider_after_grace', 'driver_free'])

    def test_reload_cannot_change_secrets_clock_or_database(self):
        properties = build_contract()['$defs']['PolicySettings']['properties']
        for key in ('token_secret', 'provider_secret', 'operators', 'database_path', 'now', 'host', 'port'):
            self.assertNotIn(key, properties)

    def test_adapters_do_not_expose_future_failure_points(self):
        authored = json.loads((ROOT / 'adapter-contract.json').read_text())
        early = project_adapter(authored, 3)
        self.assertNotIn('providers', early)
        self.assertNotIn('signatures', early)
        self.assertEqual([p['name'] for p in early['transaction_faults']['points']], ['migration.before_commit'])
        provider = project_adapter(authored, 17)['providers']
        self.assertNotIn('payout', [item['name'] for item in provider['kinds']])
        self.assertNotIn('refund', [item['name'] for item in provider['kinds']])

    def test_all_fault_and_provider_schema_names_align(self):
        authored = json.loads((ROOT / 'adapter-contract.json').read_text())
        schemas = build_contract()['$defs']
        self.assertEqual(set(schemas['FaultSpec']['properties']['point']['enum']),
                         {p['name'] for p in authored['transaction_faults']['points']})
        self.assertEqual(set(schemas['ScenarioRules']['properties']['rules']['items']['properties']['kind']['enum']),
                          {item['name'] for item in authored['providers']['kinds']} - {'query'})

    def test_event_adapter_activation_and_injection_boundary(self):
        authored = json.loads((ROOT / 'adapter-contract.json').read_text())
        self.assertNotIn('events', project_adapter(authored, 21))
        delivery = project_adapter(authored, 22)
        self.assertIn('events', delivery)
        self.assertNotIn('injection', delivery['events'])
        self.assertIn('injection', project_adapter(authored, 23)['events'])
        before = project(build_contract(), 21)
        current = project(build_contract(), 22)
        self.assertNotIn('/admin/events', [route['path'] for route in before['http']])
        self.assertIn('/admin/events', [route['path'] for route in current['http']])
        self.assertIn('EventEnvelope', current['$defs'])
        self.assertNotIn('fixtures events-inject', [command['command'] for command in current['cli']])
        self.assertIn('fixtures events-inject', [command['command'] for command in project(build_contract(), 23)['cli']])

    def test_future_dependent_assertions_are_not_graded_early(self):
        activation = build_activation(json.loads((ROOT / 'catalogue.json').read_text()))
        first = {a['id'] for a in active_assertions(activation, 10)}
        after = {a['id'] for a in active_assertions(activation, 11)}
        self.assertIn('R10-T04-A01', first)
        self.assertNotIn('R10-T04-A02', first)
        self.assertIn('R10-T04-A02', after)
        self.assertNotIn('R07-T04-A02', {a['id'] for a in active_assertions(activation, 7)})
        self.assertIn('R07-T04-A02', {a['id'] for a in active_assertions(activation, 13)})
        self.assertIn('R02-T01-A01', {a['id'] for a in active_assertions(activation, 2)})
        self.assertNotIn('R02-T01-A02', {a['id'] for a in active_assertions(activation, 2)})
        self.assertIn('R02-T01-A02', {a['id'] for a in active_assertions(activation, 3)})

    def test_refund_formula_is_partition_independent_and_bounded(self):
        # Verify the written contract's arithmetic; NOT application acceptance tests.
        for total in range(1, 31):
            for credit in range(total + 1):
                prior_credit = prior_provider = 0
                for refunded in range(1, total + 1):
                    c = (refunded * credit + total - 1) // total
                    p = refunded - c
                    self.assertLessEqual(c, credit)
                    self.assertLessEqual(p, total - credit)
                    self.assertGreaterEqual(c - prior_credit, 0)
                    self.assertGreaterEqual(p - prior_provider, 0)
                    prior_credit, prior_provider = c, p
                self.assertEqual((prior_credit, prior_provider), (credit, total-credit))
        self.assertEqual(math.ceil(10 * 300 / 1000), 3)

    def test_cumulative_earnings_rounding_and_negative_payout_rule(self):
        def entitlement(net):
            return int((Decimal(net) * Decimal('0.8')).quantize(Decimal('1'), rounding=ROUND_HALF_UP))
        self.assertEqual(entitlement(2) - entitlement(3), 0)
        self.assertEqual(entitlement(750) - entitlement(1000), -200)
        self.assertEqual(max(0, -200), 0)
        self.assertEqual(max(0, -200 + 300), 100)

    def test_generation_cannot_reset_observed_records(self):
        catalogue = json.loads((ROOT / 'catalogue.json').read_text())
        generated = expected_files(catalogue)
        self.assertFalse(any(name.startswith('evidence/') for name in generated))
        plan = json.loads(generated['requirements/R01/reference.json'])
        self.assertEqual(plan['record_type'], 'authored-reference-plan-not-observed-evidence')
        self.assertEqual(plan['observed_evidence'], 'evidence/R01.json')


class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix='mobility-evidence-unit-')
        self.root = Path(self.tmp.name)
        (self.root / 'evidence').mkdir()
        # Synthetic unit fixture only; never written into the study's evidence/.
        self.commit = 'a' * 40
        self.digest = 'b' * 64

    def tearDown(self):
        self.tmp.cleanup()

    def record(self, **changes):
        record = {'kind': 'gold', 'checkpoint': 'G01', 'source_commit': self.commit,
                  'spec_sha256': self.digest, 'status': 'passed', 'command': ['pytest', '-q'],
                  'test_ids': ['tests/test_feature.py::test_one'], 'exit_code': 0,
                  'passed': 1, 'failed': 0, 'skipped': 0, **changes}
        data = json.dumps(record, sort_keys=True).encode()
        (self.root / 'evidence/result.json').write_bytes(data)
        return {**record, 'artifact': {'path': 'evidence/result.json', 'sha256': hashlib.sha256(data).hexdigest()}}

    def verify(self, record, kind='gold'):
        return verify_result(self.root, record, kind, 'G01', self.commit,
                             {'tests/test_feature.py::test_one'}, self.digest)

    def test_complete_hash_bound_record_shape(self):
        self.assertEqual(self.verify(self.record()), [])

    def test_nonnull_failed_evidence_is_rejected(self):
        self.assertTrue(self.verify(self.record(status='failed', exit_code=1, passed=0, failed=1)))

    def test_empty_mismatched_or_skipped_tests_rejected(self):
        for changes in ({'test_ids': []}, {'test_ids': ['wrong']}, {'skipped': 1}, {'passed': 0}):
            self.assertTrue(self.verify(self.record(**changes)))

    def test_stale_spec_and_missing_source_binding_rejected(self):
        self.assertTrue(self.verify(self.record(spec_sha256='c'*64)))
        self.assertTrue(self.verify(self.record(source_commit=None)))

    def test_tampering_with_artifact_or_claims_is_rejected(self):
        record = self.record()
        (self.root / 'evidence/result.json').write_text('{}')
        self.assertTrue(self.verify(record))
        record = self.record()
        record['command'] = ['different-command']
        self.assertTrue(self.verify(record))

    def test_traversal_and_symlink_evidence_rejected(self):
        with self.assertRaises(ValueError):
            read_artifact(self.root, {'path': 'evidence/../outside.json', 'sha256': 'a'*64})
        (self.root / 'outside.json').write_text('{}')
        (self.root / 'evidence/link.json').symlink_to(self.root / 'outside.json')
        with self.assertRaises(ValueError):
            read_artifact(self.root, {'path': 'evidence/link.json', 'sha256': hashlib.sha256(b'{}').hexdigest()})

    def test_negative_predecessor_needs_observed_expected_failure(self):
        record = self.record(kind='predecessor', exit_code=1, passed=0, failed=1,
                             expected_failures=['tests/test_feature.py::test_one'])
        self.assertEqual(self.verify(record, 'predecessor'), [])
        self.assertTrue(self.verify(self.record(kind='predecessor'), 'predecessor'))

    def test_fake_git_hash_or_symbolic_checkpoint_is_rejected(self):
        repository = ROOT.parents[1]
        head = subprocess.check_output(['git', '-C', str(repository), 'rev-parse', 'HEAD'], text=True).strip()
        self.assertTrue(verify_commit(repository, head))
        self.assertFalse(verify_commit(repository, 'G01'))
        self.assertFalse(verify_commit(repository, '0'*40))

    def test_authored_labels_cannot_replace_observed_evidence(self):
        activation = build_activation(json.loads((ROOT / 'catalogue.json').read_text()))
        issues = evidence_issues(ROOT, activation)
        self.assertTrue(any('missing observed' in issue for issue in issues))

    def test_changed_executable_bundle_invalidates_old_results(self):
        bundle = 'd' * 64
        old = self.record()
        args = (self.root, old, 'gold', 'G01', self.commit, {'tests/test_feature.py::test_one'}, self.digest, bundle)
        self.assertTrue(verify_result(*args))
        new = self.record(test_bundle_sha256=bundle)
        self.assertEqual(verify_result(self.root, new, 'gold', 'G01', self.commit,
                                      {'tests/test_feature.py::test_one'}, self.digest, bundle), [])

    def test_boolean_counts_are_not_observed_integer_counts(self):
        self.assertTrue(self.verify(self.record(passed=True, failed=False, skipped=False, exit_code=False)))

    def test_binary_source_artifact_hash_is_verified(self):
        data = b'def test_feature():\n    assert True\n'
        (self.root / 'evidence/test_feature.py').write_bytes(data)
        pointer = {'path': 'evidence/test_feature.py', 'sha256': hashlib.sha256(data).hexdigest()}
        self.assertEqual(read_artifact(self.root, pointer, decode_json=False), data)


if __name__ == '__main__':
    unittest.main()
