"""Fresh-process A/B replay of recorded Buyer, pack and Skip snapshots.

Public inputs and fixed analysis budgets are identical. No game is controlled.
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import os
import resource
import statistics
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]


def worker(root,path,kind):
    sys.path.insert(0,str(root))
    import Buyer.market as market
    from Buyer.response import ResponseEvaluator
    from Buyer.evaluate import Evaluator
    counters=Counter();depth=0;budgets={}
    original_worlds=market.worlds
    def worlds(*args,**kwargs):
        result=original_worlds(*args,**kwargs);counters['generated_layouts']+=len(result[0]);return result
    market.worlds=worlds
    for cls in (ResponseEvaluator,Evaluator):
        original=cls.evaluate
        def wrapped(self,*args,_original=original,**kwargs):
            nonlocal depth
            counters['evaluator_requests']+=1
            before=self.budget[0] if self.budget else 0;outer=depth==0;depth+=1
            try:return _original(self,*args,**kwargs)
            finally:
                depth-=1
                if self.budget is not None:budgets[id(self.budget)]=self.budget
                if outer:counters['native_inside_evaluators']+=(self.budget[0] if self.budget else 0)-before
        cls.evaluate=wrapped
    state=json.loads(path.read_text());start=time.perf_counter()
    try:
        if kind=='shop':
            from Buyer.purchase import analyze_shop
            report=analyze_shop(state);plan=report['buylist'][0];prediction=plan.get('prediction',{})
            decision=dict(action=report.get('recommended_action'),items=plan.get('items'),sell_ids=plan.get('sell_ids'),plan=report.get('recommended'))
            packs=[dict(id=p.get('offer_id'),model=p.get('model','layout-native'),utility=p.get('graph_expected_gain'),
                simulated_layouts=p.get('simulated_layouts'),eligible=p.get('eligible'),cost=p.get('cost')) for p in report.get('packs',[])]
            detail=dict(packs=packs,coverage=report.get('coverage'),excluded=report.get('excluded'),voucher_budget=report.get('voucher_budget'),
                native_budget=report.get('native_budget'),reason=report.get('reason'))
            detail['planet_candidates']=[dict(name=p['items'][0]['name'],plan=p['plan_id'],dominated=p.get('dominated'),
                eligible=p.get('native_eligible',True),safety=p.get('safety_block'),strategic_utility=p.get('strategic_utility'),
                economic_utility=p.get('economic_utility'),model_clearance=p.get('prediction',{}).get('model_clear_probability_interval'))
                for p in report.get('buylist',[]) if len(p.get('items',[]))==1 and p['items'][0].get('kind')=='Planet']
        elif kind=='pack':
            report=market.analyze_pack(state);decision=report['action'];prediction=report.get('prediction',{})
            detail=dict(scope=report.get('scope'),excluded=report.get('excluded_choices'))
        else:
            from Buyer.skips import decide_skip
            report=decide_skip(state,options=state['buyer']);decision=report['action'];prediction={}
            detail=dict(reason=report.get('reason'),alternatives=[{k:a.get(k) for k in ('status','skipped','preferred','reason','skip_clear_probability',
                'play_clear_probability','net_utility','shop_opportunity_upper_bound','growth_opportunity_lost','simulated_layouts')} for a in report.get('alternatives',[])])
        result=dict(status=report.get('status','evaluated'),decision=decision,detail=detail,
            prediction={k:prediction.get(k) for k in ('mean_score_per_played_hand','model_clear_probability_interval','expected_hands_used_next_blind','cash_after_purchase')})
    except Exception as error:result=dict(status='error',error=type(error).__name__+': '+str(error))
    # Shared budgets count once, including direct target preparation between
    # evaluate() requests. Retaining the lists also prevents object-ID reuse.
    counters['native_score_evaluations']=sum(b[0] for b in budgets.values())
    result.update(seconds=time.perf_counter()-start,peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,counters=dict(counters),
        input_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
        sources={p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in ('Buyer/purchase.py','Buyer/market.py','Buyer/skips.py','Buyer/strategy.py','Buyer/hand_stats.py','Buyer/native/math_graph.c','derrisor.py')})
    return result


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--baseline',type=Path);p.add_argument('--manifest',type=Path,default=ROOT/'docs/validation/buyer-architecture/inputs.json')
    p.add_argument('--output',type=Path);p.add_argument('--repeats',type=int,default=3);p.add_argument('--worker',type=Path);p.add_argument('--input',type=Path);p.add_argument('--kind')
    args=p.parse_args()
    if args.worker:print(json.dumps(worker(args.worker,args.input,args.kind),sort_keys=True));return
    if not args.baseline or args.repeats<1:p.error('baseline and positive repeats required')
    inputs=json.loads(args.manifest.read_text());data={}
    for label,root in (('before',args.baseline.resolve()),('after',ROOT)):
        subprocess.run(['make','all'],cwd=root,check=True,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
        data[label]=[]
        for item in inputs:
            path=ROOT/item['file'];runs=[]
            for repeat in range(args.repeats):
                env={**os.environ,'PYTHONPATH':str(root),'DERRISOR_LIBRARY':str(root/'.build/libderrisor.so')}
                try:
                    raw=subprocess.check_output([sys.executable,str(Path(__file__).resolve()),'--worker',str(root),'--input',str(path),'--kind',item['kind']],
                        cwd=root,env=env,text=True,timeout=180)
                    runs.append(json.loads(raw))
                except subprocess.TimeoutExpired:runs.append(dict(status='timeout',seconds=180,counters={}))
            stable=lambda r:{k:r.get(k) for k in ('status','decision','error','prediction','detail')}
            data[label].append(dict(input=item,runs=runs,deterministic=len({json.dumps(stable(r),sort_keys=True) for r in runs})==1))
            print(label,item['seed'],item['kind'],runs[-1]['status'],round(statistics.mean(r['seconds'] for r in runs),3),flush=True)
    summary={};differences=[]
    for label,rows in data.items():
        summary[label]={kind:dict(cases=len(selected),mean_seconds=statistics.mean(r['seconds'] for row in selected for r in row['runs']),
            total_native_score_evaluations=sum(row['runs'][0]['counters'].get('native_score_evaluations',0) for row in selected),
            generated_layouts=sum(row['runs'][0]['counters'].get('generated_layouts',0) for row in selected),
            evaluator_requests=sum(row['runs'][0]['counters'].get('evaluator_requests',0) for row in selected),
            peak_rss_kib=max(r.get('peak_rss_kib',0) for row in selected for r in row['runs']),
            statuses=dict(Counter(row['runs'][0]['status'] for row in selected)))
            for kind in ('shop','pack','skip') if (selected:=[r for r in rows if r['input']['kind']==kind])}
    for old,new in zip(data['before'],data['after']):
        a=old['runs'][0];b=new['runs'][0]
        if a.get('decision')!=b.get('decision') or a['status']!=b['status']:
            differences.append(dict(input=old['input']['file'],before=a.get('decision',a.get('error')),after=b.get('decision',b.get('error')),
                before_prediction=a.get('prediction'),after_prediction=b.get('prediction'),after_detail=b.get('detail'),quality='inconclusive without played outcomes; inspect the recorded utility/safety reasons'))
    report=dict(repeats=args.repeats,summary=summary,differences=differences,measurements=data,
        scope=f'{len(inputs)} real public snapshots; fixed identical analysis budgets; no run-win claim. Native counts include scoring/target budget calls, excluding classification and new scalar math queries.',
        memory_scope='Linux peak RSS per fresh worker, KiB; includes imports, instrumentation and catalogs.')
    if args.output:args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n')
    else:print(json.dumps(report,indent=2))


if __name__=='__main__':main()
