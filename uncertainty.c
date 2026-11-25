#include <float.h>
#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "uncertainty.h"

typedef struct {
    const Stateg *base;
    const BeliefOptions *options;
    PublicCard pool[BELIEF_POOL_LIMIT];
    int eligible[BELIEF_POOL_LIMIT], eligible_count, pool_count;
    int hidden[BELIEF_HAND_LIMIT], hidden_count, hand_count;
    Stateg *worlds;
    double *weights, weight_total;
    int capacity, count, tries, evaluations, candidates;
    uint64_t random;
    bool exhausted, found, fewest;
    Choice *best;
    BeliefReport *report;
} Context;

/* Synthetic, reproducible sampler, independent of Balatro's RNG. */
static uint32_t random32(Context *c) {
    c->random ^= c->random >> 12;
    c->random ^= c->random << 25;
    c->random ^= c->random >> 27;
    return (uint32_t)((c->random * UINT64_C(2685821657736338717)) >> 32);
}
static unsigned bounded(Context *c, unsigned n) {
    uint32_t value, threshold = (uint32_t)(0u-n) % n;
    do { value = random32(c); } while (value < threshold);
    return value % n;
}
static bool face(const PublicCard *p) {
    return p->card.enchant != ENCHANT_STONE && p->front_level >= 11 && p->front_level <= 13;
}
static double nominal(int level) {
    return level == 14 ? 11.4 : level > 10 ? 10 + (level-10)*0.1 : level;
}
static double sort_key(const PublicCard *p, int mode) {
    /* Installed get_nominal: Spades > Hearts > Clubs > Diamonds.
       Unobservable unique/original-suit tie breakers impose NO constraint. */
    static const int suit[] = {3,2,1,4};
    double mult = p->card.enchant == ENCHANT_STONE ? -1000 : mode == 2 ? 1000 : 1;
    return nominal(p->front_level) + suit[p->front_nipe]*0.01*mult;
}
static bool compatible(Context *c, const PublicCard *picked) {
    if (!c->options->sort_mode) return true;
    double previous = DBL_MAX;
    int hidden = 0;
    for (int i=0; i<c->hand_count; i++) {
        const Card *card = get(&c->base->cards_in_hand,i);
        PublicCard p;
        if (!card->level) p = picked[hidden++];
        else {
            p.card=*card;
            p.front_level=c->options->front_level[i] ? c->options->front_level[i] : card->level;
            p.front_nipe=c->options->front_level[i] ? c->options->front_nipe[i] : card->nipe;
        }
        if (p.front_nipe<0 || p.front_nipe>3) return false;
        double current=sort_key(&p,c->options->sort_mode);
        if (current > previous + 1e-10) return false;
        previous=current;
    }
    return true;
}
static unsigned choose_count(unsigned n,unsigned k) {
    if (k>n-k) k=n-k;
    unsigned value=1;
    for (unsigned i=1;i<=k;i++) value=value*(n-k+i)/i;
    return value;
}
static double order_weight(Context *c,const PublicCard *picked) {
    if (!c->options->sort_mode) return 1;
    double keys[BELIEF_HAND_LIMIT];bool hidden[BELIEF_HAND_LIMIT];int at=0;
    for (int i=0;i<c->hand_count;i++) {
        const Card *card=get(&c->base->cards_in_hand,i);PublicCard p;
        hidden[i]=!card->level;
        if (hidden[i]) p=picked[at++];
        else {
            p.card=*card;
            p.front_level=c->options->front_level[i] ? c->options->front_level[i] : card->level;
            p.front_nipe=c->options->front_level[i] ? c->options->front_nipe[i] : card->nipe;
        }
        keys[i]=sort_key(&p,c->options->sort_mode);
    }
    double weight=1;
    for (int start=0;start<c->hand_count;) {
        int end=start,unknown=0;
        while (end<c->hand_count && fabs(keys[end]-keys[start])<1e-10) {unknown+=hidden[end];end++;}
        int total=end-start,known=total-unknown;
        if (c->report->exact) {
            /* Marginalize unobservable tie breakers. Up to a constant from
               known-only cards, the likelihood is known! / total!. */
            for (int factor=known+1;factor<=total;factor++) weight/=factor;
        } else if (known && unknown) {
            /* Hidden cards were canonically sorted already: correct only
               their interleaving with known ties, by 1 / C(total,unknown). */
            if (bounded(c,choose_count((unsigned)total,(unsigned)unknown))) return 0;
        }
        start=end;
    }
    return weight;
}
static bool store_world(Context *c, const PublicCard *picked) {
    if (!compatible(c,picked)) return true;
    double weight=order_weight(c,picked);
    if (!weight) return true;
    if (c->count>=c->capacity) return false;
    Stateg *s=&c->worlds[c->count];
    *s=*c->base;
    ini(&s->cards_in_hand);
    int hidden=0;
    for (int i=0; i<c->hand_count; i++) {
        const Card *original=get(&c->base->cards_in_hand,i);
        Card card=original->level ? *original : picked[hidden].card;
        if (!original->level) {
            const PublicCard *p=&picked[hidden++];
            c->report->rank_probability[i][p->front_level]+=weight;
            c->report->suit_probability[i][p->front_nipe]+=weight;
        }
        int before=tam(&s->cards_in_hand);
        add(&s->cards_in_hand,&card,sizeof(card));
        if (tam(&s->cards_in_hand)!=before+1) {
            clear(&s->cards_in_hand);
            return false;
        }
    }
    c->weights[c->count]=weight;c->weight_total+=weight;
    c->count++;
    return true;
}
static bool enumerate(Context *c, int depth, bool *used, PublicCard *picked) {
    if (depth==c->hidden_count) { c->tries++; return store_world(c,picked); }
    for (int i=0; i<c->eligible_count; i++) {
        int at=c->eligible[i];
        if (used[at]) continue;
        used[at]=true; picked[depth]=c->pool[at];
        if (!enumerate(c,depth+1,used,picked)) return false;
        used[at]=false;
    }
    return true;
}
static bool sample(Context *c) {
    int indices[BELIEF_POOL_LIMIT];
    PublicCard picked[BELIEF_HAND_LIMIT];
    while (c->count<c->capacity && c->tries<c->options->attempts) {
        c->tries++;
        memcpy(indices,c->eligible,(size_t)c->eligible_count*sizeof(int));
        for (int i=0; i<c->hidden_count; i++) {
            int at=i+(int)bounded(c,(unsigned)(c->eligible_count-i));
            int tmp=indices[i];indices[i]=indices[at];indices[at]=tmp;
            picked[i]=c->pool[indices[i]];
        }
        /* Conditioning exchangeable hidden positions on the observed order.
           Random input order keeps equal nominal keys exchangeable. */
        if (c->options->sort_mode) for (int i=1; i<c->hidden_count; i++) {
            PublicCard p=picked[i];int j=i;
            while (j>0 && sort_key(&picked[j-1],c->options->sort_mode)<sort_key(&p,c->options->sort_mode)) {
                picked[j]=picked[j-1];j--;
            }
            picked[j]=p;
        }
        if (!store_world(c,picked)) return false;
    }
    return c->count==c->capacity;
}
static void copy_choice(Choice *to, const Choice *from) {
    clear(&to->selected);*to=*from;ini(&to->selected);
    for (Node *n=from->selected.start;n;n=n->next) add(&to->selected,n->data,sizeof(int));
}
static bool same_action(const Choice *a,const Choice *b) {
    if (a->item!=b->item || a->lucky_first!=b->lucky_first || a->lucky_second!=b->lucky_second ||
        a->swap_first!=b->swap_first || a->swap_second!=b->swap_second || tam(&a->selected)!=tam(&b->selected)) return false;
    for (int i=0;i<tam(&a->selected);i++)
        if (*(int *)get(&a->selected,i)!=*(int *)get(&b->selected,i)) return false;
    return true;
}
static void evaluate_fixed(Context *c,Choice *candidate) {
    c->candidates++;
    /* No unobserved-target transformations: those require remembered public
       action constraints before another posterior can be constructed. */
    if ((candidate->lucky_first>=0 && !((Card *)get(&c->base->cards_in_hand,candidate->lucky_first))->level) ||
        (candidate->lucky_second>=0 && !((Card *)get(&c->base->cards_in_hand,candidate->lucky_second))->level)) return;
    Statistics sum={0};
    double minimum=DBL_MAX,maximum=0,probability=0;
    int money=INT32_MAX;
    double types[POKER_TYPE_COUNT]={0},scored[BELIEF_HAND_LIMIT]={0};
    for (int i=0;i<c->count;i++) {
        if (++c->evaluations>c->options->evaluations) {c->exhausted=true;return;}
        if (!evaluate_action(&c->worlds[i],candidate)) return;
        const Statistics *v=&candidate->stats;
        double weight=c->weights[i];
        probability+=weight*v->win_probability;
        sum.expected_score+=weight*v->expected_score;sum.expected_awarded_score+=weight*v->expected_awarded_score;
        sum.expected_money+=weight*v->expected_money;sum.permanent_mult+=weight*v->permanent_mult;
        sum.permanent_xmult+=weight*v->permanent_xmult;sum.chips+=weight*v->chips;sum.mult+=weight*v->mult;
        if (v->minimum_score<minimum) minimum=v->minimum_score;
        if (v->maximum_score>maximum) maximum=v->maximum_score;
        if (v->guaranteed_money<money) money=v->guaranteed_money;
        types[v->hand]+=weight;
        for (int j=0;j<c->hand_count;j++) if (v->scored_card_mask & (UINT64_C(1)<<j)) scored[j]+=weight;
    }
    sum.expected_score/=c->weight_total;sum.expected_awarded_score/=c->weight_total;
    sum.expected_money/=c->weight_total;sum.permanent_mult/=c->weight_total;
    sum.permanent_xmult/=c->weight_total;sum.chips/=c->weight_total;sum.mult/=c->weight_total;
    probability/=c->weight_total;
    sum.win_probability=c->report->exact ? probability : fmin(probability,1-DBL_EPSILON);
    sum.minimum_score=c->report->exact ? minimum : 0;
    sum.maximum_score=maximum;
    sum.guaranteed_money=c->report->exact ? money : 0;
    if (c->report->exact) for (int j=0;j<c->hand_count;j++)
        if (scored[j]==c->weight_total) sum.scored_card_mask|=UINT64_C(1)<<j;
    for (int j=1;j<POKER_TYPE_COUNT;j++) if (types[j]>types[sum.hand]) sum.hand=(PokerType)j;
    candidate->stats=sum;
    if (!c->found || choice_preferred(candidate,c->best,c->fewest)) {
        copy_choice(c->best,candidate);c->found=true;
        c->report->sample_minimum=minimum;c->report->sample_maximum=maximum;
        c->report->probability_estimate=probability;
        for (int j=0;j<POKER_TYPE_COUNT;j++) c->report->hand_probability[j]=types[j]/c->weight_total;
        for (int j=0;j<c->hand_count;j++) c->report->scoring_probability[j]=scored[j]/c->weight_total;
    }
}

