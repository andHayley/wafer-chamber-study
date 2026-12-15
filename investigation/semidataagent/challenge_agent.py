"""Shared challenge/reinvestigation protocol for single and multi agents."""
import copy
from .batch_agent import BatchInvestigation,BatchPolicy,DETAIL,CHECKS
from .causal_agent_v3 import signature,report_errors
from .challenge_review import review_scope,review_errors,review_feedback,uncertainty_errors
from .evidence_binding import bind_report,bind_review,business_version,cards_for,source_binding,unresolved_errors
from .process_pairwise import local_options,legal_comparison_pairs


def selectable_pair_menu(pairs, focus_ids, limit=24):
    """Compact, diverse ready-to-copy menu; validation accepts every legal pair."""
    selected=[];seen=set()
    for pass_number in (0,1):
        for cid in focus_ids:
            options=[p for p in pairs if cid in p['candidate_ids'] and
                     tuple(p['context_ids']) not in seen]
            if options:
                choice=options[0]
                selected.append(choice);seen.add(tuple(choice['context_ids']))
                if len(selected)>=limit:return selected
    for choice in pairs:
        key=tuple(choice['context_ids'])
        if key not in seen:
            selected.append(choice);seen.add(key)
            if len(selected)>=limit:break
    return selected


class ChallengePolicy(BatchPolicy):
    def __init__(self,log=None,allow_paid_api=False):
        if not allow_paid_api:raise RuntimeError('Paid API disabled for offline verification')
        super().__init__(log)
    def enrich_context(self,*args,**kwargs):
        prompt,ctx=super().enrich_context(*args,**kwargs)
        prompt+=' Final ranking is yours to decide from yield and process evidence. Inspect each leading candidate and its strongest chamber/process competitors. In reports cite candidate_id, context_evidence_id, status and reason; support_codes, gap_codes and original facts are bound by the program. Only chambers and context IDs in reportable_context_ids may appear in ranked_candidates. Initial shortlist IDs are NOT reportable until you retrieve a detail card. If fewer than ten chambers have detail cards, submit fewer than ten ranked rows or fetch more detail; never fill the list with unexamined chambers. Include ranking_status and indistinguishable_groups containing only source-visible candidates. If indistinguishable_groups is nonempty, ranking_status MUST equal priority_only_unresolved; if it is empty, use ordered_suspicions. Review compares the leader against all required competitors. Cite leader_evidence_ids and competitor_evidence_ids, explain counterevidence and what would change judgment; do NOT retranscribe leader_facts or competitor_facts. Program binding retains every retrieved context. A parameter or SPC anomaly supports a process hypothesis only when its timing and context match; it does not prove causation. Missing evidence is not normal. Revise without new evidence is limited to two cycles. Use resolve_unresolved when no defensible ordering is available. '
        prompt+=' Review in two stages. First inspect each leading chamber against alternative chambers at its OWN step, recipe and time; use local_controls in comparative_review_scope, retrieve eligible controls when useful, and state missing or contrary local evidence. Second compare the leader and rivals across steps only as investigation priority. Use conclusion priority_preferred with ranking_status priority_only_unresolved and an indistinguishable group when causal separation is missing; this is an ordered triage list, not a verified root cause. Use leader_preferred only for a retrieved, direction-matched direct pair at the SAME step and with supported evidence. If review_feedback lists suggested_unresolved_groups, include those groups in the next proposal or explain why they do not apply. For priority_preferred or indistinguishable use discriminators: []; cite source contexts and explain the limitation. Never attach an unrelated pair_evidence_id. '
        prompt=prompt.replace('If indistinguishable_groups is nonempty, ranking_status MUST equal priority_only_unresolved; if it is empty, use ordered_suspicions.',
            'The program derives unresolved groups from your comparative conclusions; do not repeat them in a second field.')
        prompt=prompt.replace('Include ranking_status and indistinguishable_groups containing only source-visible candidates.',
            'In a proposal include ranking_status and set indistinguishable_groups to []. The program creates unresolved groups from the later comparative review. If you cannot defend any order, use resolve_unresolved.')
        prompt=prompt.replace('Use conclusion priority_preferred with ranking_status priority_only_unresolved and an indistinguishable group when causal separation is missing;',
            'Use conclusion priority_preferred when causal separation is missing; the program binds the unresolved group and preserves your ordering;')
        prompt=prompt.replace('If review_feedback lists suggested_unresolved_groups, include those groups in the next proposal or explain why they do not apply.',
            'Treat review_feedback as a request to check evidence; do not copy suggested groups into the proposal.')
        prompt+=' For each local_check copy acknowledged_counterevidence_codes exactly from comparative_review_scope.required_counterevidence_codes, then explain the material contrary or missing evidence in words. legal_context_pairs is a compact ready-to-copy menu; the validator also accepts other retrieved, like-for-like pairs that meet the same criteria. If rejected, choose one of the short legal pairs returned in the error instead of repeating the rejected pair. If no local contrast is available, report the gap. '
        prompt+=' Before accepting the top chamber, compare it with the strongest retrieved process-supported chamber even if that chamber is below rank three. Use comparative_review_scope.competition_fact_table to state the leader and rival concurrent and earlier normalized-loss gaps, process signal, sample counts, time context, and counterevidence separately. Parameter, SPC and derived alarm views of one observation are one signal. The selected_context_facts names three DIFFERENT yield quantities: concurrent_normalized_loss_gap, earlier_same_chamber_normalized_loss_gap and target_vs_control_yield_pp. Check each sign against its own field; never infer a concurrent sign from a generic nonpositive_yield_gap code. If evidence favors a rival, revise the order; otherwise state the unresolved tradeoff. '
        ctx['revision_guard']=dict(limit=2,count=self._investigation.revisions_without_evidence,
            meaning='No new source cards; changing prose, ranking or re-reading identical evidence does not reset the count.')
        proposal=self._investigation.proposal
        if proposal:
            scope=review_scope(proposal,self._investigation.tools);ctx['comparative_review_scope']=scope
        if self.execution_state['phase'] in ['analysis','verification']:
            visible_cards=cards_for(self._investigation.tools)
            ctx['visible_context_directory']=[dict(context_evidence_id=c['evidence_id'],chamber_id=c['candidate_id'],
                route_step_id=c['route_step_id'],recipe_id=c['recipe_id'],window_start=c['window_start'],
                window_end=c['window_end']) for c in visible_cards.values()]
            ctx['reportable_context_ids']={cid:sorted(c['evidence_id'] for c in visible_cards.values()
                                                      if c['candidate_id']==cid)
                                           for cid in sorted({c['candidate_id'] for c in visible_cards.values()},key=int)}
            all_pairs=legal_comparison_pairs(self._investigation.tools.packet,visible_cards)
            focus=[]
            if proposal:
                focus=[r['candidate_id'] for r in proposal.get('ranked_candidates',[])[:3]]
                focus+=scope['required_competitors']
            else:
                for entry in self._investigation.tools.trace:
                    if entry['tool']=='analyze_root_cause':
                        focus += [r['candidate_id'] for r in entry['result'].get('initial_top10',[])[:10]
                                  if r.get('candidate_type')=='chamber']
                    elif entry['tool']=='detect_spc_anomaly':
                        process=entry['result'].get('candidates',[])
                        focus += [r['candidate_id'] for r in sorted(process,
                                  key=lambda x:-x['max_process_strength'])[:3]
                                  if r['max_process_strength']>0]
            focus=list(dict.fromkeys(focus))
            ctx['legal_context_pairs']=selectable_pair_menu(all_pairs,focus)
            ctx['legal_context_pairs_total']=len(all_pairs)
            prompt+=' Each context_evidence_id maps to exactly one chamber in visible_context_directory. compare_candidates requires two context IDs from DIFFERENT chambers. Never compare two contexts of the same chamber. '
            if self.execution_state['phase']=='analysis':
                packet=self._investigation.tools.packet
                contexts={c['evidence_id']:c for c in packet['candidate_evidence']}
                suggestions={}
                for cid in sorted({c['candidate_id'] for c in visible_cards.values()},key=int):
                    choices=local_options(packet,cid,limit=1)
                    if choices:
                        option=choices[0]
                        source=contexts[option['context_ids'][0]]
                        suggestions[cid]={'control_chamber_id':option['control_chamber_id'],
                            'route_step_id':source['route_step_id'],'recipe_id':source['recipe_id'],
                            'control_detail_retrieved':any(c['candidate_id']==option['control_chamber_id']
                                                           for c in visible_cards.values())}
                        if set(option['context_ids']) <= set(visible_cards):
                            suggestions[cid]['comparable_context_ids']=option['context_ids']
                ctx['same_step_control_options']=suggestions
        if self.execution_state['phase']=='verification':
            ctx['actions']=[{'action':'verify','proposal_id':scope['proposal_id'],'checks':CHECKS,
                'note':'Review outcome','review':{'proposal_id':scope['proposal_id'],
                'evidence_version':scope['evidence_version'],
                'local_checks':[{'candidate_id':cid,
                    'status':scope['local_controls'][cid]['status'],
                    'pair_evidence_ids':[x['pair_evidence_id'] for x in scope['local_controls'][cid]['retrieved']],
                    'acknowledged_counterevidence_codes':scope['required_counterevidence_codes'][cid],
                    'rationale':'explain same-step comparison and source limits',
                    'missing_or_counterevidence':'specific missing or contradictory local evidence'}
                    for cid in [scope['leader']]+scope['required_competitors']],
                'comparisons':[{
                    'leader':scope['leader'],'competitor':cid,
                    'leader_evidence_ids':scope['source_evidence_ids'][scope['leader']][:1],
                    'competitor_evidence_ids':scope['source_evidence_ids'][cid][:1],
                    'conclusion':'priority_preferred',
                    'rationale':'explain cross-step priority and counterevidence without causal claim',
                    'would_change_judgment':'specific missing data or observation',
                    'discriminators':[]} for cid in scope['required_competitors']]}},
                {'action':'request_more','question':'Specific unresolved question','calls':[
                    {'tool':DETAIL[0],'arguments':{'chamber_ids':['observed device']}}]},
                {'action':'revise','issues':['Specific reason to revise or disclose unresolved candidates']}]
        if self.execution_state['phase']=='analysis':
            for action in ctx['actions']:
                if action['action']=='propose':action['report'].update(ranking_status='priority_only_unresolved',
                    indistinguishable_groups=[])
        if self.execution_state['phase'] in ['analysis','verification']:
            if ctx['legal_context_pairs']:
                ctx['actions'].append({'action':'batch' if self.execution_state['phase']=='analysis' else 'request_more','question':'Compare a leading candidate with an alternative chamber at the same step, recipe and time when eligible; keep cross-step priority separate.','calls':[{'tool':'compare_candidates','arguments':{'context_ids':ctx['legal_context_pairs'][0]['context_ids']}}]})
            ctx['actions'].append({'action':'resolve_unresolved','reason':'Specific evidence limitation or unresolved comparison',
                                   'evidence_ids':['visible C-...']})
        for action in ctx['actions']:
            if action.get('action')=='propose':
                for row in action['report'].get('ranked_candidates',[]):
                    row.pop('support_codes',None);row.pop('gap_codes',None)
        return prompt,ctx
    def decide(self,*args,**kwargs):
        result=super().decide(*args,**kwargs);raw=self.last_raw_action
        if isinstance(raw,dict) and isinstance(raw.get('action'),dict):raw=raw['action']
        if isinstance(raw,dict) and raw.get('action') in ['verify','request_more','resolve_unresolved']:
            keys={'verify':['action','proposal_id','checks','note','review'],'request_more':['action','question','calls'],
                  'resolve_unresolved':['action','reason','evidence_ids']}[raw['action']]
            return {k:raw[k] for k in keys if k in raw},result[1]
        return result


