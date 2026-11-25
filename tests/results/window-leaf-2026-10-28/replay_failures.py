"""Offline failure-vector replay; --opportunity integrates public draw pairs."""
import argparse
from dataclasses import replace
from itertools import combinations
import json
from pathlib import Path
import resource
import sys
import time

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--root',required=True,type=Path)
parser.add_argument('--opportunity',action='store_true')
parser.add_argument('--output',type=Path)
args=parser.parse_args();sys.dont_write_bytecode=True;sys.path.insert(0,str(args.root.resolve()))
import derrisor as d
from pairplay.catalog import state_from_dict
vectors=json.loads((args.root/'tests/fixtures/window-leaf-native.json').read_text())
t=time.perf_counter();result={}
for name in ('window','leaf'):
    native=state_from_dict(vectors[name]);r=d.decide_blind(native)
    result[name]={'action':r['action'],'points_before_discard_or_after_preparation':r['evaluation']['expected_awarded_score'],
                  'scope':r['evaluation_scope'],'context':r['decision_context']}
if args.opportunity:
    native=state_from_dict(vectors['window']);total=certain=0;probability=score=0.;maximum=0
    for i,j in combinations(range(len(native.deck)),2):
        hand=list(native.cards_in_hand)
        for slot,card in zip((4,6),(native.deck[i],native.deck[j])):
            debuffed=card.enchant!='ENCHANT_STONE' and (card.nipe==2 or card.enchant=='ENCHANT_WILD')
            hand[slot]=replace(card,debuffed=debuffed)
        hypothetical=replace(native,cards_in_hand=hand,discard=0,
            deck=[c for k,c in enumerate(native.deck) if k not in (i,j)])
        v=d.decide_blind(hypothetical,allow_discard=False)['evaluation']
        total+=1;certain+=v['win_probability']==1;probability+=v['win_probability']
        score+=v['expected_awarded_score'];maximum=max(maximum,v['expected_awarded_score'])
    result['public_one_redraw_diagnostic']={'pairs':total,'certain_winning_pairs':certain,
        'conditional_win_probability':probability/total,'mean_points':score/total,'max_points':maximum,
        'assumptions':'uniform pairs without replacement from the recorded public histogram; native scoring model',
        'scope':'possible consequences of this one action, not the real hidden draw order or an observed run win'}
result['seconds']=time.perf_counter()-t;result['peak_rss_kib']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
if args.output:args.output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(result,ensure_ascii=False,indent=2))
