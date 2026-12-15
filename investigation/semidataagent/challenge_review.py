"""Evidence-grounded review for the process-only investigation."""
import re
from datetime import datetime
from .causal_agent_v3 import signature, TOOL_NAMES
from .evidence_binding import source_binding, bind_review
from .process_pairwise import pair_options, local_options

def visible_cards(tools):
    return {c['evidence_id']: c for e in tools.trace if e['result']['status'] == 'ok'
            for c in e['result'].get('cards', [])}

def evidence_version(tools):
    return signature([{'id': e['evidence_id'], 'tool': e['tool'], 'arguments': e['arguments'], 'result': e['result']}
                      for e in tools.trace])

def rivals(report, tools):
    rows = report.get('ranked_candidates', [])
    ids = [r.get('candidate_id') for r in rows if isinstance(r, dict)]
    required = set(ids[1:3])
    for e in tools.trace:
        result = e['result']
        if e['tool'] == 'analyze_root_cause' and result.get('initial_top10'):
            eligible = [r for r in result['initial_top10'] if r.get('candidate_type') == 'chamber'
                        and r.get('candidate_id') in tools.allowed]
            required.update(r.get('candidate_id') for r in eligible[:2])
    # Challenge the proposed leader with the strongest retrieved process signal,
    # even when the model placed that chamber below its first two rivals.
    process_cards = [c for c in visible_cards(tools).values()
                     if c['process']['evaluable_measurements'] and
                     c['process']['strength'] > 0]
    if process_cards:
        strongest = max(process_cards,
                        key=lambda c: (c['process']['strength'], -int(c['candidate_id'])))
        required.add(strongest['candidate_id'])
    required.discard(ids[0] if ids else None)
    return sorted(required, key=lambda x: int(x))


def selected_fact_table(report, cards):
    """Unambiguous metric names for cited contexts, with no ranking judgment."""
    facts = {}
    for row in report.get('ranked_candidates', []):
        card = cards.get(row.get('context_evidence_id')) if isinstance(row, dict) else None
        if not card:
            continue
        y = card['yield_evidence']
        process = card['process']
        signals = sorted(({
            'parameter_name': family['parameter_name'],
            'strength': family['strength'],
            'median_z': family.get('median_z'),
            'alarm_wafers': family.get('alarm_wafers'),
            'measurement_time_min': family.get('measurement_time_min'),
            'measurement_time_max': family.get('measurement_time_max'),
            'alarm_source': family.get('alarm_source'),
        } for family in process.get('families', []) if family['strength'] > 0),
            key=lambda f: (-f['strength'], f['parameter_name']))[:3]
        facts[row['candidate_id']] = {
            'context_evidence_id': card['evidence_id'],
            'route_step_id': card['route_step_id'],
            'recipe_id': card['recipe_id'],
            'window_start': card['window_start'],
            'window_end': card['window_end'],
            'target_exposed_wafers': card['target_exposed'],
            'cross_lot_exposed_wafers': card['cross_lot_exposed'],
            'cross_lot_control_wafers': card['cross_lot_control'],
            'concurrent_normalized_loss_gap': y['concurrent'].get('gap'),
            'concurrent_status': y['concurrent']['status'],
            'earlier_same_chamber_normalized_loss_gap': y['earlier_same_chamber'].get('gap'),
            'earlier_same_chamber_status': y['earlier_same_chamber']['status'],
            'target_vs_control_yield_pp': y.get('yield_loss_pp'),
            'process_strength': process['strength'],
            'process_signals': signals,
            'spc_evaluable_measurements': process['evaluable_measurements'],
            'spc_observed_measurements': process['observed_measurements'],
            'support_codes': card['support_codes'],
            'gap_codes': card['gap_codes'],
        }
    return facts


