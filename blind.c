/* One-redraw consequences from public current-card response classes.
   Hypergeometric counts aggregate the draw; no successor tree is expanded. */
#include <math.h>
#include <stdint.h>
#include <limits.h>
#include <stdlib.h>
#include <string.h>
#include "decision.h"
#include "policy.h"

static bool has(const List *indices, int index) {
    for (Node *n=indices->start;n;n=n->next)
        if (*(int *)n->data==index) return true;
    return false;
}

/* A fixed boss refill changes drawn cards, not the number of cards removed
   from the hand. Zero preserves the ordinary refill implied by the action. */
static int replacement_draws(const Stateg *state,int ordinary) {
    return state->replacement_draw_count>0 ? state->replacement_draw_count : ordinary;
}

static double rank_opportunity(int total, int matches, int draws) {
    long double miss=1;
    if (draws>total) draws=total;
    for (int i=0;i<draws;i++)
        miss*=total-matches-i<=0 ? 0 : (long double)(total-matches-i)/(total-i);
    return (double)(1-miss);
}

static int compare_gain(const void *a,const void *b) {
    double x=*(const double *)a,y=*(const double *)b;
    return (x>y)-(x<y);
}

typedef struct {
    const Card *card;
    int suit_key;
    bool found;
    double minimum,closure,permanent,pace_probability;
    double mass[REDRAW_SCORE_BINS+1];
} RedrawWitness;

static bool same_response_card(const Card *a,const Card *b) {
    return a->level==b->level && a->chips==b->chips && a->enchant==b->enchant &&
           a->edit==b->edit && a->seal==b->seal && a->royal==b->royal &&
           a->debuffed==b->debuffed && a->scored==b->scored;
}

/* A finite-population draw law. Equal native cards form a class; choosing k
   copies has mass C(class_size,k), so duplicates never become independent
   draws. The denominator is C(pool_size,draws). No random sampling or cache
   survives the snapshot. Unknown identities fail explicitly. */
typedef struct {
    Card card;
    int count;
} DrawClass;

typedef struct {
    Stateg probe;
    DrawClass *classes;
    int count,draws;
    RedrawLaw *law;
    long double denominator;
    bool valid;
} DrawContext;

static long double draw_choose(int n,int k) {
    if(k<0 || k>n)return 0;
    long double value=1;
    for(int i=1;i<=k;i++)value=value*(n-i+1)/i;
    return value;
}

static int score_bin(double score,double target) {
    return score>=target?REDRAW_SCORE_BINS:(int)fmax(0,floor(score*REDRAW_SCORE_BINS/target));
}

/* Exact native score tails for this fixed action, then downward quantization.
   Random score mechanisms stay correlated inside evaluate_action(). */
static void score_mass(const Stateg *state,const Choice *play,double target,double weight,double *mass) {
    int low=score_bin(play->stats.minimum_score,target),high=score_bin(play->stats.maximum_score,target);
    if(low==high) {mass[low]+=weight;return;}
    double previous=1;
    Choice copy=*play;ini(&copy.selected);
    for(Node*n=play->selected.start;n;n=n->next)add(&copy.selected,n->data,sizeof(int));
    for(int b=low+1;b<=high;b++) {
        Stateg probe=*state;probe.target_score=target*b/REDRAW_SCORE_BINS;
        double tail=evaluate_action(&probe,&copy)?copy.stats.win_probability:0;
        tail=fmin(previous,fmax(0,tail));mass[b-1]+=weight*(previous-tail);previous=tail;
    }
    mass[high]+=weight*previous;choice_clear(&copy);
}

static bool same_draw_card(const Card *a,const Card *b) {
    return same_response_card(a,b) && a->nipe==b->nipe;
}

static bool held_scales(const Stateg*s) {
    for(Node*n=s->jockers.start;n;n=n->next) {
        const Jocker*j=n->data;if(j->effect==JOCKER_HELD_LEVEL_XMULT&&j->amount!=1)return true;
        if(j->effect==JOCKER_BLUEPRINT||j->effect==JOCKER_BRAINSTORM)return true;
    }
    const List*lists[]={&s->cards_in_hand,&s->deck};
    for(int i=0;i<2;i++)for(Node*n=lists[i]->start;n;n=n->next) {
        const Card*c=n->data;if(!c->debuffed&&c->enchant==ENCHANT_STEEL)return true;
    }
    return false;
}

static void draw_terms(DrawContext *c,int at,int left,long double mass) {
    if(!c->valid)return;
    if(!left) {
        Choice play;choice_init(&play);
        double weight=(double)(mass/c->denominator);
        bool found=choose_action_policy(&c->probe,false,&play,NULL,false,true);
        c->law->outcomes++;
        unsigned int available=available_hand_mask(&c->probe);
        for(int h=0;h<POKER_TYPE_COUNT;h++)if(available&(1u<<h))c->law->availability[h]+=weight;
        if(found) {
            score_mass(&c->probe,&play,c->probe.target_score,weight,c->law->score_mass);
            c->law->mean+=weight*play.stats.expected_capped_score;
            c->law->closure+=weight*play.stats.win_probability;
            c->law->hand_probability[play.stats.hand]+=weight;
            double pace=c->probe.target_score/c->probe.hands;
            Stateg paced=c->probe;paced.target_score=pace;
            Choice response;choice_init(&response);
            if(choose_action_policy(&paced,false,&response,NULL,false,true))
                c->law->pace+=weight*response.stats.win_probability;
            choice_clear(&response);
        } else {c->law->no_play+=weight;c->law->score_mass[0]+=weight;}
        choice_clear(&play);return;
    }
    if(at==c->count)return;
    int available=0;
    for(int i=at;i<c->count;i++)available+=c->classes[i].count;
    if(available<left)return;
    DrawClass *group=&c->classes[at];
    int n=left<group->count?left:group->count;
    for(int k=0;k<=n;k++) {
        draw_terms(c,at+1,left-k,mass*draw_choose(group->count,k));
        if(k<n)add(&c->probe.cards_in_hand,&group->card,sizeof(Card));
    }
    for(int k=0;k<n;k++)remove_at(&c->probe.cards_in_hand,tam(&c->probe.cards_in_hand)-1);
}

bool redraw_law(const Stateg *state,uint64_t mask,int limit,RedrawLaw *law) {
    memset(law,0,sizeof(*law));
    if(!redraw_order_invariant(state))return false;
    int hand=tam(&state->cards_in_hand),total=tam(&state->deck),discarded=0;
    if(hand>16 || hand<1 || !mask || (mask>>hand) || state->hands<1 || state->discard<1 || state->required_card_mask || limit<1)return false;
    for(int i=0;i<hand;i++) {
        const Card *card=get(&state->cards_in_hand,i);
        if(card->level<2 || card->level>14)return false;
        discarded+=!!(mask&(UINT64_C(1)<<i));
    }
    if(discarded>5 || total<1 || (mask&state->required_card_mask)!=state->required_card_mask)return false;
    int draws=replacement_draws(state,discarded);
    if(draws>total)draws=total; /* No within-blind recycling of played/discarded cards. */
    if(draws<1)return false;
    DrawContext c={.probe=*state,.draws=draws,.law=law,.valid=true};
    c.classes=calloc((size_t)total,sizeof(*c.classes));if(!c.classes)return false;
    for(Node*n=state->deck.start;n;n=n->next) {
        const Card *card=n->data;
        if(card->level<2 || card->level>14 || (card->nipe>=4 && card->enchant!=ENCHANT_STONE)) {free(c.classes);return false;}
        int i=0;while(i<c.count&&!same_draw_card(card,&c.classes[i].card))i++;
        if(i==c.count)c.classes[c.count++].card=*card;
        c.classes[i].count++;
    }
    /* Count class combinations first; never partially evaluate a law. */
    long double ways[6]={1},next[6];
    for(int i=0;i<c.count;i++) {
        memset(next,0,sizeof(next));
        for(int d=0;d<=draws;d++)for(int k=0;k<=c.classes[i].count&&k+d<=draws;k++)
            next[d+k]+=ways[d];
        memcpy(ways,next,sizeof(ways));
    }
    if(ways[draws]>limit) {free(c.classes);return false;}
    ini(&c.probe.cards_in_hand);ini(&c.probe.deck);ini(&c.probe.items);ini(&c.probe.jockers);
    c.probe.discard--;c.probe.required_card_mask=0;
    for(int i=0;i<hand;i++)if(!(mask&(UINT64_C(1)<<i)))
        add(&c.probe.cards_in_hand,get(&state->cards_in_hand,i),sizeof(Card));
    /* Current scoring only inspects the remaining pool's count. The law
       integrates identities above; this list must never be used for draws. */
    for(Node*n=state->deck.start;n&&tam(&c.probe.deck)<total-draws;n=n->next)add(&c.probe.deck,n->data,sizeof(Card));
    for(Node*n=state->jockers.start;n;n=n->next) {
        Jocker value=*(Jocker*)n->data;
        if(value.effect==JOCKER_DISCARD_DECAY_XMULT) {
            value.xmult-=discarded*value.amount;
            if(value.xmult<=1) {c.valid=false;break;}
        }
        add(&c.probe.jockers,&value,sizeof(value));
    }
    c.denominator=draw_choose(total,draws);
    if(c.valid)draw_terms(&c,0,draws,1);
    clear(&c.probe.cards_in_hand);clear(&c.probe.deck);clear(&c.probe.jockers);clear(&c.probe.items);free(c.classes);
    return c.valid;
}

/* Suits are interchangeable only if they cannot complete a flush and no
   Joker distinguishes their identities. Each physical copy retains its mass. */
