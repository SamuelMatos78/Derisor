"""Read-only local monitor for real Buyer events; never evaluates or dispatches actions."""
from collections import deque
from copy import deepcopy
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import argparse
import json
from pathlib import Path
from threading import Lock, Thread
import time
from urllib.parse import unquote, urlsplit
import webbrowser

ROOT=Path(__file__).resolve().parents[1]
ASSETS=ROOT/'human_data/buyer/debug'
PREDICTION=('clear_probability_interval','discounted_clearance_utility','surplus_reinvestment_gain',
            'terminal_liquidation_wealth','terminal_cash','mean_round_score','mean_score_per_played_hand',
            'expected_unused_hand_income','expected_hands_used_next_blind','samples','horizon_targets')
PREDICTION+=('announced_boss_guard','expected_scored_card_count','expected_suit_processings','model_clear_probability_interval','sampling_cdf_error','cash_after_purchase','next_interest',
             'horizon_mean_score_per_hand','horizon_available_hands','evaluated_horizon_rounds','tarot_projection')
ORDER=('limite inferior de conclusão','utilidade no horizonte','reinvestimento do excedente',
       'riqueza final com revenda','dinheiro final','menor custo','menos itens','desempate por ID')


def plan_summary(plan):
    result={k:deepcopy(plan[k]) for k in ('plan_id','action','items','sell_ids','net_cost','delta_score',
             'policy_base_value','policy_base_trace','dominated','native_eligible','delta_clearance_utility','evaluation_cache','selection_priority','graph_value','guard_reason','random_effect','announced_boss_guard','planned_followup','purchase_order','liquidation') if k in plan}
    p=plan.get('prediction',{})
    result['prediction']={k:deepcopy(p[k]) for k in PREDICTION if k in p}
    # The same tuple used by purchase.py; no competing policy in the viewer.
    from .purchase import _key
    try:result['rank']=list(_key(plan))
    except KeyError:result['rank']=deepcopy(plan.get('rank')) # Compact historical logs may omit dimensions.
    return result


def report_summary(report):
    result={k:deepcopy(report[k]) for k in ('status','reason','model','recommended','recommended_action','guaranteed_cash_gain',
             'excluded','reroll','liquidation','shop_policy','suppression','native_budget','limitations','action','coverage',
             'market_native_budget','priority_cache','evaluation_statistics','connections','compiled_graph',
             'pareto_frontier','native_finalist_verification','selection_order','graph_baseline','owned_item_ablations') if k in report}
    result['buylist']=[plan_summary(p) for p in report.get('buylist',[])]
    result['baseline']={k:deepcopy(report.get('baseline',{})[k]) for k in PREDICTION if k in report.get('baseline',{})}
    if 'prediction' in report:result['prediction']={k:deepcopy(report['prediction'][k]) for k in PREDICTION if k in report['prediction']}
    if report.get('excluded_choices'):result['excluded']=[{'name':name,'reasons':[str(reason)]} for name,reason in report['excluded_choices'].items()]
    for name in ('alternatives','candidates','choices'):
        if name in report:result[name]=deepcopy(report[name])
    return result


class DebugState:
    def __init__(self):
        self.lock=Lock()
        self.data={'version':0,'mode':'live','status':'Aguardando Buyer','context':{},'candidates':[],
                   'report':None,'graph':None,'events':[],'updated_at':None,'started_at':None,
                   'statistics':None,'priority_cache':None}
        self.events=deque(maxlen=80)

    def _changed(self):
        self.data['version']+=1
        self.data['updated_at']=datetime.now(timezone.utc).isoformat()

    def observe_snapshot(self,snapshot):
        g=snapshot.get('state',{});blind=g.get('blind',{})
        if not isinstance(blind,dict):blind={}
        public={k:g[k] for k in ('phase','ante','money','hands_left','discards_left') if k in g}
        public['blind']={k:blind[k] for k in ('name','target_score','score','on_deck') if k in blind}
        public['jokers']=[{'id':r.get('id'),'name':r.get('name'),'debuffed':r.get('debuffed',False),
                           'edition':r.get('edition')} for r in g.get('jokers',[])]
        public['consumables']=[{'id':r.get('id'),'name':r.get('name'),'kind':r.get('kind',r.get('set'))}
                               for r in g.get('consumables',[])]
        pack=g.get('pack') if isinstance(g.get('pack'),dict) else {}
        public['pack_cards']=[{'id':r.get('id'),'name':r.get('name'),'kind':r.get('kind',r.get('set'))}
                              for r in pack.get('cards',[]) if isinstance(r,dict)]
        with self.lock:
            if self.data['context']==public:return
            self.data['context']=public;self._changed()

    def publish(self,row):
        kind=row.get('kind')
        if kind=='snapshot':self.observe_snapshot(row.get('snapshot',{}));return
        if kind not in ('buyer_progress','buyer_evaluation','buyer_decision','shop_advice','pack_decision',
                         'skip_decision','held_consumable_decision','buyer_action','paused','stopped','state','connected'):return
        with self.lock:
            entry={'time':row.get('time'),'kind':kind}
            if kind=='buyer_evaluation':
                self.data.update(status='Iniciando avaliação da loja',candidates=[],report=None,graph=None,
                                 started_at=time.time(),seconds=None,progress={'stage':'normalizing'},statistics=None,priority_cache=None)
            elif kind=='buyer_progress':
                stage=row.get('stage');entry['stage']=stage
                if row.get('selection_order') is not None:self.data['selection_order']=list(row['selection_order'])
                if row.get('statistics') is not None:self.data['statistics']=deepcopy(row['statistics'])
                if row.get('priority_cache') is not None:self.data['priority_cache']=deepcopy(row['priority_cache'])
                if stage=='baseline':
                    for key in ('ante','money'):
                        if key in row:self.data['context'][key]=row[key]
                if stage=='connections':self.data['graph']=deepcopy(row['graph'])
                elif stage=='candidate':
                    item=plan_summary(row['plan']);items=self.data['candidates']
                    items[:]=[p for p in items if p.get('plan_id')!=item.get('plan_id')]
                    items.append(item)
                    self.data['progress']={k:deepcopy(row[k]) for k in ('stage','native_calls','rank') if k in row}
                    self.data['progress']['plan']=item
                    entry['plan_id']=item.get('plan_id')
                else:
                    self.data['progress']={k:deepcopy(row[k]) for k in ('stage','offer','sell','items',
                                             'connection_potential','native_calls','recommended','forecast',
                                             'layout_index','layout_count','cost','choices','graph_only') if k in row}
                    entry['checking']=deepcopy(self.data['progress'])
                self.data['status']='Avaliando'
            elif kind in ('buyer_decision','shop_advice','pack_decision','skip_decision','held_consumable_decision'):
                report=report_summary(row.get('report',{}))
                self.data.update(report=report,report_kind=kind,status='Decisão calculada')
                self.data['candidates']=report['buylist']
                self.data['seconds']=row.get('seconds')
                if report.get('selection_order'):self.data['selection_order']=list(report['selection_order'])
                self.data['statistics']=deepcopy(report.get('evaluation_statistics',self.data['statistics']))
                self.data['priority_cache']=deepcopy(report.get('priority_cache',self.data['priority_cache']))
            elif kind in ('paused','stopped'):
                self.data['status']=row.get('reason',kind)
            elif kind=='state':
                context=self.data['context']
                if 'game_state' in row:context['phase']=row['game_state']
                if 'ante' in row:context['ante']=row['ante']
                if row.get('blind'):context['blind']={'name':row['blind'],'target_score':row.get('target_score'),'score':row.get('score')}
            elif kind=='buyer_action':
                self.data['last_action']=deepcopy(row.get('action'));entry['action']=row.get('action')
            self.events.append(entry);self.data['events']=list(self.events);self._changed()

    def snapshot(self):
        with self.lock:return deepcopy(self.data)