bool choose_hidden_action(const Stateg *base,const List *pool,const BeliefOptions *options,
                          bool fewest,Choice *best,BeliefReport *report,char *error,size_t error_size) {
    Context *c=calloc(1,sizeof(*c));
    const char *reason="invalid hidden-card model";
    bool success=false;
    if (!c) goto done;
    memset(report,0,sizeof(*report));report->active=true;
    c->base=base;c->options=options;c->report=report;c->best=best;c->fewest=fewest;
    c->random=UINT64_C(0x9e3779b97f4a7c15) ^ options->seed;
    c->hand_count=tam(&base->cards_in_hand);c->pool_count=tam(pool);
    if (c->hand_count<1 || c->hand_count>BELIEF_HAND_LIMIT ||
        c->pool_count<1 || c->pool_count>BELIEF_POOL_LIMIT || options->samples<1 || options->samples>2048 ||
        options->exact_limit<1 || options->exact_limit>4096 || options->sort_mode<0 || options->sort_mode>2 ||
        options->attempts<options->samples || options->evaluations<1) goto done;
    for (int i=0;i<c->hand_count;i++) if (!((Card *)get(&base->cards_in_hand,i))->level) c->hidden[c->hidden_count++]=i;
    if (!c->hidden_count) goto done;
    for (int i=0;i<c->pool_count;i++) {
        c->pool[i]=*(PublicCard *)get(pool,i);
        if (c->pool[i].front_level<2 || c->pool[i].front_level>14 ||
            c->pool[i].front_nipe<0 || c->pool[i].front_nipe>3) goto done;
        if (!options->face_only || face(&c->pool[i])) c->eligible[c->eligible_count++]=i;
    }
    if (c->eligible_count<c->hidden_count || c->pool_count-c->hidden_count<tam(&base->deck)) goto done;
    int assignments=1;
    for (int i=0;i<c->hidden_count;i++) {
        if (assignments>options->exact_limit/(c->eligible_count-i)) {assignments=options->exact_limit+1;break;}
        assignments*=c->eligible_count-i;
    }
    report->exact=assignments<=options->exact_limit;
    c->capacity=report->exact ? assignments : options->samples;
    c->worlds=calloc((size_t)c->capacity,sizeof(*c->worlds));
    c->weights=calloc((size_t)c->capacity,sizeof(*c->weights));
    if (!c->worlds || !c->weights) {reason="allocation failure";goto done;}
    if (report->exact) {
        bool used[BELIEF_POOL_LIMIT]={false};PublicCard picked[BELIEF_HAND_LIMIT];
        if (!enumerate(c,0,used,picked)) {reason="allocation failure";goto done;}
    } else if (!sample(c)) {reason="not enough independent compatible hidden-card hypotheses";goto done;}
    if (!c->count) {reason="public hand order and card pool are contradictory";goto done;}
    for (int i=0;i<c->hand_count;i++) for (int j=0;j<15;j++) report->rank_probability[i][j]/=c->weight_total;
    for (int i=0;i<c->hand_count;i++) for (int j=0;j<4;j++) report->suit_probability[i][j]/=c->weight_total;
    Choice candidate;choice_init(&candidate);
    /* Exhaustive current-card subsets, exactly as the native play rule. */
    for (unsigned mask=1;mask<(1u<<c->hand_count) && !c->exhausted;mask++) {
        unsigned bits=mask;int count=0;while (bits) {count+=(int)(bits&1u);bits>>=1;}
        if (count>5 || (base->required_play_count && count!=base->required_play_count)) continue;
        clear(&candidate.selected);
        for (int i=0;i<c->hand_count;i++) if (mask&(1u<<i)) add(&candidate.selected,&i,sizeof(i));
        evaluate_fixed(c,&candidate);
    }
    choice_clear(&candidate);
    /* Native proposals add existing preparations/reorders. Their world-local
       optima are proposals ONLY: every resulting action is reevaluated FIXED
       over ALL hypotheses before the shared lexicographic comparison. */
    Choice proposals[8];int proposal_count=0;
    for (int i=0;i<c->count && i<8 && !c->exhausted;i++) {
        Choice p;choice_init(&p);
        if (choose_action_policy(&c->worlds[i],fewest,&p,NULL,false,true)) {
            bool seen=false;
            for (int j=0;j<proposal_count;j++) if (same_action(&p,&proposals[j])) seen=true;
            if (!seen) {choice_init(&proposals[proposal_count]);copy_choice(&proposals[proposal_count++],&p);evaluate_fixed(c,&p);}
        }
        choice_clear(&p);
    }
    for (int i=0;i<proposal_count;i++) choice_clear(&proposals[i]);
    if (c->exhausted) {reason="hidden-card evaluation budget exhausted";goto done;}
    if (!c->found) {reason="no action supported across the public hidden-card hypotheses";goto done;}
    best->discard_reason="current_hidden_distribution; observe again after this action";
    report->outcomes=c->count;report->attempts=c->tries;
    report->candidates=c->candidates;report->evaluations=c->evaluations;report->public_pool_count=c->pool_count;
    /* Proposals depend on samples: use a PREDECLARED universe bound, not
       merely the number of actions that happened to be proposed. */
    double jokers=tam(&base->jockers);
    double alternatives=1.0+tam(&base->items)*(1.0+c->hand_count*c->hand_count)
        +jokers*(jokers-1)/2.0;
    report->candidate_universe_bound=((1u<<c->hand_count)-1)*alternatives;
    report->probability_error=report->exact ? 0 : sqrt(log(2.0*report->candidate_universe_bound/0.05)/(2*c->count));
    if (report->probability_error>1) report->probability_error=1;
    success=true;
done:
    if (!success && error && error_size) snprintf(error,error_size,"%s",reason);
    if (c) {
        for (int i=0;i<c->count;i++) clear(&c->worlds[i].cards_in_hand);
        free(c->worlds);free(c->weights);free(c);
    }
    return success;
}