def competition_fact_table(facts, leader, competitors, local_controls):
    """Program-bound side-by-side observations, without a preferred winner."""
    rows = []
    for cid in competitors:
        left, right = facts.get(leader), facts.get(cid)
        if not left or not right:
            continue
        same_step = left['route_step_id'] == right['route_step_id']
        same_recipe = left['recipe_id'] == right['recipe_id']
        overlap = (datetime.fromisoformat(left['window_start']) <
                   datetime.fromisoformat(right['window_end']) and
                   datetime.fromisoformat(right['window_start']) <
                   datetime.fromisoformat(left['window_end']))
        rows.append({
            'leader': leader, 'competitor': cid,
            'leader_facts': left, 'competitor_facts': right,
            'same_route_step': same_step, 'same_recipe': same_recipe,
            'overlapping_window': overlap,
            'comparison_scope': ('matched_context_possible' if same_step and same_recipe and overlap
                                 else 'cross_step_priority_only'),
            'leader_local_control_status': local_controls[leader]['status'],
            'competitor_local_control_status': local_controls[cid]['status'],
            'physical_causation_established': False,
        })
    return rows


def obvious_fact_claim_errors(report, cards):
    """Reject narrow, explicit sign contradictions; do not claim full prose grading."""
    facts = selected_fact_table(report, cards)
    errors = []
    for row in report.get('ranked_candidates', []):
        if not isinstance(row, dict) or row.get('candidate_id') not in facts:
            continue
        cid = row['candidate_id']
        reason = row.get('reason')
        if not isinstance(reason, str):
            continue
        for clause in re.split(r'[,;.]', reason.lower()):
            metric = None
            match = re.search(r'\bconcurrent\s+gap\b', clause)
            if match and 'earlier' not in clause and 'prior' not in clause:
                metric = 'concurrent_normalized_loss_gap'
            elif 'concurrent' not in clause:
                match = re.search(r'\b(?:earlier(?:[- ]same[- ]chamber)?|prior)\s+gap\b', clause)
            if metric is None and match and 'concurrent' not in clause:
                metric = 'earlier_same_chamber_normalized_loss_gap'
            if metric is None or match is None:
                continue
            value = facts[cid][metric]
            if value is None:
                continue
            # Only words following this metric's "gap" describe its sign.
            # "No positive association (concurrent gap -0.07)" must not be
            # misread as a claim that the concurrent gap itself is positive.
            tail = clause[match.end():]
            says_nonpositive = (bool(re.search(r'\b(nonpositive|negative|below zero)\b', tail))
                                and not bool(re.search(r'\bnot\s+negative\b', tail)))
            says_positive = (bool(re.search(r'\bpositive\b', tail))
                             and not bool(re.search(r'\b(no|not)\s+positive\b', tail)))
            if (says_nonpositive and value > 0) or (says_positive and value <= 0):
                errors.append(f'Contradictory {metric} sign in reason for {cid}; '
                              f'check {facts[cid]["context_evidence_id"]}')
    return errors

def facts_for(cid, cards):
    out = []
    for c in sorted(cards.values(), key=lambda c: c['evidence_id']):
        if c['candidate_id'] != cid:
            continue
        out.append(dict(evidence_id=c['evidence_id'], gap_codes=sorted(c['gap_codes']),
                        support_codes=sorted(c['support_codes']), process_strength=c['process']['strength'],
                        observed=c['process']['observed_measurements'], evaluable=c['process']['evaluable_measurements'],
                        alarm_measurements=c['process']['alarm_measurements'], cross_lot_exposed=c['cross_lot_exposed'],
                        cross_lot_control=c['cross_lot_control'], yield_assessment=c['yield_assessment'],
                        yield_evidence=c['yield_evidence']))
    return out


def counterevidence_codes(card, local_status):
    """Material contrary or missing facts for the selected process context."""
    codes = []
    for name in ('concurrent', 'earlier_same_chamber'):
        observation = card['yield_evidence'][name]
        if observation['status'] != 'ok':
            codes.append(name + '_not_evaluable')
        elif observation.get('gap') is not None and observation['gap'] <= 0:
            codes.append(name + '_nonpositive_gap')
    process = card['process']
    if process['evaluable_measurements'] < process['observed_measurements']:
        codes.append('spc_incomplete')
    if process['evaluable_measurements'] == 0:
        codes.append('spc_not_evaluable')
    elif process['strength'] <= 0:
        codes.append('no_process_deviation')
    if local_status == 'supports_control':
        codes.append('local_control_supports_competitor')
    elif local_status == 'mixed_local_evidence':
        codes.append('mixed_local_control_evidence')
    elif local_status == 'eligible_control_not_retrieved':
        codes.append('eligible_local_control_not_retrieved')
    elif local_status == 'no_eligible_local_control':
        codes.append('no_eligible_local_control')
    return sorted(codes)