static int relevant_suits(const Stateg *state) {
    int required=5,mask=0;
    for (Node *n=state->jockers.start;n;n=n->next) {
        const Jocker*j=n->data;int e=j->effect;
        if(e==JOCKER_BLACKBOARD_XMULT||e==JOCKER_SMEARED)return -1;
        if(e==JOCKER_SCORED_SUIT_MULT) {if(j->level>=4)return -1;mask|=1<<j->level;}
        if(e==JOCKER_IDOL) {int suit=j->target-TARGET_HEARTS;if(suit<0||suit>=4)return -1;mask|=1<<suit;}
        if(e==JOCKER_BLOODSTONE)mask|=1;
        if(e==JOCKER_SEEING_DOUBLE_MULT)mask|=1<<1;
        if (e==JOCKER_FOUR_FINGERS) required=4;
    }
    for (int suit=0;suit<4;suit++) {
        int count=0;
        for (Node *n=state->cards_in_hand.start;n;n=n->next) {
            const Card *c=n->data;
            if (c->enchant!=ENCHANT_STONE && (c->nipe==suit ||
                (c->enchant==ENCHANT_WILD && !c->debuffed))) count++;
        }
        if (count>=required-1) mask|=1<<suit;
    }
    return mask;
}

/* Aggregate the native response to each eligible forced slot. A one-card
   redraw averages the uniform Bell selection. Larger redraws use the worst
   possible forced slot/card, so omitted extra cards cannot invalidate the
   floor. This integrates current-action response classes, not future trees. */
static bool forced_response(Stateg *probe,const List *pool,const Card *witness,int draws,
                            double *minimum,double *closure) {
    int held=tam(&probe->cards_in_hand),count=0;double mean=0,probability=0,low=INFINITY,close=1;
    for(int i=0;i<held;i++) {
        Choice play;choice_init(&play);probe->required_card_mask=UINT64_C(1)<<i;
        bool found=choose_action_policy(probe,false,&play,NULL,false,false);
        if(found) {
            mean+=fmin(probe->target_score,play.stats.minimum_score);probability+=play.stats.win_probability;
            low=fmin(low,play.stats.minimum_score);close=fmin(close,play.stats.win_probability);count++;
        }
        choice_clear(&play);if(!found) {probe->required_card_mask=0;return false;}
    }
    if(draws>1)for(Node*n=pool->start;n;n=n->next) {
        const Card*card=n->data;if(card==witness)continue;
        if(card->level<2 || card->level>14) {probe->required_card_mask=0;return false;}
        add(&probe->cards_in_hand,card,sizeof(*card));probe->required_card_mask=UINT64_C(1)<<held;
        Choice play;choice_init(&play);bool found=choose_action_policy(probe,false,&play,NULL,false,false);
        if(found) {low=fmin(low,play.stats.minimum_score);close=fmin(close,play.stats.win_probability);}
        choice_clear(&play);remove_at(&probe->cards_in_hand,held);
        if(!found) {probe->required_card_mask=0;return false;}
    }
    probe->required_card_mask=0;
    *minimum=draws==1?mean/count:low;*closure=draws==1?probability/count:close;return count>0;
}

/* The best witnessed SINGLE-card improvement is attainable whenever that
   card occurs in the multi-card redraw. Negative held-card interactions
   invalidate this monotone bound and are excluded explicitly. Other drawn
   cards can remain unplayed; their identity is never assumed. */
static bool redraw_bound(const Stateg *state,const Choice *current,uint64_t mask,
                         double *mean,double *chance,double *close,int *favorable,double *growth,
                         double pace_target,double *pace_probability,double *score_law,bool after_play) {
    bool order_known=redraw_order_invariant(state);
    bool additive_floor=!order_known&&!held_scales(state);
    int total=tam(&state->deck),discarded=0;
    for (int i=0;i<tam(&state->cards_in_hand);i++) discarded+=(mask>>i)&1;
    int removed=discarded,draws=replacement_draws(state,discarded);
    if(draws>total)draws=total;
    if (!draws || (!after_play&&(mask&state->required_card_mask)!=state->required_card_mask)) return false;
    for (Node *n=state->jockers.start;n;n=n->next) {
        int effect=((const Jocker *)n->data)->effect;
        const Jocker*j=n->data;
        if(draws>1 && ((effect==JOCKER_HELD_LEVEL_MULT&&j->amount<0) ||
           (effect==JOCKER_HELD_LEVEL_XMULT&&j->amount<1) ||
           (effect==JOCKER_BLACKBOARD_XMULT&&j->xmult>0&&j->xmult<1)))return false;
        if(!order_known && effect==JOCKER_HELD_LEVEL_MULT&&j->amount<0)return false;
        if(state->required_card_mask && ((effect==JOCKER_HAND_GROWTH&&j->hand==HIGH_CARD) ||
           (effect==JOCKER_HELD_LEVEL_MULT&&j->amount<0)))return false;
    }
    Stateg probe=*state;
    ini(&probe.cards_in_hand);ini(&probe.deck);ini(&probe.jockers);ini(&probe.items);
    if(after_play) {if(probe.hands>1)probe.hands--;}
    else probe.discard--;
    probe.required_card_mask=0;
    probe.held_order_floor=additive_floor;
    Choice retained;choice_init(&retained);
    int index=0;
    for (int i=0;i<tam(&state->cards_in_hand);i++) {
        if ((mask>>i)&1) continue;
        add(&probe.cards_in_hand,get(&state->cards_in_hand,i),sizeof(Card));
        if (has(&current->selected,i)) add(&retained.selected,&index,sizeof(index));
        index++;
    }
    int kept=index;
    for (Node *n=state->deck.start;n && tam(&probe.deck)<total-draws;n=n->next)
        add(&probe.deck,n->data,sizeof(Card));
    bool supported=true;
    for (Node *n=state->jockers.start;n;n=n->next) {
        Jocker value=*(Jocker *)n->data;
        /* Nonnegative additions can be omitted to certify any held order.
           Extra unknown held cards may lower Raised Fist or disable
           Blackboard, so their conditional bonus is omitted for k>1. */
        if((!order_known && !additive_floor && (value.effect==JOCKER_HELD_LEVEL_MULT||value.effect==JOCKER_RAISED_FIST)) ||
           (draws>1&&value.effect==JOCKER_RAISED_FIST))value.effect=JOCKER_NONE;
        if(draws>1&&value.effect==JOCKER_BLACKBOARD_XMULT) {value.effect=JOCKER_NONE;value.xmult=1;}
        if (!after_play && value.effect==JOCKER_DISCARD_DECAY_XMULT) {
            value.xmult-=removed*value.amount;
            /* Destruction also changes capacity and edition effects. */
            if (value.xmult<=1) supported=false;
        }
        add(&probe.jockers,&value,sizeof(value));
    }
    double *gains=malloc((size_t)total*sizeof(*gains));
    double *growths=growth ? malloc((size_t)total*sizeof(*growths)) : NULL;
    double *pace_values=pace_probability ? malloc((size_t)total*sizeof(*pace_values)) : NULL;
    RedrawWitness *cached=calloc((size_t)total,sizeof(*cached));
    int cached_count=0,suits=state->required_card_mask ? -1 : relevant_suits(&probe);
    if(pace_probability)*pace_probability=0;
    supported=supported && gains && cached && (!growth || growths) && (!pace_probability || pace_values);
    if(supported&&!state->required_card_mask&&kept&&!evaluate_action(&probe,&retained)) {
        clear(&retained.selected);
        if(!choose_action_policy(&probe,false,&retained,NULL,false,false))memset(&retained.stats,0,sizeof(retained.stats));
    }
    if (growth && retained.stats.win_probability!=1) supported=false;
    int at=0;
    if (supported) {
        double base=state->required_card_mask?0:retained.stats.minimum_score;
        *favorable=0;
        double exact_mean=0,exact_close=0;
        for (Node *n=state->deck.start;n;n=n->next) {
            const Card *card=n->data;
            if (card->level<2 || card->level>14) { supported=false;break; }
            int key=suits<0 ? 4+card->nipe : card->nipe<4 && (suits&(1<<card->nipe)) ? 1<<card->nipe : 0;
            int equivalent=-1;
            for (int i=0;i<cached_count;i++)
                if (cached[i].suit_key==key && same_response_card(card,cached[i].card)) { equivalent=i;break; }
            RedrawWitness result={0};
            if (equivalent>=0) result=cached[equivalent];
            else {
                add(&probe.cards_in_hand,card,sizeof(Card));
                Choice witness;choice_init(&witness);
                if(state->required_card_mask)result.found=forced_response(&probe,&state->deck,card,draws,&result.minimum,&result.closure);
                else {
                    result.found=choose_action_policy(&probe,false,&witness,NULL,false,false);
                    result.minimum=witness.stats.minimum_score;result.closure=witness.stats.win_probability;
                }
                if(score_law&&draws==1&&result.found) {
                    if(state->required_card_mask)result.mass[score_bin(result.minimum,state->target_score)]=1;
                    else score_mass(&probe,&witness,state->target_score,1,result.mass);
                }
                if(pace_probability && !state->required_card_mask && pace_target>0) {
                    Stateg pace_probe=probe;pace_probe.target_score=pace_target;
                    Choice pace_witness=witness;
                    if(result.found&&evaluate_action(&pace_probe,&pace_witness))
                        result.pace_probability=pace_witness.stats.win_probability;
                }
                result.permanent=witness.stats.permanent_mult;
                result.card=card;result.suit_key=key;
                choice_clear(&witness);remove_at(&probe.cards_in_hand,kept);
                cached[cached_count++]=result;
            }
            if(score_law&&draws==1)for(int b=0;b<=REDRAW_SCORE_BINS;b++)score_law[b]+=result.mass[b]/total;
            bool found=result.found;
            if (growth && (!found || result.closure!=1)) {supported=false;break;}
            if(growth)growths[at]=fmax(0,result.permanent-current->stats.permanent_mult);
            if(pace_values)pace_values[at]=result.pace_probability;
            if (draws==1 && !found) { supported=false;break; }
            if (draws==1) {
                exact_mean+=fmin(state->target_score,result.minimum)/total;
                exact_close+=result.closure/total;
            }
            double gain=found ? fmax(0,result.minimum-base) : 0;
            gains[at++]=fmin(gain,fmax(0,state->target_score-base));
            *favorable+=state->required_card_mask ? result.minimum>fmin(state->target_score,current->stats.expected_awarded_score) : gain>0;
        }
        if (supported) {
            if(pace_values) {
                qsort(pace_values,(size_t)total,sizeof(*pace_values),compare_gain);
                double previous_pace=0,expected_best_pace=0;
                for(int i=0;i<total;i++)if(pace_values[i]>previous_pace) {
                    expected_best_pace+=(pace_values[i]-previous_pace)*rank_opportunity(total,total-i,draws);
                    previous_pace=pace_values[i];
                }
                *pace_probability=expected_best_pace;
            }
            if(growth) {
                qsort(growths,(size_t)total,sizeof(*growths),compare_gain);double previous_growth=0;*growth=0;
                for(int i=0;i<total;i++)if(growths[i]>previous_growth) {
                    *growth+=(growths[i]-previous_growth)*rank_opportunity(total,total-i,draws);previous_growth=growths[i];
                }
            }
            qsort(gains,(size_t)total,sizeof(*gains),compare_gain);
            if(score_law&&draws>1) {
                double previous=0;
                for(int i=0;i<total;) {
                    int end=i+1;while(end<total&&gains[end]==gains[i])end++;
                    double cdf=(double)(draw_choose(end,draws)/draw_choose(total,draws));
                    score_law[score_bin(base+gains[i],state->target_score)]+=fmax(0,cdf-previous);
                    previous=cdf;i=end;
                }
            }
            double expected=0,previous=0;
            int closing=0;
            for (int i=0;i<total;i++) {
                if (base+gains[i]>=state->target_score) closing++;
                if (gains[i]<=previous) continue;
                expected+=(gains[i]-previous)*rank_opportunity(total,total-i,draws);
                previous=gains[i];
            }
            *mean=draws==1 ? exact_mean : fmin(base,state->target_score)+expected;
            *chance=rank_opportunity(total,*favorable,draws);
            *close=draws==1 ? fmin(1,exact_close) : base>=state->target_score ? 1 : rank_opportunity(total,closing,draws);
        }
    }
    free(gains);free(growths);free(pace_values);free(cached);choice_clear(&retained);clear(&probe.cards_in_hand);
    clear(&probe.deck);clear(&probe.jockers);clear(&probe.items);
    return supported;
}

