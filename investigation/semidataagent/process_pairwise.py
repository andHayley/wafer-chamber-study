"""Direct chamber comparison using yield and process evidence only."""
import hashlib
import json
from datetime import datetime


def _mean(values):
    return sum(values) / len(values) if values else None


def compare(packet, args):
    if set(args) != {'context_ids'}:
        raise ValueError('Provide context_ids [A, B]')
    ids = args['context_ids']
    contexts = {c['evidence_id']: c for c in packet['candidate_evidence']}
    if (not isinstance(ids, list) or len(ids) != 2 or
            any(not isinstance(i, str) or i not in contexts for i in ids)):
        raise ValueError('Two valid context evidence IDs required')
    a, b = [contexts[i] for i in ids]
    if a['candidate_id'] == b['candidate_id']:
        raise ValueError('Two distinct chambers are required')
    ya, yb = a['yield_evidence'], b['yield_evidence']
    def yield_support(y):
        return [y[k] for k in ('concurrent', 'earlier_same_chamber')
                if y[k]['status'] == 'ok']
    va, vb = yield_support(ya), yield_support(yb)
    a_scores = [x['score'] for x in va]
    b_scores = [x['score'] for x in vb]
    a_process = float(a['process']['strength'])
    b_process = float(b['process']['strength'])
    ready = bool(va and vb and
                 min(a['cross_lot_exposed'], a['cross_lot_control']) >= 5 and
                 min(b['cross_lot_exposed'], b['cross_lot_control']) >= 5)
    gap = (_mean(a_scores) - _mean(b_scores)) if (a_scores and b_scores) else None
    process_gap = a_process - b_process
    a_only = len(set(a['target_wafer_ids']) - set(b['target_wafer_ids']))
    b_only = len(set(b['target_wafer_ids']) - set(a['target_wafer_ids']))
    shared = len(set(a['target_wafer_ids']) & set(b['target_wafer_ids']))
    same_step = a['route_step_id'] == b['route_step_id']
    same_recipe = a['recipe_id'] == b['recipe_id']
    overlap = (datetime.fromisoformat(a['window_start']) < datetime.fromisoformat(b['window_end'])
               and datetime.fromisoformat(b['window_start']) < datetime.fromisoformat(a['window_end']))
    if not ready:
        assessment = 'insufficient_discriminating_evidence'
    elif not (same_step and same_recipe and overlap):
        assessment = 'not_like_for_like'
    elif min(a_only, b_only) < 5:
        assessment = 'shared_path_no_exclusive_control'
    else:
        assessment = 'descriptive_comparison_available'
    result = {
        'context_ids': ids,
        'candidate_ids': [a['candidate_id'], b['candidate_id']],
        'yield_score_a': _mean(a_scores), 'yield_score_b': _mean(b_scores),
        'yield_gap_a_minus_b': gap,
        'process_strength_a': a_process, 'process_strength_b': b_process,
        'process_gap_a_minus_b': process_gap,
        'cross_lot_support': {
            'a': [a['cross_lot_exposed'], a['cross_lot_control']],
            'b': [b['cross_lot_exposed'], b['cross_lot_control']],
        },
        'comparison_scope': {'same_route_step': same_step, 'same_recipe': same_recipe,
                             'overlapping_time': overlap, 'a_only_target_wafers': a_only,
                             'b_only_target_wafers': b_only, 'shared_target_wafers': shared},
        'assessment': assessment,
        'supports_a_over_b': bool(assessment == 'descriptive_comparison_available'
                                  and gap is not None and gap >= 0
                                  and process_gap >= 0 and (gap > 0 or process_gap > 0)),
        'supports_b_over_a': bool(assessment == 'descriptive_comparison_available'
                                  and gap is not None and gap <= 0
                                  and process_gap <= 0 and (gap < 0 or process_gap < 0)),
        'interpretation': 'Descriptive chamber comparison; not causal proof.',
        'limitations': [
            'Shared routes and time trends may confound the comparison.',
            'Parameter, SPC and derived alarm signals share observation lineage.',
        ],
        'readiness_policy': {
            'min_cross_lot_exposed_and_control': 5,
            'min_exclusive_target_wafers_per_side': 5,
            'causal_significance_claim': False,
        },
    }
    result['pair_evidence_id'] = 'P-' + hashlib.sha256(
        json.dumps(result, sort_keys=True).encode()).hexdigest()[:16]
    return result