def local_control_scope(tools, candidate_ids, cards):
    """Source-bound within-step evidence, separate from cross-step priority."""
    visible = set(cards)
    result = {}
    for cid in candidate_ids:
        eligible = local_options(tools.packet, cid, limit=2)
        retrieved = []
        for entry in tools.trace:
            if entry['tool'] != 'compare_candidates' or entry['result'].get('status') != 'ok':
                continue
            pair = entry['result']
            if (cid not in pair['candidate_ids'] or
                    pair['assessment'] != 'descriptive_comparison_available' or
                    not set(pair['context_ids']) <= visible):
                continue
            side = pair['candidate_ids'].index(cid)
            retrieved.append({'pair_evidence_id': pair['pair_evidence_id'],
                              'control_chamber_id': pair['candidate_ids'][1 - side],
                              'context_ids': pair['context_ids'],
                              'supports_candidate': pair['supports_a_over_b'] if side == 0 else pair['supports_b_over_a'],
                              'supports_control': pair['supports_b_over_a'] if side == 0 else pair['supports_a_over_b']})
        supports = any(x['supports_candidate'] for x in retrieved)
        opposes = any(x['supports_control'] for x in retrieved)
        status = ('mixed_local_evidence' if supports and opposes else
                  'supports_candidate' if supports else
                  'supports_control' if opposes else
                  'local_comparison_inconclusive' if retrieved else
                  'eligible_control_not_retrieved' if eligible else
                  'no_eligible_local_control')
        result[cid] = {'status': status, 'retrieved': retrieved,
                       'suggested_controls': [{'control_chamber_id': x['control_chamber_id'],
                                               'context_ids': x['context_ids'],
                                               'route_step_match': x['comparison_scope']['same_route_step']}
                                              for x in eligible],
                       'interpretation': 'Local association only; cannot prove a physical cause.'}
    return result

def review_scope(report, tools):
    rows = report.get('ranked_candidates', [])
    leader, rr, cards = rows[0]['candidate_id'], rivals(report, tools), visible_cards(tools)
    missing = {}
    for tool in TOOL_NAMES[3:]:
        covered = {c['candidate_id'] for e in tools.trace if e['tool'] == tool and e['result']['status'] == 'ok'
                   for c in e['result'].get('cards', [])}
        missing[tool] = sorted(({leader} | set(rr)) - covered, key=int)
    options={cid:pair_options(tools.packet,leader,cid,cards.keys()) for cid in rr}
    local=local_control_scope(tools,[leader]+rr,cards)
    selected={row['candidate_id']:cards.get(row.get('context_evidence_id'))
              for row in rows if isinstance(row,dict)}
    required_counterevidence={}
    for cid in [leader]+rr:
        card=selected.get(cid) or next((card for card in cards.values()
                                       if card['candidate_id']==cid),None)
        required_counterevidence[cid]=(counterevidence_codes(card,local[cid]['status'])
                                       if card else [])
    facts=selected_fact_table(report, cards)
    return dict(proposal_id=signature(report), evidence_version=evidence_version(tools), leader=leader,
                required_competitors=rr, missing_coverage=missing, non_chamber_alternatives=[],
                candidate_scope='Chamber plus route-step, recipe and time context; no image evidence.',
                source_evidence_ids={cid: [f['evidence_id'] for f in facts_for(cid, cards)] for cid in [leader] + rr},
                source_binding=source_binding(tools, {leader, *rr}),
                candidate_pair_options=options,
                local_controls=local,
                required_counterevidence_codes=required_counterevidence,
                selected_context_facts=facts,
                competition_fact_table=competition_fact_table(facts,leader,rr,local),
                metric_definitions={'concurrent_normalized_loss_gap': 'Comparable same-product/step/recipe other-chamber normalized loss difference; positive supports association.',
                                    'earlier_same_chamber_normalized_loss_gap': 'Current versus earlier same-chamber normalized loss difference; positive supports association.',
                                    'target_vs_control_yield_pp': 'Different target-versus-control yield comparison in percentage points; do not conflate with either normalized loss gap.'},
                review_stages='First inspect each leading chamber against same-step controls; then compare cross-step investigation priority and disclose unresolved causality.',
                facts_policy='All retrieved process contexts, including counterevidence, are bound by the program. Cite IDs and explain; do not copy source arrays.',
                independent_machine_alarms='not_available',
                lineage='Parameter, SPC and derived excursion history share observations; do not count them three times.')