static void add_mask(uint64_t *masks,int *count,uint64_t mask) {
    if (!mask) return;
    for (int i=0;i<*count;i++) if (masks[i]==mask) return;
    masks[(*count)++]=mask;
}

/* Extra alternatives cannot lower the attained max score only when native
   tie priorities do not introduce action-dependent money/permanent gains. */
static bool score_monotone_policy(const Stateg *state) {
    for (Node *n=state->jockers.start;n;n=n->next) {
        int effect=((const Jocker *)n->data)->effect;
        if (effect==JOCKER_IDOL || effect==JOCKER_HAND_GROWTH || effect==JOCKER_GOLD_CARD_MONEY || effect==JOCKER_FACE_MONEY) return false;
    }
    const List *lists[]={&state->cards_in_hand,&state->deck};
    for (int i=0;i<2;i++) for (Node *n=lists[i]->start;n;n=n->next) {
        const Card *c=n->data;
        if (!c->debuffed && (c->enchant==ENCHANT_LUCKY || c->seal==SEAL_GOLD)) return false;
    }
    return true;
}

static bool current_pace_probability(const Stateg *state,const Choice *current,double target,double *probability) {
    if(state->hands<=0 || target<0)return false;
    Stateg probe=*state;probe.target_score=target;
    Choice action=*current;ini(&action.selected);
    for(Node*n=current->selected.start;n;n=n->next)add(&action.selected,n->data,sizeof(int));
    bool found=evaluate_action(&probe,&action);
    if(found)*probability=action.stats.win_probability;
    choice_clear(&action);return found;
}

static bool pair_response_edges(const Stateg*,const Choice*,unsigned,int,unsigned*,unsigned*,unsigned*,double*,double);
static double pair_edge_probability(const int*,const int*,int,int,const unsigned*);

/* Combine overlapping score certificates by a CDF envelope, not independence.
   max(P(single-card witness), P(qualifying Two Pair)) is a rigorous lower
   bound on their union for this one draw. Rank-edge counts are exact. */
static void rank_score_envelope(const Stateg*s,unsigned mask,bool after_play,double*law) {
    if(tam(&s->cards_in_hand)>16||s->required_card_mask)return;
    int kept[15]={0},pool[15]={0},removed=0;
    for(int i=0;i<tam(&s->cards_in_hand);i++) {
        const Card*c=get(&s->cards_in_hand,i);
        if(mask&(1u<<i))removed++;else kept[c->enchant==ENCHANT_STONE?0:c->level]++;
    }
    int draws=replacement_draws(s,removed);
    if(draws>tam(&s->deck))draws=tam(&s->deck);
    for(Node*n=s->deck.start;n;n=n->next) {const Card*c=n->data;pool[c->enchant==ENCHANT_STONE?0:c->level]++;}
    Stateg floor=*s;ini(&floor.jockers);
    bool order_known=redraw_order_invariant(s);
    for(Node*n=s->jockers.start;n;n=n->next) {
        Jocker j=*(Jocker*)n->data;
        if((j.effect==JOCKER_HELD_LEVEL_MULT&&j.amount<0)||
           (j.effect==JOCKER_HELD_LEVEL_XMULT&&j.amount<1)||
           (j.effect==JOCKER_BLACKBOARD_XMULT&&j.xmult>0&&j.xmult<1)) {clear(&floor.jockers);return;}
        if((!order_known&&(j.effect==JOCKER_RAISED_FIST||j.effect==JOCKER_HELD_LEVEL_MULT)) ||
           (draws>1&&j.effect==JOCKER_RAISED_FIST))j.effect=JOCKER_NONE;
        if(draws>1&&j.effect==JOCKER_BLACKBOARD_XMULT) {j.effect=JOCKER_NONE;j.xmult=1;}
        add(&floor.jockers,&j,sizeof(j));
    }
    if(after_play) {floor.discard++;if(floor.hands>1)floor.hands--;}
    unsigned closing[13],paced[13],growing[13];double growth=0;
    double target=s->target_score/s->hands;
    if(pair_response_edges(&floor,NULL,mask,draws,closing,paced,growing,&growth,target)) {
        double pc=pair_edge_probability(kept,pool,tam(&s->deck),draws,closing);
        double pp=pair_edge_probability(kept,pool,tam(&s->deck),draws,paced);
        if(pc>=0&&pp>=0) {
            double tail[REDRAW_SCORE_BINS+2]={0};int pace=score_bin(target,s->target_score);
            for(int b=REDRAW_SCORE_BINS;b>=0;b--)tail[b]=tail[b+1]+law[b];
            for(int b=1;b<=REDRAW_SCORE_BINS;b++)tail[b]=fmax(tail[b],b<=pace?fmax(pc,pp):pc);
            tail[0]=1;
            for(int b=0;b<=REDRAW_SCORE_BINS;b++)law[b]=fmax(0,tail[b]-tail[b+1]);
        }
    }
    clear(&floor.jockers);
}

/* Bounded statistical renewal model, not a game-state search. A future
   response law is conditioned on the observed post-play refill. The DP
   allocates hands/discards over score counts; no cards, RNG states or future
   inventories are generated. Reusing that law is an explicit approximation,
   never an asserted lower bound on actual full-Blind survival. */
typedef struct {double clear,residual,hands,discards;} ResourceValue;
typedef struct {ResourceValue *values;int hands,discards;} ResourceModel;

static bool resource_allowed(int hands,int discards) {
    return hands>0&&hands<=SHRT_MAX&&discards>0&&discards<=SHRT_MAX&&
        (long double)hands*(discards+1)*REDRAW_SCORE_BINS*REDRAW_SCORE_BINS<=REDRAW_RESOURCE_WORK;
}

