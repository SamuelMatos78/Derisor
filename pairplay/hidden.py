"""Transport public composition/order constraints to native hidden-card inputs.

No action ranking or score formula lives here. Sampling and the fixed-action
comparison run in C. Hidden IDs are used only as action recipients.
"""
from collections import Counter
from pathlib import Path
import json
import math

from Buyer.model import card, SUITS


def _key(row):
    rank=row.get('rank_id');suit=row.get('suit')
    if type(rank) is not int or not 2<=rank<=14 or suit not in SUITS:
        raise ValueError('Public card composition lacks rank/suit')
    properties=row.get('visible_properties') or {}
    if not isinstance(properties,dict):raise ValueError('Invalid visible properties')
    permanent=properties.get('perma_bonus',0)
    if type(permanent) not in (int,float) or not math.isfinite(permanent) or permanent<0 or int(permanent)!=permanent:
        raise ValueError('Invalid public permanent chips')
    permanent=int(permanent)
    edition=row.get('edition_key')
    if isinstance(edition,str):edition=edition.removeprefix('e_')
    return (rank,suit,row.get('enhancement_key'),edition,row.get('seal'),permanent)


def public_belief(snapshot, engine, drs):
    state=snapshot['state'];visibility=state.get('visibility')
    if not isinstance(visibility,dict) or visibility.get('schema_version')!=1:
        raise ValueError('Reload the updated Bridge visibility module for hidden-card decisions')
    full=state.get('shop_analysis',{}).get('full_deck')
    unavailable=visibility.get('known_unavailable')
    if (not isinstance(full,list) or not isinstance(unavailable,list)
            or any(not isinstance(r,dict) for r in full+unavailable)):
        raise ValueError('Public deck and observed-unavailable composition are required')
    counts=Counter();examples={}
    for row in full:
        if 'id' in row:raise ValueError('Public deck composition must not contain instance IDs')
        count=row.get('count',1)
        if type(count) is not int or count<1:raise ValueError('Invalid public card multiplicity')
        key=_key(row);counts[key]+=count;examples[key]=row
    hidden=[r for r in state['hand'] if r.get('face_down') or r.get('hidden')]
    visible=[r for r in state['hand'] if not r.get('face_down') and not r.get('hidden')]
    # Subtract only facts actually observed face up. Never correlate a back's
    # instance ID with a previous identity or an area-specific deck list.
    for group,anonymous in ((unavailable,True),(visible,False)):
        for row in group:
            if anonymous and 'id' in row:raise ValueError('Known-unavailable composition must be anonymous')
            count=row.get('count',1) if anonymous else 1
            if type(count) is not int or count<1:raise ValueError('Invalid observed card multiplicity')
            counts[_key(row)]-=count
    if any(n<0 for n in counts.values()):raise ValueError('Observed cards contradict the public deck composition')
    pool_size=sum(counts.values());outside=pool_size-len(hidden)-state['deck_count']
    if outside<0 or outside>state.get('discard_count',0)+state.get('play_count',0):
        raise ValueError('Unseen-area counts contradict the public card composition')
    order=visibility.get('ordering') or {}
    if not isinstance(order,dict) or type(order.get('verified',False)) is not bool:
        raise ValueError('Invalid verified-order metadata')
    mode='none'
    if order.get('verified'):
        if order.get('mode') not in ('rank','suit') or order.get('ids')!=[r['id'] for r in state['hand']]:
            raise ValueError('Verified public hand order is stale or invalid')
        mode=order['mode']
        # Older Lua certified IDs only. A public transformation can change
        # get_nominal while retaining IDs; reject that stale constraint,
        # rather than inventing hidden identities to satisfy it.
        previous=None
        for row in state['hand']:
            if row.get('face_down') or row.get('hidden'):continue
            rank=row['rank_id'];suit={0:3,1:2,2:1,3:4}[SUITS[row['suit']]]
            value=11.4 if rank==14 else 10+(rank-10)*.1 if rank>10 else rank
            factor=-1000 if row.get('enhancement_key')=='m_stone' else 1000 if mode=='suit' else 1
            value+=suit*.01*factor
            if previous is not None and value>previous+1e-10:
                mode='none';break
            previous=value
    contexts=visibility.get('hidden_constraints') or []
    if not isinstance(contexts,list) or any(not isinstance(r,dict) or type(r.get('face_only')) is not bool for r in contexts):
        raise ValueError('Invalid public visibility constraints')
    by_id={r.get('id'):r for r in contexts if isinstance(r,dict)}
    face_only=bool(hidden) and all(by_id.get(r['id'],{}).get('face_only') is True for r in hidden)
    settings=json.loads((Path(engine)/'human_data/visibility/rules.json').read_text())
    options=settings['computation']
    pool=[]
    for i,(key,count) in enumerate(sorted(counts.items(),key=lambda p:repr(p[0]))):
        if count:
            row=examples[key]
            pool.append(drs.PublicIdentity(card(row,'public-type-'+str(i)),count,
                                           row['rank_id'],SUITS[row['suit']]))
    origins=[drs.SortOrigin(i,row['rank_id'],SUITS[row['suit']]) for i,row in enumerate(state['hand'])
             if not row.get('face_down') and not row.get('hidden')]
    belief=drs.HiddenBelief(pool=pool,sort_mode=mode,face_only=face_only,visible_origins=origins,**options)
    return belief,{'public_pool_count':pool_size,'unseen_unavailable_count':outside,
                   'ordering':mode,'ordering_invalidated_by_visible_facts':bool(order.get('verified') and mode=='none'),'all_backs_known_to_be_faces':face_only,
                   'hidden_identities_read':False,'pool_source':'full public composition minus face-up observations'}


