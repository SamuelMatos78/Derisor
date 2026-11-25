"""Compare two source trees on identical public snapshots; never starts a game.

Usage: python tools/refactor_benchmark.py --baseline /path/to/before --output report.json
Temporary instrumented C builds count evaluate_action calls without changing rules.
"""
import argparse
import ctypes as C
from dataclasses import replace
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]


def instrument(root,folder):
    source=(root/'decision.c').read_text()
    marker='bool evaluate_action(const Stateg *state,Choice *choice) {'
    # Older trees occasionally use a space after the comma.
    if marker not in source:marker='bool evaluate_action(const Stateg *state, Choice *choice) {'
    if source.count(marker)!=1:raise ValueError('Cannot locate native action entry point')
    source=source.replace(marker,'''static unsigned long long measured_calls;
unsigned long long measured_read(void) { return measured_calls; }
void measured_reset(void) { measured_calls=0; }
'''+marker+'\n    measured_calls++;',1)
    temporary=folder/'decision.c';temporary.write_text(source)
    library=folder/'native.so'
    subprocess.run(['cc','-std=c11','-O2','-fPIC','-shared','-I'+str(root),str(temporary),
        *[str(root/name) for name in ('derrisor_api.c','blind.c','uncertainty.c','poker.c','util.c')],
        '-lm','-o',str(library)],check=True,capture_output=True)
    return library


def worker(root,library):
    sys.path.insert(0,str(root))
    import derrisor as d
    from Buyer.benchmark import fixture
    from Buyer.purchase import analyze_shop
    from pairplay.catalog import state_from_dict
    lib=d._lib();lib.measured_read.restype=C.c_ulonglong
    best=lib.drs_evaluate_best;best.argtypes=lib.drs_evaluate.argtypes;best.restype=C.c_char_p
    orders=[]
    for label,enchant in (('equivalent_bonus','ENCHANT_BONUS'),('duplicate_lucky_glass','ENCHANT_LUCKY')):
        cards=[d.Card(str(i),11,10,0,enchant=enchant) for i in range(5)]
        if enchant=='ENCHANT_LUCKY':cards[-1]=replace(cards[-1],enchant='ENCHANT_GLASS')
        state=d.GameState(1e9,cards,jockers=[d.Jocker('chad',effect='JOCKER_FIRST_CARD_RETRIGGER',amount=2)] if enchant=='ENCHANT_LUCKY' else [])
        lib.measured_reset();start=time.perf_counter()
        with d._snapshot(state) as handle:
            result=d._result(handle,best(handle,(C.c_int*5)(0,1,2,3,4),5,-1,-1,-1,-1,-1,-1,-1))
        orders.append(dict(case=label,calls=lib.measured_read(),seconds=time.perf_counter()-start,evaluation=result['evaluation']))
    rows=json.loads((root/'tests/fixtures/second-run-regression.json').read_text())
    replays=[]
    for index,row in enumerate(rows):
        if 'native_state' not in row:continue
        state=state_from_dict(row['native_state']);lib.measured_reset();start=time.perf_counter()
        result=d.decide_blind(state)
        replays.append(dict(index=index,seconds=time.perf_counter()-start,calls=lib.measured_read(),decision=result))
    shops=[]
    for label in ('explicit_four_rounds','default_local'):
        state=fixture(52)
        if label=='default_local':state['buyer'].pop('max_rounds',None);state['buyer'].pop('max_pairs',None)
        start=time.perf_counter();report=analyze_shop(state)
        shops.append(dict(case=label,seconds=time.perf_counter()-start,recommended=report.get('recommended'),
            action=report.get('recommended_action'),budget=report.get('native_budget'),coverage=report.get('coverage'),
            prediction=report['buylist'][0].get('prediction'),
            fixture_sha256=hashlib.sha256(json.dumps(state,sort_keys=True).encode()).hexdigest()))
    return dict(orders=orders,replays=replays,shops=shops,
        source_sha256={p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in ('decision.c','blind.c','Buyer/purchase.py','Buyer/model.py')})


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--baseline',type=Path)
    parser.add_argument('--output',type=Path)
    parser.add_argument('--repeats',type=int,default=3)
    parser.add_argument('--worker',type=Path)
    parser.add_argument('--library',type=Path)
    args=parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args.worker.resolve(),args.library),sort_keys=True));return
    if not args.baseline or args.repeats<1:parser.error('--baseline and positive repeats are required')
    measurements={}
    with tempfile.TemporaryDirectory(prefix='derisor-measure-') as temp:
        for label,root in (('before',args.baseline.resolve()),('after',ROOT)):
            folder=Path(temp)/label;folder.mkdir();library=instrument(root,folder)
            env={**os.environ,'DERRISOR_LIBRARY':str(library),'PYTHONPATH':str(root)}
            measurements[label]=[json.loads(subprocess.check_output([sys.executable,str(Path(__file__).resolve()),
                '--worker',str(root),'--library',str(library)],cwd=root,env=env,text=True)) for _ in range(args.repeats)]
    before=measurements['before'][0];after=measurements['after'][0]
    differences=[]
    for old,new in zip(before['replays'],after['replays']):
        a=old['decision'];b=new['decision']
        if a['action']!=b['action'] or a['evaluation']!=b['evaluation']:
            differences.append(dict(index=old['index'],before_action=a['action'],after_action=b['action'],
                before_score=a['evaluation']['expected_awarded_score'],after_score=b['evaluation']['expected_awarded_score'],
                reason=b['decision_context']['discard_reason']))
    summary={}
    for label,runs in measurements.items():
        summary[label]=dict(replay_median_seconds=statistics.median(sum(r['seconds'] for r in run['replays']) for run in runs),
            replay_calls=sum(r['calls'] for r in runs[0]['replays']),
            orders=[dict(case=r['case'],calls=r['calls']) for r in runs[0]['orders']],
            shops=[dict(case=row['case'],median_seconds=statistics.median(run['shops'][i]['seconds'] for run in runs),
                recommended=row['recommended'],native_calls=row['budget']['used']) for i,row in enumerate(runs[0]['shops'])])
    output=dict(summary=summary,decision_differences=differences,repeats=args.repeats,measurements=measurements,
        scope='Offline current snapshots, conditional projections and work counts; no full-run win rate or realized economy.',
        unavailable_metrics=['win_rate','realized_hands_per_blind','realized_discards','realized_cash','live_purchase_frequency'])
    rendered=json.dumps(output,indent=2)+'\n'
    if args.output:args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(rendered)
    else:print(rendered)


if __name__=='__main__':main()
