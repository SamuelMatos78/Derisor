"""Twenty explicit Red Deck seeds, API-only, with one factual record per run.

This module is a lifecycle harness, not a strategy: pairplay/C/Buyer play the
run. Buyer owns the optional Skip policy. Seed labels never reach the scorer.
"""
from .outcome import run_outcome
import argparse
from datetime import datetime,timezone
import hashlib
import json
import os
import math
from pathlib import Path
import subprocess
import sys
import time

from .derisor_bridge import DerisorBridgeClient

ROOT=Path(__file__).resolve().parents[1]
SEEDS=tuple(f'D{i:07d}' for i in range(20))


def fingerprints():
    """Hash a closed set of agent inputs, never paths supplied by a manifest."""
    sources=sorted(list((ROOT/'Buyer').glob('*.py'))+list((ROOT/'pairplay').glob('*.py'))+
                   list((ROOT/'human_data').rglob('*.json'))+list((ROOT/'Buyer/native').glob('*.c'))+
                   list((ROOT/'human_data/buyer/generated').glob('*.h'))+
                   [ROOT/'derrisor.py',ROOT/'.build/libderrisor.so',ROOT/'.build/libbuyergraph.so'])
    return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in sources}


def summarize(rows):
    wins=sum(r.get('status')=='win' for r in rows)
    losses=sum(r.get('status')=='loss' for r in rows)
    failures=sum(r.get('status') in ('agent_error','timeout','interrupted') for r in rows)
    attempted=sum(r.get('status')!='pending' for r in rows)
    return {'scheduled':len(rows),'attempted':attempted,'wins':wins,'losses':losses,'agent_failures':failures,
            'game_win_rate':wins/(wins+losses) if wins+losses else None,
            'strict_success_rate':wins/attempted if attempted else None,
            'pending':sum(r.get('status')=='pending' for r in rows)}


def hand_summary(path):
    """Keep real observed outcomes and counts; no forecast is a game result."""
    result={'truncated_records':0,'play_actions':0,'discard_actions':0,'purchases':0,'rerolls':0,'pack_choices':0,'skips':0,
            'max_ante_observed':0,'last_observed':None,'pauses':[]}
    if not path.exists():return result
    for line in path.open(encoding='utf-8'):
        try:row=json.loads(line)
        except json.JSONDecodeError:
            result['truncated_records']+=1;continue
        if row['kind']=='snapshot':
            game=row['snapshot']['state']
            result['max_ante_observed']=max(result['max_ante_observed'],game.get('ante') or 0)
            result['last_observed']={k:game.get(k) for k in ('phase','ante','money','blind','run_outcome')}
        elif row['kind']=='api_action':
            kind=(row.get('action') or {}).get('type')
            field={'play_cards':'play_actions','discard_cards':'discard_actions','buy_item':'purchases','buy_and_use_item':'purchases',
                   'reroll_shop':'rerolls','choose_pack_item':'pack_choices','skip_blind':'skips'}.get(kind)
            if field:result[field]+=1
        elif row['kind']=='paused':result['pauses'].append(row.get('reason'))
    return result


