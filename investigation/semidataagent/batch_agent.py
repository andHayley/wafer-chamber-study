"""Dependency-gated serial reasoning with concurrent independent read-only tools.

Business evidence, source validation and candidate scoring are unchanged from v5.
The coordinator is a deterministic state machine, not an extra model turn.
"""
import copy,json,time
from concurrent.futures import ThreadPoolExecutor
from .causal_agent_v3 import PacketTools,PolicyV3,TOOL_NAMES,ALL_TOOLS,CHECKS,report_errors,signature

FOUNDATION=TOOL_NAMES[:3]
DETAIL=TOOL_NAMES[3:]

class BatchTools(PacketTools):
    def __init__(self,packet):
        super().__init__(packet);self.batches=[];self.seen=set()

    def call_batch(self,actor,calls,phase):
        if not isinstance(calls,list) or not 1<=len(calls)<=24:raise ValueError('Provide a nonempty calls list')
        if len(self.trace)+len(calls)>24:raise ValueError('Batch exceeds remaining 24-tool budget')
        allowed=FOUNDATION if phase=='foundation' else DETAIL+['compare_candidates']
        if phase!='foundation' and not set(FOUNDATION)<={e['tool'] for e in self.trace if e['result']['status']=='ok'}:
            raise ValueError('Candidate queries require completed foundation evidence')
        keys=[]
        for c in calls:
            if not isinstance(c,dict) or set(c)!={'tool','arguments'} or c['tool'] not in allowed:raise ValueError('Batch has an unknown or dependent tool')
            args=c['arguments']
            if not isinstance(args,dict):raise ValueError('arguments must be an object')
            if phase=='foundation':
                if args:raise ValueError('Foundation tools take no arguments')
            elif c['tool']=='compare_candidates':
                from .process_pairwise import compare, legal_comparison_pairs
                visible={card['evidence_id'] for entry in self.trace
                         if entry['result'].get('status')=='ok'
                         for card in entry['result'].get('cards',[])}
                approved=legal_comparison_pairs(self.packet,visible)
                chosen=args.get('context_ids')
                if (set(args)!={'context_ids'} or not isinstance(chosen,list)
                        or len(chosen)!=2 or
                        frozenset(chosen) not in
                        {frozenset(pair['context_ids']) for pair in approved}):
                    context_map={card['evidence_id']:card for card in self.packet['candidate_evidence']}
                    if not isinstance(chosen,list) or len(chosen)!=2:
                        cause='provide exactly two context_ids'
                    elif any(cid not in context_map for cid in chosen):
                        cause='unknown context_id; use source-visible candidate evidence IDs'
                    elif any(cid not in visible for cid in chosen):
                        cause='retrieve both detail cards first'
                    elif chosen[0]==chosen[1] or (context_map[chosen[0]]['candidate_id']==
                                                   context_map[chosen[1]]['candidate_id']):
                        cause='choose two different chambers'
                    else:
                        cause=compare(self.packet,{'context_ids':chosen})['assessment']
                    wanted={context_map[cid]['candidate_id'] for cid in (chosen if isinstance(chosen,list) else [])
                            if isinstance(cid,str) and cid in context_map}
                    suggestions=[p['context_ids'] for p in approved
                                 if wanted.intersection(p['candidate_ids'])][:3]
                    if not suggestions:
                        suggestions=[p['context_ids'] for p in approved[:3]]
                    raise ValueError('Invalid matched comparison ('+cause+
                                     '); choose a legal_context_pair: '+str(suggestions))
            else:
                ids=args.get('chamber_ids')
                if set(args)!={'chamber_ids'} or not isinstance(ids,list) or not 1<=len(ids)<=10 or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids) or not set(ids)<=self.allowed:
                    raise ValueError('Use 1-10 distinct observed chamber_ids; no placeholders or intra-batch dependencies')
            key=signature(c)
            if key in self.seen or key in keys:raise ValueError('Identical read already available; do not repeat it')
            keys.append(key)
        started=time.perf_counter();group=f'B{len(self.batches)+1:02d}'
        def work(c):
            # Each worker owns its trace; shared packet/context data is read-only.
            local=copy.copy(self);local.trace=[]
            start=time.perf_counter()
            try:entry=local.call(actor,c['tool'],c['arguments'])
            except Exception as exc:
                entry={'actor':actor,'tool':c['tool'],'arguments':c['arguments'],'snapshot_id':self.snapshot_id,
                       'result':{'status':'error','detail':type(exc).__name__},'elapsed_ms':(time.perf_counter()-start)*1000}
            return entry,{'start_offset_ms':(start-started)*1000,'end_offset_ms':(time.perf_counter()-started)*1000}
        with ThreadPoolExecutor(max_workers=min(4,len(calls))) as pool:results=list(pool.map(work,calls))
        # Commit in request order, never completion order: deterministic source IDs.
        for key,(entry,interval) in zip(keys,results):
            entry.update(evidence_id=f'E{len(self.trace)+1:02d}',batch_id=group,execution_interval=interval)
            self.trace.append(entry)
            if entry['result']['status']=='ok':self.seen.add(key)
        self.batches.append({'batch_id':group,'phase':phase,'calls':len(calls),'workers':min(4,len(calls)),
            'wall_ms':(time.perf_counter()-started)*1000,'sum_tool_ms':sum(e['elapsed_ms'] for e,_ in results)})
        return [e for e,_ in results]

