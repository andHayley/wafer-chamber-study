"""Offline protocol test double for both schedules. No model inference."""
from semidataagent.causal_agent_v3 import TOOL_NAMES, CHECKS, signature
from semidataagent.challenge_agent import ChallengeInvestigation
from semidataagent.challenge_review import review_scope
from semidataagent.process_pairwise import pair_options, local_options

class ScriptedPolicy:
    name = 'scripted-process-protocol'
    uses_model = False

    def __init__(self):
        self.execution_state = {}

    def ranked(self):
        tools = self._investigation.tools
        initial = next(e['result']['initial_top10'] for e in tools.trace
                       if e['tool'] == 'analyze_root_cause')
        ids = []
        for row in initial:
            cid = row['candidate_id']
            if cid not in ids:
                ids.append(cid)
        for cid in sorted(tools.allowed, key=int):
            if cid not in ids:
                ids.append(cid)
        return ids[:min(10, len(tools.allowed))]

    def best_card(self, cid):
        cards = [c for e in self._investigation.tools.trace
                 for c in e['result'].get('cards', []) if c['candidate_id'] == cid]
        return max(cards, key=lambda c: (c['context_score'], c['process']['strength'], c['evidence_id']))

    def pairs(self, ids):
        tools = self._investigation.tools
        rivals = ids[1:3]
        initial = next(e['result']['initial_top10'] for e in self._investigation.tools.trace
                       if e['tool'] == 'analyze_root_cause')
        rivals += [r['candidate_id'] for r in initial[:2] if r['candidate_id'] != ids[0]]
        process_cards = [c for e in tools.trace for c in e['result'].get('cards', [])
                         if c['process']['evaluable_measurements'] and c['process']['strength'] > 0]
        if process_cards:
            strongest = max(process_cards,
                            key=lambda c: (c['process']['strength'], -int(c['candidate_id'])))
            if strongest['candidate_id'] != ids[0]:
                rivals.append(strongest['candidate_id'])
        rivals = sorted(set(rivals), key=int)
        out = {}
        for cid in rivals:
            visible = {c['evidence_id'] for e in tools.trace for c in e['result'].get('cards', [])}
            options = pair_options(tools.packet, ids[0], cid, visible, limit=1)
            pair_ids = options[0]['context_ids'] if options else None
            found = next((e['result'] for e in self._investigation.tools.trace
                          if e['tool'] == 'compare_candidates' and e['result'].get('status') == 'ok'
                          and e['result']['context_ids'] == pair_ids), None)
            out[cid] = {'result': found, 'context_ids': pair_ids}
        return out

    def decide(self, actor, task, trace, notes, remaining_tools, *, remaining_decisions=48):
        inv = self._investigation
        if inv.phase == 'foundation':
            return {'action': 'batch', 'calls': [{'tool': n, 'arguments': {}} for n in TOOL_NAMES[:3]]}, None
        ids = self.ranked()
        if inv.phase in ('details', 'coverage'):
            missing = inv.coverage({'ranked_candidates': [{'candidate_id': x} for x in ids]})
            calls = [{'tool': n, 'arguments': {'chamber_ids': missing[n]}}
                     for n in TOOL_NAMES[3:] if missing[n]]
            return {'action': 'batch', 'calls': calls}, None
        if inv.phase == 'analysis':
            desired_controls = set()
            for cid in [ids[0]] + sorted(self.pairs(ids), key=int):
                options = local_options(inv.tools.packet, cid, limit=1)
                if options:
                    desired_controls.add(options[0]['control_chamber_id'])
            if desired_controls:
                missing_local = inv.coverage({'ranked_candidates': [
                    {'candidate_id': cid} for cid in sorted(desired_controls, key=int)]})
                calls = [{'tool': name, 'arguments': {'chamber_ids': missing_local[name]}}
                         for name in TOOL_NAMES[3:] if missing_local[name]]
                if calls:
                    return {'action': 'batch', 'calls': calls}, None
            pairs = self.pairs(ids)
            visible = {c['evidence_id'] for e in inv.tools.trace for c in e['result'].get('cards', [])}
            retrieved = {frozenset(e['result']['context_ids']) for e in inv.tools.trace
                         if e['tool'] == 'compare_candidates' and e['result'].get('status') == 'ok'}
            local_calls = []
            for cid in [ids[0]] + sorted(pairs, key=int):
                options = local_options(inv.tools.packet, cid, visible, limit=1)
                if options:
                    context_ids = options[0]['context_ids']
                    key = frozenset(context_ids)
                    if key not in retrieved:
                        local_calls.append({'tool': 'compare_candidates',
                                            'arguments': {'context_ids': context_ids}})
                        retrieved.add(key)
            if local_calls:
                return {'action': 'batch', 'calls': local_calls}, None
            rows = []
            for cid in ids:
                c = self.best_card(cid)
                rows.append({'candidate_id': cid, 'context_evidence_id': c['evidence_id'],
                             'status': 'suspected' if c['support_codes'] else 'insufficient_evidence',
                             'reason': 'Scripted protocol probe; evidence requires analyst interpretation.'})
            unresolved = [cid for cid, item in pairs.items()
                          if item['result'] is None or not item['result']['supports_a_over_b']]
            report = {'ranked_candidates': rows, 'confirmed_root_cause': False,
                      'limitations': ['Observational comparison is not proof of physical causation.'],
                      'ranking_status': 'priority_only_unresolved' if unresolved else 'ordered_suspicions',
                      'indistinguishable_groups': ([{'candidate_ids': [ids[0], cid],
                          'reason': 'No adequately discriminating yield and process contrast.'}
                          for cid in unresolved])}
            return {'action': 'propose', 'report': report}, None
        scope = review_scope(inv.proposal, inv.tools)
        pairs = self.pairs(ids)
        local_checks = []
        for cid in [scope['leader']] + scope['required_competitors']:
            local = scope['local_controls'][cid]
            local_checks.append({
                'candidate_id': cid, 'status': local['status'],
                'pair_evidence_ids': sorted(x['pair_evidence_id'] for x in local['retrieved']),
                'acknowledged_counterevidence_codes': scope['required_counterevidence_codes'][cid],
                'rationale': 'The local same-step control status follows the retrieved source cards and matched pair records.',
                'missing_or_counterevidence': 'Unretrieved alternatives and process counterevidence remain explicit; no causal claim is made.'})
        comparisons = []
        for cid in scope['required_competitors']:
            pair = pairs[cid]['result']
            if pair:
                lc, rc = (next(c for e in inv.tools.trace for c in e['result'].get('cards', [])
                               if c['evidence_id'] == context_id) for context_id in pair['context_ids'])
            else:
                lc, rc = self.best_card(ids[0]), self.best_card(cid)
            supports = bool(pair and pair['supports_a_over_b'])
            comparisons.append({
                'leader': ids[0], 'competitor': cid,
                'leader_evidence_ids': [lc['evidence_id']],
                'competitor_evidence_ids': [rc['evidence_id']],
                'conclusion': 'leader_preferred' if supports else 'priority_preferred',
                'rationale': 'The first device is prioritized for investigation; cross-step evidence cannot establish its physical cause.',
                'would_change_judgment': 'A larger contemporaneous comparable control group and independent machine fault log.',
                'discriminators': ([{'kind': 'process_comparison',
                    'leader_evidence_id': lc['evidence_id'], 'competitor_evidence_id': rc['evidence_id'],
                    'pair_evidence_id': pair['pair_evidence_id'],
                    'interpretation': 'This contrast does not prove causation; route and time confounding remain.'}]
                    if supports else [])})
        return {'action': 'verify', 'proposal_id': signature(inv.proposal),
                'checks': CHECKS, 'note': 'Checked source binding and all required competing process contexts.',
                'review': {'proposal_id': scope['proposal_id'], 'evidence_version': scope['evidence_version'],
                           'local_checks': local_checks,
                           'comparisons': comparisons}}, None
