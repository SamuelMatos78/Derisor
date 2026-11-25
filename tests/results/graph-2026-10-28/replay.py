import argparse,json,resource,sys,time
from pathlib import Path
p=argparse.ArgumentParser();p.add_argument('--root',type=Path,required=True);p.add_argument('--input',type=Path,required=True);p.add_argument('--model',required=True);p.add_argument('--output',type=Path,required=True);args=p.parse_args()
sys.dont_write_bytecode=True;sys.path.insert(0,str(args.root))
from Buyer.purchase import analyze_shop
s=json.loads(args.input.read_text());s['buyer']={**s.get('buyer',{}),'model':args.model,'live_execution':True,'offer_samples':32}
t=time.perf_counter();r=analyze_shop(s);elapsed=time.perf_counter()-t
args.output.with_suffix('.report.json').write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False)+'\n')
m={'model':args.model,'seconds':elapsed,'rss_kib':resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,'status':r.get('status'),'action':r.get('recommended_action'),'plan':r.get('recommended'),'budget':r.get('native_budget'),'suppression':r.get('suppression')}
args.output.with_suffix('.metrics.json').write_text(json.dumps(m,indent=2)+'\n');print(json.dumps(m),flush=True)
