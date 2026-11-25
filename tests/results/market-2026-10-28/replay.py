"""Public offline market controls; no HTTP or game actions are performed."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import resource
import sys
import time

engine=Path(sys.argv[1]);out=Path(sys.argv[2]);out.mkdir(parents=True,exist_ok=True)
sys.path.insert(0,str(engine))
from Buyer.purchase import analyze_shop
from tests.test_market import state

cases=[]
for name,money,slots in [('one-slot',80,1),('two-slots',80,2),('three-slots',80,3),
                         ('below-interest-balance',20,2),('shared-purchase-budget',8,2)]:
    cases.append((name,state(money=money,slots=slots),'controlled finite public pool'))
for choices in (1,2):
    s=state();s['state']['shop_analysis']['generation'].update(weights={'Planet':1})
    s['state']['offers']=[{'id':'pack','name':'controlled Celestial','kind':'Booster','cost':4,
                         'pack':{'kind':'Celestial','size':5,'choose':choices}}]
    s['buyer']={'max_rerolls_per_shop':0}
    cases.append((f'pack-five-choose-{choices}',s,'controlled identical Planet fallback; pack cost paid once'))
summary=[]
for name,snapshot,scope in cases:
    before=deepcopy(snapshot);a=time.perf_counter();r=analyze_shop(snapshot);elapsed=time.perf_counter()-a
    assert snapshot==before
    (out/(name+'-input.json')).write_text(json.dumps(snapshot,ensure_ascii=False,indent=2)+'\n')
    (out/(name+'-report.json')).write_text(json.dumps(r,ensure_ascii=False,indent=2)+'\n')
    summary.append({'case':name,'scope':scope,'seconds':elapsed,
        'peak_rss_kib_process':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        'recommended_action':r.get('recommended_action'),'recommended':r.get('recommended'),
        'reroll':r['reroll'],'pack_forecasts':r.get('packs'),
        'result_sha256':hashlib.sha256(json.dumps(r,sort_keys=True).encode()).hexdigest()})
(out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
print(json.dumps([{k:v for k,v in x.items() if k not in ('reroll','pack_forecasts')} for x in summary],indent=2))
