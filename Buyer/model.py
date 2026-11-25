"""Public-data normalization and explicit counterfactual configuration edits.

Numeric game effects are marshalled to the native scorer. This module does
not implement the order of scoring or a competing poker evaluator.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import asdict, replace
import json
import math
from pathlib import Path

import derrisor as d
from pairplay.catalog import _jocker_fields
from .history import configuration_version, scoring_version

ROOT=Path(__file__).resolve().parents[1]
RULES=json.loads((ROOT/"human_data/buyer/rules.json").read_text())
JOKERS={r["name"]:r for r in json.loads((ROOT/"human_data/jokers/jokers.json").read_text())}
CONSUMABLES={r["name"]:dict(r,category=category) for category,rows in
             json.loads((ROOT/"human_data/consumables/consumables.json").read_text()).items() for r in rows}
HANDS={"High Card":"HIGH_CARD","Pair":"PAIR","Two Pair":"TWO_PAIR","Three of a Kind":"THREE_OF_A_KIND",
       "Straight":"STRAIGHT","Flush":"FLUSH","Full House":"FULL_HOUSE","Four of a Kind":"FOUR_OF_A_KIND",
       "Straight Flush":"STRAIGHT_FLUSH","Royal Flush":"ROYAL_FLUSH","Five of a Kind":"FIVE_OF_A_KIND",
       "Flush House":"FLUSH_HOUSE","Flush Five":"FLUSH_FIVE"}
SUITS={"Hearts":0,"Clubs":1,"Diamonds":2,"Spades":3}
ENCHANT={"m_bonus":"ENCHANT_BONUS","m_mult":"ENCHANT_MULT","m_wild":"ENCHANT_WILD",
         "m_glass":"ENCHANT_GLASS","m_steel":"ENCHANT_STEEL","m_stone":"ENCHANT_STONE",
         "m_gold":"ENCHANT_GOLD","m_lucky":"ENCHANT_LUCKY"}
EDIT={"foil":"EDIT_FOIL","holo":"EDIT_HOLOGRAPHIC","polychrome":"EDIT_POLYCHROME"}
SEALS={name:"SEAL_"+name.upper() for name in ("Red","Gold","Blue","Purple")}


class Unsupported(ValueError):
    pass


def number(value,label,*,integer=False,minimum=None):
    if type(value) not in ((int,) if integer else (int,float)) or not math.isfinite(value):
        raise ValueError(f"{label} must be a finite {'integer' if integer else 'number'}")
    if minimum is not None and value<minimum:raise ValueError(f"{label} is below {minimum}")
    return value


def canonical_consumable(name):
    if name in CONSUMABLES:return name
    options=[n for n in CONSUMABLES if n.removeprefix("The ")==str(name).removeprefix("The ")]
    return options[0] if len(options)==1 else name


def card(row,identity):
    if isinstance(row,d.Card):return replace(row,id=identity)
    if row.get("face_down") or row.get("hidden"):raise Unsupported("hidden card identity is unavailable")
    if "level" in row:
        fields={k:v for k,v in row.items() if k in d.Card.__dataclass_fields__};fields["id"]=identity
        return d.Card(**fields)
    rank=number(row.get("rank_id"),"rank_id",integer=True,minimum=2)
    if rank>14:raise ValueError("rank_id exceeds Ace")
    suit=SUITS.get(row.get("suit"))
    if suit is None:raise Unsupported("missing public suit")
    key=row.get("enhancement_key");enchant=ENCHANT.get(key,"ENCHANT_NONE")
    if key and key not in ENCHANT:raise Unsupported(f"unknown enhancement {key}")
    raw_edition=row.get("edition_key")
    key=raw_edition.removeprefix("e_") if isinstance(raw_edition,str) else None
    if raw_edition and key not in EDIT:raise Unsupported(f"unknown playing-card edition {raw_edition}")
    seal=row.get("seal")
    if seal and seal not in SEALS:raise Unsupported(f"unknown seal {seal}")
    permanent=number(row.get("visible_properties",{}).get("perma_bonus",0),"permanent chips",integer=True,minimum=0)
    nominal=number(row.get("nominal_chips",11 if rank==14 else min(rank,10)),"nominal chips",integer=True,minimum=0)
    return d.Card(identity,rank,permanent if enchant=="ENCHANT_STONE" else nominal+permanent,
                  suit,enchant,EDIT.get(key,"EDIT_NONE"),SEALS.get(seal,"SEAL_NONE"),
                  bool(row.get("royal")),False,bool(row.get("debuffed")))


def expand_deck(rows,*,prefix="deck"):
    if not isinstance(rows,list):raise Unsupported("full public deck composition is missing")
    result=[]
    for row in rows:
        count=1 if isinstance(row,d.Card) else number(row.get("count",1),"card count",integer=True,minimum=1)
        if count>1024 or len(result)+count>1024:raise ValueError("deck exceeds supported analysis budget")
        for _ in range(count):
            identity=(row.id if isinstance(row,d.Card) else row.get("id")) if count==1 else None
            result.append(card(row,str(identity) if identity is not None else f"{prefix}-{len(result)}"))
    if not result:raise Unsupported("empty deck")
    if len({c.id for c in result})!=len(result):raise ValueError("duplicate public deck identity")
    return result


def is_negative(row):
    return str(row.get("edition_key","")).removeprefix("e_")=="negative"


def hand_shift(row):
    return 0 if row.get("debuffed") else RULES["hand_size"].get(row.get("name"),0)


def shift_round_resources(config,row,direction):
    if row.get('debuffed'):return
    resources=RULES.get('round_resources',{}).get(row.get('name'),{})
    if not resources:return
    config['analysis']=dict(config['analysis'])
    future=dict(config['analysis'].get('next_blind',{}));config['analysis']['next_blind']=future
    for key,delta in resources.items():
        config[key]+=direction*delta
        base='base_'+key
        if base in future:future[base]+=direction*delta
    if config['hands']<1 or config['discards']<0:raise Unsupported('Joker change leaves invalid round resources')


def _path(properties,path):
    for key in path:properties=properties.get(key) if isinstance(properties,dict) else None
    return properties


def joker(row,deck,context,*,fresh=False):
    """Build current native Joker fields from explicit rules and observed values."""
    identity=str(row.get("id",row.get("name","joker")))
    if row.get("debuffed") or row.get("_expired"):
        return d.Jocker(identity,sell_value=int(row.get("sell_value",0)),eternal=bool(row.get("eternal")))
    if isinstance(row.get("engine"),d.Jocker):fields=asdict(row["engine"])
    elif isinstance(row.get("engine"),dict):
        fields=_jocker_fields(row["engine"])
    else:
        name=row.get("name");entry=JOKERS.get(name,{})
        if name in RULES["unsupported_reasons"]:raise Unsupported(name+": "+RULES["unsupported_reasons"][name])
        metadata=entry.get("pairplay",{});spec=metadata.get("jocker")
        profile=RULES["joker_profiles"].get(name,{})
        if not isinstance(spec,dict) and "fields" not in profile:
            raise Unsupported(f"{name}: no verified native scoring model")
        fields=_jocker_fields(spec if isinstance(spec,dict) else profile["fields"])
        if fresh:fields.update(RULES.get("fresh_values",{}).get(name,{}))
        if "phase" in context:
            for key,value in metadata.get("api_required_state",{}).items():
                if context.get(key)!=value:raise Unsupported(f"{name} requires observed {key}={value}")
        properties=row.get("visible_properties",{})
        if name=="Throwback" and _path(properties,["x_mult"]) is None:
            skips=context.get('skips',context.get('skip_context',{}).get('skips'))
            if not fresh or skips is None:raise Unsupported("Throwback requires its observed current xMult or the public skip count for a fresh offer")
            fields['xmult']=1+number(skips,'public skips',integer=True,minimum=0)*profile['events']['skips']['delta']
        for field,path in {**metadata.get("api_fields",{}),**profile.get("api_fields",{})}.items():
            value=_path(properties,path)
            if value is None and fresh:continue
            fields[field]=number(value,f"{name}.{field}",minimum=0)
        if "deck_scaling" in profile:
            rule=profile["deck_scaling"];n=sum(c.enchant==rule["enchant"] for c in deck)
            fields[rule["field"]]=rule["base"]+rule["amount"]*n
        if "enhanced_threshold" in profile:
            rule=profile["enhanced_threshold"]
            fields["xmult"]=rule["xmult"] if sum(c.enchant!="ENCHANT_NONE" for c in deck)>=rule["count"] else 1
        if name=="Joker Stencil":fields["xmult"]=0  # derive counterfactual slot count natively
        if fields.get("effect")=="JOCKER_TAROT_MULT" and "tarot_usage" not in context:
            raise Unsupported("Fortune Teller requires a known run Tarot total")
    fields.pop("id",None)
    fields.update(row.get("_values",{}))
    edition=str(row.get("edition_key","")).removeprefix("e_")
    if edition and edition not in EDIT and edition!="negative":raise Unsupported("unsupported Joker edition")
    fields.update(id=identity,sell_value=number(row.get("_values",{}).get("sell_value",row.get("sell_value",0)),"sale value",integer=True,minimum=0),eternal=bool(row.get("eternal")),
                  edit=EDIT.get(edition,fields.get("edit","EDIT_NONE")))
    return d.Jocker(**fields)


def bridge_joker_fields(row,state):
    """Transport-only fallback for newly modelled observed Joker properties."""
    profile=RULES["joker_profiles"].get(row.get("name"))
    if not profile:return None
    rows=state.get("shop_analysis",{}).get("full_deck")
    if rows is None and (profile.get("deck_scaling") or profile.get("enhanced_threshold")):
        raise Unsupported("this Joker requires the updated public full-deck composition")
    deck=expand_deck(rows) if rows else []
    return {k:v for k,v in asdict(joker(row,deck,state)).items() if k!="id"}


def normalize(value, *, profile=None):
    """Accept the verified Bridge envelope or an explicit normalized Buyer state."""
    if not isinstance(value,dict):raise ValueError("state must be an object")
    raw=deepcopy(value.get("state",value))
    options=dict(raw.get("buyer",{}));options.update(value.get("buyer",{}))
    from .profiles import snapshot
    if profile is None:
        profile=snapshot(options.get('profile'))
    options={**profile['policies'].get('evaluation',{}),**options}
    options.setdefault('allow_discard',profile['policies'].get('hand_play',{}).get('allow_discard',True))
    if 'reinvest_surplus' in profile['policies'].get('shop',{}):
        options.setdefault('reinvest_surplus',profile['policies']['shop']['reinvest_surplus'])
    if options.get('risk_profile')=='aggressive':options.setdefault('max_pairs',8)
    for name,low,high in (("samples",1,4096),("formation_samples",1,4096),("max_rounds",1,24),
                          ("max_offers",1,128),("max_pairs",0,128),("max_native_calls",1,200000),
                          ("exact_limit",0,100000),("max_reorders",1,128),("max_rerolls_per_shop",0,32),
                          ("rerolls_used",0,100000),("reroll_spent",0,1000000),
                          ("offer_samples",1,4096),("offer_exact_limit",0,100000),
                          ("max_market_native_calls",1,1000000),("response_samples",1,4096)):
        if name in options:
            v=number(options[name],name,integer=True,minimum=low)
            if v>high:raise ValueError(f"{name} exceeds {high}")
    if options.get('model','graph-v3') not in ('legacy','connections-v2','graph-v3'):raise ValueError('unknown Buyer model')
    for field in ('live_execution','response_portfolio','response_cache','connection_priority','verify_native','batch_transport','selection_suppression','response_surface'):
        if field in options and type(options[field]) is not bool:raise ValueError(field+' must be boolean')
    if options.get('skip_policy','enabled') not in ('enabled','disabled'):raise ValueError('unknown Skip policy')
    if not 0<number(options.get("gamma",1),"gamma")<=1:raise ValueError("gamma must lie in (0,1]")
    if not 0<number(options.get("confidence_alpha",.05),"confidence_alpha")<1:raise ValueError("confidence_alpha must lie in (0,1)")
    if "reinvest_surplus" in options and type(options["reinvest_surplus"]) is not bool:
        raise ValueError("reinvest_surplus must be boolean")
    analysis=raw.get("shop_analysis",{})
    deck=expand_deck(raw.get("full_deck",analysis.get("full_deck")))
    owned=deepcopy(raw.get("jokers",[]))
    if not isinstance(owned,list):raise ValueError("jokers must be a list")
    for i,row in enumerate(owned):
        for field in ("eternal","rental","perishable","debuffed"):
            if field in row and type(row[field]) is not bool:raise ValueError(f"{field} must be boolean")
        row.setdefault("id",f"owned-{i}")
        row["_fresh"]=False
    if len({r['id'] for r in owned})!=len(owned):raise ValueError("duplicate owned Joker identity")
    money=number(raw.get("money"),"money",integer=True)
    cap=number(raw.get("jokers_capacity",raw.get("joker_limit",5)),"joker capacity",integer=True,minimum=0)
    if len(owned)>cap:raise Unsupported("owned Joker count exceeds observed capacity")
    hand_size=number(raw.get("hand_limit",8),"hand limit",integer=True,minimum=1)
    if hand_size>16:raise Unsupported("hand sizes above sixteen exceed native formation budget")
    levels={HANDS.get(k,k):v for k,v in raw.get("poker_hand_levels",raw.get("poker_hands",{})).items()}
    for level in levels.values():number(level,"hand level",integer=True,minimum=1)
    offers=raw.get("offers")
    if offers is None:
        offers=[]
        for area,rows in raw.get("shop",{}).items():
            for source in rows:
                row=deepcopy(source);row.setdefault("shop_area",area);offers.append(row)
    else:offers=deepcopy(offers)
    for i,row in enumerate(offers):
        for field in ("eternal","rental","perishable","debuffed"):
            if field in row and type(row[field]) is not bool:raise ValueError(f"{field} must be boolean")
        row.setdefault("id",f"offer-{i}")
        name=canonical_consumable(row.get("name"))
        row["name"]=name
        row["_fresh"]=True
        row["cost"]=number(row.get("cost",row.get("price")),"observed purchase price",integer=True,minimum=0)
        row["kind"]=row.get("kind",row.get("set"))
        if not row["kind"]:
            row["kind"]="Joker" if name in JOKERS or row.get("engine") else CONSUMABLES.get(name,{}).get("type")
    if len({r['id'] for r in offers})!=len(offers):raise ValueError("duplicate offer identity")
    ante=number(raw.get("ante",1),"ante",integer=True,minimum=1)
    economy=deepcopy(raw.get("economy",analysis.get("economy",{})))
    next_blind=raw.get("next_blind",analysis.get("next_blind",{}))
    target=options.get("target_blind_score",next_blind.get("score"))
    if target is None:
        target=raw.get("target_score") or raw.get("blind",{}).get("target_score")
    if target is None or target<=0:raise Unsupported("next public Blind score or explicit target is required")
    number(target,"target score",minimum=0)
    hands=number(options.get("hands_per_round",next_blind.get("hands",raw.get("hands_left",4))),
                 "hands per round",integer=True,minimum=1)
    discards=number(next_blind.get("discards",raw.get("discards_left",3)),"discards",integer=True,minimum=0)
    output={"money":money,"jokers":owned,"joker_limit":cap,"deck":deck,"levels":levels,
            "hand_size":hand_size,"hands":hands,"discards":discards,"offers":offers,
            "ante":ante,"target":target,"next_kind":next_blind.get("kind","unknown"),
            "economy":economy,"options":options,"raw":raw,"analysis":analysis,
            "tarot_usage":number(raw.get("tarot_usage",0),"Tarot count",integer=True,minimum=0),
            "cash_floor":number(raw.get("bankruptcy_floor",analysis.get("bankruptcy_floor",
                -20*sum(r.get("name")=="Credit Card" and not r.get("debuffed") for r in owned))),"cash floor",integer=True),
            "transform":None,"planets_used":0,"cards_added":0,"cards_sold":0,
            "rental_count":sum(bool(r.get("rental")) for r in owned)}
    from .policies import load
    output['_runtime']=load(options.get('strategy'),risk_profile=options.get('risk_profile'),profile=profile)
    output['_profile']={key:profile[key] for key in ('name','revision','hash')}
    from .graph import validate_editor_data
    output['_graph_edits']=validate_editor_data(profile['graph_edits'])
    output['_skip_data']=profile['skips']
    output["version"]=scoring_version(raw)
    return output


def evolve(config,event,amount=1):
    """Apply a declared persistent event to copied Joker parameters, in units/events."""
    if amount==0:return
    for row in config["jokers"]:
        if row.get("_expired") or row.get("debuffed"):continue
        profile=RULES["joker_profiles"].get(row.get("name"),{})
        if config['options'].get('model','graph-v3')=='graph-v3':
            from .graph import event_rules
            rules=event_rules(row.get('name'))
            if rules is None:raise Unsupported('compiled Buyer graph unavailable; run make buyer-graph all')
        else:rules={**RULES["events"].get(row.get("name"),{}),**profile.get("events",{})}
        rule=rules.get(event)
        if not rule:continue
        current=joker(row,config["deck"],config["raw"],fresh=row.get("_fresh",False))
        field=rule["field"];value=getattr(current,field)+rule["delta"]*amount
        if "destroy_at" in rule and value<=rule["destroy_at"]:row["_expired"]=True
        row.setdefault("_values",{})[field]=max(0,value)


def transform(deck,operation,targets):
    """Pure public-card edit; caller must supply legal currently editable IDs."""
    result=list(deck);index={c.id:i for i,c in enumerate(deck)}
    if len(set(targets))!=len(targets) or any(i not in index for i in targets):raise ValueError("invalid transform targets")
    op=operation["op"]
    if len(targets)>operation.get("count",len(targets)):raise ValueError("too many Tarot targets")
    if op=="destroy":return [c for c in result if c.id not in targets]
    if op=="copy":
        if len(targets)!=2:raise ValueError("Death requires source and destination")
        result[index[targets[1]]]=replace(result[index[targets[0]]],id=targets[1]);return result
    for identity in targets:
        i=index[identity];c=result[i]
        if op=="enhance":
            value=operation["value"]
            nominal=11 if c.level==14 else min(c.level,10)
            chips=c.chips-nominal if value=="ENCHANT_STONE" and c.enchant!="ENCHANT_STONE" else c.chips
            if c.enchant=="ENCHANT_STONE" and value!="ENCHANT_STONE":chips+=nominal
            result[i]=replace(c,enchant=value,chips=chips)
        elif op=="suit":result[i]=replace(c,nipe=operation["value"])
        elif op=="rank_increment":
            level=2 if c.level==14 else c.level+1
            chips=c.chips+(11 if level==14 else min(level,10))-(11 if c.level==14 else min(c.level,10))
            result[i]=replace(c,level=level,chips=c.chips if c.enchant=="ENCHANT_STONE" else chips)
        else:raise Unsupported(f"unmodelled card transformation {op}")
    return result


def copy_config(config):
    """Copy mutable planning fields; share read-only public observations.

    Cards are replaced, not edited in place. Each branch owns Joker counters,
    levels, cash/economy and deferred transforms. The raw dictionary itself is
    copied because pack edits replace its editable-card fields.
    """
    out=dict(config)
    for key in ('jokers','transform','transform_queue'):
        if key in config:out[key]=deepcopy(config[key])
    for key in ('deck','offers'):
        if key in config:out[key]=list(config[key])
    for key in ('raw','economy','levels','prices_paid'):
        if key in config:out[key]=dict(config[key])
    return out


def candidate(config,offer,*,sell=None):
    """Apply one purchase to a deep copy, accounting for sale, slots and cash."""
    out=copy_config(config);row=deepcopy(offer);row["_fresh"]=True;price=row["cost"]
    if out["economy"].get("inflation"):
        raise Unsupported("inflation reprices Joker resale values; this counterfactual price model is not implemented")
    if sell is not None:
        old=next((r for r in out["jokers"] if r["id"]==sell),None)
        if old is None or old.get("eternal"):raise Unsupported("illegal Joker sale")
        out["money"]+=number(old.get("sell_value"),"sale value",integer=True,minimum=0)
        out["jokers"].remove(old)
        out["hand_size"]-=hand_shift(old)
        shift_round_resources(out,old,-1)
        if old.get("name")=="Credit Card" and not old.get("debuffed"):out["cash_floor"]+=20
        if is_negative(old):out["joker_limit"]-=1
        evolve(out,"cards_sold");out["cards_sold"]+=1
    if row.get("kind")=="Planet" and any(r.get("name")=="Astronomer" and not r.get("debuffed") for r in out["jokers"]):
        price=0
    if out["money"]-price<out["cash_floor"]:raise Unsupported("unaffordable")
    out["money"]-=price
    out.setdefault("prices_paid",{})[row["id"]]=price
    kind=row.get("kind")
    from .policies import current
    hold=current(config).get('inventory',{}).get('hold_consumables',[])
    if kind in ('Planet','Tarot','Spectral') and row['name'] in hold and not row.get('_pack_use'):
        if row.get('_buy_and_use') or row.get('_held_use'):
            raise Unsupported('configured to hold this consumable')
        raw=out['raw']
        held=raw.get('consumables',[])
        if len(held)>=raw.get('consumable_limit',2):
            raise Unsupported('no slot to hold consumable')
        out['raw']={**raw,'consumables':[*held,row]}
        return out
    if kind=="Joker":
        if is_negative(row):out["joker_limit"]+=1
        if len(out["jokers"])+1>out["joker_limit"]:raise Unsupported("no legal Joker slot")
        old_shift=sum(hand_shift(r) for r in out["jokers"])
        out["jokers"].append(row)
        shift_round_resources(out,row,1)
        new_shift=sum(hand_shift(r) for r in out["jokers"])
        out["hand_size"]+=new_shift-old_shift
        if not 1<=out["hand_size"]<=16:raise Unsupported("unsupported resulting hand size")
        joker(row,out["deck"],out["raw"],fresh=True)
        if row.get("name")=="Credit Card" and not row.get("debuffed"):out["cash_floor"]-=20
    elif kind=="Planet":
        if not row.get("_pack_use") and len(config["raw"].get("consumables",[]))>=config["raw"].get("consumable_limit",2):
            raise Unsupported("no temporary consumable slot for Planet purchase")
        spec=CONSUMABLES.get(row["name"],{}).get("pairplay",{}).get("item")
        if not spec or spec["effect"]!="ITEM_PLANET":raise Unsupported("unknown Planet")
        hand=spec["hand"];out["levels"][hand]=out["levels"].get(hand,1)+1
        if hand=="STRAIGHT_FLUSH":out["levels"]["ROYAL_FLUSH"]=out["levels"][hand]
        evolve(out,"planets_used");out["planets_used"]+=1
    elif kind=="Tarot":
        if config['options'].get('live_execution') and not row.get('_pack_use') and not CONSUMABLES.get(row['name'],{}).get('pairplay',{}).get('item'):
            raise Unsupported('Tarot is not executable by the live native player')
        if not row.get("_pack_use") and (len(config["raw"].get("consumables",[]))+int(bool(config.get("transform")))+len(config.get("transform_queue",[]))
                >=config["raw"].get("consumable_limit",2)):
            raise Unsupported("no consumable slot for Tarot purchase")
        operation=RULES["tarot_transforms"].get(row["name"])
        if operation is None:raise Unsupported("Tarot generation/random outcomes not yet valued")
        deferred=False
        if operation["op"]=="cash_double":out["money"]+=min(operation["cap"],max(0,out["money"]))
        elif operation["op"]=="sell_total":out["money"]+=min(operation["cap"],sum(r.get("sell_value",0) for r in out["jokers"]))
        elif row.get("targets"):
            editable=set(config["raw"].get("editable_card_ids",[]))
            if not set(row["targets"])<=editable:raise Unsupported("Tarot targets are not publicly editable now")
            removed=sum(c.id in row["targets"] and c.enchant=="ENCHANT_GLASS" for c in out["deck"]) if operation["op"]=="destroy" else 0
            out["deck"]=transform(out["deck"],operation,row["targets"])
            evolve(out,"glass_destroyed",removed)
        else:
            pending={"operation":operation,"name":row["name"]}
            if out.get('transform'):out.setdefault('transform_queue',[]).append(pending)
            else:out['transform']=pending
            deferred=True
        if not deferred:out["tarot_usage"]+=1
    elif kind=="Spectral" and row.get("_pack_use"):
        from .market import DATA
        operation=DATA['pack_direct_effects'].get(row['name'])
        if operation is None:raise Unsupported('Spectral effect is not represented by the native projection')
        if operation['op']=='all_planets':
            for hand in set(HANDS.values()):out['levels'][hand]=out['levels'].get(hand,1)+operation['levels']
        elif operation['op']=='seal':
            targets=set(row.get('targets',[]))
            if not targets or not targets<=set(config['raw'].get('editable_card_ids',[])):
                raise Unsupported('Spectral targets must be visible pack-hand cards')
            out['deck']=[replace(c,seal=operation['value']) if c.id in targets else c for c in out['deck']]
        else:raise Unsupported('Spectral operation is not supported')
    elif kind in ("Default","Enhanced","Playing Card"):
        out["deck"].append(card(row,f"bought-{row['id']}"));evolve(out,"cards_added");out["cards_added"]+=1
    elif kind=="Voucher" and row["name"] in ("Grabber","Nacho Tong","Paint Brush","Palette"):
        owned_vouchers={r.get('name') if isinstance(r,dict) else r for r in config['raw'].get('vouchers',[])}
        if row['name'] in owned_vouchers:raise Unsupported('Voucher already redeemed')
        if row['name'] in ('Grabber','Nacho Tong'):
            out['hands']+=1
            future=dict(out['analysis'].get('next_blind',{}))
            if 'base_hands' in future:future['base_hands']+=1
            out['analysis']=dict(out['analysis'],next_blind=future)
        else:
            out['hand_size']+=1
            if out['hand_size']>16:raise Unsupported('unsupported resulting hand size')
    elif kind=="Voucher" and row["name"] in ("Seed Money","Money Tree"):
        out["economy"]["interest_cap"]=50 if row["name"]=="Seed Money" else 100
    else:raise Unsupported("purchase type has no verified marginal model")
    if row.get('_pack_use') and 'editable_hand_cards' in out['raw']:
        mapping={c.id:c for c in out['deck']}
        out['raw']['editable_hand_cards']=[mapping[c.id] for c in out['raw']['editable_hand_cards'] if c.id in mapping]
        out['raw']['editable_card_ids']=[c.id for c in out['raw']['editable_hand_cards']]
    out["rental_count"]=sum(bool(r.get("rental")) for r in out["jokers"])
    return out
