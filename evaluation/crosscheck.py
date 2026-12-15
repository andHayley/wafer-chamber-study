"""Reproduce the primary paired checks for Sections 5.3 and 5.4 using frozen outputs."""
import csv
from pathlib import Path
ROOT = Path(__file__).resolve().parent

def indexed(name,field,where=ROOT/'replay'/'data'):
    with (where/name).open(encoding='utf-8-sig', newline='') as f:
        return {(r['case'],r[field]):r for r in csv.DictReader(f)}

def require(cond):
    if not cond:
        raise ValueError("Inconsistent archived observations")

def hit(r,k=1):
    return bool(set(r['ranking'].split()[:k]) & set(r['truth'].split()))

review=indexed('review.csv','stage')
raw=indexed('raw-first.csv','stage',ROOT)
exposed={c for (c,s),r in review.items() if r['truth']}
controls={c for (c,s),r in review.items() if not r['truth']}
require((len(exposed),len(controls)) == (30,10))
valid,act=[],[]
for stage,expected in [('visible_final',(13,11,11,9)),('blind_final',(14,11,8,5))]:
    raw_hits={c for c in exposed if raw[c,stage]['chamber'] in review[c,stage]['truth'].split()}
    success={c for c in exposed if review[c,stage]['valid']=='1' and hit(review[c,stage])}
    actions={c for c in success if review[c,stage]['action']=='investigate'}
    false_actions={c for c in controls if review[c,stage]['action']=='investigate'}
    scores=tuple(map(len,(raw_hits,success,actions,false_actions)))
    require(actions<=success<=raw_hits and scores==expected)
    print(stage,'raw Top-1 / valid Top-1 / valid Top-1 and investigate / controls advised to investigate:',scores)
    valid.append(success)
    act.append(actions)
require(len(valid[0]&valid[1])==10)
require(len((act[0]-act[1])&valid[1])==3)
print('Valid Top-1 newly hit:',sorted(valid[1]-valid[0]),'lost:',sorted(valid[0]-valid[1]))
print('Both hit, but immediate inspection deferred:', sorted((act[0]-act[1])&valid[1]))
goals=indexed('goals.csv','condition')
for arm,expected in [('single',(26,18,19,3)),('multi',(28,20,20,1))]:
    orig='original-'+arm
    risk='risk-'+arm
    both={c for c in exposed if goals[c,orig]['delivered']==goals[c,risk]['delivered']=='1'}
    old={c for c in exposed if hit(goals[c,orig]) and goals[c,orig]['delivered']=='1'}
    new={c for c in exposed if hit(goals[c,risk]) and goals[c,risk]['delivered']=='1'}
    scores=(len(both),len(old&both),len(new&both),len(new-both))
    require(old<=new and scores==expected)
    print(arm,'both valid / yield hits within both / risk hits within both / risk hits after no valid list:',scores)
    print(arm,'changed from incorrect to correct first choice on valid lists:',sorted((new-old)&both))