static bool resource_better(ResourceValue a,ResourceValue b) {
    if(fabs(a.clear-b.clear)>POLICY_EPSILON)return a.clear>b.clear;
    if(fabs(a.residual-b.residual)>POLICY_EPSILON)return a.residual<b.residual;
    if(fabs(a.hands-b.hands)>POLICY_EPSILON)return a.hands<b.hands;
    return a.discards<b.discards-POLICY_EPSILON;
}
static ResourceValue resource_at(const ResourceModel*m,int h,int d,int r) {
    return m->values[((size_t)h*(m->discards+1)+d)*(REDRAW_SCORE_BINS+1)+r];
}
static ResourceValue resource_play(const ResourceModel*m,int h,int d,int r,int score) {
    ResourceValue value=resource_at(m,h-1,d,score>=r?0:r-score);value.hands++;
    return value;
}
static ResourceValue resource_observed(const ResourceModel*m,int h,int d,int r,int score) {
    ResourceValue value=resource_play(m,h,d,r,score);
    if(d) {
        ResourceValue redraw=resource_at(m,h,d-1,r);redraw.discards++;
        if(resource_better(redraw,value))value=redraw;
    }
    return value;
}
static bool resource_build(const double*law,int hands,int discards,ResourceModel*m) {
    memset(m,0,sizeof(*m));
    if(!law||!resource_allowed(hands,discards))return false;
    double mass=0;for(int b=0;b<=REDRAW_SCORE_BINS;b++) {
        if(!isfinite(law[b])||law[b]<0)return false;
        mass+=law[b];
    }
    if(fabs(mass-1)>1e-8)return false;
    m->hands=hands;m->discards=discards;
    size_t cells=(size_t)(m->hands+1)*(m->discards+1)*(REDRAW_SCORE_BINS+1);
    m->values=calloc(cells,sizeof(*m->values));if(!m->values)return false;
    for(int h=0;h<=m->hands;h++)for(int d=0;d<=m->discards;d++) {
        ResourceValue *row=&m->values[((size_t)h*(m->discards+1)+d)*(REDRAW_SCORE_BINS+1)];
        row[0].clear=1;
        for(int r=1;r<=REDRAW_SCORE_BINS;r++) {
            if(!h) {row[r].residual=r;continue;}
            ResourceValue value={0};
            for(int b=0;b<=REDRAW_SCORE_BINS;b++)if(law[b]) {
                ResourceValue option=resource_observed(m,h,d,r,b);double p=law[b]/mass;
                value.clear+=p*option.clear;value.residual+=p*option.residual;
                value.hands+=p*option.hands;value.discards+=p*option.discards;
            }
            row[r]=value;
        }
    }
    return true;
}
static bool resource_model(const Stateg*s,const Choice*play,ResourceModel*m) {
    /* Renewal requires a fixed set of legal types after the next play. */
    if(s->forbid_repeat_hand_types || (s->hand_type_commitment && !s->forbidden_hand_types) ||
       s->required_card_mask||!resource_allowed(s->hands,s->discard))return false;
    double law[REDRAW_SCORE_BINS+1]={0},mean=0,chance=0,close=0;int favorable=0;
    uint64_t mask=0;for(Node*n=play->selected.start;n;n=n->next)mask|=UINT64_C(1)<<*(int*)n->data;
    if(!redraw_bound(s,play,mask,&mean,&chance,&close,&favorable,NULL,0,NULL,law,true))return false;
    rank_score_envelope(s,(unsigned)mask,true,law);
    return resource_build(law,s->hands,s->discard,m);
}
static ResourceValue resource_current(const ResourceModel*m,const double*law,bool discard) {
    ResourceValue value={0};double mass=0;
    for(int b=0;b<=REDRAW_SCORE_BINS;b++)mass+=law[b];
    if(!mass) {value.residual=REDRAW_SCORE_BINS;return value;}
    for(int b=0;b<=REDRAW_SCORE_BINS;b++)if(law[b]) {
        ResourceValue option=discard?resource_observed(m,m->hands,m->discards-1,REDRAW_SCORE_BINS,b):
            resource_play(m,m->hands,m->discards,REDRAW_SCORE_BINS,b);
        double p=law[b]/mass;
        value.clear+=p*option.clear;value.residual+=p*option.residual;
        value.hands+=p*option.hands;value.discards+=p*(option.discards+discard);
    }
    return value;
}

bool score_resource_comparison(const double*future,const double*current,const double*redraw,
                               int hands,int discards,double*out) {
    if(!current||!redraw||!out)return false;
    for(int i=0;i<2;i++) {
        const double*law=i?redraw:current;double mass=0;
        for(int b=0;b<=REDRAW_SCORE_BINS;b++) {if(!isfinite(law[b])||law[b]<0)return false;mass+=law[b];}
        if(fabs(mass-1)>1e-8)return false;
    }
    ResourceModel model;if(!resource_build(future,hands,discards,&model))return false;
    ResourceValue a=resource_current(&model,current,false),b=resource_current(&model,redraw,true);
    out[0]=a.clear;out[1]=b.clear;out[2]=a.residual;out[3]=b.residual;
    out[4]=a.hands;out[5]=b.hands;out[6]=a.discards;out[7]=b.discards;
    free(model.values);return true;
}

static bool statistical_discard(const Stateg *state,Choice *best,List *discarded) {
    int hand=tam(&state->cards_in_hand);
    if(state->hands>0) {
        best->discard_pace_target=state->target_score/state->hands;
        double pace_probability=0;
        if(current_pace_probability(state,best,best->discard_pace_target,&pace_probability))
            best->discard_current_pace_probability=pace_probability;
    }
    if (hand>63 || !tam(&state->deck)) return false;
    for (Node *n=state->deck.start;n;n=n->next) {
        const Card *c=n->data;
        if (c->level<2 || c->level>14 || (c->nipe>=4 && c->enchant!=ENCHANT_STONE)) {
            best->discard_reason="remaining_deck_distribution_unknown";
            return false;
        }
    }
    uint64_t protected=0,masks[256];int count=0;
    List scoring;ini(&scoring);classify_choice(state,best,&scoring);
    for (int i=0;i<hand;i++)
        if (has(&scoring,i)) protected|=UINT64_C(1)<<i;
    clear(&scoring);
    for (int i=0;i<hand;i++)add_mask(masks,&count,UINT64_C(1)<<i);
    for (int goal=-1;goal<14;goal++) {
        uint64_t mask=0;int selected=0;
        for (int i=0;i<hand && selected<5;i++) {
            const Card *c=get(&state->cards_in_hand,i);
            bool keep=protected&(UINT64_C(1)<<i);
            if (goal>=0 && goal<4) keep|=c->nipe==goal || c->enchant==ENCHANT_WILD;
            if (goal>=4) {
                int low=goal-3; /* 1..10; Ace also represents one in wheel. */
                int rank=c->level==14 && low==1 ? 1 : c->level;
                keep|=rank>=low && rank<low+5;
            }
            if (!keep) { mask|=UINT64_C(1)<<i;selected++; }
        }
        add_mask(masks,&count,mask);
    }
    /* Rank-focused alternatives may replace the current scoring cards too.
       A held effect is a scored tradeoff, never an absolute card lock. */
    for(int r=2;r<=14;r++)for(int t=r;t<=14;t++) {
        uint64_t keep=0;int present=0;
        for(int i=0;i<hand;i++) {const Card*c=get(&state->cards_in_hand,i);
            if(c->enchant!=ENCHANT_STONE&&(c->level==r||c->level==t)) {keep|=UINT64_C(1)<<i;present++;}}
        if(!present)continue;
        for(Node*n=best->selected.start;n&&present<hand-5;n=n->next) {
            uint64_t bit=UINT64_C(1)<<*(int*)n->data;if(!(keep&bit)) {keep|=bit;present++;}}
        uint64_t mask=((UINT64_C(1)<<hand)-1)&~keep;
        if(hand-present<=5)add_mask(masks,&count,mask);
    }
    if(state->required_card_mask) {
        uint64_t forced=state->required_card_mask,extra=forced;
        count=0;add_mask(masks,&count,forced);
        int number=0;for(int i=0;i<hand;i++)number+=!!(extra&(UINT64_C(1)<<i));
        for(int i=0;i<hand && number<5;i++)if(!(extra&(UINT64_C(1)<<i)) &&
            !has(&best->selected,i) && !valuable_held_card(state,best,i)) {extra|=UINT64_C(1)<<i;number++;}
        add_mask(masks,&count,extra);
    }
    int guided_count=count;
    /* In a small fully observed population, include every physical discard
       choice. Larger pools keep the existing guided masks and exact bounds. */
    if(hand<=8 && tam(&state->deck)<=8 && !state->required_card_mask)
        for(unsigned mask=1;mask<(1u<<hand);mask++) {
            int removed=0;for(int j=0;j<hand;j++)removed+=!!(mask&(1u<<j));
            if(removed<=5)add_mask(masks,&count,mask);
        }
    bool score_order=score_monotone_policy(state);
    double old=best->stats.expected_capped_score;
    double current_pace=best->discard_current_pace_probability;
    double best_mean=old,best_close=best->stats.win_probability,best_pace=current_pace;
    uint64_t selected_mask=0;
    ResourceModel model;bool modelled=resource_model(state,best,&model);
    ResourceValue current_value={0},selected_value={0},reported_value={0};bool reported=false;
    if(modelled) {
        double law[REDRAW_SCORE_BINS+1]={0};score_mass(state,best,state->target_score,1,law);
        current_value=selected_value=resource_current(&model,law,false);
        best->discard_resource_model=true;best->play_model_clearance=current_value.clear;
        best->play_model_hands=current_value.hands;best->discard_model_clearance=-1;
        best->play_model_residual=current_value.residual*state->target_score/REDRAW_SCORE_BINS;
    }
    best->discard_expected_score_gain=0;
    best->redraw_pace_probability_lower_bound=-1;
    best->discard_reason=current_pace>=1-1e-12 && !state->required_card_mask ?
        "current_play_guarantees_remaining_score_pace" : "no_statistical_discard_improvement";
    int selections=0;
    for(int k=1;k<=5 && k<=hand;k++)selections+=(int)draw_choose(hand,k);
    int jokers=tam(&state->jockers);
    long double work=3.0L*selections*(1+jokers*(long double)(jokers-1)/2);
    int exact_budget=(int)(REDRAW_EXACT_BUDGET/work);
    for (int i=0;i<count;i++) {
        double mean=0,chance=0,close=0,pace_chance=0;int favorable=0;
        double law[REDRAW_SCORE_BINS+1]={0};
        RedrawLaw exact;
        bool integrated=exact_budget>0 && redraw_law(state,masks[i],
            exact_budget<REDRAW_EXACT_LIMIT?exact_budget:REDRAW_EXACT_LIMIT,&exact);
        if(integrated) {
            exact_budget-=exact.outcomes;mean=exact.mean;close=exact.closure;pace_chance=exact.pace;
            chance=close; /* Closure event, not an independent rank event. */
            memcpy(law,exact.score_mass,sizeof(law));
        }
        if(!integrated && i>=guided_count)continue;
        if (!integrated && !redraw_bound(state,best,masks[i],&mean,&chance,&close,&favorable,NULL,
                          best->discard_pace_target,&pace_chance,law,false)) continue;
        if(!integrated&&modelled) {
            rank_score_envelope(state,(unsigned)masks[i],false,law);
            double moment=0;for(int b=0;b<=REDRAW_SCORE_BINS;b++)moment+=law[b]*state->target_score*b/REDRAW_SCORE_BINS;
            mean=fmax(mean,moment);close=fmax(close,law[REDRAW_SCORE_BINS]);
        }
        if (!best->redraw_bound_available || mean>best->redraw_expected_score_lower_bound) {
            best->redraw_bound_available=true;
            best->redraw_exact=integrated;
            best->redraw_improvement_probability=chance;
            best->redraw_expected_score_lower_bound=mean;
            best->redraw_closure_probability_lower_bound=close;
            best->redraw_pace_probability_lower_bound=pace_chance;
            best->discard_expected_score_gain=mean-old;
            best->redraw_favorable_cards=favorable;
        }
        const double eps=1e-12;
        bool guaranteed_close=close>=1-eps;
        if(!integrated && !guaranteed_close && !score_order && (masks[i]&(masks[i]-1)))continue;
        ResourceValue value={0};
        if(modelled) {
            value=resource_current(&model,law,true);
            if(!reported||resource_better(value,reported_value)) {
                reported=true;reported_value=value;best->discard_model_clearance=value.clear;
                best->discard_model_hands=value.hands;best->discard_model_discards=value.discards;
                best->discard_model_residual=value.residual*state->target_score/REDRAW_SCORE_BINS;
            }
            if(!resource_better(value,selected_value))continue;
        } else {
            if(close+eps<best->stats.win_probability)continue;
            if(!guaranteed_close && pace_chance+eps<current_pace)continue;
            if(!guaranteed_close && pace_chance<=current_pace+eps && mean<=old+eps)continue;
            if(selected_mask && (close<best_close-eps ||
               (fabs(close-best_close)<=eps && (pace_chance<best_pace-eps ||
                (fabs(pace_chance-best_pace)<=eps && mean<=best_mean+eps)))))continue;
        }
        selected_mask=masks[i];best_mean=mean;best_close=close;best_pace=pace_chance;
        if(modelled)selected_value=value;
        best->redraw_bound_available=true;best->redraw_exact=integrated;
        best->redraw_improvement_probability=chance;
        best->redraw_expected_score_lower_bound=mean;
        best->redraw_closure_probability_lower_bound=close;
        best->redraw_pace_probability_lower_bound=pace_chance;
        best->redraw_favorable_cards=favorable;
    }
    if(modelled)free(model.values);
    if (!selected_mask) {
        if(modelled)best->discard_reason="native_score_law_preserves_resources";
        return false;
    }
    clear(discarded);
    for (int i=0;i<hand;i++) if ((selected_mask>>i)&1) add(discarded,&i,sizeof(i));
    best->discard_expected_score_gain=best_mean-old;
    best->discard_reason=modelled?"native_score_law_resource_comparison":best_close>=1-1e-12 ? "native_redraw_guarantees_blind_closure" :
        best_pace>current_pace+1e-12 ? "native_redraw_improves_score_pace_probability" :
        "native_redraw_improves_expected_score_below_pace";
    return true;
}