class BatchPolicy(PolicyV3):
    def __init__(self,log=None):super().__init__(log);self.execution_state={}
    def enrich_context(self,actor,task,trace,notes,prompt,context):
        prompt,ctx=super().enrich_context(actor,task,trace,notes,prompt,context)
        prompt=prompt.replace('The workflow is collect -> propose -> verify -> finish. A proposal alone is NOT verified. If a proposal exists and is not reviewed, single must call verify; coordinator must delegate verification. Once reviewed, single/coordinator should finish using that proposal_id. Do not repeatedly propose the same report or repeat rejected actions. A new proposal needs a new review. ', '')
        state=self.execution_state;phase=state['phase']
        if phase=='foundation':
            actions=[{'action':'batch','calls':[{'tool':n,'arguments':{}} for n in FOUNDATION]}]
        elif phase in ['details','coverage']:
            actions=[{'action':'batch','calls':[{'tool':n,'arguments':{'chamber_ids':['observed ID']}} for n in DETAIL]}]
        elif phase=='analysis':
            actions=[{'action':'propose','report':{'ranked_candidates':[{'candidate_id':'ID','context_evidence_id':'C-...',
                'support_codes':[],'gap_codes':[],'status':'suspected or insufficient_evidence','reason':'brief evidence-based rationale'}],'confirmed_root_cause':False,'limitations':[]}},
                {'action':'batch','calls':[{'tool':DETAIL[0],'arguments':{'chamber_ids':['observed ID']}}]}]
        else:
            actions=[{'action':'verify','proposal_id':state['proposal_id'],'checks':CHECKS,'note':'specific review of sources, contradictions and alternatives'},
                     {'action':'revise','issues':['specific defect in the current proposal']}]
        prompt+=' The execution_state and actions below are authoritative. A program coordinates dependency stages; never delegate, note, or finish. Plan independent tool requests together in one batch. Each call in the batch must have fully known arguments; no result references within a batch. Every tool call counts separately against the shared 24-call budget. Never repeat a successful identical read: reuse evidence. Foundation must finish before candidate detail queries. Only after a valid proposal can verification run. If draft_needing_coverage is present, collect its missing coverage before resubmitting it; do not churn candidate lists. Choose your investigation candidates and final order. Report up to ten distinct chamber IDs with observed context cards; a short list is permitted but missing positions count as Top-K misses. For every report row, use status insufficient_evidence whenever its cited card has an empty support_codes list; suspected is forbidden for that card. Nonempty source support permits either suspected or insufficient_evidence. Never fabricate support to avoid an insufficient status. '
        prompt+=' compare_candidates compares two observed chamber/process contexts using yield and process evidence. Query it for direct rival discrimination; marginal positive scores alone do not establish preference. '
        prompt+=' The initial yield list and strongest_process_signals are separate views. Before choosing detail chamber_ids, inspect the leading positive process signals even when their chambers are absent from the yield top ten. Include the strongest three positive process chambers in detail investigation when available; split requests into more than one batch if needed. This is a coverage instruction, not an instruction to rank them first. Validate step, recipe and time before using a process signal in the final ordering. '
        ctx['execution_state']=state;ctx['actions']=actions
        return prompt,ctx
    def decide(self,*a,**kw):
        result=super().decide(*a,**kw);raw=self.last_raw_action
        if isinstance(raw,dict) and isinstance(raw.get('action'),dict):raw=raw['action']
        if isinstance(raw,dict) and raw.get('action') in ['batch','revise']:
            keys=['action','calls'] if raw['action']=='batch' else ['action','issues']
            return {k:raw[k] for k in keys if k in raw},result[1]
        return result

