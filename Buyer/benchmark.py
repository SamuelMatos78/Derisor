"""Reproducible offline cost/coverage benchmark, not a run-win experiment."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import resource
import statistics
import subprocess
import sys
import time


def fixture(size):
    from dataclasses import asdict
    import derrisor as d
    return {'money':25,'jokers_capacity':5,'hand_limit':8,'hands_left':4,'discards_left':3,
        'ante':2,'next_blind':{'kind':'Small','score':800,'hands':4,'discards':3},
        'full_deck':[asdict(d.Card(str(i),i%13+2,11 if i%13==12 else min(i%13+2,10),(i//13)%4)) for i in range(size)],
        'jokers':[{'id':'j','name':'Joker','sell_value':2}],
        'offers':[{'id':'ice','name':'Ice Cream','kind':'Joker','cost':5,'sell_value':2},
                  {'id':'x','name':'Cavendish','kind':'Joker','cost':4,'sell_value':2},
                  {'id':'p','name':'Mercury','kind':'Planet','cost':3},
                  {'id':'t','name':'The Sun','kind':'Tarot','cost':3}],
        'buyer':{'samples':8,'formation_samples':32,'max_rounds':4,'max_pairs':8,'seed':20261027}}


def worker(size):
    from .purchase import analyze_shop
    state=fixture(size);start=time.perf_counter();report=analyze_shop(state);elapsed=time.perf_counter()-start
    best=report.get('buylist',[{}])[0]
    return {'deck_size':size,'seconds':elapsed,'peak_rss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            'status':report['status'],'recommended':report.get('recommended'),
            'score':best.get('prediction',{}).get('mean_round_score'),
            'clear_probability_interval':best.get('prediction',{}).get('clear_probability_interval'),
            'native_budget':report.get('native_budget'),'coverage':report.get('coverage'),
            'fixture_sha256':hashlib.sha256(json.dumps(state,sort_keys=True).encode()).hexdigest(),
            'result_sha256':hashlib.sha256(json.dumps(report,sort_keys=True).encode()).hexdigest()}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sizes',type=int,nargs='+',default=[52,80,104])
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--worker',type=int)
    parser.add_argument('--output',type=Path)
    args=parser.parse_args()
    if args.worker is not None:print(json.dumps(worker(args.worker)));return
    if args.repeats<1 or any(n<1 or n>1024 for n in args.sizes):parser.error('invalid benchmark bounds')
    trials=[]
    for size in args.sizes:
        runs=[json.loads(subprocess.check_output([sys.executable,'-m','Buyer.benchmark','--worker',str(size)],text=True)) for _ in range(args.repeats)]
        trials.append({'deck_size':size,'median_seconds':statistics.median(r['seconds'] for r in runs),
            'peak_rss_kib':max(r['peak_rss_kib'] for r in runs),
            'deterministic':len({r['result_sha256'] for r in runs})==1,'runs':runs})
    result={'schema_version':1,'python':sys.version,'platform':platform.platform(),'trials':trials,
        'quality_scope':'Native-score/constraint regressions are independent controls; this measures conditional projections, not live win rate.',
        'memory_scope':'Linux ru_maxrss: fresh child process including Python, C library, catalogs and history; KiB.'}
    output=json.dumps(result,indent=2)+'\n'
    if args.output:args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(output)
    else:print(output)


if __name__=='__main__':main()
