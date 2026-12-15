"""Expose existing contextual yield scores with explicit assessability, never fusion."""
def baseline_status(packet):
    return 'ok' if packet.get('historical_baseline_yield_percent') is not None and packet.get('historical_baseline_n', 0) >= 20 else 'insufficient_history'


def assessment(packet, context):
    y = context['yield_evidence']
    valid = [k for k in ('concurrent', 'earlier_same_chamber') if
             y[k]['status'] == 'ok' and min(y[k]['exposed_n'], y[k]['control_n']) >= 5]
    if baseline_status(packet) != 'ok':
        status = 'baseline_unavailable'
    elif not valid:
        status = 'insufficient_comparison_data'
    elif context['context_score'] > 0:
        status = 'supported_yield_association'
    else:
        status = 'no_positive_yield_association'
    return dict(status=status, evaluable=status not in ('baseline_unavailable', 'insufficient_comparison_data'),
                usable_comparisons=valid, partial_comparison=len(valid)==1,
                interpretation='Association is not proof of cause; absent support is not proof of normality.')


def ranking_view(packet):
    contexts={c['evidence_id']:c for c in packet['candidate_evidence']}
    supported=[];unranked=[]
    for row in packet['rankings']['context']:
        c=contexts[row['evidence_id']];a=assessment(packet,c)
        item=dict(row, yield_assessment=a, yield_evidence=c['yield_evidence'])
        if a['status']=='supported_yield_association' and row['score']>0:
            supported.append(item)
        else:
            unranked.append(dict(candidate_id=row['candidate_id'],evidence_id=row['evidence_id'],yield_assessment=a))
    return dict(initial_top10=supported[:10],supported_candidates=supported,
                unranked_candidates=sorted(unranked,key=lambda r:int(r['candidate_id'])),
                method='contextual_yield_existing_scores',baseline_status=baseline_status(packet),
                comparison_scope='Same product, step, recipe; contemporary other chambers and earlier same chamber.',
                ranking_policy='Positive assessable yield association only; no zero-score padding. Explicit queries may investigate any observed chamber; revise with evidence.')