class BatchInvestigation:
    def __init__(self,packet,policy):
        self.tools=BatchTools(packet);self.policy=policy
        self.task={'task_id':f"S{packet['seed']}-L{packet['lot_id']}",'kind':'B','objective':'Rank process and chamber causes of the target yield anomaly; show parameter, SPC and uncertainty evidence'}
        self.phase='foundation';self.proposal=None;self.pending=None;self.reviewed=None;self.report=None
        self.notes=[];self.decisions=[];self.transitions=[];self.invalid_streak=0;self.status='budget_exhausted'
    def done_tools(self):return {e['tool'] for e in self.tools.trace if e['result']['status']=='ok'}
    def coverage(self,report):
        ids={c.get('candidate_id') for c in report.get('ranked_candidates',[]) if isinstance(c,dict)} if isinstance(report,dict) else set()
        return {name:sorted(ids-{c['candidate_id'] for e in self.tools.trace if e['tool']==name and e['result']['status']=='ok' for c in e['result'].get('cards',[])}) for name in DETAIL}
    def transition(self,phase,reason):
        if phase!=self.phase:self.transitions.append({'from':self.phase,'to':phase,'reason':reason});self.phase=phase
    def actor(self,arm):
        if arm=='single':return 'single'
        return 'data' if self.phase in ['foundation','details','coverage'] else 'analysis' if self.phase=='analysis' else 'verification'
    def accept(self,actor,action):
        name=action.get('action');errors=[]
        expected='data' if self.phase in ['foundation','details','coverage'] else 'analysis' if self.phase=='analysis' else 'verification'
        if actor not in ['single',expected]:return ['Actor is not allowed in current dependency stage']
        if name=='batch' and self.phase in ['foundation','details','coverage','analysis']:
            self.tools.call_batch(actor,action.get('calls'),self.phase)
            if self.phase=='foundation' and set(FOUNDATION)<=self.done_tools():self.transition('details','foundation complete')
            elif self.phase=='details' and set(TOOL_NAMES)<=self.done_tools():self.transition('analysis','process tools available')
            elif self.phase=='coverage' and not any(self.coverage(self.pending).values()):self.transition('analysis','draft candidate coverage complete')
        elif name=='propose' and self.phase=='analysis':
            report=action.get('report');errors=report_errors(report,self.tools)
            if not errors:
                self.proposal=report;self.pending=None;self.reviewed=None
                self.notes.append({'actor':actor,'proposal_id':signature(report),'proposal':report})
                self.transition('verification','valid formal proposal')
            elif all('must batch-query missing chamber_ids:' in e for e in errors):
                self.pending=report;self.transition('coverage','new candidates require tool coverage')
                errors=[]
        elif name=='verify' and self.phase=='verification':
            errors=report_errors(self.proposal,self.tools)
            if action.get('proposal_id')!=signature(self.proposal) or set(action.get('checks',[]))!=set(CHECKS) or not action.get('note'):
                errors.append('Review current proposal with all checks and specific rationale')
            if not errors:
                self.reviewed=signature(self.proposal);self.notes.append({'actor':actor,'reviewed_proposal_id':self.reviewed,'note':action['note'],'checks':CHECKS})
                self.report={**self.proposal,'priority_top5':self.proposal['ranked_candidates'][:5]};self.status='completed';self.transition('end','fresh verification accepted')
        elif name=='revise' and self.phase=='verification':
            issues=action.get('issues')
            if not isinstance(issues,list) or not issues or any(not isinstance(i,str) or not i.strip() for i in issues):errors=['Provide concrete revision issues']
            else:
                self.notes.append({'actor':actor,'note':'Revision required: '+'; '.join(issues)});self.proposal=None;self.reviewed=None;self.transition('analysis','verifier requests revision')
        else:errors=['Action is not allowed in current dependency stage']
        return errors
    def run(self,arm,engine='dependency_state_machine'):
        began=time.monotonic()
        while self.phase!='end' and len(self.decisions)<48:
            if sum(d.get('tokens') or 0 for d in self.decisions)>=700000:self.status='token_budget_exhausted';break
            actor=self.actor(arm);phase=self.phase
            self.policy.execution_state={'phase':phase,'proposal_id':signature(self.proposal) if self.proposal else None,
                'draft_needing_coverage':self.pending,'missing_coverage':self.coverage(self.pending) if self.pending else {},
                'remaining_decisions':48-len(self.decisions),'remaining_tool_calls':24-len(self.tools.trace)}
            try:action,tokens=self.policy.decide(actor,self.task,self.tools.trace,self.notes,24-len(self.tools.trace),remaining_decisions=48-len(self.decisions))
            except Exception as exc:
                self.status='model_error';self.decisions.append({'actor':actor,'action':'error','detail':type(exc).__name__+': '+str(exc),'tokens':None});break
            action=action if isinstance(action,dict) else {};event={'actor':actor,'phase':phase,'action':action.get('action'),'tokens':tokens};self.decisions.append(event)
            try:errors=self.accept(actor,action)
            except (ValueError,TypeError,KeyError) as exc:errors=[str(exc)]
            if errors:
                # The source validator is unchanged; locate the offending card for repair.
                if 'No support must remain insufficient' in errors and isinstance(action.get('report'),dict):
                    visible={c['evidence_id']:c for e in self.tools.trace for c in e['result'].get('cards',[])}
                    for row in action['report'].get('ranked_candidates',[]):
                        card=visible.get(row.get('context_evidence_id')) if isinstance(row,dict) else None
                        if card and not card['support_codes'] and row.get('status')!='insufficient_evidence':
                            errors.append('Candidate '+str(row.get('candidate_id'))+' cited '+card['evidence_id']+' with no support: use status insufficient_evidence, retain all gap codes; do not invent support.')
                event.update(action='invalid',errors=errors);self.notes.append({'actor':'system','note':'; '.join(errors)})
                # A transition to coverage is progress, even though the draft was rejected.
                self.invalid_streak=self.invalid_streak+1 if self.phase==phase else 0
                if self.invalid_streak>=3:
                    if hasattr(self,'on_stall'):self.on_stall('Three consecutive invalid actions; no validated final judgment.')
                    else:self.status='no_progress'
                    break
            else:self.invalid_streak=0
        usage=[d.get('tokens') for d in self.decisions]
        return {'arm':arm,'engine':'dependency_state_machine','policy':self.policy.name,'task_id':self.task['task_id'],
            'snapshot_id':self.tools.snapshot_id,'scope':{'lot_id':self.tools.lot,'start':self.tools.start.isoformat(),'end':self.tools.end.isoformat()},
            'status':self.status,'report':self.report,'tool_trace':self.tools.trace,'decision_trace':self.decisions,'role_notes':self.notes,
            'scheduler_transitions':self.transitions,'batch_trace':self.tools.batches,'metrics':{'decisions':len(self.decisions),
            'tool_calls':len(self.tools.trace),'model_calls':len(self.decisions) if self.policy.uses_model else 0,
            'tokens':sum(usage) if usage and all(u is not None for u in usage) else None,'elapsed_ms':round((time.monotonic()-began)*1000,3)}}
