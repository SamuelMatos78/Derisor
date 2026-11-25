"""Replay series 03 public inputs offline; never connect to the game."""
import argparse,json,resource,sys,time
from pathlib import Path

parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--root',type=Path,default=Path.cwd())
parser.add_argument('--bridge',type=Path)
parser.add_argument('--output',type=Path,required=True)
args=parser.parse_args();root=args.root.resolve();here=Path(__file__).resolve().parent
bridge=(args.bridge or root.parents[1]/'capangas/derisor-bridge').resolve()
sys.path[:0]=[str(root),str(bridge)]
from Buyer.skips import decide_skip
from Buyer.market import analyze_pack
from engine_adapter import choose

start=time.monotonic();result={'skips':{}}
for key in ('tag_investment','tag_negative'):
    began=time.monotonic();report=decide_skip(json.loads((here/'inputs'/(key+'.json')).read_text()))
    result['skips'][key]={'seconds':time.monotonic()-began,'report':report}
result['tarot_pack']=analyze_pack(json.loads((here/'inputs/tarot-pack.json').read_text()))
snapshot=None;changes=[];count=0
history=root/'Buyer/results/d0000000-d000003/D0000001/events.jsonl'
for line in history.open():
    row=json.loads(line)
    if row.get('kind')=='snapshot':snapshot=row['snapshot']
    elif row.get('kind')=='decision' and snapshot:
        actual=choose(snapshot,root)
        differences=[k for k in ('action','bridge_action','evaluation','decision_context','evaluation_scope')
                     if actual.get(k)!=row.get(k)]
        count+=1
        if differences:changes.append({'action_revision':snapshot['action_revision'],'fields':differences})
result['winning_run']={'native_decisions':count,'differences':changes}
result['seconds']=time.monotonic()-start
result['peak_rss_kib']=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
args.output.parent.mkdir(parents=True,exist_ok=True)
args.output.write_text(json.dumps(result,indent=2,ensure_ascii=False)+'\n')
print(json.dumps({'seconds':result['seconds'],'peak_rss_kib':result['peak_rss_kib'],
                  'winning_run':result['winning_run'],'tarot_action':result['tarot_pack']['action']}))
if count!=54 or changes:raise SystemExit('Winning-run regression changed')