def flip_probabilities(snapshot,belief,engine):
    """Public draw-rule probabilities, distinct from identity posteriors."""
    state=snapshot['state'];blind=state['blind'];name=blind['name']
    if blind.get('disabled'):return {'after_play':0,'after_discard':0,'source':'disabled blind'}
    if name=='The House':return {'after_play':0,'after_discard':0,'initial_deal':1,
                                 'source':'first deal while hands_played=0 and discards_used=0'}
    if name=='The Fish':return {'after_play':1,'after_discard':0,'source':'press_play sets prepped; drawn_to_hand clears it'}
    if name=='The Wheel':
        normal=state['visibility'].get('normal_probability')
        if type(normal) not in (int,float) or not math.isfinite(normal) or normal<0:
            raise ValueError('The Wheel requires the observed normal probability multiplier')
        rules=json.loads((Path(engine)/'human_data/visibility/rules.json').read_text())
        denominator=rules['blinds']['The Wheel']['denominator']
        if type(denominator) not in (int,float) or not math.isfinite(denominator) or denominator<=0:
            raise ValueError('Invalid configured Wheel denominator')
        p=min(1,normal/denominator)
        return {'after_play':p,'after_discard':p,'source':'observed normal_probability / 7'}
    if name=='The Mark':
        pareidolia=any(r.get('name')=='Pareidolia' and not r.get('debuffed') for r in state.get('jokers',[]))
        if pareidolia:return {'after_play':1,'after_discard':1,'source':'Pareidolia makes every card a face'}
        # Before any unavailable backs exist, their total face count is fixed:
        # Mark backs are faces. With ambiguous older contexts, report no exact
        # numerical next-draw estimate instead of inventing an identity.
        h=sum(bool(r.get('face_down') or r.get('hidden')) for r in state['hand'])
        unseen=sum(r.count for r in belief.pool)-h-state['deck_count']
        face_count=sum(r.count for r in belief.pool if r.card.enchant!='ENCHANT_STONE' and 11<=r.front_level<=13)
        if not belief.face_only or unseen:
            return {'after_play':None,'after_discard':None,'source':'face-only rule; unavailable origins remain ambiguous'}
        denominator=sum(r.count for r in belief.pool)-h
        p=(face_count-h)/denominator if denominator else 0
        return {'after_play':p,'after_discard':p,'source':'public face-only composition conditional on current backs'}
    raise ValueError('No verified face-down rule for '+str(name))

