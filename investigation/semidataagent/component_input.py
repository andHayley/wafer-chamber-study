"""Strict process-evidence projection at the Agent boundary.

This branch intentionally contains no image, FabEye, or WaferX evidence.
"""
import copy

FORBIDDEN_KEYS = {
    'process_score', 'process_contribution', 'parameter_score',
    'spatial_process_contribution', 'fused_score', 'fusion_score',
    'fused_top10', 'target_patterns', 'active_pattern_mass',
    'uncertain_target_wafers', 'target_image_records', 'image_score',
    'explained_pattern', 'patterns', 'path_evidence',
}


def strip_forbidden(value):
    if isinstance(value, dict):
        return {k: strip_forbidden(v) for k, v in value.items()
                if k not in FORBIDDEN_KEYS}
    if isinstance(value, list):
        return [strip_forbidden(v) for v in value]
    return copy.deepcopy(value)


def component_packet(packet):
    fields = [
        'seed', 'lot_id', 'product_id', 'start', 'end', 'target_ids',
        'target_yield_percent', 'historical_baseline_yield_percent',
        'historical_baseline_n', 'candidate_evidence',
        'independent_alarm_status',
    ]
    result = {k: strip_forbidden(packet[k]) for k in fields if k in packet}
    result['rankings'] = {
        'context': strip_forbidden(packet['rankings']['context'])
    }
    result['candidate_evidence'].sort(key=lambda c: (
        int(c['candidate_id']), c['route_step_id'], c['recipe_id'],
        c['window_start'], c['evidence_id']))
    directory = {}
    for c in result['candidate_evidence']:
        if not c['target_wafer_ids']:
            continue
        row = directory.setdefault(c['candidate_id'], {
            'candidate_type': 'chamber', 'candidate_id': c['candidate_id'],
            'target_wafer_ids': set(), 'route_step_ids': set(),
            'recipe_ids': set(), 'context_count': 0,
        })
        row['target_wafer_ids'].update(c['target_wafer_ids'])
        row['route_step_ids'].add(c['route_step_id'])
        row['recipe_ids'].add(c['recipe_id'])
        row['context_count'] += 1
    result['candidate_directory'] = [
        {k: sorted(v) if isinstance(v, set) else v
         for k, v in directory[cid].items()}
        for cid in sorted(directory, key=int)
    ]
    result['input_contract'] = (
        'process-evidence-v1; no image evidence; candidate ID order is not '
        'a ranking; explicit queries required')
    return result
