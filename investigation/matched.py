"""Matched-table prompts, validation, and paired draft-review decisions."""
import json
from matched_evidence import context_owners

REPORT = ('Return exactly one JSON object. Its keys are decision, ranking, comparison, '
          'counterevidence, limitations. decision is "triage" or "abstain". ranking is a list of '
          'up to 10 distinct chamber IDs in descending priority. Each element is an object with '
          'chamber (string ID), evidence_id (exact context card ID for this chamber), reason '
          '(short statement grounded in that context). For triage give at least two chambers, '
          'comparison is an object with leader and challenger (the first and second chamber IDs), '
          'and reason (why their matched process and yield evidence justify that priority). '
          'For abstain give an empty ranking, comparison=null and use limitations to explain why. '
          'counterevidence and limitations are short nonempty strings. An unconfirmed priority '
          'list is allowed. Compare matched controls and sample sizes; respect step, recipe and time. '
          'SPC, parameter and derived alarms may share one source. Unknown is not normal. '
          'Do not claim physical causality. Use only the provided table; no outside lookup.')


def parse_report(value):
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return None


def binding_checks(report, owners):
    if not isinstance(report, dict):
        return ['Invalid JSON report'], []
    issues, bound = [], []
    rows = report.get('ranking')
    if not isinstance(rows, list):
        return ['ranking must be an array'], []
    for key in ('counterevidence', 'limitations'):
        if not isinstance(report.get(key), str) or not report[key].strip():
            issues.append('Missing ' + key)
    decision = report.get('decision')
    if not (decision == 'triage' and 2 <= len(rows) <= 10 or decision == 'abstain' and not rows):
        issues.append('Inconsistent decision and ranking')
    for row in rows:
        if not isinstance(row, dict):
            issues.append('Invalid ranking row')
            continue
        cid, eid = str(row.get('chamber', '')), row.get('evidence_id')
        if not isinstance(eid, str) or owners.get(eid) != cid or cid in bound:
            issues.append('Invalid chamber/card binding or duplicate chamber')
            continue
        bound.append(cid)
        if not isinstance(row.get('reason'), str) or not row['reason'].strip():
            issues.append('Missing candidate reason')
    comparison = report.get('comparison')
    if decision == 'triage':
        if (not isinstance(comparison, dict) or len(bound) < 2
                or [str(comparison.get(k)) for k in ('leader', 'challenger')] != bound[:2]
                or not isinstance(comparison.get('reason'), str) or not comparison['reason'].strip()):
            issues.append('Comparison must bind the first and second candidate and give a reason')
    elif decision == 'abstain' and comparison is not None:
        issues.append('Abstention requires a null comparison')
    return issues, bound