class DebugSession:
    def __init__(self,port=8767,*,state=None):
        self.state=state or DebugState()
        self.images={p.name:p for category in ('jokers','vouchers','consumables')
                     for p in (ROOT/'human_data'/category).rglob('*.png')}
        session=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_GET(self):
                path=unquote(urlsplit(self.path).path)
                if path=='/api/state':
                    value=session.state.snapshot();value.setdefault('selection_order',list(ORDER))
                    body=json.dumps(value,ensure_ascii=False,allow_nan=False).encode();mime='application/json'
                elif path in ('/','/debug.js','/debug.css'):
                    name={'/':'index.html','/debug.js':'debug.js','/debug.css':'debug.css'}[path]
                    body=(ASSETS/name).read_bytes();mime={'/':'text/html','/debug.js':'text/javascript','/debug.css':'text/css'}[path]
                elif path.startswith('/images/') and path[8:] in session.images:
                    body=session.images[path[8:]].read_bytes();mime='image/png'
                else:self.send_error(404);return
                self.send_response(200);self.send_header('Content-Type',mime+'; charset=utf-8' if mime!='image/png' else mime)
                self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)))
                self.end_headers();self.wfile.write(body)
        self.server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
        self.url=f'http://127.0.0.1:{self.server.server_port}'
        self.thread=Thread(target=self.server.serve_forever,daemon=True);self.thread.start()

    def publish(self,row):self.state.publish(row)
    def observe_snapshot(self,snapshot):self.state.observe_snapshot(snapshot)
    def open_browser(self):Thread(target=webbrowser.open,args=(self.url,),daemon=True).start()
    def close(self):
        self.server.shutdown();self.server.server_close();self.thread.join(timeout=2)


def follow_record(path,state,stop):
    """Tail a single JSONL record, preserving partial writes until newline."""
    position=0;pending=''
    while not stop.is_set():
        if path.exists():
            if path.stat().st_size<position:position=0;pending=''
            with path.open(encoding='utf-8') as stream:
                stream.seek(position);chunk=stream.read();position=stream.tell()
            lines=(pending+chunk).split('\n');pending=lines.pop()
            for line in lines:
                if not line.strip():continue
                try:row=json.loads(line)
                except json.JSONDecodeError:continue
                if isinstance(row,dict):state.publish(row)
        stop.wait(.4)


def main():
    from threading import Event
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--record',type=Path,required=True,help='Follow a terminal.jsonl or events.jsonl without playing')
    parser.add_argument('--port',type=int,default=8767)
    parser.add_argument('--no-browser',action='store_true')
    args=parser.parse_args()
    if not 1<=args.port<=65535:parser.error('port must be in 1..65535')
    if not args.record.is_file():parser.error('record file does not exist')
    state=DebugState();state.data['mode']='record';state.data['record']=str(args.record)
    try:session=DebugSession(args.port,state=state)
    except OSError as error:parser.error(str(error))
    stop=Event();thread=Thread(target=follow_record,args=(args.record,state,stop),daemon=True);thread.start()
    print('Buyer debugger (read-only): '+session.url,flush=True)
    if not args.no_browser:session.open_browser()
    try:
        while not stop.wait(1):pass
    except KeyboardInterrupt:pass
    finally:stop.set();thread.join(timeout=2);session.close()


if __name__=='__main__':main()