def review_feedback(report, tools, errors, review=None):
    """Small, source-bound repair instructions for a rejected review."""
    scope = review_scope(report, tools)
    cards = visible_cards(tools)
    relevant = {scope['leader'], *scope['required_competitors']}
    contexts = [dict(context_evidence_id=c['evidence_id'], chamber_id=c['candidate_id'],
                     route_step_id=c['route_step_id'], recipe_id=c['recipe_id'],
                     window_start=c['window_start'], window_end=c['window_end'])
                for c in cards.values() if c['candidate_id'] in relevant]
    pairs = [dict(candidate_ids=e['result']['candidate_ids'], context_ids=e['result']['context_ids'],
                  pair_evidence_id=e['result']['pair_evidence_id'],
                  assessment=e['result']['assessment'], supports_a_over_b=e['result']['supports_a_over_b'],
                  comparison_scope=e['result']['comparison_scope'])
             for e in tools.trace if e['tool'] == 'compare_candidates' and e['result'].get('status') == 'ok']
    proposed_groups = []
    for item in (review or {}).get('comparisons', []):
        if not isinstance(item, dict) or item.get('conclusion') not in ('indistinguishable', 'priority_preferred'):
            continue
        ids = [item.get('leader'), item.get('competitor')]
        if len(set(ids)) != 2 or not set(ids) <= relevant:
            continue
        if any(set(ids) <= set(g.get('candidate_ids', []))
               for g in report.get('indistinguishable_groups', [])):
            continue
        proposed_groups.append({'candidate_ids': ids,
                                'reason': 'The retrieved pair does not distinguish these chambers under the matched-context rule.'})
    return {'issues': errors, 'leader': scope['leader'],
            'required_competitors': scope['required_competitors'],
            'missing_detail_coverage': scope['missing_coverage'],
            'visible_contexts': sorted(contexts, key=lambda x: (int(x['chamber_id']), x['context_evidence_id'])),
            'retrieved_pairs': pairs,
            'suggested_unresolved_groups': proposed_groups,
            'candidate_pair_options': scope['candidate_pair_options'],
            'local_controls': scope['local_controls'],
            'repair_rule': 'First cite the local-control status for each leading chamber. Direct matched pairs are only within one step, recipe and time. Across steps use priority_preferred with unresolved causality, or indistinguishable; do not cite an unrelated pair_evidence_id.'}

def uncertainty_errors(report, tools):
    errors = []
    errors.extend(obvious_fact_claim_errors(report, visible_cards(tools)))
    if report.get('ranking_status') not in ['ordered_suspicions', 'priority_only_unresolved']:
        errors.append('State ranking_status: ordered_suspicions or priority_only_unresolved')
    groups = report.get('indistinguishable_groups')
    if not isinstance(groups, list):
        return errors + ['Provide indistinguishable_groups, possibly empty']
    visible = {c['candidate_id'] for c in visible_cards(tools).values()}
    for g in groups:
        ids = g.get('candidate_ids', []) if isinstance(g, dict) else []
        if len(ids) < 2 or len(set(ids)) != len(ids) or not set(ids) <= tools.allowed or not g.get('reason'):
            errors.append('Invalid indistinguishable group')
        elif not set(ids) <= visible:
            errors.append('Indistinguishable group requires visible source evidence')
    if groups and report.get('ranking_status') != 'priority_only_unresolved':
        errors.append('Unresolved groups require priority_only_unresolved')
    return errors

