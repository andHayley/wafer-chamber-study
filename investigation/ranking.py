"""Accept reviewed triage lists even if the physical cause remains open."""
def reported_rankings(run):
    """Keep an unresolved investigation priority separate from a reviewed ranking."""
    report = run.get('report') or {}
    accepted = run.get('status') == 'completed' and report.get('ranking_status') == 'ordered_suspicions'
    reviewed = report.get('ranked_candidates', []) if accepted else []
    priority = reviewed if accepted else report.get('provisional_priorities', [])
    return ([x['candidate_id'] for x in priority if isinstance(x, dict) and 'candidate_id' in x],
            [x['candidate_id'] for x in reviewed if isinstance(x, dict) and 'candidate_id' in x])


def reviewed_priority_ranking(run):
    report = run.get('report') or {}
    priority, ordered = reported_rankings(run)
    if ordered:
        return ordered
    if (run.get('status') == 'unresolved' and report.get('priority_review_accepted') is True
            and isinstance(report.get('comparative_review'), dict)):
        return priority
    return []