def pair_options(packet, chamber_a, chamber_b, visible_context_ids=None, limit=3):
    """Suggest source-visible like-for-like contexts; never invent a contrast."""
    contexts = packet['candidate_evidence']
    visible = set(visible_context_ids) if visible_context_ids is not None else None
    left = [c for c in contexts if c['candidate_id'] == chamber_a and
            (visible is None or c['evidence_id'] in visible)]
    right = [c for c in contexts if c['candidate_id'] == chamber_b and
             (visible is None or c['evidence_id'] in visible)]
    ranked = []
    for a in left:
        for b in right:
            result = compare(packet, {'context_ids': [a['evidence_id'], b['evidence_id']]})
            ranked.append(result)
    order = {'descriptive_comparison_available': 0,
             'shared_path_no_exclusive_control': 1,
             'insufficient_discriminating_evidence': 2, 'not_like_for_like': 3}
    ranked.sort(key=lambda r: (order[r['assessment']],
                               -min(r['comparison_scope']['a_only_target_wafers'],
                                    r['comparison_scope']['b_only_target_wafers']),
                               r['context_ids']))
    return [{'context_ids': r['context_ids'], 'candidate_ids': r['candidate_ids'],
             'assessment': r['assessment'], 'comparison_scope': r['comparison_scope'],
             'supports_a_over_b': r['supports_a_over_b'],
             'supports_b_over_a': r['supports_b_over_a']}
            for r in ranked[:limit]]


def local_options(packet, chamber_id, visible_context_ids=None, limit=3):
    """Find same-step alternative chambers for one candidate, without fault truth."""
    candidate = [c for c in packet['candidate_evidence'] if c['candidate_id'] == chamber_id]
    step_recipe = {(c['route_step_id'], c['recipe_id']) for c in candidate}
    alternatives = sorted({c['candidate_id'] for c in packet['candidate_evidence']
                           if c['candidate_id'] != chamber_id and
                           (c['route_step_id'], c['recipe_id']) in step_recipe}, key=int)
    found = []
    for other in alternatives:
        for option in pair_options(packet, chamber_id, other, visible_context_ids, limit=1):
            if option['assessment'] == 'descriptive_comparison_available':
                found.append({'candidate_id': chamber_id, 'control_chamber_id': other,
                              **option})
    found.sort(key=lambda x: (not x['supports_a_over_b'],
                              not x['supports_b_over_a'],
                              -min(x['comparison_scope']['a_only_target_wafers'],
                                   x['comparison_scope']['b_only_target_wafers']),
                              int(x['control_chamber_id']), x['context_ids']))
    return found[:limit]


def legal_comparison_pairs(packet, visible_context_ids):
    """All usable matched pairs whose two detail cards were retrieved.

    Local-control *suggestions* choose one best context per chamber pair. That
    shortlist is not the validity rule for an Agent-selected context pair.
    """
    visible = set(visible_context_ids)
    groups = {}
    for context in packet['candidate_evidence']:
        if context['evidence_id'] in visible:
            groups.setdefault((context['route_step_id'], context['recipe_id']), []).append(context)
    pairs = []
    for group in groups.values():
        group.sort(key=lambda c: (int(c['candidate_id']), c['evidence_id']))
        for index, first in enumerate(group):
            for second in group[index + 1:]:
                if first['candidate_id'] == second['candidate_id']:
                    continue
                result = compare(packet, {'context_ids': [first['evidence_id'], second['evidence_id']]})
                if result['assessment'] == 'descriptive_comparison_available':
                    pairs.append({'context_ids': result['context_ids'],
                                  'candidate_ids': result['candidate_ids'],
                                  'assessment': result['assessment'],
                                  'route_step_id': first['route_step_id'],
                                  'recipe_id': first['recipe_id']})
    return sorted(pairs, key=lambda p: (tuple(map(int, p['candidate_ids'])),
                                      p['context_ids']))
