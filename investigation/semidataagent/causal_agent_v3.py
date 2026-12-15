"""Process-only evidence investigation: yield, SPC, equipment and excursions."""
import hashlib
import json
import time
from datetime import datetime

from .component_input import component_packet
from .model_policy import ModelPolicy
from .process_pairwise import compare
from .yield_assessment import assessment, baseline_status, ranking_view

TOOL_NAMES = ['get_wafer_yield', 'detect_spc_anomaly', 'analyze_root_cause',
              'get_equipment_data', 'get_excursion_history', 'get_yield_impact']
ALL_TOOLS = TOOL_NAMES + ['compare_candidates']
CHECKS = ['scope_time', 'source_lineage', 'alternatives', 'contradictions', 'uncertainty']


def signature(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def claims(c):
    support, gaps = [], []
    if c['yield_assessment']['status'] == 'supported_yield_association':
        support.append('yield_association')
    if c['process']['strength'] > 0:
        support.append('process_deviation')
    if not c['yield_assessment']['evaluable']:
        gaps.append(c['yield_assessment']['status'])
    if c['yield_assessment']['partial_comparison']:
        gaps.append('partial_yield_comparison')
    y = c['yield_evidence']
    if y['yield_loss_pp'] is not None and y['yield_loss_pp'] <= 0:
        gaps.append('nonpositive_yield_gap')
    if c['process']['evaluable_measurements'] < c['process']['observed_measurements']:
        gaps.append('spc_incomplete')
    if c['cross_lot_exposed'] < 5 or c['cross_lot_control'] < 5:
        gaps.append('limited_cross_lot_comparison')
    same = c.get('target_wafer_ids', [])
    if same:
        gaps.append('candidate_context_requires_comparison')
    if not support:
        gaps.append('insufficient_discriminating_evidence')
    return support, gaps


class PacketTools:
    def __init__(self, packet):
        packet = component_packet(packet)
        self.packet = packet
        self.trace = []
        self.snapshot_id = signature(packet)
        self.lot = str(packet['lot_id'])
        self.start = datetime.fromisoformat(packet['start'])
        self.end = datetime.fromisoformat(packet['end'])
        self.contexts = {r['evidence_id']: dict(r, yield_assessment=assessment(packet, r))
                         for r in packet['candidate_evidence']}
        self.allowed = {r['candidate_id'] for r in packet['candidate_directory']}

    def cards(self, ids):
        selected = []
        for cid in ids:
            for c in self.contexts.values():
                if c['candidate_id'] != cid:
                    continue
                support, gaps = claims(c)
                selected.append({k: c[k] for k in [
                    'candidate_id', 'evidence_id', 'route_step_id', 'recipe_id',
                    'window_start', 'window_end', 'target_exposed',
                    'target_wafer_ids', 'cross_lot_exposed', 'cross_lot_control',
                    'context_score', 'yield_evidence', 'yield_assessment']}
                    | {'support_codes': support, 'gap_codes': gaps,
                       'same_target_exposure_candidates': [],
                       'process': {k: v for k, v in c['process'].items()
                                   if k != 'families'} | {
                                       'families': [{k: v for k, v in f.items()
                                                     if k not in ['measurement_ids', 'limit_versions']}
                                                    for f in c['process']['families']]},
                       'prior_alarm_measurements': c['prior_alarm_measurements']})
        return selected

    def call(self, actor, name, args):
        started = time.monotonic()
        try:
            if name not in ALL_TOOLS:
                raise ValueError('Unknown process tool')
            if name in TOOL_NAMES[3:]:
                ids = args.get('chamber_ids')
                if (set(args) != {'chamber_ids'} or not isinstance(ids, list) or
                        not 1 <= len(ids) <= 10 or any(not isinstance(i, str) for i in ids) or
                        len(set(ids)) != len(ids) or not set(ids) <= self.allowed):
                    raise ValueError('Provide 1-10 distinct observed chamber_ids')
            elif name != 'compare_candidates' and args:
                raise ValueError('This process tool takes no arguments')
            p = self.packet
            if name == 'compare_candidates':
                result = compare(p, args)
            elif name == 'get_wafer_yield':
                result = {'yield_percent': p['target_yield_percent'],
                          'target_wafers': len(p['target_ids']),
                          'baseline_yield_percent': p['historical_baseline_yield_percent'],
                          'baseline_n': p['historical_baseline_n'],
                          'baseline_status': baseline_status(p)}
            elif name == 'analyze_root_cause':
                result = {**ranking_view(p), 'eligible_chambers': sorted(self.allowed, key=int),
                          'candidate_directory': p['candidate_directory'],
                          'directory_order': 'numeric ID, not priority', 'top_k': 10}
            elif name == 'detect_spc_anomaly':
                result = {'candidates': [
                    {'candidate_id': cid,
                     'max_process_strength': max(c['process']['strength']
                         for c in self.contexts.values() if c['candidate_id'] == cid),
                     'has_unevaluable': any(
                         c['process']['evaluable_measurements'] < c['process']['observed_measurements']
                         for c in self.contexts.values() if c['candidate_id'] == cid)}
                    for cid in sorted(self.allowed, key=int)], 'normal_is_no_fault': False}
            else:
                result = {'cards': self.cards(args['chamber_ids']),
                          'independent_machine_alarm_status': 'not_available',
                          'alarm_lineage': 'derived SPC; do not add repeated parameter/SPC/history signals',
                          'tool_focus': name}
            result = {'status': 'ok', **result}
        except (KeyError, ValueError) as exc:
            result = {'status': 'invalid_request', 'detail': str(exc)}
        entry = {'actor': actor, 'tool': name, 'arguments': args,
                 'evidence_id': f'E{len(self.trace) + 1:02d}',
                 'snapshot_id': self.snapshot_id, 'result': result,
                 'elapsed_ms': (time.monotonic() - started) * 1000}
        self.trace.append(entry)
        return entry


def report_errors(report, tools):
    errors = []
    rows = report.get('ranked_candidates', []) if isinstance(report, dict) else []
    if not isinstance(rows, list) or not 1 <= len(rows) <= min(10, len(tools.allowed)):
        return ['Report 1-10 observed process chambers, or close as unresolved.']
    ids = [r.get('candidate_id') for r in rows if isinstance(r, dict)]
    if len(ids) != len(rows) or len(set(ids)) != len(ids) or not set(ids) <= tools.allowed:
        errors.append('Invalid or repeated chamber')
    visible = {c['evidence_id']: c for e in tools.trace
               for c in e['result'].get('cards', [])}
    needed = set(TOOL_NAMES) - {e['tool'] for e in tools.trace
                                if e['result']['status'] == 'ok'}
    if needed:
        errors.append('Missing tools: ' + ','.join(sorted(needed)))
    for name in TOOL_NAMES[3:]:
        covered = {c['candidate_id'] for e in tools.trace if e['tool'] == name
                   and e['result']['status'] == 'ok' for c in e['result'].get('cards', [])}
        missing = sorted(set(ids) - covered, key=int)
        if missing:
            errors.append(name + ' must batch-query missing chamber_ids: ' + str(missing))
    for row in rows:
        c = visible.get(row.get('context_evidence_id'))
        if c is None or c['candidate_id'] != row.get('candidate_id'):
            errors.append('Candidate lacks visible matching process context')
            continue
        if set(row.get('support_codes', [])) != set(c['support_codes']):
            errors.append('Copy exact source support codes')
        if set(row.get('gap_codes', [])) != set(c['gap_codes']):
            errors.append('Copy exact source gap codes')
        if not row.get('reason') or row.get('status') not in ['suspected', 'insufficient_evidence']:
            errors.append('State rationale and uncertainty')
        if not c['support_codes'] and row.get('status') != 'insufficient_evidence':
            errors.append('No support must remain insufficient')
    if report.get('confirmed_root_cause') is not False:
        errors.append('This observational investigation cannot confirm a cause')
    return sorted(set(errors))


class PolicyV3(ModelPolicy):
    def __init__(self, log=None):
        super().__init__('deepseek-flash', available_tools=ALL_TOOLS)
        self.log = log

    def enrich_context(self, actor, task, trace, notes, prompt, context):
        prompt += (' Evidence is process-only: yield, SPC, equipment data, derived excursion '
                   'history and yield impact. Compare the first candidate with competitors. '
                   'Use compare_candidates with two context IDs when a marginal association '
                   'does not distinguish chambers. Keep unknown and insufficient evidence explicit.')
        context['process_evidence_only'] = True
        return prompt, context

    def decide(self, *args, **kwargs):
        raw, tokens = super().decide(*args, **kwargs)
        if self.log:
            self.log({'actor': args[0], 'raw_action': raw,
                      'usage': self.last_usage, 'model': self.last_response_model})
        return raw, tokens