/* Rank occupancy integrates count combinations, not successor game states.
   A rank with >=2 copies supplies one pair, >=3 a triple, and so on. */
static long double rank_choose(int n,int k) {
    if (k<0 || k>n) return 0;
    long double value=1;
    for (int i=1;i<=k;i++) value=value*(n-i+1)/i;
    return value;
}

static double locked_rank_probability(const int *kept,const int *pool,int total,int draws,unsigned int wanted) {
    long double dp[6][3][2][2][2]={0},next[6][3][2][2][2];
    dp[0][0][0][0][0]=1;
    for (int rank=0;rank<15;rank++) {
        if (rank==1) continue;
        long double coefficient[6];
        for (int k=0;k<=draws;k++) coefficient[k]=rank_choose(pool[rank],k);
        for (int d=0;d<=draws;d++) for (int p=0;p<3;p++) for (int t=0;t<2;t++)
            for (int q=0;q<2;q++) for (int f=0;f<2;f++) next[d][p][t][q][f]=0;
        for (int d=0;d<=draws;d++) for (int p=0;p<3;p++) for (int t=0;t<2;t++)
            for (int q=0;q<2;q++) for (int f=0;f<2;f++) {
                long double ways=dp[d][p][t][q][f];
                if (!ways) continue;
                for (int k=0;k+d<=draws && k<=pool[rank];k++) {
                    int count=rank ? kept[rank]+k : 0;
                    int pairs=p+(count>=2);if (pairs>2) pairs=2;
                    next[d+k][pairs][t || count>=3][q || count>=4][f || count>=5]+=ways*coefficient[k];
                }
            }
        for (int d=0;d<=draws;d++) for (int p=0;p<3;p++) for (int t=0;t<2;t++)
            for (int q=0;q<2;q++) for (int f=0;f<2;f++) dp[d][p][t][q][f]=next[d][p][t][q][f];
    }
    long double favorable=0;
    for (int p=0;p<3;p++) for (int t=0;t<2;t++) for (int q=0;q<2;q++) for (int f=0;f<2;f++) {
        bool legal=((wanted&(1u<<PAIR)) && p>=1) || ((wanted&(1u<<TWO_PAIR)) && p>=2) ||
            ((wanted&(1u<<THREE_OF_A_KIND)) && t) || ((wanted&(1u<<FULL_HOUSE)) && p>=2 && t) ||
            ((wanted&(1u<<FOUR_OF_A_KIND)) && q) || ((wanted&(1u<<FIVE_OF_A_KIND)) && f);
        if (legal) favorable+=dp[draws][p][t][q][f];
    }
    return (double)fminl(1,favorable/rank_choose(total,draws));
}

typedef struct { unsigned short mask; long double mass; } PairMass;
/* Exact union of qualifying rank-pair edges, by occupancy coefficients. */
static double pair_edge_probability(const int *kept,const int *pool,int total,int draws,const unsigned *edges) {
    bool any=false;for(int r=0;r<13;r++)any|=edges[r]!=0;if(!any)return 0;
    size_t capacity=(size_t)(draws+1)*8192;
    PairMass *a=calloc(capacity,sizeof(*a)),*b=calloc(capacity,sizeof(*b));int *lookup=malloc(capacity*sizeof(*lookup));
    if(!a||!b||!lookup) {free(a);free(b);free(lookup);return -1;}
    int counts[6]={1},next[6];a[0]=(PairMass){0,1};
    for(int rank=0;rank<15;rank++) {
        if(rank==1)continue;
        memset(lookup,255,capacity*sizeof(*lookup));memset(next,0,sizeof(next));
        for(int d=0;d<=draws;d++)for(int at=0;at<counts[d];at++) {
            PairMass current=a[d*8192+at];
            for(int k=0;k+d<=draws&&k<=pool[rank];k++) {
                unsigned mask=current.mask;
                if(rank>=2 && kept[rank]+k>=2) {
                    if(edges[rank-2]&mask)continue;
                    mask|=1u<<(rank-2);
                }
                int cell=(d+k)*8192+(int)mask,index=lookup[cell];
                if(index<0) {index=next[d+k]++;lookup[cell]=index;b[(d+k)*8192+index]=(PairMass){(unsigned short)mask,0};}
                b[(d+k)*8192+index].mass+=current.mass*rank_choose(pool[rank],k);
            }
        }
        PairMass *swap=a;a=b;b=swap;memcpy(counts,next,sizeof(counts));
    }
    long double miss=0;for(int at=0;at<counts[draws];at++)miss+=a[draws*8192+at].mass;
    free(a);free(b);free(lookup);return (double)fminl(1,fmaxl(0,1-miss/rank_choose(total,draws)));
}

/* Pessimistic current-action response for each possible Two Pair rank class.
   New-rank Chips use the minimum across the public unordered pool. A rank
   with any debuffed card gets zero Chips/activations. Unknown enhancement,
   edition and suit bonuses are omitted. These
   are lower-bound coefficients, never guessed next-card identities. */
