"""Cash-option ordering for already funded observed purchases and Arcana packs."""
from copy import deepcopy
from functools import lru_cache
from math import isclose
from .model import RULES,Unsupported


def cash_option(config,pack,money_after_payment):
    """Exact grouped integration in the public pack generator.

    Noncash names with identical category/probability are exchangeable for
    this cash-only question. No pack identity, seed or score is inspected.
    """
    from .market import generation,_options,pack_spec
    spec=pack_spec(pack)
    if spec['kind']!='Arcana':return {'expected_cash_option':0,'cash_reveal_probability':0,'states':0}
    source=generation(config);choices=spec['choose'];slots=spec['size']
    sell_total=sum(r.get('sell_value',0) for r in config['jokers']);calls=0
    @lru_cache(maxsize=1024)
    def visit(slot,excluded,found):
        nonlocal calls
        calls+=1
        if slot==slots:
            # At most two different vanilla cash Tarots; evaluate both orders
            # when a Mega pack allows both. Cash is a choice, not a promise.
            gains=[]
            for name in found:
                op=RULES['tarot_transforms'][name]
                gain=min(op['cap'],max(0,money_after_payment)) if op['op']=='cash_double' else min(op['cap'],sell_total)
                gains.append((name,gain))
            best=max([0]+[g for _,g in gains])
            if choices>1 and len(gains)>1:
                for first_index,(first,gain) in enumerate(gains):
                    for second_index,(second,_) in enumerate(gains):
                        if first_index==second_index:continue
                        op=RULES['tarot_transforms'][second]
                        next_gain=min(op['cap'],max(0,money_after_payment+gain)) if op['op']=='cash_double' else min(op['cap'],sell_total)
                        best=max(best,gain+next_gain)
            return best,float(bool(gains))
        options=_options(config,source,list(excluded),pack_kind=spec['kind'],slot=slot)
        names={}
        for row,p in options:
            if row is not None:names[row['name']]=(row.get('kind'),names.get(row['name'],('',0))[1]+p)
        groups={}
        for name,(kind,p) in names.items():
            op=RULES['tarot_transforms'].get(name,{})
            cash=op.get('op') in ('cash_double','sell_total')
            key=('cash',name) if cash else ('other',kind,round(p,14))
            groups.setdefault(key,[]).append((name,p))
        expected=probability=0.0
        for key,rows in groups.items():
            name=sorted(rows)[0][0];weight=sum(p for _,p in rows)
            next_found=tuple(sorted((*found,name))) if key[0]=='cash' else found
            answer=visit(slot+1,tuple(sorted((*excluded,name))),next_found)
            expected+=weight*answer[0];probability+=weight*answer[1]
        return expected,probability
    expected,probability=visit(0,(),())
    return {'expected_cash_option':expected,'cash_reveal_probability':probability,'states':calls,
            'scope':'exact exchangeable-category integration of public pack generator; maximum usable cash choice, not guaranteed refund'}
