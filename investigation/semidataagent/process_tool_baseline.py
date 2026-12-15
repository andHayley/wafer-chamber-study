"""Frozen, truth-blind process baseline using the same six data tools.

This is an exhaustive diagnostic reference, not an Agent input. The three
process-related views share observation lineage and contribute only one
process category to the lexicographic ordering.
"""
from collections import defaultdict

from .causal_agent_v3 import PacketTools, TOOL_NAMES


BASELINE_VERSION = 'process-tool-lexicographic-v1'


def _yield_support(card):
    comparisons = [card['yield_evidence'][name]
                   for name in ('concurrent', 'earlier_same_chamber')]
    positive = [x for x in comparisons if x['status'] == 'ok'
                and x.get('gap') is not None and x['gap'] > 0]
    return len(positive), max((float(x['score']) for x in positive), default=0.0)


def _key(card):
    process = card['process']
    strength = float(process['strength']) if process['evaluable_measurements'] else 0.0
    yield_count, yield_score = _yield_support(card)
    # Joint process/outcome support takes priority. SPC, parameter and derived
    # alarm views are one process signal, never three additive votes.
    return (int(strength > 0 and yield_count > 0), int(strength > 0),
            yield_count, strength, yield_score, float(card['context_score']),
            -len(card['gap_codes']))


def run(packet, top_k=10):
    tools = PacketTools(packet)
    for name in TOOL_NAMES[:3]:
        if tools.call('fixed_baseline', name, {})['result']['status'] != 'ok':
            raise ValueError('Foundation tool failed')
    chambers = sorted(tools.allowed, key=int)
    cards = {}
    for start in range(0, len(chambers), 10):
        ids = chambers[start:start + 10]
        for name in TOOL_NAMES[3:]:
            result = tools.call('fixed_baseline', name,
                                {'chamber_ids': ids})['result']
            if result['status'] != 'ok':
                raise ValueError(f'{name} failed')
            for card in result['cards']:
                cards[card['evidence_id']] = card
    grouped = defaultdict(list)
    for card in cards.values():
        grouped[card['candidate_id']].append(card)
    rows = []
    for cid, contexts in grouped.items():
        best = sorted(contexts, key=lambda c: (_key(c), c['evidence_id']),
                      reverse=True)[0]
        yield_count, _ = _yield_support(best)
        rows.append({'candidate_id': cid, 'context_evidence_id': best['evidence_id'],
                     'route_step_id': best['route_step_id'],
                     'recipe_id': best['recipe_id'],
                     'window_start': best['window_start'],
                     'window_end': best['window_end'],
                     'process_strength': best['process']['strength'],
                     'positive_yield_comparisons': yield_count,
                     'support_codes': best['support_codes'],
                     'gap_codes': best['gap_codes'],
                     'ordering_key': _key(best)})
    rows.sort(key=lambda row: (row['ordering_key'], -int(row['candidate_id'])),
              reverse=True)
    return {'version': BASELINE_VERSION, 'ranked_candidates': rows[:top_k],
            'candidate_count': len(rows), 'tool_calls': len(tools.trace),
            'tool_names': sorted({e['tool'] for e in tools.trace}),
            'lineage_policy': 'parameter, SPC and derived alarm are one process signal',
            'truth_used': False, 'model_calls': 0}
