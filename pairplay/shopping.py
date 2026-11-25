"""Execute explicit Buyer plans one observed, revision-guarded API step at a time."""
from collections import deque
from copy import deepcopy
import time

from .balatrobot import InvalidState
from Buyer.market import PACK_PHASES


def _offers(game):
    if 'offers' in game:return game['offers']
    return [row for rows in game.get('shop',{}).values() for row in rows]


def _reroll_rows(game):
    if "shop" in game:
        return game["shop"].get("jokers", [])
    return [r for r in game.get("offers", []) if r.get("kind", r.get("set")) not in ("Voucher", "Booster")]


def _legal(snapshot, action):
    entries=[r for r in snapshot.get('actions_available',[]) if r.get('type')==action['type']]
    for entry in entries:
        params=entry.get('parameters',{})
        if 'id' in action:
            ids=params.get('id',{}).get('item_ids',[])
            ids=[r.get('id') if isinstance(r,dict) else r for r in ids]
            if action['id'] not in ids:continue
        if action['type'] in ('select_blind','skip_blind') and params.get('blind')!=action.get('blind'):continue
        return action
    raise InvalidState(f"Auto-buy action is not advertised as legal by the API: {action}")


class AutoBuyer:
    """No scoring rules: follow Buyer, validate observations, never retry a purchase.

    Acknowledgment is not completion: the offered card must disappear and a
    newly bought consumable must be identified before its use is proposed.
    """
    def __init__(self, *, timeout=30, options=None, on_progress=None):
        self.steps=deque();self.pending=None;self.proposed=None;self.timeout=timeout
        self.rerolls_used=0;self.reroll_spent=0
        self.options=dict(options or {})
        self.on_progress=on_progress
        self.profile_version=None

    def _confirmed(self,snapshot):
        pending=self.pending;step=pending['step'];game=snapshot['state'];kind=step['type']
        if snapshot.get('session_id')!=pending['session_id']:
            raise InvalidState('Auto-buy API session changed during an action; check the shop before restarting')
        if snapshot['action_revision']==pending['revision']:return False
        if kind=='cash_out':return game['phase']!=pending['phase']
        if kind=='select_blind':return game['phase']!='BLIND_SELECT'
        if kind=='skip_blind':
            next_blind=game.get('blind',{}).get('on_deck') if isinstance(game.get('blind'),dict) else None
            return (game['phase'] in PACK_PHASES or game['phase']=='BLIND_SELECT' and
                    next_blind in ('Small','Big','Boss') and next_blind!=step['blind'])
        if kind=='buy_item' and step.get('kind')=='Booster':
            return (game['money']==pending['money_before']-step['cost'] and
                    game['phase'] in PACK_PHASES and bool(game.get('pack',{}).get('cards')))
        if kind in ('choose_pack_item','skip_pack'):
            if game['phase'] in ('SHOP','BLIND_SELECT'):return True
            if game['phase']!=pending['phase']:
                raise InvalidState('Pack phase changed before selection confirmation')
            if kind=='skip_pack':return False
            ids={r['id'] for r in game.get('pack',{}).get('cards',[])}
            return step['id'] not in ids and game.get('pack',{}).get('choices_left')==pending['pack_choices_before']-1
        if game['phase']!='SHOP':raise InvalidState('Auto-buy shop changed before transaction confirmation')
        if kind=='sell_item':
            return (step['id'] not in {r['id'] for r in game.get('jokers',[])} and
                    game['money']==pending['sale_money_after'])
        if kind=='use_consumable':return step['id'] not in {r['id'] for r in game.get('consumables',[])}
        if kind=='reroll_shop':
            ids={r['id'] for r in _reroll_rows(game)}
            if not ids or ids & pending['reroll_ids_before']:return False
            retained={area:[r['id'] for r in game.get('shop',{}).get(area,[])] for area in ('boosters','vouchers','consumables')}
            if retained!=pending['retained_shop_before']:
                raise InvalidState('Reroll changed a retained pack/voucher area unexpectedly')
            if game['money']!=pending['money_before']-step['cost']:
                raise InvalidState('Auto-buy reroll charge differs from the observed price')
            return True
        if kind=='buy_item':
            if step['id'] in {r['id'] for r in _offers(game)}:return False
            # The game attaches the item before its queued cash debit. A new
            # item alone must not authorize planning with the pre-buy wallet.
            if game['money']!=pending['money_before']-step['cost']:return False
            if step.get('kind')=='Joker':
                bought=[r for r in game.get('jokers',[]) if r['id'] not in pending['jokers_before']
                        and r.get('name')==step['name']]
                if len(bought)>1:raise InvalidState('Auto-buy could not uniquely identify the purchased Joker')
                if not bought:return False
            if step.get('use_after_buy'):
                from Buyer.model import canonical_consumable
                bought=[r for r in game.get('consumables',[]) if r['id'] not in pending['consumables_before']
                        and canonical_consumable(r.get('name'))==step['name']]
                if len(bought)>1:raise InvalidState('Auto-buy could not uniquely identify the purchased consumable')
                if not bought:return False
                self.steps.appendleft({'type':'use_consumable','id':bought[0]['id']})
            return True
        raise InvalidState('Unknown auto-buy confirmation step')

    def next_action(self,snapshot,log,history=()):
        """Return a single API action, or None while observing a pending step."""
        if self.pending:
            if not self._confirmed(snapshot):
                if time.monotonic()-self.pending['started']>self.timeout:
                    raise InvalidState('Auto-buy action was acknowledged but its state change was not observed')
                return None
            if self.pending['step']['type']=='reroll_shop':
                self.rerolls_used+=1;self.reroll_spent+=self.pending['step']['cost']
            self.pending=None
        game=snapshot['state'];phase=game['phase']
        from Buyer.profiles import snapshot as strategy_snapshot
        profile=strategy_snapshot(self.options.get('profile'))
        if self.profile_version is not None and profile['hash']!=self.profile_version:
            self.steps.clear()
        self.profile_version=profile['hash']
        if phase!='SHOP':self.rerolls_used=0;self.reroll_spent=0
        if phase in ('ROUND_EVAL','BLIND_SELECT'):
            if self.steps:raise InvalidState('Auto-buy left the shop with an incomplete purchase plan')
            if phase=='ROUND_EVAL':step={'type':'cash_out'}
            else:
                entries=[r for r in snapshot.get('actions_available',[]) if r.get('type')=='select_blind']
                if not entries:raise InvalidState('API did not offer the next Blind selection')
                from Buyer.skips import decide_skip
                report=decide_skip(snapshot,options=self.options,profile=profile)
                log.event('skip_decision',report=report)
                step=report['action']
        elif phase in PACK_PHASES:
            if self.steps:raise InvalidState('Opened a pack with an unfinished direct purchase plan')
            from Buyer.market import analyze_pack
            report=analyze_pack({**snapshot,'buyer':{**snapshot.get('buyer',{}),**self.options}},profile=profile)
            log.event('pack_decision',report=report)
            step=report['action']
        elif phase=='SHOP':
            if not self.steps:
                from Buyer.purchase import analyze_shop
                from Buyer.model import CONSUMABLES, canonical_consumable, RULES
                # A deferred Tarot must also be executable by the existing
                # blind adapter; Hanged Man has an offline model but no C item.
                prepared=deepcopy(snapshot);raw=prepared['state'];excluded=[]
                def supported(row):
                    name=canonical_consumable(row.get('name'));op=RULES['tarot_transforms'].get(name,{})
                    kind=row.get('kind',row.get('set'))
                    if kind=='Booster':
                        from Buyer.market import pack_spec
                        if pack_spec(row)['kind'] in ('Arcana','Spectral') and raw.get('shop_analysis',{}).get('market_schema_version')!=1:
                            excluded.append(row['id']);return False
                    if kind in ('Tarot','Planet') and not CONSUMABLES.get(name,{}).get('pairplay',{}).get('item'):
                        excluded.append(row['id']);return False
                    if row.get('targets') and op.get('op') not in ('cash_double','sell_total'):
                        excluded.append(row['id']);return False
                    return True
                if 'offers' in raw:raw['offers']=[r for r in raw['offers'] if supported(r)]
                else:raw['shop']={area:[r for r in rows if supported(r)] for area,rows in raw.get('shop',{}).items()}
                prepared['buyer']={**prepared.get('buyer',{}),**self.options,'live_execution':True,'rerolls_used':self.rerolls_used,'reroll_spent':self.reroll_spent}
                log.event('buyer_evaluation',renewed_slots=raw.get('shop_analysis',{}).get('generation',{}).get('slots_per_reroll'),
                          observed_offers=sum(len(rows) for rows in raw.get('shop',{}).values()) if 'shop' in raw else len(raw.get('offers',[])))
                started=time.perf_counter()
                report=analyze_shop({**prepared,'history':list(history)},on_progress=self.on_progress,profile=profile)
                log.event('buyer_decision',report=report,execution_excluded_ids=excluded,
                          seconds=time.perf_counter()-started)
                if report.get('status')!='evaluated':
                    raise InvalidState('Auto-buy cannot evaluate this shop: '+report.get('reason',report.get('status','invalid report')))
                plan=report['buylist'][0]
                if report.get('recommended_action')=='reroll_shop' or plan['action']=='save':
                    reroll=report.get('reroll',{})
                    offered=any(r.get('type')=='reroll_shop' for r in snapshot.get('actions_available',[]))
                    step={'type':'reroll_shop','cost':reroll['cost']} if reroll.get('recommended') and offered else {'type':'cash_out'}
                else:
                    ordered=plan.get('execution_steps')
                    if ordered is None:
                        ordered=[{'type':'sell_item','id':i} for i in plan['sell_ids']]+[{'type':'buy_item',**item} for item in plan['items']]
                    for step in ordered:
                        step=dict(step)
                        if step['type']=='buy_item':
                            operation=RULES['tarot_transforms'].get(step['name'],{})
                            hold=profile['policies'].get('inventory',{}).get('hold_consumables',[])
                            step['use_after_buy']=step['name'] not in hold and (
                                step['kind']=='Planet' or operation.get('op') in ('cash_double','sell_total'))
                        self.steps.append(step)
                    if not self.steps:raise InvalidState('Buyer returned an empty purchase plan')
                    step=self.steps[0]
            else:step=self.steps[0]
        else:return None
        if step['type']=='buy_item':
            row=next((r for r in _offers(game) if r['id']==step['id']),None)
            if row is None or row.get('cost',row.get('price'))!=step['cost']:
                raise InvalidState('Auto-buy offer or price changed; the remaining plan was not executed')
        if step['type']=='reroll_shop' and game.get('shop_analysis',{}).get('reroll_cost')!=step['cost']:
            raise InvalidState('Auto-buy reroll price changed before execution')
        action={k:step[k] for k in ('type','id','blind','cards') if k in step}
        self.proposed=step
        return _legal(snapshot,action)

    def sent(self,snapshot):
        """Called only after acknowledgment; next snapshot must confirm mutation."""
        if self.proposed is None or self.pending is not None:raise InvalidState('Auto-buy has no unique pending proposal')
        step=self.proposed
        if self.steps and self.steps[0] is step:self.steps.popleft()
        self.pending={'step':step,'started':time.monotonic(),'revision':snapshot['action_revision'],
            'session_id':snapshot.get('session_id'),'phase':snapshot['state']['phase'],
            'jokers_before':{r['id'] for r in snapshot['state'].get('jokers',[])},
            'consumables_before':{r['id'] for r in snapshot['state'].get('consumables',[])},
            'money_before':snapshot['state']['money'],
            'reroll_ids_before':{r['id'] for r in _reroll_rows(snapshot['state'])},
            'retained_shop_before':{area:[r['id'] for r in snapshot['state'].get('shop',{}).get(area,[])] for area in ('boosters','vouchers','consumables')},
            'pack_choices_before':snapshot['state'].get('pack',{}).get('choices_left')}
        if step['type']=='sell_item':
            row=next(r for r in snapshot['state']['jokers'] if r['id']==step['id'])
            self.pending['sale_money_after']=snapshot['state']['money']+row['sell_value']
        self.proposed=None
