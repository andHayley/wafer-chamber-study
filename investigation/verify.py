"""Offline validation from the repository root: python investigation/verify.py"""
from collections import Counter
import csv
import json
import unittest

from matched_evidence import rank_table
from semidataagent.causal_agent_v3 import ALL_TOOLS
from semidataagent.batch_agent import BatchTools
from semidataagent.evidence_v3 import process_support
from study import INDEX, MODEL, ROOT, execute, fixed_order, load_packet, stable_table


def rows(name):
    with (ROOT.parent / 'evaluation/replay/data' / (name + '.csv')).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


class Protocol(unittest.TestCase):
    def test_checksums_and_all_fixed_lists(self):
        split = {r['case']: r['source_packet_sha256'] for r in rows('split')}
        self.assertEqual(split, {case: item['sha256'] for case, item in INDEX.items()})
        self.assertEqual(Counter(row['group'] for row in INDEX.values()), dict(A=40, B=16, C=18, D=40))
        archived = {r['case']: r['archived_fixed'].split() for r in rows('reference')}
        cards = {r['case']: r['archived_fixed_cards'].split() for r in rows('reference')}
        for table in ('same-evidence', 'role-review', 'goals'):
            for row in rows(table):
                if row.get('arm', row.get('condition')) == 'fixed':
                    archived[row['case']] = row['ranking'].split()
        self.assertEqual(set(archived), set(INDEX))
        for case in INDEX:
            with self.subTest(case=case):
                packet = load_packet(case)
                table, _ = stable_table(case, packet)
                full = fixed_order(packet)
                projected = rank_table(table)
                self.assertEqual(full['model_calls'], 0)
                self.assertEqual(full['ranking'], archived[case])
                self.assertEqual(full['ranking'], [r['candidate_id'] for r in projected])
                ids = [r['context_evidence_id'] for r in full['ranked_candidates']]
                self.assertEqual(ids, [r['context_evidence_id'] for r in projected])
                if case in cards:
                    self.assertEqual(cards[case], ids)

    def test_poster_example(self):
        result = execute('S10105-L495', 'fixed')
        self.assertEqual(result['ranking'][0], '27')
        self.assertEqual(result['ranking'][3], '17')
        packet = load_packet('S10105-L495')
        contexts = {r['evidence_id']: r for r in packet['candidate_evidence']}
        leader = contexts[result['ranked_candidates'][0]['context_evidence_id']]
        other = contexts[result['ranked_candidates'][3]['context_evidence_id']]
        self.assertAlmostEqual(leader['yield_evidence']['concurrent']['gap'], 0.072, places=3)
        self.assertAlmostEqual(other['yield_evidence']['concurrent']['gap'], 0.145, places=3)
        heater = next(r for r in leader['process']['families'] if r['parameter_name'] == 'heater_temp_c')
        self.assertEqual((heater['alarm_wafers'], heater['wafer_count']), (2, 8))

    def test_scripted_tool_coverage_and_roles(self):
        for arm, expected in [('single', {'single'}), ('multi', {'data', 'analysis', 'verification'})]:
            result = execute('S10105-L495', 'scripted', arm=arm)
            self.assertTrue(result['protocol_test_only'])
            self.assertEqual({r['actor'] for r in result['decision_trace']}, expected)
            self.assertEqual({r['tool'] for r in result['tool_trace']}, set(ALL_TOOLS))
            self.assertEqual(result['metrics']['model_calls'], 0)
            self.assertTrue(result['report']['priority_review_accepted'])
            self.assertFalse(result['report']['confirmed_root_cause'])

    def test_forbidden_repeats_and_dependencies(self):
        tools = BatchTools(load_packet('S10105-L495'))
        with self.assertRaises(ValueError):
            tools.call_batch('single', [{'tool': 'get_equipment_data',
                                         'arguments': {'chamber_ids': ['27']}}], 'details')
        first = [{'tool': 'get_wafer_yield', 'arguments': {}}]
        tools.call_batch('single', first, 'foundation')
        with self.assertRaises(ValueError):
            tools.call_batch('single', first, 'foundation')

    def test_signal_deduplication(self):
        series = [dict(measurement_id=str(i), source='sensor', wafer_id=i, chamber_id=4,
                       route_step_id=7, product_id=3, recipe_id=9, parameter_id=42,
                       value=12, evaluated=True, z=2, alarm=i < 3) for i in range(10)]
        score = process_support(series)
        self.assertEqual(score, process_support(series * 3))
        self.assertAlmostEqual(score['strength'], max(0.5, (0.3 - 0.05) / 0.45))
        gap = process_support([dict(r, evaluated=False) for r in series])
        self.assertEqual(gap['evaluable_measurements'], 0)
        self.assertIsNone(gap['families'][0]['median_z'])

    def test_experimental_arms_without_network(self):
        requests = []
        def fake(body):
            requests.append(body)
            self.assertEqual(body['model'], MODEL)
            self.assertEqual(body['thinking']['type'], 'disabled')
            self.assertNotIn('risk_chambers', repr(body))
            self.assertNotIn('ground_truth', repr(body))
            reply = {'action': 'defer', 'ranking': [], 'judgment': 'Insufficient matched evidence.'}
            return dict(usage={'total_tokens': 1}, choices=[{'message': {'content': json.dumps(reply)}}])
        for arm in ('single', 'multi'):
            requests.clear()
            result = execute('S8111-L329', 'matched', arm=arm, send=fake)
            self.assertEqual(len(requests), 2)
            self.assertEqual(result['status'], 'unaccepted')
            requests.clear()
            result = execute('S10105-L495', 'autonomous', arm=arm, task='risk', send=fake)
            self.assertEqual(len(requests), 3)
            self.assertEqual(result['ranking'], [])
            self.assertEqual(result['status'], 'unresolved')
        requests.clear()
        execute('S9111-L265', 'shared-draft', send=fake)
        self.assertEqual(len(requests), 3)
        self.assertEqual(requests[1]['messages'][1], requests[2]['messages'][1])
        requests.clear()
        case = 'S10105-L495'
        execute(case, 'review-order', send=fake)
        self.assertEqual(len(requests), 5)
        prompts = dict(zip(INDEX[case]['review_order'], requests))
        self.assertIn('ORIGINAL ANALYST DRAFT', str(prompts['visible_first']))
        self.assertNotIn('ORIGINAL ANALYST DRAFT', str(prompts['blind_first']))
        self.assertIn('ORIGINAL ANALYST DRAFT', str(prompts['blind_final']))


if __name__ == '__main__':
    unittest.main(verbosity=2)
