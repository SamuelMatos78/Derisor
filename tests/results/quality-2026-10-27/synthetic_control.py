"""Paired public-deck model control; no live RNG or hidden data."""
import json,time
from Buyer.model import normalize
from Buyer.evaluate import Evaluator,simulate,horizon
from Buyer.benchmark import fixture
out=[]
for target,hand_size,label in ((450,8,'ante1_big'),(600,7,'ante1_manacle_score_and_size')):
 state=fixture(52);state.update(jokers=[],offers=[],money=4,hands_left=4,discards_left=4,hand_limit=hand_size,
  next_blind={'kind':'Boss' if hand_size==7 else 'Big','score':target,'hands':4,'discards':4})
 state['buyer']={'samples':256,'formation_samples':32,'max_rounds':1,'exact_limit':0,'seed':20261027,'max_pairs':0}
 start=time.perf_counter();config=normalize(state);r=Evaluator().evaluate(config)
 trials=[simulate(config,20261027+i*104729,horizon(config)[0]) for i in range(256)]
 out.append({'case':label,'samples':r['samples'],'clear_probability_bounds':r['model_clear_probability_interval'],
   'sampling_error':r['sampling_cdf_error'],'mean_round_score':r['mean_round_score'],'seconds':time.perf_counter()-start,'trial_results':trials,'input':state})
print(json.dumps(out,indent=2))