static bool pair_response_edges(const Stateg *state,const Choice *protected_play,unsigned mask,int draws,
        unsigned *closing,unsigned *paced,unsigned *growing,double *growth_floor,double pace_target) {
    if(!redraw_order_invariant(state))return false;
    int held[15]={0},pool[15]={0};double floor_chips[15]={0};bool debuffed_rank[15]={0};Stateg probe=*state;ini(&probe.cards_in_hand);ini(&probe.deck);ini(&probe.items);
    probe.discard--;probe.hand_type_commitment=true;
    int original_to_kept[16];
    for(int i=0;i<tam(&state->cards_in_hand);i++) {
        original_to_kept[i]=-1;
        if(mask&(1u<<i))continue;
        Card*c=get(&state->cards_in_hand,i);original_to_kept[i]=tam(&probe.cards_in_hand);add(&probe.cards_in_hand,c,sizeof(*c));
        if(c->enchant!=ENCHANT_STONE)held[c->level]++;
    }
    for(Node*n=state->deck.start;n;n=n->next) {
        const Card*c=n->data;if(c->enchant==ENCHANT_STONE||c->level<2||c->level>14)continue;
        int rank=c->level;
        if(!pool[rank] || c->chips<floor_chips[rank])floor_chips[rank]=c->chips;
        debuffed_rank[rank]|=c->debuffed;pool[rank]++;
    }
    int total=tam(&state->deck),kept=tam(&probe.cards_in_hand);
    for(Node*n=state->deck.start;n&&tam(&probe.deck)<total-draws;n=n->next)add(&probe.deck,n->data,sizeof(Card));
    for(Node*n=state->jockers.start;n;n=n->next) {
        const Jocker*j=n->data;
        if(j->effect==JOCKER_RAISED_FIST || j->effect==JOCKER_BLACKBOARD_XMULT || j->effect==JOCKER_FOUR_FINGERS ||
           j->effect==JOCKER_DISCARD_DECAY_XMULT || (j->effect==JOCKER_HELD_LEVEL_MULT&&j->amount<0) ||
           (j->effect==JOCKER_SCORED_SUIT_MULT&&j->amount<0) ||
           ((j->effect==JOCKER_SEEING_DOUBLE_MULT||j->effect==JOCKER_IDOL)&&j->amount<1)) {clear(&probe.cards_in_hand);clear(&probe.deck);return false;}
    }
    if(protected_play) {
        Choice retained=*protected_play;ini(&retained.selected);
        for(Node*n=protected_play->selected.start;n;n=n->next) {int i=original_to_kept[*(int*)n->data];if(i>=0)add(&retained.selected,&i,sizeof(i));}
        bool safe=evaluate_action(&probe,&retained)&&retained.stats.win_probability==1;
        clear(&retained.selected);if(!safe) {clear(&probe.cards_in_hand);clear(&probe.deck);return false;}
    }
    for(int r=0;r<13;r++)closing[r]=paced[r]=growing[r]=0;
    *growth_floor=0;
    for(int r=2;r<=14;r++)for(int t=r+1;t<=14;t++) {
        int missing=(held[r]<2?2-held[r]:0)+(held[t]<2?2-held[t]:0);
        if(missing>draws || held[r]+pool[r]<2 || held[t]+pool[t]<2)continue;
        int ranks[2]={r,t};
        for(int group=0;group<2;group++)for(int need=held[ranks[group]];need<2;need++) {
            int rank=ranks[group];
            Card coefficient={.level=(uint8_t)rank,.chips=debuffed_rank[rank]?0:floor_chips[rank],.nipe=4,.debuffed=debuffed_rank[rank]};
            add(&probe.cards_in_hand,&coefficient,sizeof(coefficient));
        }
        int slots_r[16],slots_t[16],nr=0,nt=0;
        for(int i=0;i<tam(&probe.cards_in_hand);i++) {const Card*c=get(&probe.cards_in_hand,i);if(c->enchant==ENCHANT_STONE)continue;if(c->level==r)slots_r[nr++]=i;if(c->level==t)slots_t[nt++]=i;}
        double best_floor=-1,best_growth=0;
        for(int a=0;a<nr;a++)for(int b=a+1;b<nr;b++)for(int c=0;c<nt;c++)for(int d=c+1;d<nt;d++) {
            Choice play;choice_init(&play);int slots[4]={slots_r[a],slots_r[b],slots_t[c],slots_t[d]};
            for(int k=0;k<4;k++)add(&play.selected,&slots[k],sizeof(int));
            if(protected_play)for(Node*n=protected_play->selected.start;n;n=n->next) {int i=original_to_kept[*(int*)n->data];if(i>=0&&!has(&play.selected,i))add(&play.selected,&i,sizeof(i));}
            if(tam(&play.selected)<=5 && optimize_play_order(&probe,&play,false) && play.stats.minimum_score>best_floor) {
                best_floor=play.stats.minimum_score;best_growth=play.stats.permanent_mult-(protected_play?protected_play->stats.permanent_mult:0);
            }
            choice_clear(&play);
        }
        if(best_floor>=state->target_score) {
            closing[r-2]|=1u<<(t-2);closing[t-2]|=1u<<(r-2);
            if(best_growth>0) {growing[r-2]|=1u<<(t-2);growing[t-2]|=1u<<(r-2);if(!*growth_floor||best_growth<*growth_floor)*growth_floor=best_growth;}
        }
        if(best_floor>=(pace_target>0?pace_target:state->target_score/state->hands)) {paced[r-2]|=1u<<(t-2);paced[t-2]|=1u<<(r-2);}
        while(tam(&probe.cards_in_hand)>kept)remove_at(&probe.cards_in_hand,tam(&probe.cards_in_hand)-1);
    }
    clear(&probe.cards_in_hand);clear(&probe.deck);return true;
}

/* Current retained-card score only: no draw, no guessed identities.
   Unconstrain the classified type solely to measure known-card quality. */
static void retained_quality(const Stateg *state,unsigned mask,double *minimum,double *mean) {
    Stateg probe=*state;ini(&probe.cards_in_hand);ini(&probe.items);
    probe.forbidden_hand_types=0;probe.required_card_mask=0;probe.hand_type_commitment=true;probe.target_score=0;
    for(int i=0;i<tam(&state->cards_in_hand);i++)if(!(mask&(1u<<i)))add(&probe.cards_in_hand,get(&state->cards_in_hand,i),sizeof(Card));
    Choice measured;choice_init(&measured);
    bool found=choose_action_policy(&probe,false,&measured,NULL,false,false);
    *minimum=found ? measured.stats.minimum_score : 0;*mean=found ? measured.stats.expected_awarded_score : 0;
    choice_clear(&measured);clear(&probe.cards_in_hand);
}

/* No legal current play: recover an allowed rank type without wasting a hand.
   Probability concerns TYPE AVAILABILITY, never winning the blind. */
static bool recover_locked_rank(const Stateg *state,Choice *best) {
    unsigned int rank_types=(1u<<PAIR)|(1u<<TWO_PAIR)|(1u<<THREE_OF_A_KIND)|
        (1u<<FULL_HOUSE)|(1u<<FOUR_OF_A_KIND)|(1u<<FIVE_OF_A_KIND);
    unsigned int wanted=(~state->forbidden_hand_types)&rank_types;
    int hand=tam(&state->cards_in_hand),total=tam(&state->deck),pool[15]={0},held[15]={0};
    if (state->required_card_mask) return false;
    if ((!state->hand_type_commitment && !state->forbid_repeat_hand_types) || !state->forbidden_hand_types || !wanted ||
        state->required_play_count || state->discard<=0 || !total || hand>16) return false;
    for (Node *n=state->deck.start;n;n=n->next) {
        const Card *c=n->data;
        if (c->enchant!=ENCHANT_STONE && (c->level<2 || c->level>14)) return false;
        pool[c->enchant==ENCHANT_STONE ? 0 : c->level]++;
    }
    for (Node *n=state->cards_in_hand.start;n;n=n->next) {
        const Card *c=n->data;
        if (c->enchant!=ENCHANT_STONE && (c->level<2 || c->level>14)) return false;
        held[c->enchant==ENCHANT_STONE ? 0 : c->level]++;
    }
    double probability=0,quality_min=0,quality_mean=0,closing_best=0,pace_best=0;unsigned int selected=0;int fewest=6;
    for (unsigned int mask=1;mask<(1u<<hand);mask++) {
        int discarded=0,kept[15];
        for (int i=0;i<15;i++) kept[i]=held[i];
        for (int i=0;i<hand;i++) if ((mask>>i)&1) {
            const Card *c=get(&state->cards_in_hand,i);
            kept[c->enchant==ENCHANT_STONE ? 0 : c->level]--;discarded++;
        }
        int draws=replacement_draws(state,discarded);if(draws>total)draws=total;
        if (discarded>5 || draws<1) continue;
        double chance=locked_rank_probability(kept,pool,total,draws,wanted);
        double close=0,pace=0;
        if(wanted==(1u<<TWO_PAIR)) {
            unsigned closing[13],paced[13],growing[13];double growth=0;
            if(pair_response_edges(state,NULL,mask,draws,closing,paced,growing,&growth,0)) {
                close=pair_edge_probability(kept,pool,total,draws,closing);pace=pair_edge_probability(kept,pool,total,draws,paced);
                if(close<0||pace<0)continue;
            }
        }
        bool same_close=fabs(close-closing_best)<=1e-12,same_pace=fabs(pace-pace_best)<=1e-12;
        bool improves=close>closing_best+1e-12 || (same_close && pace>pace_best+1e-12);
        bool equal=same_close && same_pace && chance>0 && fabs(chance-probability)<=1e-12;
        if(!improves && (!same_close || !same_pace || chance+1e-12<probability || (equal&&discarded>fewest)))continue;
        double qmin=0,qmean=0;retained_quality(state,mask,&qmin,&qmean);
        if (improves || (same_close&&same_pace&&chance>probability+1e-12) || (equal && (discarded<fewest || qmin>quality_min || (qmin==quality_min&&qmean>quality_mean)))) {
            probability=chance;selected=mask;fewest=discarded;quality_min=qmin;quality_mean=qmean;closing_best=close;pace_best=pace;
        }
    }
    if (!selected || probability<=0) return false;
    clear(&best->selected);
    for (int i=0;i<hand;i++) if ((selected>>i)&1) add(&best->selected,&i,sizeof(i));
    best->discard_action=true;best->improvement_probability=probability;
    best->improvement_budget_probability=probability;
    best->discard_reason="restore_locked_rank_type_from_public_pool";
    best->recovery_retained_minimum=quality_min;best->recovery_retained_mean=quality_mean;
    best->rank_recovery_closure_lower=closing_best;best->rank_recovery_pace_probability=pace_best;
    return true;
}

