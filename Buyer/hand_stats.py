"""Finite-population rank/suit laws; no draw order, game seed or future states."""
from functools import lru_cache
from math import comb,factorial
import derrisor as d

TYPES=('HIGH_CARD','PAIR','TWO_PAIR','THREE_OF_A_KIND','FULL_HOUSE','FOUR_OF_A_KIND','FIVE_OF_A_KIND')

@lru_cache(maxsize=256)
def _rank_law(counts,added,weights,draws,base_values):
    n=sum(counts);draws=min(draws,n+added);den=comb(n+added,draws)
    # Coefficients: product C(old_rank,k) * p_rank**l/l!.
    mass={(0,0,0,False,False,False):1.0}
    for rank,population in enumerate(counts):
        probability=weights[rank];next_mass={}
        for (old,new,pairs,triple,quad,five),value in mass.items():
            for k in range(min(population,draws-old-new)+1):
                for l in range(min(added-new,draws-old-new-k)+1):
                    if l and not probability:continue
                    count=k+l if rank else 0
                    key=(old+k,new+l,min(2,pairs+(count>=2)),triple or count>=3,quad or count>=4,five or count>=5)
                    next_mass[key]=next_mass.get(key,0)+value*comb(population,k)*probability**l/factorial(l)
        mass=next_mass
    result=dict.fromkeys(TYPES[1:],0.0);mean=total=0.0;patterns={}
    for (old,new,pairs,triple,quad,five),coefficient in mass.items():
        if old+new!=draws:continue
        probability=coefficient*factorial(added)/factorial(added-new)/den
        available=(True,pairs>=1,pairs>=2,triple,pairs>=2 and triple,quad,five)
        mask=sum(1<<i for i,present in enumerate(available) if present)
        patterns[mask]=patterns.get(mask,0)+probability
        mean+=probability*max(value for value,present in zip(base_values,available) if present);total+=probability
        for name,present in zip(TYPES[1:],available[1:]):
            if present:result[name]+=probability
    result.update(rank_native_base_moment=mean,mass=total,rank_patterns=tuple(sorted(patterns.items())))
    return result


def rank_selection(patterns,values):
    """Disjoint best-rank capability law, retaining overlapping availability.

    Values are declared scoring potentials. No independence assumption is
    needed: every rank-occupancy atom contributes to exactly one winner.
    """
    result=dict.fromkeys(TYPES,0.0)
    for mask,p in patterns:
        winner=max((h for i,h in enumerate(TYPES) if mask&(1<<i)),key=lambda h:values[h])
        result[winner]+=p
    return result

@lru_cache(maxsize=512)
def _color_event(counts,old_draws,new_draws,needed):
    if needed<=0:return 1.0
    if old_draws+new_draws<needed:return 0.0
    n=sum(counts);mass={(0,0,False):1.0}
    for suit,population in enumerate(counts):
        nxt={};p=.25 if suit<4 else 0
        for (old,new,found),value in mass.items():
            for k in range(min(population,old_draws-old)+1):
                for l in range(new_draws-new+1):
                    if l and p==0:continue
                    key=(old+k,new+l,found or suit<4 and k+l>=needed)
                    nxt[key]=nxt.get(key,0)+value*comb(population,k)*p**l/factorial(l)
        mass=nxt
    return mass.get((old_draws,new_draws,True),0)*factorial(new_draws)/comb(n,old_draws)

def flush_probability(deck,draws,added=0,new_wild_probability=0,required=5):
    n=len(deck);draws=min(draws,n+added);oldwild=sum(c.enchant=='ENCHANT_WILD' and not c.debuffed for c in deck)
    colors=[sum(c.nipe==s and c.enchant!='ENCHANT_STONE' and (c.enchant!='ENCHANT_WILD' or c.debuffed) for c in deck) for s in range(4)]
    colors.append(n-oldwild-sum(colors));result=0.0
    for new in range(max(0,draws-n),min(added,draws)+1):
        old=draws-new;part=comb(added,new)*comb(n,old)/comb(n+added,draws)
        for w in range(max(0,old-(n-oldwild)),min(oldwild,old)+1):
            pw=comb(oldwild,w)*comb(n-oldwild,old-w)/comb(n,old)
            for z in range(new+1):
                pz=comb(new,z)*new_wild_probability**z*(1-new_wild_probability)**(new-z)
                if pz:result+=part*pw*pz*_color_event(tuple(colors),old-w,new-z,required-w-z)
    return min(1,max(0,result))

@lru_cache(maxsize=128)
def _values(levels):return tuple(d.hand_base_value(name,dict(levels).get(name,1)) for name in TYPES)

def composition(deck,hand_size,levels,*,added=0,rank_weights=None,new_wild_probability=0,required_flush=5):
    if not deck and not added:raise ValueError('empty population')
    counts=[0]*15
    for c in deck:counts[0 if c.enchant=='ENCHANT_STONE' else c.level]+=1
    weights=[0.0]*15
    for rank,p in (rank_weights or {}).items():weights[int(rank)]=p
    if added and abs(sum(weights)-1)>1e-10:raise ValueError('generated rank distribution must sum to one')
    result=dict(_rank_law(tuple(counts),added,tuple(weights),hand_size,_values(tuple(sorted(levels.items())))))
    result['FLUSH']=flush_probability(deck,hand_size,added,new_wild_probability,required_flush)
    result['scope']='exact public finite-population type availability; not native score, hand policy or run win probability'
    return result
