from pathlib import Path
import json,sys
folder=Path(sys.argv[1]);rows=[]
for line in (folder/'events.jsonl').read_text().splitlines():
 try:rows.append(json.loads(line))
 except ValueError:pass
last=None;proposal=None;pending=None;hands=[];buys=[];blinds={};gaps=[];manual=[]
for row in rows:
 kind=row['kind']
 if kind=='manual_interlude':
  manual.append(row);proposal=None;pending=None
 if kind=='snapshot':
  snapshot=row['snapshot'];game=snapshot['state'];blind=game.get('blind',{})
  if pending and game.get('phase') in ('SELECTING_HAND','ROUND_EVAL','SHOP','GAME_OVER') and (not game.get('busy') or game.get('phase') in ('ROUND_EVAL','GAME_OVER')):
   count=game.get('hands_played');score=blind.get('score')
   if type(count) is int and count==pending['hands_before']+1 and type(score) in (int,float) and score>=pending['score_before']:
    actual=score-pending['score_before'];stats=pending['evaluation']
    maximum=stats['maximum_score']
    pending.update(actual_awarded=actual,within_native_range=stats['minimum_score']-1e-6<=actual and (maximum is None or actual<=maximum+1e-6),
       score_check_scope='visible_cards_lower_bound' if maximum is None else 'full_native_range')
    hands.append(pending);pending=None
   elif type(count) is int and count>pending['hands_before']+1:
    gaps.append('multiple hands between snapshots');pending=None

  last=snapshot
 elif kind=='decision':
  proposal=row
 elif kind=='api_action' and row.get('action',{}).get('type')=='play_cards' and proposal and last:
  g=last['state'];pending={'time':row['time'],'blind':g['blind']['name'],'ante':g['ante'],
     'hands_before':g['hands_played'],'score_before':g['blind']['score'],'target':g['blind']['target_score'],'evaluation':proposal['evaluation'],
     'cards':row['action']['cards'],'context':proposal.get('decision_context')}
 elif kind=='buyer_decision':
  report=row['report'];selected=report.get('buylist',[{}])[0]
  buys.append({'time':row['time'],'recommendation':selected.get('plan_id'),'items':selected.get('items'),
     'sales':selected.get('sell_ids'),'net_cost':selected.get('net_cost'),'delta_score':selected.get('delta_score'),
     'baseline_score':report.get('baseline',{}).get('mean_round_score'),
     'predicted_score':selected.get('prediction',{}).get('mean_round_score'),
     'model_clear_interval':selected.get('prediction',{}).get('model_clear_probability_interval'),
     'samples':selected.get('prediction',{}).get('samples')})
for h in hands:
 if h['score_before']+h['actual_awarded']>=h['target']:
  key=(h['ante'],h['blind']);blinds[str(key)]={'ante':h['ante'],'blind':h['blind'],'score':h['score_before']+h['actual_awarded'],'target':h['target'],'hands_played':h['hands_before']+1}
summary={'completed_hands':len(hands),'score_range_mismatches':sum(not h['within_native_range'] for h in hands),
         'exact_expected_score_matches':sum(h['evaluation'].get('expected_awarded_score') is not None and abs(h['actual_awarded']-h['evaluation']['expected_awarded_score'])<1e-6 for h in hands),
         'visible_lower_bound_checks':sum(h['score_check_scope']=='visible_cards_lower_bound' for h in hands),'scoring':hands,'blinds_cleared':list(blinds.values()),'buyer_decisions':buys,'gaps':gaps,'manual_interludes':manual,
         'last_state':{'phase':last['state']['phase'],'ante':last['state'].get('ante'),'blind':last['state'].get('blind')} if last else None,
         'stops':[{k:r.get(k) for k in ('time','kind','reason')} for r in rows if r['kind'] in ('paused','stopped')]}
(folder/'analysis.json').write_text(json.dumps(summary,indent=2)+'\n')
print(json.dumps({k:v for k,v in summary.items() if k not in ('scoring','buyer_decisions','gaps')},indent=2))
