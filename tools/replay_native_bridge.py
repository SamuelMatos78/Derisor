"""Replay recorded card decisions through the live local-C entry point, offline."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import statistics
import sys
import time

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from pairplay.derisor_bridge import DerisorBridgeClient


def replay(events,*,ante,blind,repeats):
    client=DerisorBridgeClient()
    def offline(*args,**kwargs):
        raise RuntimeError('Offline replay attempted an HTTP request')
    client._request=offline
    cases=[];snapshot=None
    for line,text in enumerate(events.open(encoding='utf-8'),1):
        row=json.loads(text)
        if row['kind']=='snapshot':snapshot=row['snapshot']
        if row['kind']!='decision' or row.get('action',{}).get('type') not in ('PLAY_CARDS','DISCARD_CARDS'):continue
        game=(snapshot or {}).get('state',{})
        if game.get('ante')!=ante or game.get('blind',{}).get('name')!=blind:continue
        before=deepcopy(snapshot);runs=[]
        for _ in range(repeats):
            start=time.perf_counter()
            result=client.decision(dict(fewest_cards=False,allow_discard=True),snapshot=snapshot)
            runs.append(dict(seconds=time.perf_counter()-start,response=result))
        cases.append(dict(source_line=line,hands=game['hands_left'],discards=game['discards_left'],
            before={k:row.get(k) for k in ('action','bridge_action','evaluation','decision_context')},
            after=runs[0]['response']['decision'],mean_seconds=statistics.mean(r['seconds'] for r in runs),
            repeat_seconds=[r['seconds'] for r in runs],
            deterministic=all(r['response']==runs[0]['response'] for r in runs),snapshot_unchanged=before==snapshot))
    if not cases:raise ValueError('No matching recorded card decisions')
    return dict(events=str(events),events_sha256=hashlib.sha256(events.read_bytes()).hexdigest(),
        ante=ante,blind=blind,repeats=repeats,cases=cases,
        summary=dict(recorded_discards=sum(r['before']['action']['type']=='DISCARD_CARDS' for r in cases),
            local_discards=sum(r['after']['action']['type']=='DISCARD_CARDS' for r in cases),
            deterministic=all(r['deterministic'] for r in cases),
            mean_seconds=statistics.mean(r['mean_seconds'] for r in cases)),
        scope='Independent recorded states; HTTP disabled; no game played and no counterfactual win-rate claim.')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('events',type=Path);p.add_argument('--ante',type=int,required=True)
    p.add_argument('--blind',required=True);p.add_argument('--repeats',type=int,default=3)
    p.add_argument('--output',type=Path,required=True);args=p.parse_args()
    if args.repeats<1:p.error('repeats must be positive')
    report=replay(args.events,ante=args.ante,blind=args.blind,repeats=args.repeats)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(report['summary']))


if __name__=='__main__':main()
