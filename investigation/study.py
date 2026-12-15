"""One-case experiment drivers. Only the CLI supplies an online transport."""
import gzip
import hashlib
import json
from pathlib import Path

import matched
import review_experiment as review
from matched_evidence import build_table, serialize_table, context_owners
from ranking import reviewed_priority_ranking
from scripted import ScriptedPolicy
from semidataagent.challenge_agent import ChallengeInvestigation, ChallengePolicy
from semidataagent.process_tool_baseline import run as fixed

ROOT = Path(__file__).resolve().parent
PACKETS = ROOT / 'packets'
INDEX = json.loads((PACKETS / 'manifest.json').read_bytes())
MODEL = 'deepseek-flash'
RISK = ('Rank process chambers by how likely they are to have increased defect risk '
        'for the target wafers; show parameter, SPC and uncertainty evidence')
ROLES = {
    'draft': 'You are the investigator drafting the report.',
    'self': 'You are the original investigator reviewing your own draft.',
    'independent': 'You are an independent investigator reviewing the analyst draft.',
}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def load_packet(case):
    if case not in INDEX:
        raise ValueError('Unknown case. See packets/manifest.json.')
    data = gzip.decompress((PACKETS / (case + '.json.gz')).read_bytes())
    if sha(data) != INDEX[case]['sha256']:
        raise ValueError('Changed packet: ' + case)
    packet = json.loads(data)
    if case != f"S{packet['seed']}-L{packet['lot_id']}":
        raise ValueError('Mismatched packet ID')
    return packet


def stable_table(case, packet):
    table = build_table(packet)
    wire = serialize_table(table)
    expected = INDEX[case].get('table_sha256')
    if expected and sha(wire.encode()) != expected:
        raise ValueError('Candidate table changed: ' + case)
    return table, wire


def fixed_order(packet):
    result = fixed(packet)
    result['ranking'] = [row['candidate_id'] for row in result['ranked_candidates']]
    return result


def autonomous(packet, arm, task, group, send=None):
    """The offline policy exercises scheduling only. A transport selects the actual model."""
    if send is None:
        policy = ScriptedPolicy()
    else:
        policy = ChallengePolicy(allow_paid_api=True)
        policy.transport = send
    engine = ChallengeInvestigation(packet, policy)
    if group == 'B':
        engine.task['task_id'] = 'lot-' + str(packet['lot_id'])
    if task == 'risk':
        engine.task['objective'] = RISK
    result = engine.run(arm)
    result['ranking'] = reviewed_priority_ranking(result)
    result['protocol_test_only'] = send is None
    return result


def messages(system, user):
    return [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}]


def call(send, text):
    body = dict(model=MODEL, temperature=0, max_tokens=3000,
                response_format={'type': 'json_object'}, thinking={'type': 'disabled'}, messages=text)
    result = send(body)
    choice = result['choices'][0]
    return (choice['message'].get('content') or '', result.get('usage') or {},
            choice.get('finish_reason'))


def matched_pair(table, wire, arm, send):
    """B. One call for drafting and one for reassessment of the same full table."""
    analyst = ('You are the analyst in a role-separated investigation.' if arm == 'multi'
               else 'You are the sole investigator.')
    reviewer = ('You are the verification role receiving the analyst draft.' if arm == 'multi'
                else 'You are the same investigator reviewing your own draft.')
    draft, usage, _ = call(send, messages(analyst + ' Draft a triage report. ' + matched.REPORT, wire))
    if usage.get('total_tokens', 0) >= 700000:
        raise RuntimeError('token_budget_exhausted')
    final, _, _ = call(send, messages(
        reviewer + ' Reassess the evidence, then return the full final report. ' + matched.REPORT,
        wire + '\nDraft received:\n' + draft))
    report = matched.parse_report(final)
    errors, ranking = matched.binding_checks(report, context_owners(table))
    return {'status': 'unaccepted' if errors else report['decision'], 'errors': errors,
            'proposal': matched.parse_report(draft), 'report': report, 'ranking': [] if errors else ranking}


def shared_draft(table, wire, stages, send):
    """C. Two reviewers see the same original text. Each gets exactly one pass."""
    records = {}
    for stage in stages:
        if stage == 'draft':
            system = ROLES[stage] + review.COMMON + review.DRAFT
            user = wire
        else:
            if not records['draft']['model']:
                records[stage] = {'status': 'missing_draft'}
                continue
            system = ROLES[stage] + review.COMMON + review.REVIEW
            user = wire + '\nORIGINAL DRAFT (verbatim)\n' + draft
        raw, _, finish = call(send, messages(system, user))
        if stage == 'draft':
            draft = raw
        model = matched.parse_report(raw)
        if not isinstance(model, dict):
            model = {}
        report = review.formal_report(table, model)
        if finish == 'length':
            report.update(valid=False, ranking=[], action='unknown')
            report['errors'].append('truncated')
        records[stage] = dict(status='valid' if report['valid'] else 'invalid_report',
                              model=model, report=report,
                              read_checks=review.check_readbacks(table, model) if stage == 'draft' else [])
    return {'records': records}


def review_order(table, wire, stages, send):
    """D. Swap early draft access. Each reviewer sees only its own preliminary judgment."""
    records = {}
    for stage in stages:
        prompt, error = review.request(stage, wire, records)
        model = {}
        if prompt:
            raw, _, finish = call(send, prompt)
            model = matched.parse_report(raw)
            if finish == 'length' or not isinstance(model, dict) or not model:
                model, error = {}, 'failed:ValueError'
        records[stage] = review.evaluate(stage, table, model, error, prompt)
    return {'records': records}


def execute(case, mode, arm='single', task='yield', send=None):
    packet = load_packet(case)
    meta = INDEX[case]
    if mode == 'fixed':
        return fixed_order(packet)
    if mode == 'scripted':
        return autonomous(packet, arm, task, meta['group'])
    if send is None:
        raise ValueError('A model transport is required for this experiment.')
    if mode == 'autonomous':
        return autonomous(packet, arm, task, meta['group'], send)
    table, wire = stable_table(case, packet)
    if mode == 'matched':
        return matched_pair(table, wire, arm, send)
    if mode == 'shared-draft':
        return shared_draft(table, wire, meta['review_order'], send)
    if mode == 'review-order':
        return review_order(table, wire, meta['review_order'], send)
    raise ValueError('Unknown mode')