class ChallengeInvestigation(BatchInvestigation):
    def __init__(self,packet,policy):
        super().__init__(packet,policy);policy._investigation=self
        self.followups=[];self.reviews=[]
        self.revisions_without_evidence=0;self.revision_evidence_version=None
        self.last_valid_proposal=None;self.guard_events=[]
    def close_unresolved(self,reason,origin='program_guard',cited_ids=None,priority_review_accepted=False):
        cards=cards_for(self.tools);draft=self.proposal or self.last_valid_proposal
        scope=review_scope(draft,self.tools) if draft else None
        report=dict(investigation_outcome='unresolved',verified_localization=False,confirmed_root_cause=False,
            ranked_candidates=[],ranking_status='priority_only_unresolved',closure_origin=origin,reason=reason,
            provisional_priorities=copy.deepcopy((draft or {}).get('ranked_candidates',[])),
            priority_review_accepted=priority_review_accepted,
            source_evidence_ids=sorted(cards),agent_cited_evidence_ids=list(cited_ids or []),
            source_binding=source_binding(self.tools,{c['candidate_id'] for c in cards.values()}),
            open_comparisons=scope['required_competitors'] if scope else [],
            missing_coverage=scope['missing_coverage'] if scope else {},
            limitations=['No validated final ranking. Provisional priorities must not be scored as successful localization.',
                         'Protocol incompleteness does not prove the underlying devices are physically indistinguishable.',
                         'All observed counterevidence and unevaluable fields remain in bound_evidence.'])
        errors=unresolved_errors(report,self.tools)
        if errors:return errors
        self.report=report;self.status='unresolved';self.transition('end','explicit unresolved closure')
        self.guard_events.append(dict(reason=reason,origin=origin,business_evidence_version=business_version(self.tools)))
        return []
    def on_stall(self,reason):
        return self.close_unresolved(reason)
    def accept(self,actor,action):
        name=action.get('action')
        if actor not in ['single',self.actor('multi')]:return ['Actor not allowed in current stage']
        if name=='resolve_unresolved' and self.phase in ['analysis','verification']:
            ids=action.get('evidence_ids');reason=action.get('reason')
            if not isinstance(reason,str) or len(reason.strip())<20:return ['Explain the unresolved question']
            if not isinstance(ids,list) or not ids or any(not isinstance(e,str) or e not in cards_for(self.tools) for e in ids):
                return ['Cite visible evidence for unresolved closure']
            return self.close_unresolved(reason,origin='agent_declared',cited_ids=ids)
        if name=='revise' and self.phase=='verification':
            issues=action.get('issues')
            if not isinstance(issues,list) or not issues or any(not isinstance(i,str) or not i.strip() for i in issues):
                return ['Provide concrete revision issues']
            version=business_version(self.tools)
            if version!=self.revision_evidence_version:
                self.revision_evidence_version=version;self.revisions_without_evidence=0
            self.revisions_without_evidence+=1
            if self.revisions_without_evidence>=2:
                self.notes.append({'actor':actor,'note':'Revision limit reached: '+'; '.join(issues)})
                return self.close_unresolved('Two revision requests without new source evidence; comparison remains unverified.')
        if name=='propose' and self.phase=='analysis':
            r=action.get('report')
            if not isinstance(r,dict):return ['Report must be an object']
            r,errors=bind_report(r,self.tools);errors+=uncertainty_errors(r,self.tools)
            if errors:return errors
            action=copy.deepcopy(action);action['report']=r
        if name=='request_more' and self.phase=='verification':
            question=action.get('question');calls=action.get('calls')
            if not isinstance(question,str) or len(question.strip())<20:return ['Provide a concrete follow-up question']
            if not isinstance(calls,list) or not calls:return ['Provide supported detail tool calls']
            # Each request must expand per-tool candidate coverage. Rearranging
            # previously read devices is not new investigation.
            for c in calls:
                if not isinstance(c,dict) or c.get('tool') not in DETAIL+['compare_candidates']:return ['Follow-up uses detail tools only']
                if c.get('tool')=='compare_candidates':continue
                ids=c.get('arguments',{}).get('chamber_ids',[])
                covered={q['candidate_id'] for e in self.tools.trace if e['tool']==c['tool'] for q in e['result'].get('cards',[])}
                if not isinstance(ids,list) or not set(ids)-covered:return ['No new coverage; use existing evidence or report unresolved']
            previous=signature(self.proposal);before=len(self.tools.trace)
            self.tools.call_batch(actor,calls,'analysis')
            self.followups.append(dict(actor=actor,question=question,previous_proposal=previous,new_evidence=[e['evidence_id'] for e in self.tools.trace[before:]]))
            self.notes.append({'actor':actor,'note':'Follow-up: '+question+'; draft must be reconsidered with new evidence.'})
            self.proposal=None;self.pending=None;self.reviewed=None
            self.transition('analysis','review requested additional evidence; old review invalidated')
            return []
        if name=='verify' and self.phase=='verification':
            errors=report_errors(self.proposal,self.tools)+uncertainty_errors(self.proposal,self.tools)
            bound_report,binding_errors=bind_report(self.proposal,self.tools)
            errors+=binding_errors
            if self.proposal.get('source_binding')!=bound_report.get('source_binding'):
                errors.append('Report source binding is missing or stale')
            errors+=review_errors(action.get('review'),self.proposal,self.tools)
            if errors:
                errors=sorted(set(errors))
                # A rejected comparison invalidates the proposed ordering. Return
                # to analysis instead of inviting repeated verification of it.
                substantive=('preference','preferred','Indistinguishable pair',
                             'Do not prefer','No positive','comparison candidates require')
                if any(any(word.lower() in err.lower() for word in substantive) for err in errors):
                    feedback=review_feedback(self.proposal,self.tools,errors,action.get('review'))
                    self.notes.append({'actor':'system','review_feedback':feedback})
                    self.guard_events.append({'reason':'verification_rejected',
                                              'issues':errors,'review_feedback':feedback,
                                              'business_evidence_version':business_version(self.tools)})
                    self.accept(actor,{'action':'revise','issues':errors})
                return errors
            unresolved_comparison=any(p.get('conclusion') in ('priority_preferred','indistinguishable')
                                      for p in action['review'].get('comparisons',[]))
            if self.proposal.get('ranking_status')=='priority_only_unresolved' or unresolved_comparison:
                bound=bind_review(action['review'],self.proposal,self.tools)
                facts=review_scope(self.proposal,self.tools)
                bound['bound_selected_context_facts']=facts['selected_context_facts']
                bound['bound_competition_fact_table']=facts['competition_fact_table']
                self.reviews.append(bound)
                errors=self.close_unresolved('Local controls and cross-step review support a triage order, but do not separate the physical root cause.',origin='comparative_review',priority_review_accepted=True)
                if not errors:
                    self.report['comparative_review']=bound
                    self.report['unresolved_groups']=bound['bound_unresolved_groups']
                return errors
            errors=super().accept(actor,action)
            if not errors:
                bound=bind_review(action['review'],self.proposal,self.tools)
                facts=review_scope(self.proposal,self.tools)
                bound['bound_selected_context_facts']=facts['selected_context_facts']
                bound['bound_competition_fact_table']=facts['competition_fact_table']
                self.reviews.append(bound)
                self.report['comparative_review']=bound
            return errors
        errors=super().accept(actor,action)
        if name=='propose' and not errors:self.last_valid_proposal=copy.deepcopy(self.proposal)
        return errors
    def run(self,*args,**kwargs):
        result=super().run(*args,**kwargs)
        result.update(followup_requests=self.followups,comparative_reviews=self.reviews,
                      verification_contract='bound-facts-v2; not a causal-correctness oracle',
                      fixed_ranking=False,guard_events=self.guard_events,
                      bound_evidence=copy.deepcopy(cards_for(self.tools)),
                      verified_localization_report=result['status']=='completed',
                      automatic_retry_allowed=False if result['status']=='unresolved' else None)
        return result