def review_errors(review, report, tools):
    if not isinstance(review, dict):
        return ['Structured comparative review is required']
    scope, cards = review_scope(report, tools), visible_cards(tools)
    errors = []
    if review.get('proposal_id') != scope['proposal_id'] or review.get('evidence_version') != scope['evidence_version']:
        errors.append('Review is stale: bind current proposal and evidence version')
    expected = bind_review(review, report, tools)
    for key in ['source_binding', 'bound_candidate_evidence_ids', 'bound_unresolved_groups']:
        if key in review and review[key] != expected[key]: errors.append('Altered program-bound review facts')
    for key, fact_key in [('bound_selected_context_facts','selected_context_facts'),
                          ('bound_competition_fact_table','competition_fact_table')]:
        if key in review and review[key] != scope[fact_key]:
            errors.append('Altered program-bound review facts')
    submitted_checks = review.get('local_checks', [])
    for submitted, bound in zip(submitted_checks if isinstance(submitted_checks, list) else [],
                                expected.get('local_checks') or []):
        if (isinstance(submitted, dict) and 'bound_context_evidence_ids' in submitted and
                submitted['bound_context_evidence_ids'] != bound['bound_context_evidence_ids']):
            errors.append('Altered program-bound local context references')
    if any(scope['missing_coverage'].values()): errors.append('Comparison candidates require detail coverage: ' + str(scope['missing_coverage']))
    pairs = review.get('comparisons', [])
    if not isinstance(pairs, list): return errors + ['comparisons must be a list']
    competitor_ids = [p.get('competitor') for p in pairs if isinstance(p, dict)]
    if len(competitor_ids) != len(pairs) or len(set(competitor_ids)) != len(pairs) or set(competitor_ids) != set(scope['required_competitors']):
        errors.append('Compare the leader with every required competitor exactly once')
    local_checks = review.get('local_checks')
    if not isinstance(local_checks, list):
        errors.append('Review every leading chamber against its own same-step controls')
        local_checks = []
    local_ids = [x.get('candidate_id') for x in local_checks if isinstance(x, dict)]
    required_local = {scope['leader'], *scope['required_competitors']}
    if len(local_ids) != len(local_checks) or len(set(local_ids)) != len(local_ids) or set(local_ids) != required_local:
        errors.append('Local-control checks must cover the leader and every required competitor exactly once')
    for check in local_checks:
        if not isinstance(check, dict) or check.get('candidate_id') not in required_local:
            continue
        cid = check['candidate_id']
        expected_local = scope['local_controls'][cid]
        if check.get('status') != expected_local['status']:
            errors.append('Local-control status does not match source evidence for ' + cid)
        expected_pairs = sorted(x['pair_evidence_id'] for x in expected_local['retrieved'])
        submitted_pairs = check.get('pair_evidence_ids')
        if (not isinstance(submitted_pairs, list) or
                any(not isinstance(x, str) for x in submitted_pairs) or
                len(submitted_pairs) != len(set(submitted_pairs)) or
                sorted(submitted_pairs) != expected_pairs):
            errors.append('Local-control pair references are incomplete or incorrect for ' + cid)
        if check.get('acknowledged_counterevidence_codes') != scope['required_counterevidence_codes'][cid]:
            errors.append('Counterevidence codes incomplete or incorrect for ' + cid)
        for key in ('rationale', 'missing_or_counterevidence'):
            if not isinstance(check.get(key), str) or len(check[key].strip()) < 20:
                errors.append('Explain local control and missing or contrary evidence for ' + cid)
    if (report.get('ranking_status') == 'ordered_suspicions' and not any(
            isinstance(pair,dict) and pair.get('conclusion') in ('priority_preferred','indistinguishable')
            for pair in pairs) and any(
            scope['local_controls'][cid]['status'] == 'eligible_control_not_retrieved'
            for cid in required_local)):
        errors.append('Ordered suspicion requires retrieving available local controls')
    for pair in pairs:
        if not isinstance(pair, dict): continue
        rival, leader = pair.get('competitor'), scope['leader']
        if pair.get('leader') != leader: errors.append('Wrong comparison leader')
        if rival not in scope['required_competitors']: continue
        if 'leader_facts' in pair or 'competitor_facts' in pair: errors.append('Source facts are program-bound; cite evidence IDs instead')
        for cid, field in [(leader, 'leader_evidence_ids'), (rival, 'competitor_evidence_ids')]:
            ids = pair.get(field)
            if not isinstance(ids, list) or not ids or any(not isinstance(e, str) or e not in cards or cards[e]['candidate_id'] != cid for e in ids):
                errors.append('Missing or incorrect evidence references for ' + cid)
        conclusion = pair.get('conclusion')
        if conclusion not in ['leader_preferred', 'competitor_preferred', 'priority_preferred', 'indistinguishable']: errors.append('State a comparison conclusion')
        if conclusion == 'competitor_preferred': errors.append('Competitor preferred: revise ranking or investigate before accepting')
        if not isinstance(pair.get('rationale'), str) or len(pair['rationale'].strip()) < 20: errors.append('Explain the pairwise judgment, not only checklist compliance')
        if not isinstance(pair.get('would_change_judgment'), str) or len(pair['would_change_judgment'].strip()) < 20: errors.append('State concrete additional evidence that would change the judgment')
        if conclusion == 'leader_preferred' and any({leader, rival} <= set(g.get('candidate_ids', [])) for g in report.get('indistinguishable_groups', [])): errors.append('Do not prefer a pair declared indistinguishable')
        # The program binds unresolved groups from these conclusions; the
        # model does not have to repeat the same pair in a second JSON field.
        ds = pair.get('discriminators', [])
        if not isinstance(ds, list): errors.append('discriminators must be a list'); continue
        if conclusion == 'leader_preferred' and not ds: errors.append('Leader preference needs cited discriminatory evidence')
        if conclusion == 'leader_preferred' and not any(
            isinstance(d, dict) and d.get('kind') == 'process_comparison'
            and any(e['result'].get('status') == 'ok'
                    and e['result'].get('pair_evidence_id') == d.get('pair_evidence_id')
                    and e['result'].get('supports_a_over_b')
                    and e['result'].get('candidate_ids') == [leader, rival]
                    for e in tools.trace if e['tool'] == 'compare_candidates') for d in ds):
            errors.append('Leader preference requires a comparable, direction-matched pair with exclusive exposure controls')
        for d in ds:
            if not isinstance(d, dict): errors.append('Invalid discriminator'); continue
            lc, rc = cards.get(d.get('leader_evidence_id')), cards.get(d.get('competitor_evidence_id'))
            if not lc or not rc or lc['candidate_id'] != leader or rc['candidate_id'] != rival: errors.append('Discriminator source does not match pair'); continue
            kind = d.get('kind')
            if kind == 'process_comparison':
                paired = [e['result'] for e in tools.trace if e['tool'] == 'compare_candidates' and e['result'].get('status') == 'ok' and e['result'].get('pair_evidence_id') == d.get('pair_evidence_id')]
                if not paired or paired[-1].get('context_ids') != [lc['evidence_id'], rc['evidence_id']]: errors.append('Process preference requires a retrieved, direction-matched pair comparison')
                elif conclusion == 'leader_preferred' and not paired[-1].get('supports_a_over_b'): errors.append('Pair comparison does not support the claimed leader preference')
            elif kind == 'yield_comparison':
                if conclusion == 'leader_preferred' and lc['context_score'] <= 0: errors.append('No positive yield comparison support')
            else: errors.append('Use process_comparison or yield_comparison with bound evidence')
            if not isinstance(d.get('interpretation'), str) or len(d['interpretation'].strip()) < 20: errors.append('Explain what the discriminator does and does not establish')
    return sorted(set(errors))