/* Pareto improvement of exact public rank-pattern availability on the next
   deal. Current score/return must be identical. No guessed draw identities.
   The certificate concerns rank patterns, not future score or run victory. */
static void free_play_fillers(const Stateg *state,bool fewest,Choice *best) {
    int hand=tam(&state->cards_in_hand),total=tam(&state->deck),pool[15]={0};
    if (fewest || best->discard_action || best->item>=0 || best->swap_first>=0 || state->hands<=1 ||
        state->required_card_mask || best->stats.win_probability==1 || hand>16 || !total || tam(&best->selected)>=5) return;
    for (Node *n=state->deck.start;n;n=n->next) {
        const Card *c=n->data;
        if (c->enchant!=ENCHANT_STONE && (c->level<2 || c->level>14)) return;
        pool[c->enchant==ENCHANT_STONE ? 0 : c->level]++;
    }
    uint64_t original=0,eligible=0;int suits[4]={0};unsigned ranks=0;
    for (Node *n=best->selected.start;n;n=n->next) original|=UINT64_C(1)<<*(int *)n->data;
    for (int i=0;i<hand;i++) if (!(original&(UINT64_C(1)<<i))) {
        const Card *c=get(&state->cards_in_hand,i);
        if (c->level<2 || c->level>14) return;
        if (c->enchant!=ENCHANT_STONE) {ranks|=1u<<c->level;if(c->nipe<4)suits[c->nipe]++;}
    }
    unsigned protect_straight=0;
    for (int low=1;low<=10;low++) {
        unsigned mask=0;int present=0;
        for (int j=0;j<5;j++) {int rank=low+j==1 ? 14 : low+j;mask|=1u<<rank;present+=!!(ranks&(1u<<rank));}
        if (present>=4) protect_straight|=mask;
    }
    for (int i=0;i<hand;i++) if (!(original&(UINT64_C(1)<<i)) && !valuable_held_card(state,best,i)) {
        const Card *c=get(&state->cards_in_hand,i);
        if ((c->nipe<4 && suits[c->nipe]>=4) || (protect_straight&(1u<<c->level))) continue;
        eligible|=UINT64_C(1)<<i;
    }
    int types[6]={PAIR,TWO_PAIR,THREE_OF_A_KIND,FULL_HOUSE,FOUR_OF_A_KIND,FIVE_OF_A_KIND};
    double baseline[6],attained[6];bool initialized=false;int original_count=tam(&best->selected),extra=0;
    Choice trial=*best;ini(&trial.selected);
    for (uint64_t mask=0;mask<(UINT64_C(1)<<hand);mask++) {
        if (mask&~eligible) continue;
        int count=0;for(int i=0;i<hand;i++) count+=!!(mask&(UINT64_C(1)<<i));
        if(count+original_count>5)continue;
        int ordinary=state->cards_in_hands_regular-(hand-original_count-count);
        int draws=replacement_draws(state,ordinary);if(draws>total)draws=total;
        if(draws<0 || draws>5)continue;
        clear(&trial.selected);
        for(Node *n=best->selected.start;n;n=n->next) if (original&(UINT64_C(1)<<*(int*)n->data)) add(&trial.selected,n->data,sizeof(int));
        for(int i=0;i<hand;i++)if(mask&(UINT64_C(1)<<i))add(&trial.selected,&i,sizeof(i));
        if(mask && (!evaluate_action(state,&trial) || trial.stats.scored_card_mask!=best->stats.scored_card_mask ||
            trial.stats.hand!=best->stats.hand || trial.stats.win_probability!=best->stats.win_probability ||
            trial.stats.minimum_score!=best->stats.minimum_score || trial.stats.maximum_score!=best->stats.maximum_score ||
            trial.stats.expected_awarded_score!=best->stats.expected_awarded_score || trial.stats.expected_money!=best->stats.expected_money ||
            trial.stats.permanent_mult!=best->stats.permanent_mult || trial.stats.permanent_xmult!=best->stats.permanent_xmult))continue;
        int kept[15]={0};
        for(int i=0;i<hand;i++)if(!((mask|original)&(UINT64_C(1)<<i))) {
            const Card *c=get(&state->cards_in_hand,i);kept[c->enchant==ENCHANT_STONE ? 0 : c->level]++;
        }
        double probability[6];bool dominates=true,strict=false;
        for(int k=0;k<6;k++) {
            probability[k]=locked_rank_probability(kept,pool,total,draws,1u<<types[k]);
            if(initialized) {if(probability[k]+1e-12<attained[k])dominates=false;if(probability[k]>attained[k]+1e-12)strict=true;}
        }
        if(!initialized) {for(int k=0;k<6;k++)baseline[k]=attained[k]=probability[k];initialized=true;continue;}
        if(!dominates || !strict)continue;
        clear(&best->selected);for(Node*n=trial.selected.start;n;n=n->next)add(&best->selected,n->data,sizeof(int));
        best->stats=trial.stats;for(int k=0;k<6;k++)attained[k]=probability[k];extra=count;
    }
    if(initialized && extra) {best->filler_count=extra;best->filler_pair_before=baseline[0];best->filler_pair_after=attained[0];}
    clear(&trial.selected);
}

typedef struct {int kept[6],pool[6],draws,total,required,colors;long double favorable;} SuitLaw;
static void suit_terms(SuitLaw*law,int category,int left,long double mass,int*drawn) {
    if(category==5) {
        if(left>law->pool[5])return;
        bool found=false;
        for(int s=0;s<law->colors;s++)found|=law->kept[s]+drawn[s]+law->kept[4]+drawn[4]>=law->required;
        if(found)law->favorable+=mass*rank_choose(law->pool[5],left);
        return;
    }
    for(int k=0;k<=left&&k<=law->pool[category];k++) {drawn[category]=k;suit_terms(law,category+1,left-k,mass*rank_choose(law->pool[category],k),drawn);}
}
static int suit_bucket(const Card*c,bool smeared) {
    if(c->enchant==ENCHANT_STONE)return 5;
    if(c->enchant==ENCHANT_WILD&&!c->debuffed)return 4;
    if(c->nipe>=4)return -1;
    return smeared?(c->nipe==0||c->nipe==2?0:1):c->nipe;
}
static bool recover_locked_flush(const Stateg*state,Choice*best) {
    unsigned allowed=(~state->forbidden_hand_types)&((1u<<POKER_TYPE_COUNT)-1);
    int hand=tam(&state->cards_in_hand),total=tam(&state->deck),required=5;bool smeared=false;
    if((!state->hand_type_commitment&&!state->forbid_repeat_hand_types)||allowed!=(1u<<FLUSH)||state->discard<=0||!total||hand>16||state->required_card_mask||state->required_play_count)return false;
    for(Node*n=state->jockers.start;n;n=n->next) {int e=((Jocker*)n->data)->effect;required=e==JOCKER_FOUR_FINGERS?4:required;smeared|=e==JOCKER_SMEARED;}
    SuitLaw law={.required=required,.colors=smeared?2:4,.total=total};
    for(Node*n=state->deck.start;n;n=n->next) {int b=suit_bucket(n->data,smeared);if(b<0)return false;law.pool[b]++;}
    unsigned selected=0;double highest=-1;int least=6;
    for(unsigned mask=1;mask<(1u<<hand);mask++) {
        int discarded=0;memset(law.kept,0,sizeof(law.kept));
        for(int i=0;i<hand;i++)if(mask&(1u<<i))discarded++;else {int b=suit_bucket(get(&state->cards_in_hand,i),smeared);if(b<0)return false;law.kept[b]++;}
        int draws=replacement_draws(state,discarded);if(draws>total)draws=total;
        if(discarded>5||draws<1)continue;
        law.draws=draws;law.favorable=0;int drawn[6]={0};suit_terms(&law,0,draws,1,drawn);
        double p=(double)(law.favorable/rank_choose(total,draws));
        if(p>highest+1e-12 || (p>0&&fabs(p-highest)<=1e-12&&discarded<least)) {selected=mask;highest=p;least=discarded;}
    }
    if(!selected||highest<=0)return false;
    clear(&best->selected);for(int i=0;i<hand;i++)if(selected&(1u<<i))add(&best->selected,&i,sizeof(i));
    best->discard_action=true;best->improvement_probability=highest;best->improvement_budget_probability=-1;
    best->discard_reason="restore_locked_flush_suit_from_public_pool";return true;
}

