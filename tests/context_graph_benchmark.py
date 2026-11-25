"""Fixed public-deck response work; no live game and no win-rate assertion."""
from copy import deepcopy
import json
import hashlib
import platform
from pathlib import Path
from statistics import median
import time

from Buyer.model import normalize
from Buyer.response import ResponseEvaluator
from tests.test_buyer import state,card


def benchmark(repeats=3):
    s=state([card(rank,suit) for suit in range(4) for rank in range(2,15)],
            ante=1,money=40,hands_left=4,discards_left=3,hand_limit=8,
            next_blind={'score':300,'kind':'Small'},jokers=[
                {'id':'egg','name':'Egg','sell_value':2},
                {'id':'gift','name':'Gift Card','sell_value':2},
                {'id':'swash','name':'Swashbuckler','sell_value':2},
                {'id':'trousers','name':'Spare Trousers','sell_value':2,'visible_properties':{'mult':0}},
                {'id':'runner','name':'Runner','sell_value':2,'visible_properties':{'extra':{'chips':0,'chip_mod':15}}}])
    s['buyer'].update(max_rounds=24,response_samples=8,exact_limit=0)
    result={'repeats':repeats,'seed':0,'cards':52,'hand_size':8,'horizon':24,
            'scope':'Same public deals and native rounding; elapsed time is hardware-dependent, not a game win-rate measurement.'}
    from Buyer.graph import load_graph
    result['graph_id']=load_graph()['graph_id']
    result['python']=platform.python_version()
    result['platform']=platform.platform()
    result['native_sha256']=hashlib.sha256((Path(__file__).resolve().parents[1]/'.build/libderrisor.so').read_bytes()).hexdigest()
    predictions={}
    for name,enabled in [('exhaustive',False),('surface',True)]:
        times=[];calls=[]
        for _ in range(repeats):
            c=normalize(deepcopy(s));c['options']['response_surface']=enabled
            evaluator=ResponseEvaluator();start=time.perf_counter()
            p=evaluator.evaluate(c,formation=False);times.append(time.perf_counter()-start);calls.append(evaluator.budget[0])
        predictions[name]={k:p[k] for k in ('horizon_mean_score_per_hand','discounted_clearance_utility','terminal_cash','model_clear_probability_interval')}
        result[name]={'median_seconds':median(times),'seconds':times,'native_actions':calls,
                      'suppression':dict(evaluator.suppressed)}
    assert predictions['exhaustive']==predictions['surface'],predictions
    result['native_prediction_equal']=True
    result['speed_ratio']=result['exhaustive']['median_seconds']/result['surface']['median_seconds']
    result['prediction']=predictions['surface']
    return result


if __name__=='__main__':print(json.dumps(benchmark(),indent=2))
