"""Immutable evidence binding. Models cite IDs, not retranscribed source arrays."""
import copy,hashlib,json

def digest(x):return hashlib.sha256(json.dumps(x,sort_keys=True,separators=(',',':')).encode()).hexdigest()
def cards_for(tools):
    return {c['evidence_id']:c for e in tools.trace if e['result'].get('status')=='ok' for c in e['result'].get('cards',[])}
def pairs_for(tools):
    return {e['result']['pair_evidence_id']:e['result'] for e in tools.trace if e['tool']=='compare_candidates' and e['result'].get('status')=='ok'}

def business_version(tools):return digest({'cards':cards_for(tools),'pairs':pairs_for(tools)})
def source_binding(tools,candidate_ids):
    cards=cards_for(tools)
    ids=sorted(c['evidence_id'] for c in cards.values() if c['candidate_id'] in candidate_ids)
    facts={eid:copy.deepcopy(cards[eid]) for eid in ids}
    pairs={k:v for k,v in pairs_for(tools).items() if set(v['candidate_ids'])<=set(candidate_ids)}
    return dict(snapshot_id=tools.snapshot_id,evidence_ids=ids,pair_evidence_ids=sorted(pairs),facts_sha256=digest({'cards':facts,'pairs':pairs}))

def bind_report(raw,tools):
    if not isinstance(raw,dict):return raw,['Report must be an object']
    report=copy.deepcopy(raw);errors=[];cards=cards_for(tools)
    rows=report.get('ranked_candidates')
    if not isinstance(rows,list):return report,['ranked_candidates must be a list']
    for row in rows:
        if not isinstance(row,dict):errors.append('Invalid report row');continue
        c=cards.get(row.get('context_evidence_id'))
        if not c or c['candidate_id']!=row.get('candidate_id'):
            allowed=sorted(eid for eid,card in cards.items() if card['candidate_id']==row.get('candidate_id'))
            errors.append('Candidate '+str(row.get('candidate_id'))+' must cite a retrieved detail card; allowed context IDs: '+str(allowed))
            continue
        for key in ['support_codes','gap_codes']:
            if key in row and row[key]!=c[key]:errors.append('Model altered source '+key)
            row[key]=copy.deepcopy(c[key])
    binding=source_binding(tools,{r.get('candidate_id') for r in rows if isinstance(r,dict)})
    if 'source_binding' in report and report['source_binding']!=binding:errors.append('Altered report source binding')
    report['source_binding']=binding
    return report,errors

def bind_review(raw,report,tools):
    review=copy.deepcopy(raw)
    if not isinstance(review,dict):return review
    cards=cards_for(tools)
    for check in review.get('local_checks',[]) if isinstance(review.get('local_checks'),list) else []:
        if isinstance(check,dict):
            check.pop('context_evidence_ids',None)
            check['bound_context_evidence_ids']=sorted(
                c['evidence_id'] for c in cards.values() if c['candidate_id']==check.get('candidate_id'))
    ids={r['candidate_id'] for r in report['ranked_candidates']}
    for p in review.get('comparisons',[]) if isinstance(review.get('comparisons'),list) else []:
        if isinstance(p,dict):ids.update([p.get('leader'),p.get('competitor')])
    review['bound_unresolved_groups']=[
        {'candidate_ids':sorted({p['leader'],p['competitor']},key=int),
         'reason':p.get('rationale','')}
        for p in (review.get('comparisons',[]) if isinstance(review.get('comparisons'),list) else [])
        if isinstance(p,dict) and p.get('conclusion') in ('priority_preferred','indistinguishable')
        and isinstance(p.get('leader'),str) and p['leader'].isdigit()
        and isinstance(p.get('competitor'),str) and p['competitor'].isdigit()
        and p.get('leader') in ids and p.get('competitor') in ids
        and p.get('leader')!=p.get('competitor')]
    retrieved_pairs=pairs_for(tools)
    for check in review.get('local_checks',[]) if isinstance(review.get('local_checks'),list) else []:
        if isinstance(check,dict):
            ids.add(check.get('candidate_id'))
            for pair_id in check.get('pair_evidence_ids',[]):
                if pair_id in retrieved_pairs:ids.update(retrieved_pairs[pair_id]['candidate_ids'])
    review['source_binding']=source_binding(tools,ids)
    review['bound_candidate_evidence_ids']={cid:sorted(c['evidence_id'] for c in cards.values() if c['candidate_id']==cid)
                                          for cid in sorted(ids-{None},key=int)}
    return review

def unresolved_errors(report,tools):
    if not isinstance(report,dict):return ['Missing unresolved report']
    errors=[]
    if report.get('investigation_outcome')!='unresolved' or report.get('confirmed_root_cause') is not False:errors.append('Unresolved must not confirm a cause')
    if report.get('ranked_candidates')!=[]:errors.append('Unverified priorities must not masquerade as a final ranking')
    if report.get('verified_localization') is not False:errors.append('Unresolved is not verified localization')
    if report.get('priority_review_accepted') is True and (report.get('closure_origin')!='comparative_review' or
            not report.get('provisional_priorities')):
        errors.append('Accepted priority review requires a comparative closure and source-backed priorities')
    if not report.get('reason') or not report.get('closure_origin'):errors.append('Missing closure provenance')
    ids=report.get('source_evidence_ids',[]);cards=cards_for(tools)
    if not isinstance(ids,list) or set(ids)!=set(cards):errors.append('Unresolved report must retain every visible source reference')
    cited=report.get('agent_cited_evidence_ids',[])
    if not isinstance(cited,list) or any(e not in cards for e in cited):errors.append('Unknown agent evidence citation')
    expected=source_binding(tools,{c['candidate_id'] for c in cards.values()})
    if report.get('source_binding')!=expected:errors.append('Altered unresolved source binding')
    return errors