static bool protected_growth_discard(const Stateg *state,Choice *best,List *discarded) {
    if(!redraw_order_invariant(state))return false;
    bool growth=false;int hand=tam(&state->cards_in_hand);
    if(hand>16 || state->required_card_mask || state->discard<=0 || best->stats.win_probability!=1 || best->stats.permanent_mult>0) return false;
    for(Node*n=state->jockers.start;n;n=n->next) {
        const Jocker*j=n->data;
        if(j->effect==JOCKER_HAND_GROWTH && j->hand==TWO_PAIR && j->amount>0)growth=true;
        /* Green Joker's discard decay is not a represented monotone witness. */
        if(j->effect==JOCKER_HAND_GROWTH && j->hand==HIGH_CARD)return false;
    }
    if(!growth)return false;
    uint64_t protected=0;
    for(int i=0;i<hand;i++)if(has(&best->selected,i)||valuable_held_card(state,best,i))protected|=UINT64_C(1)<<i;
    for(Node*n=state->deck.start;n;n=n->next) {const Card*c=n->data;if(c->level<2||c->level>14)return false;}
    double highest=0;uint64_t selected=0;int least=6;
    for(uint64_t mask=1;mask<(UINT64_C(1)<<hand);mask++) {
        if(mask&protected)continue;
        int discarded=0;for(int i=0;i<hand;i++)discarded+=!!(mask&(UINT64_C(1)<<i));
        int draws=replacement_draws(state,discarded);if(draws>tam(&state->deck))draws=tam(&state->deck);
        if(discarded>5 || draws<1)continue;
        double mean=0,chance=0,close=0,gain=0;int favorable=0;
        int kept_ranks[15]={0},pool_ranks[15]={0};
        for(int i=0;i<hand;i++)if(!(mask&(UINT64_C(1)<<i))) {const Card*c=get(&state->cards_in_hand,i);kept_ranks[c->enchant==ENCHANT_STONE?0:c->level]++;}
        for(Node*n=state->deck.start;n;n=n->next) {const Card*c=n->data;pool_ranks[c->enchant==ENCHANT_STONE?0:c->level]++;}
        unsigned closing[13],paced[13],growing[13];double floor=0;
        if(pair_response_edges(state,best,(unsigned)mask,draws,closing,paced,growing,&floor,0) && floor>0) {
            double event=pair_edge_probability(kept_ranks,pool_ranks,tam(&state->deck),draws,growing);
            if(event>0) {gain=event*floor;close=1;}
        }
        if(!gain && (!redraw_bound(state,best,mask,&mean,&chance,&close,&favorable,&gain,0,NULL,NULL,false)||close!=1))continue;
        if(gain>highest+1e-12 || (gain>0&&fabs(gain-highest)<=1e-12&&discarded<least)) {highest=gain;selected=mask;least=discarded;}
    }
    if(!selected)return false;
    clear(discarded);for(int i=0;i<hand;i++)if(selected&(UINT64_C(1)<<i))add(discarded,&i,sizeof(i));
    best->redraw_growth_lower_bound=highest;best->redraw_bound_available=true;best->redraw_closure_probability_lower_bound=1;
    best->discard_reason="preserved_certain_win_with_positive_permanent_growth";return true;
}

bool choose_blind_action(const Stateg *state,bool fewest_cards,bool allow_discard,Choice *best) {
    if (!choose_action_policy(state,fewest_cards,best,NULL,false,true))
        return allow_discard && (recover_locked_rank(state,best)||recover_locked_flush(state,best));
    /* Secure a publicly known Emperor copy before another Tarot changes
       Fool's target. This preparation creates no guessed inventory. */
    for(int at=0;at<tam(&state->items);at++) {
        const Item*i=get(&state->items,at);
        if(i->effect==ITEM_COPY_LAST&&i->copies_tarot_generator&&state->max_items-tam(&state->items)+1>0) {
            best->item=at;best->sell=best->sell_item=best->swap_first=best->swap_second=-1;
            best->lucky_first=best->lucky_second=-1;
            if(!evaluate_action(state,best))return false;
            best->discard_reason="copy_public_emperor_then_reobserve";return true;
        }
    }
    bool room=false;
    for(Node*n=state->items.start;n;n=n->next)room|=((Item*)n->data)->effect==ITEM_GENERATE_TAROT && state->max_items-tam(&state->items)+1<2;
    if(room&&best->item>=0) {
        const Item*i=get(&state->items,best->item);
        if(i->effect!=ITEM_GENERATE_TAROT&&i->effect!=ITEM_GENERATE_PLANET&&i->effect!=ITEM_COPY_LAST) {
            best->discard_reason="native_preparation_frees_generator_capacity";return true;
        }
    }
    /* These free preparations only reveal new public outcomes. Never pretend
       to know the generated cards/edition; execute once, then reobserve. */
    for (int at=0;at<tam(&state->items);at++) {
        const Item *item=get(&state->items,at);
        bool usable=(item->effect==ITEM_GENERATE_TAROT || item->effect==ITEM_GENERATE_PLANET || item->effect==ITEM_COPY_LAST) &&
                    state->max_items-tam(&state->items)+1>0;
        if (item->effect==ITEM_RANDOM_EDITION) {
            for (Node *n=state->jockers.start;n;n=n->next)
                if (((const Jocker *)n->data)->edit==EDIT_NONE) usable=true;
        }
        if (!usable) continue;
        best->item=at;best->sell=best->sell_item=best->swap_first=best->swap_second=-1;
        best->lucky_first=best->lucky_second=-1;
        if (!evaluate_action(state,best)) return false;
        best->discard_reason="random_consumable_then_reobserve";return true;
    }
    if (state->joker_sale_clears_debuff && best->stats.win_probability<1 &&
        best->stats.minimum_score*state->hands<state->target_score &&
        choose_debuff_clearing_sale(state,fewest_cards,best)) {
        best->discard_reason="sell_joker_to_clear_debuff_then_observe";return true;
    }
    if (best->item>=0 || best->swap_first>=0) {
        best->discard_reason="execute_preparation_then_observe";return true;
    }
    List scored,discarded;ini(&scored);ini(&discarded);classify_choice(state,best,&scored);
    for (int i=0;i<tam(&state->cards_in_hand) && tam(&discarded)<5;i++)
        if (!has(&scored,i) && !valuable_held_card(state,best,i)) add(&discarded,&i,sizeof(i));
    bool can_discard=false;
    if (!allow_discard) best->discard_reason="disabled";
    else if (state->discard<=0) best->discard_reason="no_discards_left";
    else if (best->stats.win_probability==1) {
        can_discard=protected_growth_discard(state,best,&discarded);
        if(!can_discard)best->discard_reason="current_play_wins";
    }
    else can_discard=statistical_discard(state,best,&discarded);
    /* Retain the old rank event as a diagnostic, never as a probability gate. */
    if (allow_discard && state->discard>0 && best->stats.win_probability<1 && tam(&discarded)>0) {
        int matches=0,total=tam(&state->deck),draws=replacement_draws(state,tam(&discarded));bool known=total>0;
        for (Node *n=state->deck.start;n;n=n->next) {
            const Card *c=n->data;bool match=false;
            if (c->level<2 || c->level>14) known=false;
            for (Node *k=scored.start;k;k=k->next) {
                const Card *held=get(&state->cards_in_hand,*(int *)k->data);
                if (held->enchant!=ENCHANT_STONE && c->enchant!=ENCHANT_STONE && held->level==c->level) match=true;
            }
            matches+=match;
        }
        if (known) {
            best->improvement_probability=rank_opportunity(total,matches,draws);
            int budget=state->discard>total/draws ? total : draws*state->discard;
            best->improvement_budget_probability=rank_opportunity(total,matches,budget);
        }
    }
    if (allow_discard && state->discard>0 && state->hands==1 && best->stats.win_probability==0 &&
        !tam(&discarded) && tam(&state->deck)>0)
        for (int i=0;i<tam(&state->cards_in_hand) && tam(&discarded)<5;i++)
            if (((const Card *)get(&state->cards_in_hand,i))->debuffed || !has(&scored,i)) add(&discarded,&i,sizeof(i));
    bool forced_escape=false;
    if(!can_discard && allow_discard && state->required_card_mask && state->discard>0 && state->hands==1 && best->stats.win_probability==0 && tam(&state->deck)>0) {
        forced_escape=true;clear(&discarded);
        for(int i=0;i<tam(&state->cards_in_hand);i++)if(state->required_card_mask&(UINT64_C(1)<<i))add(&discarded,&i,sizeof(i));
        for(int i=0;i<tam(&state->cards_in_hand)&&tam(&discarded)<5;i++)if(!has(&discarded,i)&&!has(&best->selected,i)&&!valuable_held_card(state,best,i))add(&discarded,&i,sizeof(i));
    }
    if (allow_discard && state->discard>0 && state->hands==1 && best->stats.win_probability==0 &&
        tam(&discarded)>0 && tam(&state->deck)>0) {
        can_discard=true;best->discard_reason="last_hand_guaranteed_loss_without_discard";
        if(forced_escape) {
            best->redraw_bound_available=false;best->redraw_improvement_probability=0;
            best->redraw_expected_score_lower_bound=0;best->redraw_closure_probability_lower_bound=0;best->redraw_favorable_cards=0;
        }
    }
    for (int at=0;at<tam(&state->items);at++) {
        const Item *item=get(&state->items,at);
        bool blue=item->effect==ITEM_BLUE_SEAL && best->stats.win_probability==1;
        bool purple=item->effect==ITEM_PURPLE_SEAL && can_discard;
        if (!blue && !purple) continue;
        for (int i=0;i<tam(&state->cards_in_hand);i++) {
            const Card *c=get(&state->cards_in_hand,i);
            if (c->seal!=SEAL_NONE || c->debuffed || (blue ? has(&best->selected,i) : !has(&discarded,i))) continue;
            best->item=at;best->lucky_first=i;
            bool valid=evaluate_action(state,best);clear(&scored);clear(&discarded);return valid;
        }
    }
    if(can_discard)for(int i=0;i<tam(&state->cards_in_hand);i++)if((state->required_card_mask&(UINT64_C(1)<<i))&&!has(&discarded,i))can_discard=false;
    if (can_discard) {
        for (Node *n=best->selected.start;n;n=n->next) best->evaluated_slots[best->evaluated_count++]=*(int *)n->data;
        clear(&best->selected);
        for (Node *n=discarded.start;n;n=n->next) add(&best->selected,n->data,sizeof(int));
        best->discard_action=true;
    }
    clear(&scored);clear(&discarded);
    free_play_fillers(state,fewest_cards,best);return true;
}