class Runner:
    def __init__(self,output,*,endpoint='http://127.0.0.1:8765',resume=False,
                 offer_samples=None,timeout=0,client=None,play=None,model='graph-v3',skips=True,
                 buyer_debug=False,buyer_debug_port=8767,risk_profile=None,buyer_profile=None):
        self.output=Path(output);self.endpoint=endpoint;self.resume=resume
        self.offer_samples=offer_samples;self.timeout=timeout
        self.model=model;self.skips=skips;self.risk_profile=risk_profile
        self.buyer_profile=buyer_profile
        self.buyer_debug=buyer_debug;self.buyer_debug_port=buyer_debug_port;self._debug_browser_opened=False
        self.client=client or DerisorBridgeClient(endpoint);self.play=play or self._play
        self.manifest=None

    def _save(self):
        self.output.mkdir(parents=True,exist_ok=True)
        self.manifest['summary']=summarize(self.manifest['runs'])
        tmp=self.output/'manifest.tmp'
        tmp.write_text(json.dumps(self.manifest,ensure_ascii=False,indent=2)+'\n')
        os.replace(tmp,self.output/'manifest.json')

    def _wait(self,predicate,seconds=30):
        end=time.monotonic()+seconds
        while True:
            state=self.client.state()
            if predicate(state):return state
            if time.monotonic()>=end:raise RuntimeError('Timed out waiting for the game transition; no replacement action sent')
            time.sleep(.2)

    def _play(self,folder):
        command=[sys.executable,'-u','-m','pairplay','--live','--auto-buy','--endpoint',self.endpoint,
                 '--record',str(folder/'events.jsonl'),'--performance-history',str(folder/'performance.json'),
                 '--hand-history',str(folder/'eye-history.json')]
        if self.offer_samples is not None:command+=['--buyer-offer-samples',str(self.offer_samples)]
        command+=['--buyer-model',self.model]
        if self.risk_profile is not None:command+=['--buyer-risk-profile',self.risk_profile]
        if self.buyer_profile is not None:command+=['--buyer-profile',self.buyer_profile]
        if not self.skips:command+=['--no-skips']
        if self.buyer_debug:
            command+=['--buyer-debug','--buyer-debug-port',str(self.buyer_debug_port)]
            if self._debug_browser_opened:command.append('--buyer-debug-no-browser')
            self._debug_browser_opened=True
        with (folder/'terminal.jsonl').open('a',encoding='utf-8') as log:
            result=subprocess.run(command,cwd=ROOT,stdout=log,stderr=subprocess.STDOUT,
                                  timeout=self.timeout or None,check=False)
        return result.returncode

    def run(self):
        state=self.client.state();game=state['state']
        if game.get('benchmark_schema_version')!=1:
            raise RuntimeError('Reopen Balatro with the updated Bridge before running seeded benchmarks')
        if game.get('play_order_schema_version')!=1:
            raise RuntimeError('Reopen Balatro for native card scoring order before this benchmark')
        if game.get('joker_sale_schema_version')!=1:
            raise RuntimeError('Reopen Balatro for in-blind Joker sales before this benchmark')
        if self.skips and game.get('skip_schema_version')!=1:
            raise RuntimeError('Reopen Balatro for visible Skip rewards, or explicitly use --no-skips')
        if game.get('profile_name')!='Derisor':raise RuntimeError('Select the Derisor profile in the main menu before this benchmark')
        if game.get('profile_all_unlocked') is not True:raise RuntimeError('The benchmark requires all_unlocked in the selected Derisor profile')
        path=self.output/'manifest.json'
        from Buyer.profiles import snapshot as strategy_snapshot
        strategy=strategy_snapshot(self.buyer_profile)
        if path.exists():
            if not self.resume:raise RuntimeError('Benchmark results already exist; use --resume to preserve them')
            self.manifest=json.loads(path.read_text())
            if fingerprints()!=self.manifest['sources']:
                raise RuntimeError('Agent code changed; use a new output directory for a comparable benchmark')
            if (self.manifest.get('buyer_model')!=self.model or self.manifest.get('buyer_risk_profile')!=self.risk_profile
                    or self.manifest.get('skip_policy')!=('enabled' if self.skips else 'disabled')):
                raise RuntimeError('Buyer/Skip policy differs; use a new output directory')
            if self.manifest.get('strategy',strategy)['hash']!=strategy['hash']:
                raise RuntimeError('Buyer profile revision changed; use a new output directory')
            if self.offer_samples is None:self.offer_samples=self.manifest.get('offer_samples')
            elif self.offer_samples!=self.manifest.get('offer_samples'):raise RuntimeError('Offer sampling differs from the existing protocol')
            if (self.manifest.get('seeds')!=list(SEEDS) or self.manifest.get('deck')!='b_red'
                    or [r.get('seed') for r in self.manifest.get('runs',[])]!=list(SEEDS)):
                raise RuntimeError('Existing manifest has a different seed/deck protocol')
        else:
            if game['phase']!='MENU':raise RuntimeError('Start this benchmark from the main menu; the current run was not changed')
            if self.offer_samples is None:
                self.offer_samples=json.loads((ROOT/'human_data/buyer/market.json').read_text())['computation']['offer_samples']
            self.manifest={'schema_version':1,'created_utc':datetime.now(timezone.utc).isoformat(),
                'deck':'b_red','stake':1,'seeds':list(SEEDS),'skip_policy':'enabled' if self.skips else 'disabled','buyer_model':self.model,
                'buyer_risk_profile':self.risk_profile,
                'strategy':strategy,
                'profile_id':game.get('profile_id'),'profile_name':game.get('profile_name'),'all_unlocked':True,
                'offer_samples':self.offer_samples,'timeout_seconds':self.timeout,
                'sources':fingerprints(),
                'runs':[{'seed':seed,'status':'pending'} for seed in SEEDS]}
            self._save()
        for index,row in enumerate(self.manifest['runs']):
            if strategy_snapshot(self.buyer_profile)['hash']!=strategy['hash']:
                raise RuntimeError('Buyer profile changed during the benchmark')
            if row['status'] not in ('pending','running'):continue
            state=self.client.state();game=state['state'];folder=self.output/row['seed'];folder.mkdir(exist_ok=True)
            if game.get('profile_id')!=self.manifest['profile_id']:raise RuntimeError('Profile changed during the benchmark')
            if row['status']=='running':
                if not row.get('run_id') or game.get('run_id')!=row['run_id']:
                    raise RuntimeError('Interrupted run identity is unavailable; resolve the current run before resuming')
            else:
                if game['phase']!='MENU':raise RuntimeError('Expected main menu before the next seed; no active run was overwritten')
                state=self._wait(lambda s:s['state']['phase']=='MENU' and not s['state']['busy'])
                # Invoking this seeded benchmark from the menu explicitly
                # starts fresh runs, like selecting New Run in the game.
                action={'type':'start_run','stake':1,'deck':'b_red','seed':row['seed'],'replace_saved':True}
                self.client.dispatch(action,state['action_revision'])
                state=self._wait(lambda s:s['state']['phase']!='MENU' and s['state'].get('run_id') and not s['state']['busy'])
                game=state['state']
                if game.get('deck_key')!='b_red':raise RuntimeError('Observed deck is not Red Deck; the run was not played')
                row.update(status='running',run_id=game['run_id'],started_utc=datetime.now(timezone.utc).isoformat())
                self._save()
            print(json.dumps({'kind':'benchmark_run','seed':row['seed'],'run_id':row['run_id'],'terminal_log':str(folder/'terminal.jsonl')}),flush=True)
            start=time.monotonic();code=None
            try:
                code=self.play(folder)
            except subprocess.TimeoutExpired:
                row['status']='timeout'
            except KeyboardInterrupt:
                row['last_interruption_utc']=datetime.now(timezone.utc).isoformat();self._save();raise
            final=self.client.state();game=final['state']
            if game.get('run_id')!=row['run_id']:
                raise RuntimeError('Benchmark run changed outside the runner; no outcome or menu action was guessed')
            outcome=run_outcome(game)
            row.update(status=outcome if outcome in ('win','loss') else row['status'] if row['status']=='timeout' else 'agent_error',
                       return_code=code,seconds=time.monotonic()-start,
                       finished_utc=datetime.now(timezone.utc).isoformat(),history=hand_summary(folder/'events.jsonl'))
            (folder/'result.json').write_text(json.dumps(row,ensure_ascii=False,indent=2)+'\n');self._save()
            print(json.dumps({'seed':row['seed'],'status':row['status'],'summary':self.manifest['summary']}),flush=True)
            # A failed benchmark attempt may be conceded, but only the run
            # started by this harness is eligible for explicit abandonment.
            action={'type':'return_to_menu','run_id':row['run_id']}
            if outcome not in ('win','loss'):action['abandon']=True
            self.client.dispatch(action,final['action_revision'])
            self._wait(lambda s:s['state']['phase']=='MENU' and not s['state']['busy'])
        return self.manifest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,default=ROOT/'Buyer/results/d0000000-d0000019-graph-v3')
    parser.add_argument('--endpoint',default=os.environ.get('DERISOR_BRIDGE_URL','http://127.0.0.1:8765'))
    parser.add_argument('--resume',action='store_true')
    parser.add_argument('--buyer-offer-samples',type=int)
    parser.add_argument('--buyer-model',choices=('graph-v3','connections-v2','legacy'),default='graph-v3')
    parser.add_argument('--buyer-profile')
    from Buyer.policies import add_risk_profile_argument
    add_risk_profile_argument(parser)
    parser.add_argument('--no-skips',action='store_true')
    parser.add_argument('--buyer-debug',action='store_true',help='Open the read-only Buyer decision monitor during the benchmark')
    parser.add_argument('--buyer-debug-port',type=int,default=8767,help='Loopback port for --buyer-debug (default: 8767)')
    parser.add_argument('--timeout',type=float,default=0,help='Per-seed wall-clock limit; 0 is unlimited')
    parser.add_argument('--dry-run',action='store_true',help='Print the protocol without connecting or starting games')
    args=parser.parse_args()
    if not math.isfinite(args.timeout) or args.timeout<0 or (args.buyer_offer_samples is not None and not 1<=args.buyer_offer_samples<=4096):parser.error('invalid timeout/sample count')
    if not 1<=args.buyer_debug_port<=65535:parser.error('--buyer-debug-port must be in 1..65535')
    if args.dry_run:
        print(json.dumps({'deck':'b_red','stake':1,'seeds':SEEDS,'skip_policy':'disabled' if args.no_skips else 'enabled','buyer_model':args.buyer_model,'buyer_risk_profile':args.buyer_risk_profile,'buyer_debug':args.buyer_debug,'buyer_debug_port':args.buyer_debug_port},indent=2));return
    try:
        Runner(args.output,endpoint=args.endpoint,resume=args.resume,
               offer_samples=args.buyer_offer_samples,timeout=args.timeout,model=args.buyer_model,skips=not args.no_skips,
               buyer_debug=args.buyer_debug,buyer_debug_port=args.buyer_debug_port,
               risk_profile=args.buyer_risk_profile,buyer_profile=args.buyer_profile).run()
    except (RuntimeError,OSError,ValueError) as error:raise SystemExit(str(error)) from error


if __name__=='__main__':main()
