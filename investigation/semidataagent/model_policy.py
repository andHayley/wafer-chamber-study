"""Process-only JSON decision transport; no persistent credential or source truth."""
import json
import os
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


class ModelPolicy:
    uses_model = True

    def __init__(self, model='deepseek-flash', available_tools=None):
        self.name = model
        self.transport = None
        self.available_tools = list(available_tools or [])
        self.last_usage = {}
        self.last_response_model = None
        self.last_raw_action = None

    @staticmethod
    def _compact_trace(trace):
        """Losslessly bind sources in the program; send model only decision fields."""
        entries, cards = [], {}
        for e in trace:
            r = e['result']
            brief = {'status': r.get('status')}
            if e['tool'] == 'get_wafer_yield':
                brief.update({k: r.get(k) for k in ('yield_percent', 'baseline_yield_percent', 'baseline_n', 'baseline_status')})
            elif e['tool'] == 'detect_spc_anomaly':
                brief['candidates'] = r.get('candidates', [])
                brief['strongest_process_signals'] = sorted(
                    [x for x in r.get('candidates', []) if x.get('max_process_strength', 0) > 0],
                    key=lambda x: (-x['max_process_strength'], int(x['candidate_id'])))[:10]
            elif e['tool'] == 'analyze_root_cause':
                brief['initial_top10'] = [{k: row.get(k) for k in ('candidate_id', 'evidence_id', 'score', 'route_step_id', 'recipe_id')}
                                          for row in r.get('initial_top10', [])]
                brief['unranked_count'] = len(r.get('unranked_candidates', []))
                brief['eligible_chambers'] = r.get('eligible_chambers', [])
            elif e['tool'] == 'compare_candidates':
                brief.update({k: v for k, v in r.items() if k != 'status'})
            else:
                brief['card_evidence_ids'] = [c['evidence_id'] for c in r.get('cards', [])]
                for c in r.get('cards', []):
                    process = c['process']
                    raw_families = process.get('families', [])
                    families = [{k: f.get(k) for k in ('parameter_name', 'measurement_time_min',
                                'measurement_time_max', 'observed', 'evaluable', 'alarm_wafers',
                                'median_z', 'strength')}
                                for f in raw_families if f.get('strength', 0) > 0
                                or f.get('evaluable', 0) < f.get('observed', 0)]
                    yield_comparisons = {k: {f: v.get(f) for f in ('status', 'score', 'gap', 'exposed_n', 'control_n')}
                                         for k, v in c['yield_evidence'].items() if isinstance(v, dict)}
                    cards[c['evidence_id']] = {
                        'candidate_id': c['candidate_id'], 'evidence_id': c['evidence_id'],
                        'route_step_id': c['route_step_id'], 'recipe_id': c['recipe_id'],
                        'window_start': c['window_start'], 'window_end': c['window_end'],
                        'target_exposed': c['target_exposed'], 'cross_lot_exposed': c['cross_lot_exposed'],
                        'cross_lot_control': c['cross_lot_control'], 'context_score': c['context_score'],
                        'yield_assessment': c['yield_assessment'], 'yield_comparisons': yield_comparisons,
                        'support_codes': c['support_codes'], 'gap_codes': c['gap_codes'],
                        'process': {k: process.get(k) for k in ('strength', 'observed_measurements',
                                    'evaluable_measurements', 'alarm_measurements')},
                        'parameter_families': families,
                        'other_family_count': len(raw_families) - len(families),
                    }
            entries.append({'tool': e['tool'], 'arguments': e['arguments'], 'evidence_id': e['evidence_id'], 'result': brief})
        return entries, cards

    def enrich_context(self, actor, task, trace, notes, prompt, context):
        return prompt, context

    @staticmethod
    def _compact_notes(notes):
        out = []
        for n in notes:
            item = {k: n[k] for k in ('actor', 'proposal_id', 'reviewed_proposal_id',
                                      'note', 'review_feedback') if k in n}
            if 'proposal' in n:
                p = n['proposal']
                item['proposal_summary'] = {
                    'ranking_status': p.get('ranking_status'),
                    'ranked_candidates': [{k: row.get(k) for k in
                        ('candidate_id', 'context_evidence_id', 'status', 'reason')}
                        for row in p.get('ranked_candidates', [])],
                    'indistinguishable_groups': p.get('indistinguishable_groups', []),
                }
            out.append(item)
        return out[-12:]

    def decide(self, actor, task, trace, notes, remaining_tools, *, remaining_decisions=48):
        evidence, cards = self._compact_trace(trace)
        prompt = (f'You are {actor} investigating a semiconductor yield/process anomaly. '
                  'Return exactly one JSON object with a string action. Follow execution_state and actions. '
                  'Use only observed IDs. The displayed list is an action schema, not evidence. '
                  'Cite source IDs and compare alternatives. Association does not prove causation. '
                  'Unavailable SPC is unknown, not normal. Keep reasons concise.')
        context = {'task': task, 'evidence': evidence, 'evidence_cards': cards,
                   'notes': self._compact_notes(notes),
                   'remaining_tool_calls': remaining_tools, 'remaining_decisions': remaining_decisions,
                   'actions': []}
        prompt, context = self.enrich_context(actor, task, trace, notes, prompt, context)
        body = {'model': self.name, 'response_format': {'type': 'json_object'},
                'max_tokens': 3000, 'temperature': 0,
                'thinking': {'type': 'disabled'},
                'messages': [{'role': 'system', 'content': prompt},
                             {'role': 'user', 'content': json.dumps(context, ensure_ascii=False)}]}
        payload = self.transport(body)
        self.last_usage = payload.get('usage') or {}
        self.last_response_model = payload.get('model')
        content = payload['choices'][0]['message'].get('content')
        if not content:
            raise ValueError('Model returned empty content; finish_reason=' + str(payload['choices'][0].get('finish_reason')))
        raw = json.loads(content)
        self.last_raw_action = raw
        if isinstance(raw, dict) and isinstance(raw.get('action'), dict):
            raw = raw['action']
        return raw, self.last_usage.get('total_tokens')
