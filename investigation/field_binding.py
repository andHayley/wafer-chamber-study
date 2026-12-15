"""Bind process-table facts by context ID and field. No labels or language model required."""
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from matched_evidence import row_views
from semidataagent.process_pairwise import compare


GROUPS = ('concurrent', 'earlier_same_chamber')
COUNT_UNITS = {'wafers', 'observations'}
# The object is a population, measurement view or derived association, not a chamber ID.
FIELDS = {
    'other_lot_exposed_n': ('other_lot_exposed', 'wafers'),
    'other_lot_control_n': ('other_lot_controls', 'wafers'),
    'target_mean_loss': ('target_wafers', 'normalized_loss'),
    'yield_loss_pp': ('target_vs_concurrent_controls', 'percentage_points'),
    'yield_context_score': ('context_yield_association', 'context_score'),
    'process_strength': ('target_process', 'process_strength'),
    'observed': ('target_process', 'observations'),
    'evaluable': ('target_process', 'observations'),
    'alarm_measurements': ('target_process', 'observations'),
    'prior_derived_alarms': ('prior_process', 'observations'),
}
for group_name in GROUPS:
    for component, unit in (('exposed_n', 'wafers'), ('control_n', 'wafers'),
                            ('loss_gap', 'normalized_loss'), ('score', 'association_score')):
        FIELDS[f'{group_name}.{component}'] = (group_name, unit)
FIELD_UNITS = {field: unit for field, (_, unit) in FIELDS.items()}


def _card(table, evidence_id):
    if not isinstance(evidence_id, str):
        raise ValueError('A context evidence ID is required')
    matches = [row for row in row_views(table) if row['evidence_id'] == evidence_id]
    if len(matches) != 1:
        raise ValueError('Unknown or ambiguous context evidence ID: ' + evidence_id)
    return matches[0]


def _group(table, row, name):
    return dict(zip(table['comparison_columns'], row[name], strict=True))


def bind_claim(table, claim, *, expected_chamber=None):
    """Accept only a field pointer; determine the population, value, status and unit here."""
    if not isinstance(claim, dict) or set(claim) != {'evidence_id', 'field'}:
        raise ValueError('A claim must contain exactly evidence_id and field, without a value')
    field = claim['field']
    if not isinstance(field, str) or field not in FIELDS:
        raise ValueError('Unknown numeric field')
    row = _card(table, claim['evidence_id'])
    chamber = str(row['chamber_id'])
    if expected_chamber is not None and chamber != str(expected_chamber):
        raise ValueError('The evidence card does not belong to the reported chamber')
    start, end = table['windows'][row['window_ref']]
    population, unit = FIELDS[field]
    reason = None
    if population in GROUPS:
        component = field.split('.')[1]
        group = _group(table, row, population)
        value = group[component]
        if component in ('loss_gap', 'score'):
            if group['status'] != 'ok':
                reason = group['status']
            elif table['case']['baseline_status'] != 'ok':
                reason = 'unavailable_loss_baseline'
    else:
        value = row[field]
        if field in ('process_strength', 'alarm_measurements') and row['evaluable'] == 0:
            reason = 'no_evaluable_process_measurements'
        elif field == 'prior_derived_alarms' and row['observed'] == 0:
            reason = 'no_observation_time_for_prior_lookup'
        elif field in ('target_mean_loss', 'yield_context_score') and table['case']['baseline_status'] != 'ok':
            reason = 'unavailable_loss_baseline'
        elif field == 'yield_context_score' and all(_group(table, row, k)['status'] != 'ok' for k in GROUPS):
            reason = 'no_evaluable_yield_comparison'
    if value is None and reason is None:
        reason = 'source_value_missing'
    return {**claim, 'chamber_id': chamber, 'route_step_id': row['step'], 'recipe_id': row['recipe'],
            'product_id': table['case']['product_id'], 'window_start': start, 'window_end': end,
            'comparison_object': population, 'unit': unit, 'value': None if reason else value,
            'status': 'unevaluable' if reason else 'ok', 'reason': reason}


def audit_number(table, ref, *, claimed_value, unit, comparison_object, decimals, expected_chamber=None):
    """Audit an already stated number mapped to a field; never generate replacement evidence."""
    fact = bind_claim(table, ref, expected_chamber=expected_chamber)
    if type(decimals) is not int or not 0 <= decimals <= 12:
        raise ValueError('Precision must be 0 through 12 decimal places')
    errors = []
    if unit != fact['unit']:
        errors.append('wrong_unit')
    if comparison_object != fact['comparison_object']:
        errors.append('wrong_comparison_object')
    if fact['status'] == 'unevaluable':
        if claimed_value is not None:
            errors.append('number_claimed_for_unevaluable_field')
    else:
        try:
            observed = Decimal(str(claimed_value))
            if not observed.is_finite():
                raise ValueError('Nonfinite number')
            exact = Decimal(str(fact['value']))
            expected = exact if fact['unit'] in COUNT_UNITS else exact.quantize(
                Decimal(1).scaleb(-decimals), rounding=ROUND_HALF_UP)
            if observed != expected:
                errors.append('wrong_value')
        except (InvalidOperation, ValueError):
            errors.append('invalid_numeric_value')
    return {'valid': not errors, 'errors': errors, 'bound_fact': fact,
            'claimed': {'value': claimed_value, 'unit': unit, 'comparison_object': comparison_object,
                        'decimal_places': decimals}}


def comparison_scope(table, left_eid, right_eid):
    """Apply the original pair eligibility rule using only the shared visible table."""
    contexts = []
    for eid in (left_eid, right_eid):
        row = _card(table, eid)
        start, end = table['windows'][row['window_ref']]
        contexts.append({
            'evidence_id': eid, 'candidate_id': row['chamber_id'], 'route_step_id': row['step'],
            'recipe_id': row['recipe'], 'window_start': start, 'window_end': end,
            'target_wafer_ids': table['target_wafers_by_path'][row['target_wafers_ref']],
            'cross_lot_exposed': row['other_lot_exposed_n'], 'cross_lot_control': row['other_lot_control_n'],
            'process': {'strength': row['process_strength']},
            'yield_evidence': {name: _group(table, row, name) for name in GROUPS},
        })
    result = compare({'candidate_evidence': contexts}, {'context_ids': [left_eid, right_eid]})
    return {'mode': 'direct_eligible' if result['assessment'] == 'descriptive_comparison_available' else 'priority_only',
            'reason': result['assessment'], 'source_ids': [left_eid, right_eid], **result['comparison_scope']}
