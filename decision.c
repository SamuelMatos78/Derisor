#include <assert.h>
#include <limits.h>
#include <math.h>
#include <stdlib.h>
#include "decision.h"

static bool contains(const List *indices, int index) {
    for (Node *node = indices->start; node; node = node->next)
        if (*(int *)node->data == index) return true;
    return false;
}

void state_clear(Stateg *state) {
    clear(&state->deck);
    clear(&state->items);
    clear(&state->jockers);
    clear(&state->vouchers);
    clear(&state->cards_in_hand);
    clear(&state->usage_cards);
    clear(&state->poker_hands);
}

void choice_init(Choice *choice) {
    *choice = (Choice){ .item = -1, .lucky_first = -1,
                       .lucky_second = -1, .sell = -1, .sell_item = -1,
                       .swap_first = -1, .swap_second = -1,
                       .improvement_probability = -1,
                       .improvement_budget_probability = -1,
                       .discard_pace_target = -1,
                       .discard_current_pace_probability = -1,
                       .redraw_pace_probability_lower_bound = -1,
                       .discard_expected_score_gain = -1,
                       .discard_reason = "not_considered" };
    ini(&choice->selected);
}

void choice_clear(Choice *choice) { clear(&choice->selected); }

double binomial_at_least(int trials, int hits, double probability) {
    assert(trials >= 0 && probability >= 0 && probability <= 1);
    if (hits <= 0) return 1;
    if (hits > trials || probability == 0) return 0;
    if (probability == 1) return 1;
    /* Sum probability mass over success COUNTS, never activation sequences. */
    long double total = 0;
    for (int k = hits; k <= trials; k++) {
        long double mass = lgammal(trials + 1.0L) - lgammal(k + 1.0L)
                         - lgammal(trials - k + 1.0L)
                         + k * logl(probability)
                         + (trials - k) * log1pl(-probability);
        total += expl(mass);
    }
    return (double)fminl(1, total);
}

double deck_chance(const List *deck, int draws, int level, int nipe) {
    int total = tam(deck), matches = 0;
    if (draws <= 0 || total == 0) return 0;
    if (draws > total) draws = total;
    for (Node *node = deck->start; node; node = node->next) {
        const Card *card = node->data;
        if ((!level || card->level == level) &&
            (nipe < 0 || card->nipe == nipe)) matches++;
    }
    if (draws > total - matches) return 1;
    /* Hypergeometric complement: 1 - C(N-K,d)/C(N,d). */
    long double log_miss = 0;
    for (int i = 0; i < draws; i++)
        log_miss += log1pl(-(long double)matches / (total - i));
    return (double)-expm1l(log_miss);
}

/* Current observed values; no alternate state is constructed. */
static Poker_hands current_values(const Stateg *state, PokerType hand) {
    for (Node *node = state->poker_hands.start; node; node = node->next) {
        const Poker_hands *values = node->data;
        if (values->id == hand) return *values;
    }
    return poker_values(hand, 1);
}

static const Jocker *jocker_at(const Stateg *state, const Choice *choice, int index) {
    if (index == choice->swap_first) index = choice->swap_second;
    else if (index == choice->swap_second) index = choice->swap_first;
    return get(&state->jockers, index);
}

/* Resolve the effect for THIS candidate order; physical editions and identity
   stay in the copier's slot. Passive rules are not Blueprint calculations. */
static bool copier(int effect) {
    return effect == JOCKER_BLUEPRINT || effect == JOCKER_BRAINSTORM;
}

static Jocker jocker_value(const Stateg *state, const Choice *choice, int index) {
    const Jocker *own = jocker_at(state, choice, index);
    Jocker result = *own;
    int at = index, size = tam(&state->jockers);
    bool copied = copier(own->effect);
    for (int depth = 0; depth <= size; depth++) {
        const Jocker *value = jocker_at(state, choice, at);
        if (!copier(value->effect)) {
            result = *value;
            if (copied && (value->effect == JOCKER_PAREIDOLIA ||
                value->effect == JOCKER_SPLASH || value->effect == JOCKER_OOPS_ALL_6S ||
                value->effect == JOCKER_FOUR_FINGERS || value->effect == JOCKER_SHORTCUT ||
                value->effect == JOCKER_SMEARED)) result = (Jocker){0};
            break;
        }
        int next = value->effect == JOCKER_BLUEPRINT ? at + 1 : 0;
        if (next == choice->sell) next++;
        if (next >= size || next == at || depth == size) {
            result = (Jocker){0};
            break;
        }
        at = next;
    }
    result.edit = own->edit;
    result.eternal = own->eternal;
    result.sell_value = own->sell_value;
    return result;
}

int item_targets(int effect) {
    if (effect == ITEM_PLANET || effect >= ITEM_BLACK_HOLE) return 0;
    if (effect == ITEM_LUCKY_TWO || effect == ITEM_BONUS_TWO ||
        effect == ITEM_MULT_TWO || effect == ITEM_STRENGTH || effect == ITEM_DEATH ||
        (effect >= ITEM_HEARTS && effect <= ITEM_SPADES)) return 2;
    return 1;
}

typedef struct { const Stateg *state; const Choice *choice; } Projection;
static Card project_card(const Card *original, int index, void *context) {
    Projection *p = context;
    const Choice *choice = p->choice;
    Card card = *original;
    if (p->state->joker_sale_clears_debuff && choice->sell >= 0) card.debuffed = false;
    if (choice->item < 0 || (index != choice->lucky_first && index != choice->lucky_second))
        return card;
    const Item *item = get(&p->state->items, choice->item);
    switch (item->effect) {
    case ITEM_LUCKY_TWO: card.enchant = ENCHANT_LUCKY; break;
    case ITEM_BONUS_TWO: card.enchant = ENCHANT_BONUS; break;
    case ITEM_MULT_TWO: card.enchant = ENCHANT_MULT; break;
    case ITEM_WILD: card.enchant = ENCHANT_WILD; break;
    case ITEM_GLASS: card.enchant = ENCHANT_GLASS; break;
    case ITEM_STEEL: card.enchant = ENCHANT_STEEL; break;
    case ITEM_STONE:
        if (card.enchant != ENCHANT_STONE)
            card.chips -= card.level == 14 ? 11 : card.level > 10 ? 10 : card.level;
        card.enchant = ENCHANT_STONE; break;
    case ITEM_GOLD: card.enchant = ENCHANT_GOLD; break;
    case ITEM_STRENGTH: {
        int nominal = card.level == 14 ? 11 : card.level > 10 ? 10 : card.level;
        card.level = card.level == 14 ? 2 : card.level + 1;
        if (card.enchant != ENCHANT_STONE)
            card.chips += (card.level == 14 ? 11 : card.level > 10 ? 10 : card.level) - nominal;
        card.royal = card.level >= 11 && card.level <= 13;
        break;
    }
    case ITEM_DEATH:
        if (index == choice->lucky_first)
            card = *(const Card *)get(&p->state->cards_in_hand, choice->lucky_second);
        break;
    case ITEM_HEARTS: case ITEM_CLUBS: case ITEM_DIAMONDS: case ITEM_SPADES:
        card.nipe = (uint8_t)(item->effect - ITEM_HEARTS); break;
    case ITEM_RED_SEAL: card.seal = SEAL_RED; break;
    case ITEM_GOLD_SEAL: card.seal = SEAL_GOLD; break;
    case ITEM_BLUE_SEAL: card.seal = SEAL_BLUE; break;
    case ITEM_PURPLE_SEAL: card.seal = SEAL_PURPLE; break;
    default: break;
    }
    if (original->enchant == ENCHANT_STONE && card.enchant != ENCHANT_STONE &&
        item->effect != ITEM_DEATH)
        card.chips += original->level == 14 ? 11 : original->level > 10 ? 10 : original->level;
    return card;
}

static bool has_effect(const Stateg *state, const Choice *choice, int effect) {
    for (int i = 0; i < tam(&state->jockers); i++)
        if (i != choice->sell && jocker_value(state, choice, i).effect == effect) return true;
    return false;
}

static double probability_factor(const Stateg *state, const Choice *choice) {
    int count = 0;
    for (int i = 0; i < tam(&state->jockers); i++)
        if (i != choice->sell && jocker_value(state, choice, i).effect == JOCKER_OOPS_ALL_6S) count++;
    return ldexp(1.0, count > 30 ? 30 : count);
}

static bool is_face_card(const Stateg *state, const Choice *choice, const Card *card) {
    return (card->level >= 11 && card->level <= 13) ||
           has_effect(state, choice, JOCKER_PAREIDOLIA);
}

static int scoring_suit_key(int suit, bool smeared) {
    if (!smeared || suit < 0 || suit > 3) return suit;
    return suit == 0 || suit == 2 ? 0 : 1;
}

static bool matches_scored_suit(const Stateg *state, const Choice *choice,
                                const Card *card, int suit) {
    if (card->enchant == ENCHANT_WILD) return true;
    bool smeared = has_effect(state, choice, JOCKER_SMEARED);
    return scoring_suit_key(card->nipe, smeared) == scoring_suit_key(suit, smeared);
}

static bool all_held_black(const Stateg *state, const Choice *choice,
                           const Projection *projection) {
    int index = 0;
    for (const Node *node = state->cards_in_hand.start; node; node = node->next, index++) {
        if (contains(&choice->selected, index) || (state->omitted_held_mask&(UINT64_C(1)<<index))) continue;
        Card card = project_card(node->data, index, (void *)projection);
        if (card.enchant == ENCHANT_STONE ||
            ((card.enchant != ENCHANT_WILD || card.debuffed) && card.nipe != 1 && card.nipe != 3)) return false;
    }
    return true;
}

static bool scored_club_and_other_suit(const Stateg *state, const List *scored,
                                       const Projection *projection) {
    bool smeared = has_effect(state, projection->choice, JOCKER_SMEARED);
    for (const Node *a = scored->start; a; a = a->next) {
        int ai = *(const int *)a->data;
        Card ca = project_card(get(&state->cards_in_hand, ai), ai, (void *)projection);
        if (ca.debuffed || ca.enchant == ENCHANT_STONE) continue;
        int a_suit = scoring_suit_key(ca.nipe, smeared);
        bool a_club = (smeared ? a_suit == 1 : ca.nipe == 1) || ca.enchant == ENCHANT_WILD;
        bool a_other = (smeared ? a_suit != 1 : ca.nipe != 1) || ca.enchant == ENCHANT_WILD;
        for (const Node *b = scored->start; b; b = b->next) {
            int bi = *(const int *)b->data;
            if (ai == bi) continue;
            Card cb = project_card(get(&state->cards_in_hand, bi), bi, (void *)projection);
            if (cb.debuffed || cb.enchant == ENCHANT_STONE) continue;
            int b_suit = scoring_suit_key(cb.nipe, smeared);
            bool b_club = (smeared ? b_suit == 1 : cb.nipe == 1) || cb.enchant == ENCHANT_WILD;
            bool b_other = (smeared ? b_suit != 1 : cb.nipe != 1) || cb.enchant == ENCHANT_WILD;
            if ((a_club && b_other) || (a_other && b_club)) return true;
        }
    }
    return false;
}

typedef struct { long double value, mass; } MultMass;
typedef struct { int maximum; long double weight; } MultTerm;

static int mass_order(const void *a, const void *b) {
    long double x = ((const MultMass *)a)->value, y = ((const MultMass *)b)->value;
    return (x > y) - (x < y);
}

typedef struct { MultMass *mass; size_t length; bool enabled, valid; } MultLaw;
static void law_affine(MultLaw *law,long double a,long double b) {
    if (!law || !law->enabled || !law->valid) return;
    for (size_t i=0;i<law->length;i++) law->mass[i].value=law->mass[i].value*a+b;
}
/* Convolve aggregate Mult values; p<0 denotes an ordinary uniform bonus. */
static void law_event(MultLaw *law,double unit,int maximum,double p,bool product) {
    if (!law || !law->enabled || !law->valid || p==0 || maximum==0) return;
    if (p==1) { law_affine(law,product ? unit : 1,product ? 0 : unit);return; }
    size_t count=law->length*(size_t)(maximum+1);
    if (count>262144) {law->valid=false;return;}
    MultMass *next=malloc(count*sizeof(*next));
    if (!next) {law->valid=false;return;}
    size_t at=0;
    for (size_t i=0;i<law->length;i++) for (int k=0;k<=maximum;k++) {
        long double weight=p<0 ? 1.0L/(maximum+1) : k ? p : 1-p;
        next[at++]=(MultMass){product ? law->mass[i].value*(k ? unit : 1) : law->mass[i].value+k*unit,law->mass[i].mass*weight};
    }
    qsort(next,count,sizeof(*next),mass_order);size_t length=0;
    for (size_t i=0;i<count;i++) {
        if (!next[i].mass) continue;
        if (length && next[length-1].value==next[i].value) next[length-1].mass+=next[i].mass;
        else next[length++]=next[i];
    }
    free(law->mass);law->mass=next;law->length=length;
    if (!length || length>16384) law->valid=false;
}
static void score_add(Statistics *s,MultLaw *law,double value) {s->mult+=value;law_affine(law,1,value);}
static void score_scale(Statistics *s,MultLaw *law,double value) {s->mult*=value;s->lucky_step*=value;law_affine(law,value,0);}

/* Exactly ONE complete processing. Red Seal repeats this whole function.
   Held order is Steel, then the per-card joker effects, in hand order. */
static void process_card(const Stateg *state, const Choice *choice,
                         const Card *card, uint8_t enchant, bool held, bool first_face, bool raised,
                         Statistics *stats, MultLaw *law) {
    if (card->debuffed) return;
    if (held) {
        if (enchant == ENCHANT_STEEL) {
            score_scale(stats,law,1.5);
        }
    } else {
        stats->scored_processings++;
        stats->chips += enchant == ENCHANT_STONE ? 50 + card->chips : card->chips;
        if (enchant == ENCHANT_GLASS) { score_scale(stats,law,2); }
        if (enchant == ENCHANT_BONUS) stats->chips += 30;
        if (enchant == ENCHANT_MULT) score_add(stats,law,4);
        if (enchant == ENCHANT_LUCKY) {stats->lucky_processings++;law_event(law,20,1,fmin(1,probability_factor(state,choice)/5),false);}
        if (card->edit == EDIT_FOIL) stats->chips += 50;
        if (card->edit == EDIT_HOLOGRAPHIC) score_add(stats,law,10);
        if (card->seal == SEAL_GOLD) stats->guaranteed_money += 3;
        if (card->edit == EDIT_POLYCHROME) { score_scale(stats,law,1.5); }
    }
    for (int index = 0; index < tam(&state->jockers); index++) {
        if (index == choice->sell) continue;
        Jocker resolved = jocker_value(state, choice, index);
        const Jocker *jocker = &resolved;
        int effect = held ? JOCKER_HELD_LEVEL_MULT : JOCKER_SCORED_LEVEL_MULT;
        if (card->enchant == ENCHANT_STONE) continue;
        if (jocker->effect == effect &&
            (!jocker->level || card->level == jocker->level))
            score_add(stats,law,jocker->amount);
        if (held && raised && jocker->effect == JOCKER_RAISED_FIST)
            score_add(stats,law,2 * (card->level == 14 ? 11 : card->level > 10 ? 10 : card->level));
        if (held && jocker->effect == JOCKER_HELD_LEVEL_XMULT && card->level == jocker->level) {
            score_scale(stats,law,jocker->amount);
        }
        if (!held) {
            if (jocker->effect==JOCKER_BLOODSTONE && matches_scored_suit(state,choice,card,0)) {
                stats->random_xmult_processings++;
                law_event(law,jocker->amount,1,fmin(1,probability_factor(state,choice)/jocker->money_step),true);
            }
            bool face = is_face_card(state, choice, card);
            if (face && jocker->effect == JOCKER_FACE_MONEY)
                stats->expected_money += jocker->amount * fmin(1, probability_factor(state, choice) /
                    (jocker->money_step > 0 ? jocker->money_step : 2));
            if (jocker->effect == JOCKER_FIRST_FACE_XMULT && first_face) {
                score_scale(stats,law,jocker->amount);
            }
            if (jocker->effect == JOCKER_SCORED_RANK_XMULT &&
                (jocker->rank_mask & (1 << card->level))) {
                score_scale(stats,law,jocker->amount);
            }
            if (jocker->effect == JOCKER_IDOL && card->level == jocker->level &&
                matches_scored_suit(state,choice,card,jocker->target-TARGET_HEARTS))
                score_scale(stats,law,jocker->amount);
            bool even = card->level <= 10 && card->level % 2 == 0;
            bool odd = card->level == 14 || (card->level <= 10 && card->level % 2);
            if ((jocker->effect == JOCKER_SCORED_EVEN_MULT && even) ||
                (jocker->effect == JOCKER_SCORED_FACE_MULT && face) ||
                (jocker->effect == JOCKER_SCORED_SUIT_MULT &&
                 matches_scored_suit(state, choice, card, jocker->level))) score_add(stats,law,jocker->amount);
            if ((jocker->effect == JOCKER_SCORED_ODD_CHIPS && odd) ||
                (jocker->effect == JOCKER_SCORED_FACE_CHIPS && face)) stats->chips += jocker->amount;
            if (jocker->effect == JOCKER_SCORED_RANK_BONUS &&
                (jocker->rank_mask & (1 << card->level))) {
                stats->chips += jocker->chips;
                score_add(stats,law,jocker->amount);
            }
            if (jocker->effect == JOCKER_GOLD_CARD_MONEY && enchant == ENCHANT_GOLD)
                stats->guaranteed_money += (int)jocker->amount;
        }
    }
}

static int retriggers(const Stateg *state, const Choice *choice, const Card *card,
                      bool held, bool first_scored) {
    int count = card->seal == SEAL_RED ? 2 : 1;
    for (int i = 0; i < tam(&state->jockers); i++) {
        if (i == choice->sell) continue;
        Jocker resolved = jocker_value(state, choice, i);
        const Jocker *j = &resolved;
        bool rank = card->enchant != ENCHANT_STONE;
        bool face = is_face_card(state, choice, card);
        if (!held && first_scored && j->effect == JOCKER_FIRST_CARD_RETRIGGER)
            count += (int)j->amount;
        if ((held && j->effect == JOCKER_HELD_RETRIGGER) ||
            (!held && ((j->effect == JOCKER_LAST_RETRIGGER && state->hands == 1) ||
                       (j->effect == JOCKER_LOW_RETRIGGER && rank && card->level >= 2 && card->level <= 5) ||
                       (j->effect == JOCKER_FACE_RETRIGGER && rank && face)))) count++;
    }
    return count;
}

static bool contains_hand(PokerType actual, PokerType wanted) {
    if (actual == wanted || wanted == HIGH_CARD) return true;
    bool five = actual == FIVE_OF_A_KIND || actual == FLUSH_FIVE;
    bool four = actual == FOUR_OF_A_KIND || five;
    bool full = actual == FULL_HOUSE || actual == FLUSH_HOUSE;
    bool straight_flush = actual == STRAIGHT_FLUSH || actual == ROYAL_FLUSH;
    if (wanted == PAIR) return actual == TWO_PAIR || actual == THREE_OF_A_KIND || full || four;
    if (wanted == THREE_OF_A_KIND) return full || four;
    if (wanted == TWO_PAIR) return full;
    if (wanted == FOUR_OF_A_KIND) return four;
    if (wanted == FULL_HOUSE) return full;
    if (wanted == FLUSH) return straight_flush || actual == FLUSH_HOUSE || actual == FLUSH_FIVE;
    if (wanted == STRAIGHT) return straight_flush;
    return false;
}

/* Rank groups can coexist with a Flush/Straight (especially Four Fingers).
   The winning classification alone is not the set of contained patterns. */
static bool contains_current_hand(const Stateg *state, const Choice *choice,
                                  PokerType actual, PokerType wanted) {
    int ranks[15] = {0}, pairs = 0;
    Projection projection = {state, choice};
    for (Node *n = choice->selected.start; n; n = n->next) {
        int i = *(int *)n->data;
        Card c = project_card(get(&state->cards_in_hand, i), i, &projection);
        if (c.enchant != ENCHANT_STONE) ranks[c.level]++;
    }
    for (int r = 2; r <= 14; r++) {
        pairs += ranks[r] >= 2;
        if (wanted == PAIR && ranks[r] >= 2) return true;
        if (wanted == THREE_OF_A_KIND && ranks[r] >= 3) return true;
        if (wanted == FOUR_OF_A_KIND && ranks[r] >= 4) return true;
    }
    if (wanted == PAIR || wanted == THREE_OF_A_KIND || wanted == FOUR_OF_A_KIND) return false;
    if (wanted == TWO_PAIR) return pairs >= 2;
    return contains_hand(actual, wanted);
}

PokerType classify_choice(const Stateg *state, const Choice *choice, List *scored) {
    Projection projection = {state, choice};
    PokerRules rules = {
        .four_fingers = has_effect(state, choice, JOCKER_FOUR_FINGERS),
        .shortcut = has_effect(state, choice, JOCKER_SHORTCUT),
        .smeared = has_effect(state, choice, JOCKER_SMEARED),
    };
    PokerType hand = poker_classify_projected_rules(&state->cards_in_hand,
        &choice->selected, scored, project_card, &projection, &rules);
    if (hand != POKER_TYPE_COUNT && has_effect(state, choice, JOCKER_SPLASH)) {
        clear(scored);
        for (Node *n = choice->selected.start; n; n = n->next)
            add(scored, n->data, sizeof(int));
    }
    return hand;
}

bool valuable_held_card(const Stateg *state, const Choice *choice, int index) {
    const Card *c = get(&state->cards_in_hand, index);
    if (c->debuffed) return false;
    if (c->enchant == ENCHANT_STEEL || c->enchant == ENCHANT_GOLD ||
        c->seal == SEAL_BLUE) return true;
    for (int j = 0; j < tam(&state->jockers); j++) {
        Jocker value = jocker_value(state, choice, j);
        if (value.effect == JOCKER_RAISED_FIST || value.effect == JOCKER_BLACKBOARD_XMULT ||
            ((value.effect == JOCKER_HELD_LEVEL_MULT || value.effect == JOCKER_HELD_LEVEL_XMULT) &&
             (!value.level || c->level == value.level))) return true;
    }
    return false;
}

static bool supported_card(const Card *card) {
    return card->enchant <= ENCHANT_LUCKY &&
           card->edit <= EDIT_POLYCHROME && card->seal <= SEAL_PURPLE;
}

static int required_lucky_hits(const Statistics *s, long double extra, double target) {
    target = ceil(target); /* Balatro adds floor(chips * Mult) to round score. */
    if (floor(s->chips * (s->mult + (double)extra)) >= target) return 0;
    if (s->chips <= 0 || s->lucky_step <= 0) return INT_MAX;
    long double n = ceill(((long double)target / s->chips - s->mult - extra) / s->lucky_step);
    int hits = n >= INT_MAX ? INT_MAX : (int)n;
    while (hits > 0 && floor(s->chips *
           (s->mult + (double)extra + s->lucky_step * (hits - 1))) >= target) hits--;
    while (hits < INT_MAX && floor(s->chips *
           (s->mult + (double)extra + s->lucky_step * hits)) < target) hits++;
    return hits;
}

/* Convolve current-action random Mult bonuses, never future game states.
   The bound rejects unsupported distributions instead of approximating them. */
static bool random_mult_probability(const MultTerm *terms, int count,
                                    Statistics *stats, double target, double lucky_p) {
    MultMass *mass = malloc(sizeof(*mass));
    if (!mass) return false;
    mass[0] = (MultMass){0, 1};
    size_t length = 1;
    for (int i = 0; i < count; i++) {
        size_t expanded = length * (size_t)(terms[i].maximum + 1);
        if (expanded > 262144) { free(mass); return false; }
        MultMass *next = malloc(expanded * sizeof(*next));
        if (!next) { free(mass); return false; }
        size_t at = 0;
        for (size_t k = 0; k < length; k++)
            for (int x = 0; x <= terms[i].maximum; x++)
                next[at++] = (MultMass){mass[k].value + x * terms[i].weight,
                                        mass[k].mass / (terms[i].maximum + 1)};
        free(mass);
        qsort(next, expanded, sizeof(*next), mass_order);
        length = 0;
        for (size_t k = 0; k < expanded; k++) {
            if (length && next[length - 1].value == next[k].value)
                next[length - 1].mass += next[k].mass;
            else next[length++] = next[k];
        }
        if (length > 16384) { free(next); return false; }
        mass = next;
    }
    long double win = 0, mean = 0, awarded = 0, capped = 0;
    for (size_t i = 0; i < length; i++) {
        win += mass[i].mass * binomial_at_least(stats->lucky_processings,
                   required_lucky_hits(stats, mass[i].value, target), lucky_p);
        mean += mass[i].mass * mass[i].value;
        for (int k = 0; k <= stats->lucky_processings; k++) {
            long double probability;
            if (lucky_p == 0 || lucky_p == 1)
                probability = k == (lucky_p == 1 ? stats->lucky_processings : 0) ? 1 : 0;
            else probability = expl(lgammal(stats->lucky_processings + 1.0L) -
                lgammal(k + 1.0L) - lgammal(stats->lucky_processings - k + 1.0L) +
                k * logl(lucky_p) + (stats->lucky_processings - k) * log1pl(-lucky_p));
            double score=floor(stats->chips * (stats->mult + (double)mass[i].value + stats->lucky_step * k));
            awarded += mass[i].mass * probability * score;
            capped += mass[i].mass * probability * fmin(target,score);
        }
    }
    stats->minimum_score = floor(stats->chips * (stats->mult +
        (lucky_p == 1 ? stats->lucky_step * stats->lucky_processings : 0)));
    stats->maximum_score = floor(stats->chips * (stats->mult +
        (double)mass[length - 1].value + (lucky_p > 0 ? stats->lucky_step * stats->lucky_processings : 0)));
    stats->win_probability = (double)fminl(1, fmaxl(0, win));
    stats->expected_score = (double)(stats->chips * (stats->mult + mean +
                                        stats->lucky_step * stats->lucky_processings * lucky_p));
    stats->expected_awarded_score = (double)awarded;
    stats->expected_capped_score = (double)capped;
    free(mass);
    return true;
}

static bool tarot_item(int effect) {
    switch (effect) {
    case ITEM_LUCKY_TWO: case ITEM_BONUS_TWO: case ITEM_MULT_TWO:
    case ITEM_WILD: case ITEM_GLASS: case ITEM_STEEL: case ITEM_STONE:
    case ITEM_GOLD: case ITEM_STRENGTH: case ITEM_DEATH:
    case ITEM_HEARTS: case ITEM_CLUBS: case ITEM_DIAMONDS: case ITEM_SPADES:
    case ITEM_HERMIT: case ITEM_TEMPERANCE:
    case ITEM_GENERATE_TAROT: case ITEM_GENERATE_PLANET: case ITEM_RANDOM_EDITION: case ITEM_COPY_LAST: return true;
    default: return false;
    }
}

static bool evaluate_at_hand_level_gain(const Stateg *state, Choice *choice, int level_gain) {
    if (state->forbidden_hand_types >> POKER_TYPE_COUNT) return false;
    int count = tam(&choice->selected);
    if (state->hands <= 0 || count < 1 || count > 5) return false;
    if (state->required_play_count < 0 || state->required_play_count > 5 ||
        (state->required_play_count && count != state->required_play_count)) return false;
    bool swap = choice->swap_first >= 0;
    if (choice->sell < -1 || choice->sell >= tam(&state->jockers) ||
        choice->item < -1 || choice->item >= tam(&state->items) ||
        choice->sell_item < -1 || choice->sell_item >= tam(&state->items) ||
        choice->swap_first < -1 || choice->swap_first >= tam(&state->jockers) ||
        choice->swap_second < -1 || choice->swap_second >= tam(&state->jockers) ||
        swap != (choice->swap_second >= 0) ||
        (swap && choice->swap_first == choice->swap_second) ||
        (choice->item >= 0) + (choice->sell >= 0) +
        (choice->sell_item >= 0) + swap > 1) return false;
    if (choice->sell >= 0 &&
        ((const Jocker *)get(&state->jockers, choice->sell))->eternal) return false;
    if (choice->sell_item >= 0) {
        const Item *sold = get(&state->items, choice->sell_item);
        if (sold->eternal || sold->sell_value <= 0) return false;
    }
    const Item *item = choice->item >= 0 ? get(&state->items, choice->item) : NULL;
    bool planet = item && item->effect == ITEM_PLANET;
    bool tarot = item && tarot_item(item->effect);
    if (item) {
        if (item->effect < 0 || item->effect >= ITEM_EFFECT_COUNT || item->effect == ITEM_UNMODELED) return false;
        int targets = item_targets(item->effect);
        if (targets) {
            if (choice->lucky_first < 0 || choice->lucky_first >= tam(&state->cards_in_hand) ||
                choice->lucky_second >= tam(&state->cards_in_hand) || choice->lucky_second < -1 ||
                choice->lucky_first == choice->lucky_second) return false;
            if (targets == 1 && choice->lucky_second != -1) return false;
            if (item->effect == ITEM_DEATH && choice->lucky_second <= choice->lucky_first) return false;
            bool removes_stone = item->effect == ITEM_LUCKY_TWO || item->effect == ITEM_BONUS_TWO ||
                item->effect == ITEM_MULT_TWO || item->effect == ITEM_WILD ||
                item->effect == ITEM_GLASS || item->effect == ITEM_STEEL || item->effect == ITEM_GOLD;
            int target_indices[2] = {choice->lucky_first, choice->lucky_second};
            for (int i = 0; removes_stone && i < 2; i++) {
                if (target_indices[i] < 0) continue;
                const Card *target = get(&state->cards_in_hand, target_indices[i]);
                if (target->enchant == ENCHANT_STONE && target->nipe == UINT8_MAX) return false;
            }
        } else if (choice->lucky_first != -1 || choice->lucky_second != -1) return false;
        if (planet && ((unsigned)item->hand >= POKER_TYPE_COUNT ||
                       current_values(state, item->hand).level >= SHRT_MAX)) return false;
    }
    for (Node *node = state->cards_in_hand.start; node; node = node->next) {
        const Card *card = node->data;
        /* Do not silently treat an unresolved held rank as a non-Queen. */
        if (!supported_card(card) || card->level < 2 || card->level > 14) return false;
    }
    for (Node *node = state->jockers.start; node; node = node->next) {
        const Jocker *jocker = node->data;
        if (jocker->effect < JOCKER_NONE || jocker->effect >= JOCKER_EFFECT_COUNT ||
            jocker->edit > EDIT_POLYCHROME || !isfinite(jocker->mult) ||
            !isfinite(jocker->amount) || !isfinite(jocker->xmult) || jocker->xmult < 0 ||
            !isfinite(jocker->chips) || jocker->chips < 0 || jocker->rank_mask < 0 ||
            jocker->rank_mask >= (1 << 15) || (jocker->rank_mask & 3) ||
            ((jocker->chips || jocker->rank_mask) &&
             jocker->effect != JOCKER_SCORED_RANK_BONUS &&
             jocker->effect != JOCKER_SCORED_RANK_XMULT &&
             jocker->effect != JOCKER_WEE_CHIPS && jocker->effect != JOCKER_HAND_CHIP_GROWTH) ||
            ((jocker->effect == JOCKER_SCORED_RANK_BONUS ||
              jocker->effect == JOCKER_SCORED_RANK_XMULT) && !jocker->rank_mask) ||
            (jocker->effect == JOCKER_SCORED_RANK_XMULT && jocker->amount <= 0) ||
            (jocker->effect == JOCKER_IDOL &&
             (jocker->level < 2 || jocker->level > 14 || jocker->target < TARGET_HEARTS ||
              jocker->target > TARGET_SPADES || jocker->amount <= 0)) ||
            (jocker->effect == JOCKER_BLOODSTONE && (jocker->amount<1 || jocker->money_step<1)) ||
            (jocker->effect == JOCKER_SPACE_LEVEL_UP && jocker->amount < 1) ||
            (jocker->effect == JOCKER_TAROT_MULT && (state->tarot_usage < 0 || jocker->amount < 0)) ||
            (jocker->effect == JOCKER_FIRST_CARD_RETRIGGER &&
             (jocker->amount < 1 || jocker->amount > 8 || floor(jocker->amount) != jocker->amount)) ||
            (jocker->effect == JOCKER_GOLD_CARD_MONEY &&
             (jocker->amount < 0 || jocker->amount > INT_MAX || floor(jocker->amount) != jocker->amount)) ||
            (jocker->effect == JOCKER_PLANET_GROWTH &&
             jocker->target != TARGET_MULT && jocker->target != TARGET_XMULT))
            return false;
    }
    for (Node *node = state->poker_hands.start; node; node = node->next) {
        const Poker_hands *values = node->data;
        if (values->id >= POKER_TYPE_COUNT || values->level < 1) return false;
    }
    for (Node *node = choice->selected.start; node; node = node->next) {
        int index = *(int *)node->data;
        const Card *card = get(&state->cards_in_hand, index);
        if (!card || card->level < 2 || card->level > 14) return false;
        for (Node *other = node->next; other; other = other->next)
            if (*(int *)other->data == index) return false;
    }
    uint64_t selected_mask=0;
    for (Node *n=choice->selected.start;n;n=n->next) {int slot=*(int *)n->data;if(slot<64)selected_mask|=UINT64_C(1)<<slot;}
    if ((selected_mask&state->required_card_mask)!=state->required_card_mask) return false;
    List scored;
    ini(&scored);
    Statistics stats = { .lucky_step = 20 };
    Projection projection = { state, choice };
    stats.hand = classify_choice(state, choice, &scored);
    if ((unsigned)stats.hand >= POKER_TYPE_COUNT) {
        clear(&scored);
        return false;
    }
    unsigned int type_mask = (stats.hand == ROYAL_FLUSH || stats.hand == STRAIGHT_FLUSH)
        ? (1u << ROYAL_FLUSH) | (1u << STRAIGHT_FLUSH) : 1u << stats.hand;
    if (state->forbidden_hand_types & type_mask) {
        clear(&scored);
        return false;
    }
    Poker_hands values = current_values(state, stats.hand);
    if (item && ((planet && (item->hand == stats.hand ||
        (item->hand == STRAIGHT_FLUSH && stats.hand == ROYAL_FLUSH))) || item->effect == ITEM_BLACK_HOLE))
        values = poker_values(stats.hand, (short)(values.level + 1));
    if (level_gain > SHRT_MAX - values.level) {
        clear(&scored);
        return false;
    }
    if (level_gain) values = poker_values(stats.hand, (short)(values.level + level_gain));
    stats.chips = values.chips_base;
    stats.mult = values.multi_base;
    /* Blind:modify_hand runs after Planet/Space upgrades and before scored
       cards and Jokers. Lua rounds halves upward, with separate lower bounds. */
    if (state->halve_hand_base) {
        stats.chips = fmax(floor(stats.chips * 0.5 + 0.5), 0);
        stats.mult = fmax(floor(stats.mult * 0.5 + 0.5), 1);
    }
    bool seeing_double = has_effect(state, choice, JOCKER_SEEING_DOUBLE_MULT) &&
        scored_club_and_other_suit(state, &scored, &projection);
    bool blackboard_active = all_held_black(state, choice, &projection);
    bool selected_lucky=false,selected_scale=false;
    for (Node*n=scored.start;n;n=n->next) {
        int i=*(int*)n->data;Card c=project_card(get(&state->cards_in_hand,i),i,&projection);
        if(c.debuffed)continue;
        selected_lucky|=c.enchant==ENCHANT_LUCKY;
        selected_scale|=c.enchant==ENCHANT_GLASS || c.edit==EDIT_POLYCHROME ||
            (c.enchant!=ENCHANT_STONE && is_face_card(state,choice,&c) && has_effect(state,choice,JOCKER_FIRST_FACE_XMULT));
        for(int j=0;j<tam(&state->jockers);j++)if(j!=choice->sell) {
            Jocker value=jocker_value(state,choice,j);
            if(value.effect==JOCKER_SCORED_RANK_XMULT && (value.rank_mask&(1<<c.level)))selected_scale=true;
            if(value.effect==JOCKER_IDOL && c.level==value.level &&
               matches_scored_suit(state,choice,&c,value.target-TARGET_HEARTS))selected_scale=true;
        }
    }
    MultLaw law={.enabled=has_effect(state,choice,JOCKER_BLOODSTONE) || (selected_lucky&&selected_scale),.valid=true};
    if (law.enabled) {
        law.mass=malloc(sizeof(*law.mass));
        if (!law.mass) {clear(&scored);return false;}
        law.mass[0]=(MultMass){stats.mult,1};law.length=1;
    }
    int rank_processings[15] = {0};
    int first_face = -1;
    int first_scored = -1;
    bool first_face_multiplier = false;
    for (Node *node = scored.start; node; node = node->next) {
        int index = *(int *)node->data;
        Card projected = project_card(get(&state->cards_in_hand, index), index, &projection);
        const Card *card = &projected;
        if (index < 64) stats.scored_card_mask |= UINT64_C(1) << index;
        if (first_scored < 0) first_scored = index;
        if (first_face < 0 && card->enchant != ENCHANT_STONE &&
            is_face_card(state, choice, card))
            first_face = index;
        if (index == first_face && !card->debuffed) {
            for (int j = 0; j < tam(&state->jockers); j++)
                if (j != choice->sell && jocker_value(state, choice, j).effect == JOCKER_FIRST_FACE_XMULT)
                    first_face_multiplier = true;
        }
        int processings = retriggers(state, choice, card, false, index == first_scored);
        if (!card->debuffed && card->enchant != ENCHANT_STONE)
            rank_processings[card->level] += processings;
        if (!card->debuffed && card->enchant!=ENCHANT_STONE)
            for(int suit=0;suit<4;suit++)if(matches_scored_suit(state,choice,card,suit))stats.scored_suit_processings[suit]+=processings;
        for (int p = 0; p < processings; p++)
            process_card(state, choice, card, card->enchant,
                         false, index == first_face, false, &stats, &law);
    }
    for (int rank = 0; rank < 15; rank++) stats.scored_rank_processings[rank] = rank_processings[rank];
    bool card_multiplier = first_face_multiplier;
    for (Node *n = scored.start; n; n = n->next) {
        Card c = project_card(get(&state->cards_in_hand, *(int *)n->data), *(int *)n->data, &projection);
        if (!c.debuffed && (c.enchant == ENCHANT_GLASS || c.edit == EDIT_POLYCHROME)) card_multiplier = true;
        for (int j = 0; !c.debuffed && j < tam(&state->jockers); j++) {
            Jocker value = jocker_value(state, choice, j);
            if (value.effect == JOCKER_SCORED_RANK_XMULT && (value.rank_mask & (1 << c.level)))
                card_multiplier = true;
            if (value.effect == JOCKER_IDOL && c.level == value.level &&
                matches_scored_suit(state,choice,&c,value.target-TARGET_HEARTS))
                card_multiplier = true;
        }
    }
    clear(&scored);
    if (card_multiplier && stats.lucky_processings && !law.enabled) goto unsupported;
    int held_gold = 0;
    int index = 0;
    int lowest_held_index = -1, lowest_rank = 15;
    for (int i = 0; i < tam(&state->cards_in_hand); i++) {
        if (contains(&choice->selected, i) || (state->omitted_held_mask&(UINT64_C(1)<<i))) continue;
        Card card = project_card(get(&state->cards_in_hand, i), i, &projection);
        bool weakest_tie=false;
        if(state->held_order_floor && card.level==lowest_rank && lowest_held_index>=0) {
            Card other=project_card(get(&state->cards_in_hand,lowest_held_index),lowest_held_index,&projection);
            int activation=card.debuffed?0:retriggers(state,choice,&card,true,false);
            int previous=other.debuffed?0:retriggers(state,choice,&other,true,false);
            weakest_tie=activation<=previous;
        }
        if (card.enchant != ENCHANT_STONE && (card.level<lowest_rank ||
            (card.level==lowest_rank && (!state->held_order_floor||weakest_tie)))) {
            lowest_rank = card.level; lowest_held_index = i;
        }
    }
    for (Node *node = state->cards_in_hand.start; node; node = node->next, index++) {
        if (contains(&choice->selected, index) || (state->omitted_held_mask&(UINT64_C(1)<<index))) continue;
        Card projected = project_card(node->data, index, &projection);
        const Card *card = &projected;
        if (card->level == 12) stats.held_queens++;
        int processings = retriggers(state, choice, card, true, false);
        if (!card->debuffed && card->enchant == ENCHANT_GOLD) held_gold += 3*processings;
        for (int p = 0; p < processings; p++)
            process_card(state, choice, card, card->enchant,
                         true, false, index == lowest_held_index, &stats, &law);
    }
    int sale = 0;
    if (choice->sell >= 0)
        sale = ((const Jocker *)get(&state->jockers, choice->sell))->sell_value;
    if (choice->sell_item >= 0)
        sale = ((const Item *)get(&state->items, choice->sell_item))->sell_value;
    if (sale < 0 || state->money > INT_MAX - sale ||
        stats.guaranteed_money > INT_MAX - sale) goto unsupported;
    if (item && item->effect == ITEM_HERMIT) sale += state->money > 20 ? 20 : state->money > 0 ? state->money : 0;
    if (item && item->effect == ITEM_TEMPERANCE) {
        int gain = 0;
        for (Node *n = state->jockers.start; n; n = n->next) {
            int value = ((Jocker *)n->data)->sell_value;
            gain += value > 50 - gain ? 50 - gain : value;
        }
        sale += gain;
    }
    if (state->money > INT_MAX - sale) goto unsupported;
    int play_charge=state->played_card_cost*count;
    if (state->played_card_cost<0 || state->played_card_cost>1000000 || state->money+sale<INT_MIN+play_charge) goto unsupported;
    int money = state->money + sale - play_charge;
    stats.guaranteed_money += sale-play_charge;
    MultTerm terms[64];
    int term_count = 0;
    /* Ordered resolution: Planet growth enters directly as an increment, and
       swapping only changes which current Joker occupies the specified slot. */
    for (index = 0; index < tam(&state->jockers); index++) {
        if (index == choice->sell) continue;
        Jocker resolved = jocker_value(state, choice, index);
        const Jocker *jocker = &resolved;
        double before_joker_mult=stats.mult;
        double mult = jocker->mult;
        double xmult = jocker->xmult == 0 ? 1 : jocker->xmult;
        if (jocker->effect == JOCKER_CONTAINS_XMULT &&
            !contains_current_hand(state, choice, stats.hand, jocker->hand)) xmult = 1;
        if (jocker->effect == JOCKER_FINAL_HAND_XMULT && state->hands != 1) xmult = 1;
        if (jocker->effect == JOCKER_BLACKBOARD_XMULT && !blackboard_active) xmult = 1;
        if (planet && jocker->effect == JOCKER_PLANET_GROWTH) {
            if (jocker->target == TARGET_MULT) {
                mult += jocker->amount;
                if (!copier(jocker_at(state, choice, index)->effect)) stats.permanent_mult += jocker->amount;
            } else {
                xmult += jocker->amount;
                if (!copier(jocker_at(state, choice, index)->effect)) stats.permanent_xmult += jocker->amount;
            }
        }
        if (xmult <= 0 || !isfinite(xmult)) goto unsupported;
        if (jocker->edit == EDIT_FOIL) stats.chips += 50;
        if (jocker->edit == EDIT_HOLOGRAPHIC) stats.mult += 10;
        stats.mult += mult;
        switch (jocker->effect) {
        case JOCKER_FLAT_CHIPS: stats.chips += jocker->amount; break;
        case JOCKER_TAROT_MULT:
            stats.mult += jocker->amount * (state->tarot_usage + (int)tarot);
            if (tarot && !copier(jocker_at(state, choice, index)->effect))
                stats.permanent_mult += jocker->amount;
            break;
        case JOCKER_RANDOM_MULT:
            if (term_count == 64 || jocker->amount < 0 || jocker->amount > 23 ||
                floor(jocker->amount) != jocker->amount) goto unsupported;
            terms[term_count++] = (MultTerm){(int)jocker->amount, 1};
            law_event(&law,1,(int)jocker->amount,-1,false);
            break;
        case JOCKER_COUNT_MULT: stats.mult += jocker->amount*(tam(&state->jockers)-(choice->sell >= 0)); break;
        case JOCKER_DISCARD_CHIPS: stats.chips += jocker->amount*state->discard; break;
        case JOCKER_DECK_CHIPS: stats.chips += jocker->amount*tam(&state->deck); break;
        case JOCKER_MONEY_CHIPS:
            if (stats.lucky_processings || stats.guaranteed_money != sale-play_charge || stats.expected_money > 0) goto unsupported;
            stats.chips += jocker->amount*(money > 0 ? money : 0); break;
        case JOCKER_HALF_MULT: if (count <= 3) stats.mult += jocker->amount; break;
        case JOCKER_NO_DISCARD_MULT: if (state->discard == 0) stats.mult += jocker->amount; break;
        case JOCKER_CONTAINS_MULT: if (contains_current_hand(state, choice, stats.hand, jocker->hand)) stats.mult += jocker->amount; break;
        case JOCKER_CONTAINS_CHIPS: if (contains_current_hand(state, choice, stats.hand, jocker->hand)) stats.chips += jocker->amount; break;
        case JOCKER_SEEING_DOUBLE_MULT: if (seeing_double) xmult *= jocker->amount; break;
        case JOCKER_WEE_CHIPS:
            stats.chips += jocker->chips + jocker->amount * rank_processings[2]; break;
        case JOCKER_HAND_CHIP_GROWTH:
            stats.chips += jocker->chips + (contains_current_hand(state, choice, stats.hand, jocker->hand) ? jocker->amount : 0); break;
        case JOCKER_SWASHBUCKLER_MULT:
            for (int other = 0; other < tam(&state->jockers); other++)
                if (other != index && other != choice->sell)
                    stats.mult += jocker_at(state, choice, other)->sell_value;
            break;

        case JOCKER_STENCIL_MULT: {
            int capacity = state->max_jokers > 0 ? state->max_jokers : 5;
            int active = tam(&state->jockers) - (choice->sell >= 0);
            int empty = capacity - active;
            for (int j = 0; j < tam(&state->jockers); j++)
                if (j != choice->sell && jocker_at(state, choice, j)->effect == JOCKER_STENCIL_MULT) empty++;
            if (jocker->xmult == 0) xmult *= empty > 1 ? empty : 1;
            break;
        }
        default: break;
        }
        if (jocker->effect == JOCKER_HAND_GROWTH && contains_current_hand(state, choice, stats.hand, jocker->hand)) {
            if (!copier(jocker_at(state, choice, index)->effect)) stats.permanent_mult += jocker->amount;
            stats.mult += jocker->amount;
        }
        if (jocker->effect == JOCKER_MONEY_MULT) {
            if (jocker->money_step <= 0) goto unsupported;
            /* Random scoring income feeding a money Joker still requires an
               unimplemented joint aggregate distribution. */
            if (stats.lucky_processings || stats.guaranteed_money != sale-play_charge || stats.expected_money > 0)
                goto unsupported;
            stats.mult += floor((double)(money > 0 ? money : 0) / jocker->money_step) * jocker->amount;
        }
        law_affine(&law,xmult,(stats.mult-before_joker_mult)*xmult);
        stats.mult *= xmult;
        stats.lucky_step *= xmult;
        for (int t = 0; t < term_count; t++) terms[t].weight *= xmult;
        if (jocker->edit == EDIT_POLYCHROME) {
            law_affine(&law,1.5,0);
            stats.mult *= 1.5;
            stats.lucky_step *= 1.5;
            for (int t = 0; t < term_count; t++) terms[t].weight *= 1.5;
        }
    }
    if (!isfinite(stats.chips) || !isfinite(stats.mult) ||
        !isfinite(stats.lucky_step)) goto unsupported;
    /* Score is affine in the count X of successful Lucky mult activations:
       chips * (mult + lucky_step * X), X ~ Binomial(n, 1/5). */
    stats.required_hits = required_lucky_hits(&stats, 0, state->target_score);
    double chance_factor = probability_factor(state, choice);
    double lucky_probability = fmin(1, chance_factor / 5);
    stats.random_mult_processings = term_count;
    if (law.enabled) {
        if (!law.valid) goto unsupported;
        long double mean=0,awarded=0,win=0,capped=0;
        for (size_t i=0;i<law.length;i++) {
            double raw=stats.chips*(double)law.mass[i].value,score=floor(raw);
            mean+=law.mass[i].mass*raw;awarded+=law.mass[i].mass*score;
            capped+=law.mass[i].mass*fmin(state->target_score,score);
            if (score>=ceil(state->target_score)) win+=law.mass[i].mass;
        }
        stats.minimum_score=floor(stats.chips*(double)law.mass[0].value);
        stats.maximum_score=floor(stats.chips*(double)law.mass[law.length-1].value);
        stats.expected_score=(double)mean;stats.expected_awarded_score=(double)awarded;stats.expected_capped_score=(double)capped;
        stats.win_probability=(double)fminl(1,fmaxl(0,win));stats.required_hits=-1;stats.lucky_step=0;
    } else if (!random_mult_probability(terms, term_count, &stats, state->target_score, lucky_probability))
        goto unsupported;
    if (!isfinite(stats.expected_score) || !isfinite(stats.expected_awarded_score) || !isfinite(stats.minimum_score) || !isfinite(stats.maximum_score)) goto unsupported;
    stats.expected_money += stats.guaranteed_money + stats.lucky_processings * 20.0 * fmin(1, chance_factor /
        (state->lucky_money_denominator > 0 ? state->lucky_money_denominator : 20)) +
        held_gold * stats.win_probability;
    choice->stats = stats;
    free(law.mass);return true;
unsupported:
    free(law.mass);return false;
}

static bool evaluate_without_hook(const Stateg *state, Choice *choice) {
    choice->score_commitment = state->hand_type_commitment;
    if (!evaluate_at_hand_level_gain(state, choice, 0)) return false;
    if (!has_effect(state, choice, JOCKER_SPACE_LEVEL_UP)) return true;

    int size = tam(&state->jockers), trials = 0;
    double *mass = calloc((size_t)size + 1, sizeof(*mass));
    if (!mass) return false;
    mass[0] = 1;
    double factor = probability_factor(state, choice);
    for (int i = 0; i < size; i++) {
        if (i == choice->sell) continue;
        Jocker value = jocker_value(state, choice, i);
        if (value.effect != JOCKER_SPACE_LEVEL_UP) continue;
        double p = fmin(1, factor / value.amount);
        /* Convolve success COUNTS, not event sequences or future states. */
        for (int k = ++trials; k >= 0; k--)
            mass[k] = mass[k] * (1 - p) + (k ? mass[k - 1] * p : 0);
    }

    Statistics combined = choice->stats;
    long double score = 0, awarded = 0, win = 0, money = 0, upgrades = 0, capped = 0;
    bool first = true;
    for (int k = 0; k <= trials; k++) {
        if (!mass[k]) continue;
        if (k && !evaluate_at_hand_level_gain(state, choice, k)) {
            free(mass);
            return false;
        }
        const Statistics *outcome = &choice->stats;
        if (first) {
            combined = *outcome;
            combined.minimum_hand_level_upgrades = k;
            first = false;
        }
        combined.minimum_score = fmin(combined.minimum_score, outcome->minimum_score);
        combined.maximum_score = fmax(combined.maximum_score, outcome->maximum_score);
        score += mass[k] * (long double)outcome->expected_score;
        awarded += mass[k] * (long double)outcome->expected_awarded_score;
        capped += mass[k] * (long double)outcome->expected_capped_score;
        win += mass[k] * (long double)outcome->win_probability;
        money += mass[k] * (long double)outcome->expected_money;
        upgrades += mass[k] * (long double)k;
    }
    free(mass);
    combined.expected_score = (double)score;
    combined.expected_awarded_score = (double)awarded;
    combined.expected_capped_score = (double)capped;
    combined.win_probability = (double)fminl(1, fmaxl(0, win));
    combined.expected_money = (double)money;
    combined.hand_level_upgrade_trials = trials;
    combined.expected_hand_level_upgrades = (double)upgrades;
    choice->stats = combined;
    return true;
}

/* Exact finite-population removal of CURRENT unplayed cards. The native
   scorer is unchanged in each coefficient; no successor play is selected. */
bool evaluate_action(const Stateg *state,Choice *choice) {
    if(!state->random_held_discard_count)return evaluate_without_hook(state,choice);
    int slots[64],n=0;
    for(int i=0;i<tam(&state->cards_in_hand);i++)if(!contains(&choice->selected,i)) {
        if(n>=64)return false;
        slots[n++]=i;
    }
    int removed=state->random_held_discard_count<n?state->random_held_discard_count:n;
    if(removed<0 || removed>2)return false;
    Stateg probe=*state;probe.random_held_discard_count=0;
    ini(&probe.jockers);
    for(Node*p=state->jockers.start;p;p=p->next) {
        Jocker j=*(Jocker*)p->data;
        if(removed && j.effect==JOCKER_DISCARD_DECAY_XMULT) {j.xmult-=removed*j.amount;if(j.xmult<=1) {clear(&probe.jockers);return false;}}
        if(removed && j.effect==JOCKER_HAND_GROWTH && j.hand==HIGH_CARD)j.mult=fmax(0,j.mult-1);
        add(&probe.jockers,&j,sizeof(j));
    }
    Statistics sum={0},first={0};double minimum=INFINITY,maximum=0,queens=0;int worlds=0,guaranteed=INT_MAX;
    for(int a=0;a<(removed?n:1);a++)for(int b=removed==2?a+1:0;b<(removed==2?n:1);b++) {
        probe.omitted_held_mask=state->omitted_held_mask;
        if(removed)probe.omitted_held_mask|=UINT64_C(1)<<slots[a];
        if(removed==2)probe.omitted_held_mask|=UINT64_C(1)<<slots[b];
        if(!evaluate_without_hook(&probe,choice)) {clear(&probe.jockers);return false;}
        const Statistics*v=&choice->stats;if(!worlds)first=*v;worlds++;
        sum.expected_capped_score+=v->expected_capped_score;sum.expected_score+=v->expected_score;sum.expected_awarded_score+=v->expected_awarded_score;sum.win_probability+=v->win_probability;
        sum.expected_money+=v->expected_money;sum.permanent_mult+=v->permanent_mult;sum.permanent_xmult+=v->permanent_xmult;
        sum.chips+=v->chips;sum.mult+=v->mult;queens+=v->held_queens;
        minimum=fmin(minimum,v->minimum_score);maximum=fmax(maximum,v->maximum_score);
        if(v->guaranteed_money<guaranteed)guaranteed=v->guaranteed_money;
    }
    clear(&probe.jockers);if(!worlds)return false;
    first.minimum_score=minimum;first.maximum_score=maximum;first.guaranteed_money=guaranteed;
    first.expected_capped_score=sum.expected_capped_score/worlds;first.expected_score=sum.expected_score/worlds;first.expected_awarded_score=sum.expected_awarded_score/worlds;
    first.win_probability=sum.win_probability/worlds;first.expected_money=sum.expected_money/worlds;
    first.permanent_mult=sum.permanent_mult/worlds;first.permanent_xmult=sum.permanent_xmult/worlds;
    first.chips=sum.chips/worlds;first.mult=sum.mult/worlds;first.expected_held_queens=queens/worlds;
    first.held_removal_outcomes=worlds;first.held_removed_count=removed;first.required_hits=-1;
    choice->stats=first;return true;
}

void print_choice(FILE *out, const char *label, const Choice *choice) {
    fprintf(out, "%s prep=", label);
    if (choice->item >= 0 && choice->lucky_first >= 0)
        fprintf(out, "Lucky(item=%d,cards=%d,%d)", choice->item,
                choice->lucky_first, choice->lucky_second);
    else if (choice->item >= 0) fprintf(out, "Planet(item=%d)", choice->item);
    else if (choice->sell >= 0) fprintf(out, "sell(%d)", choice->sell);
    else if (choice->sell_item >= 0) fprintf(out, "sell_item(%d)", choice->sell_item);
    else if (choice->swap_first >= 0)
        fprintf(out, "swap_jockers(%d,%d)", choice->swap_first, choice->swap_second);
    else fprintf(out, "none");
    fprintf(out, " play=[");
    for (Node *node = choice->selected.start; node; node = node->next)
        fprintf(out, "%d%s", *(int *)node->data, node->next ? "," : "");
    const Statistics *s = &choice->stats;
    fprintf(out, "] %s chips=%.3f mult=%.3f lucky_step=%.3f n=%d need=%d"
            " P(win)=%.6f E(score)=%.3f E(money_delta)=%.3f gain=%.3f heldQ=%d",
            poker_name(s->hand), s->chips, s->mult, s->lucky_step,
            s->lucky_processings, s->required_hits, s->win_probability,
            s->expected_score, s->expected_money, s->permanent_mult, s->held_queens);
    if (s->permanent_xmult != 0) fprintf(out, " xmult_gain=%.3f", s->permanent_xmult);
    if (s->hand_level_upgrade_trials)
        fprintf(out, " level_trials=%d E(level_gain)=%.3f components_at_gain=%d",
                s->hand_level_upgrade_trials, s->expected_hand_level_upgrades,
                s->minimum_hand_level_upgrades);
    fputc('\n', out);
}

static bool better(const Choice *candidate, const Choice *best, bool fewest) {
    const Statistics *a = &candidate->stats, *b = &best->stats;
    /* Strict primary objective: no probability-of-loss risk budget invented.
       Optional minimum cards, then permanent gain, money, score break ties. */
    if (a->win_probability != b->win_probability)
        return a->win_probability > b->win_probability;
    if (fewest && a->win_probability == 1 && tam(&candidate->selected) != tam(&best->selected))
        return tam(&candidate->selected) < tam(&best->selected);
    if (candidate->score_commitment && best->score_commitment) {
        if (a->minimum_score != b->minimum_score) return a->minimum_score > b->minimum_score;
        if (a->expected_awarded_score != b->expected_awarded_score) return a->expected_awarded_score > b->expected_awarded_score;
    }
    if (a->permanent_mult != b->permanent_mult)
        return a->permanent_mult > b->permanent_mult;
    if (a->expected_money != b->expected_money)
        return a->expected_money > b->expected_money;
    if (a->expected_awarded_score != b->expected_awarded_score)
        return a->expected_awarded_score > b->expected_awarded_score;
    return false;
}

static void copy_choice(Choice *to, const Choice *from) {
    clear(&to->selected);
    *to = *from;
    ini(&to->selected);
    for (Node *node = from->selected.start; node; node = node->next)
        add(&to->selected, node->data, sizeof(int));
}

static bool play_order_matters(const Stateg *state, const Choice *choice) {
    if (tam(&choice->selected) < 2) return false;
    bool addition = false, multiplication = false;
    Projection projection = {state, choice};
    for (Node *n = choice->selected.start; n; n = n->next) {
        int index = *(int *)n->data;
        Card card = project_card(get(&state->cards_in_hand, index), index, &projection);
        if (card.debuffed) continue;
        if (card.enchant == ENCHANT_MULT || card.enchant == ENCHANT_LUCKY ||
            card.edit == EDIT_HOLOGRAPHIC) addition = true;
        if (card.enchant == ENCHANT_GLASS || card.edit == EDIT_POLYCHROME) multiplication = true;
    }
    bool relevant = false;
    for (Node *n = state->jockers.start; n; n = n->next) {
        int effect = ((const Jocker *)n->data)->effect;
        if (copier(effect) || effect == JOCKER_FIRST_CARD_RETRIGGER ||
            effect == JOCKER_FIRST_FACE_XMULT || effect == JOCKER_SCORED_RANK_XMULT ||
            effect == JOCKER_IDOL || effect==JOCKER_BLOODSTONE ||
            effect == JOCKER_SCORED_LEVEL_MULT || effect == JOCKER_SCORED_EVEN_MULT ||
            effect == JOCKER_SCORED_FACE_MULT || effect == JOCKER_SCORED_SUIT_MULT ||
            effect == JOCKER_SCORED_RANK_BONUS) relevant = true;
    }
    if (!relevant) return addition && multiplication;
    for (int i = 0; i < tam(&state->jockers); i++) {
        if (i == choice->sell) continue;
        Jocker value = jocker_value(state, choice, i);
        switch (value.effect) {
        case JOCKER_FIRST_CARD_RETRIGGER:
        case JOCKER_FIRST_FACE_XMULT: return true;
        case JOCKER_BLOODSTONE:
        case JOCKER_SCORED_RANK_XMULT: case JOCKER_IDOL: multiplication = true; break;
        case JOCKER_SCORED_LEVEL_MULT:
        case JOCKER_SCORED_EVEN_MULT:
        case JOCKER_SCORED_FACE_MULT:
        case JOCKER_SCORED_SUIT_MULT:
        case JOCKER_SCORED_RANK_BONUS: addition = true; break;
        default: break;
        }
    }
    return addition && multiplication;
}

/* Equality is deliberately field-wise: Card has padding, and projected Tarot
   targets can distinguish otherwise identical physical cards. Swapping equal
   projected cards leaves classification, triggers and the score law unchanged. */
static bool equivalent_play_cards(const Stateg *state,const Choice *choice,int a,int b) {
    Projection projection={state,choice};
    Card x=project_card(get(&state->cards_in_hand,a),a,&projection);
    Card y=project_card(get(&state->cards_in_hand,b),b,&projection);
    return x.level==y.level && x.chips==y.chips && x.enchant==y.enchant &&
        x.edit==y.edit && x.seal==y.seal && x.nipe==y.nipe &&
        x.royal==y.royal && x.scored==y.scored && x.debuffed==y.debuffed;
}

/* Five card classes produce at most 5^5 signatures (49 machine words).
   This action-local set also removes the already evaluated observed order
   and duplicate arrangements produced by the affine role solver. */
typedef struct { int slots[5],classes[5],count; uint64_t seen[49]; } OrderCache;
static bool order_seen(OrderCache *cache,const Choice *choice) {
    unsigned key=0;
    for(Node*n=choice->selected.start;n;n=n->next) {
        int i=0;while(i<cache->count && cache->slots[i]!=*(int*)n->data)i++;
        assert(i<cache->count);key=key*5+(unsigned)cache->classes[i];
    }
    uint64_t bit=UINT64_C(1)<<(key%64);
    bool seen=(cache->seen[key/64]&bit)!=0;cache->seen[key/64]|=bit;return seen;
}

typedef struct { int slot; double a, b; } CardOperator;

/* For fixed first-card roles, each deterministic card is M -> a*M+b.
   Adjacent exchange says i before j iff (a_j-1)b_i >= (a_i-1)b_j.
   Chips and money commute for those fixed roles. Build the coefficients
   through process_card itself; do not maintain a second scoring formula. */
static void affine_sort(CardOperator *ops,int count) {
    for (int i=1;i<count;i++) {
        CardOperator value=ops[i];int at=i;
        /* Identity operators commute with every card. Place them last so
           they cannot obstruct an otherwise strict exchange comparison. */
        while (at>0 && ((ops[at-1].a==1 && ops[at-1].b==0 && !(value.a==1 && value.b==0)) ||
            (!(ops[at-1].a==1 && ops[at-1].b==0) && !(value.a==1 && value.b==0) && ((long double)ops[at-1].a-1)*value.b > ((long double)value.a-1)*ops[at-1].b))) {ops[at]=ops[at-1];at--;}
        ops[at]=value;
    }
}
/* Fixed first-face / first-card roles turn each deterministic processing into
   M -> a*M+b. Only nonfaces can precede the first face. Enumerate that small
   prefix subset, then sort each unconstrained segment by adjacent exchange. */
static bool affine_play_orders(const Stateg *state, Choice *trial, bool fewest, Choice *best,OrderCache *cache) {
    if (has_effect(state,trial,JOCKER_BLOODSTONE) || has_effect(state,trial,JOCKER_FOUR_FINGERS)) return false;
    List scored;ini(&scored);
    if (classify_choice(state,trial,&scored)==POKER_TYPE_COUNT) {clear(&scored);return false;}
    int n=tam(&scored),slots[5],original[5],count=0,face[5];
    if(n<1 || n>5) {clear(&scored);return false;}
    Projection projection={state,trial};int k=0,faces=0;
    for(Node*p=scored.start;p;p=p->next) {
        slots[k]=*(int*)p->data;Card card=project_card(get(&state->cards_in_hand,slots[k]),slots[k],&projection);
        if(!card.debuffed && card.enchant==ENCHANT_LUCKY) {clear(&scored);return false;}
        face[k]=card.enchant!=ENCHANT_STONE && is_face_card(state,trial,&card);faces+=face[k];k++;
    }
    for(Node*p=trial->selected.start;p;p=p->next)original[count++]=*(int*)p->data;
    bool first_role=has_effect(state,trial,JOCKER_FIRST_CARD_RETRIGGER),photo=has_effect(state,trial,JOCKER_FIRST_FACE_XMULT)&&faces;
    for(int first=first_role?0:-1;first<(first_role?n:0);first++)
    for(int anchor=photo?0:-1;anchor<(photo?n:0);anchor++) {
        if(anchor>=0 && (!face[anchor] || (first>=0 && face[first] && first!=anchor)))continue;
        CardOperator ops[5];
        for(int i=0;i<n;i++) {
            Card card=project_card(get(&state->cards_in_hand,slots[i]),slots[i],&projection);
            Statistics zero={0},one={.mult=1};int times=retriggers(state,trial,&card,false,i==first);
            for(int t=0;t<times;t++) {process_card(state,trial,&card,card.enchant,false,i==anchor,false,&zero,NULL);process_card(state,trial,&card,card.enchant,false,i==anchor,false,&one,NULL);}
            double a=one.mult-zero.mult,b=zero.mult;
            if(!isfinite(a)||!isfinite(b)||a<0||b<0||a>1e12||b>1e12) {clear(&scored);return false;}
            ops[i]=(CardOperator){slots[i],a,b};
        }
        for(unsigned prefix=0;prefix<(1u<<n);prefix++) {
            if(anchor<0 && prefix)continue;
            bool valid=true;
            for(int i=0;i<n;i++)if(prefix&(1u<<i))if(face[i]||i==first||i==anchor)valid=false;
            if(!valid)continue;
            CardOperator before[5],after[5];int nb=0,na=0;
            for(int i=0;i<n;i++)if(i!=first&&i!=anchor) {if(prefix&(1u<<i))before[nb++]=ops[i];else after[na++]=ops[i];}
            affine_sort(before,nb);affine_sort(after,na);int order[5],out=0;
            if(first>=0)order[out++]=slots[first];
            for(int i=0;i<nb;i++)order[out++]=before[i].slot;
            if(anchor>=0&&anchor!=first)order[out++]=slots[anchor];
            for(int i=0;i<na;i++)order[out++]=after[i].slot;
            int pos=0;out=0;
            for(Node*p=trial->selected.start;p;p=p->next,pos++)*(int*)p->data=contains(&scored,original[pos])?order[out++]:original[pos];
            if(!order_seen(cache,trial)&&evaluate_action(state,trial)&&better(trial,best,fewest))copy_choice(best,trial);
        }
    }
    clear(&scored);return true;
}

static void ordered_plays(const Stateg *state, Choice *trial, Node **nodes,
                          int at, int count, bool fewest, Choice *best, bool *found,OrderCache *cache) {
    if (at == count) {
        if (order_seen(cache,trial))return;
        if (evaluate_action(state, trial) && (!*found || better(trial, best, fewest))) {
            copy_choice(best, trial); *found = true;
        }
        return;
    }
    for (int i = at; i < count; i++) {
        bool duplicate=false;
        for(int j=at;j<i;j++)
            if(equivalent_play_cards(state,trial,*(int*)nodes[j]->data,*(int*)nodes[i]->data)) {duplicate=true;break;}
        if(duplicate)continue;
        int saved = *(int *)nodes[at]->data;
        *(int *)nodes[at]->data = *(int *)nodes[i]->data;
        *(int *)nodes[i]->data = saved;
        ordered_plays(state, trial, nodes, at + 1, count, fewest, best, found,cache);
        saved = *(int *)nodes[at]->data;
        *(int *)nodes[at]->data = *(int *)nodes[i]->data;
        *(int *)nodes[i]->data = saved;
    }
}

bool optimize_play_order(const Stateg *state, Choice *choice, bool fewest) {
    if (!evaluate_action(state, choice)) return false;
    if (!play_order_matters(state, choice)) return true;
    int count = tam(&choice->selected);
    if (count < 1 || count > 5) return false;
    Choice best;
    choice_init(&best);
    bool found = true;
    if (found) copy_choice(&best, choice); /* stable ties retain observed order */
    OrderCache cache={0};
    for(Node*n=choice->selected.start;n;n=n->next) {
        int i=cache.count++,slot=*(int*)n->data;cache.slots[i]=slot;cache.classes[i]=i;
        for(int j=0;j<i;j++)if(equivalent_play_cards(state,choice,slot,cache.slots[j])) {cache.classes[i]=cache.classes[j];break;}
    }
    order_seen(&cache,choice);
    if (affine_play_orders(state,choice,fewest,&best,&cache)) {
        copy_choice(choice,&best);choice_clear(&best);return true;
    }
    Node *nodes[5]; int i = 0;
    List scored;ini(&scored);classify_choice(state,choice,&scored);
    bool all=has_effect(state,choice,JOCKER_FOUR_FINGERS);
    for (Node *n = choice->selected.start; n; n = n->next)
        if (all || contains(&scored,*(int *)n->data)) nodes[i++] = n;
    clear(&scored);
    ordered_plays(state, choice, nodes, 0, i, fewest, &best, &found,&cache);
    if (found) copy_choice(choice, &best);
    choice_clear(&best);
    return found;
}

/* Recursion chooses only subsets of cards ALREADY in the current hand.
   It never draws a card, clones Stateg, or resolves a random event. */
static void current_plays(const Stateg *state, int start, Choice *candidate,
                          bool fewest, Choice *best, bool *found, FILE *audit) {
    if (tam(&candidate->selected)) {
        int original[5], at = 0;
        for (Node *n = candidate->selected.start; n; n = n->next) original[at++] = *(int *)n->data;
        if (optimize_play_order(state, candidate, fewest)) {
            if (audit) print_choice(audit, "CANDIDATE", candidate);
            if (!*found || better(candidate, best, fewest)) {
                copy_choice(best, candidate);
                *found = true;
            }
        }
        at = 0;
        for (Node *n = candidate->selected.start; n; n = n->next) *(int *)n->data = original[at++];
    }
    if (tam(&candidate->selected) == 5) return; /* play rule, not storage capacity */
    for (int i = start; i < tam(&state->cards_in_hand); i++) {
        const Card *card = get(&state->cards_in_hand, i);
        if (!card->level) continue;
        add(&candidate->selected, &i, sizeof(i));
        current_plays(state, i + 1, candidate, fewest, best, found, audit);
        remove_at(&candidate->selected, tam(&candidate->selected) - 1);
    }
}

bool choose_action(const Stateg *state, bool fewest_cards, Choice *best, FILE *audit) {
    return choose_action_policy(state, fewest_cards, best, audit, true, true);
}

/* New preparation domain: a sale can remove the observed global debuff.
   The ordinary policy still chooses each sale's projected current play.
   Compare those preparations by closure probability, floor, then expected
   points. A larger sale price cannot compensate for a weaker recovered hand.
   The blind policy invokes this only when playing debuffed cards misses its
   existing per-hand budget. No eligible sale leaves the original play intact. */
bool choose_debuff_clearing_sale(const Stateg *state, bool fewest, Choice *best) {
    bool changed = false;
    Choice recovered;choice_init(&recovered);
    for (int j = 0; j < tam(&state->jockers); j++) {
        if (((const Jocker *)get(&state->jockers,j))->eternal) continue;
        Choice trial, sale;
        choice_init(&trial);choice_init(&sale);trial.sell = j;
        bool found = false;
        current_plays(state,0,&trial,fewest,&sale,&found,NULL);
        if (found) {
            const Statistics *a=&sale.stats,*b=&recovered.stats;
            bool prefer = !changed || (a->win_probability != b->win_probability ? a->win_probability>b->win_probability :
                          a->minimum_score != b->minimum_score ? a->minimum_score>b->minimum_score :
                          a->expected_awarded_score != b->expected_awarded_score ? a->expected_awarded_score>b->expected_awarded_score :
                          better(&sale,&recovered,fewest));
            if (prefer) {copy_choice(&recovered,&sale);changed=true;}
        }
        choice_clear(&trial);choice_clear(&sale);
    }
    if (changed) copy_choice(best,&recovered);
    choice_clear(&recovered);return changed;
}

/* A mandatory-use counterfactual for revealed packs. This enumerates the
   same current-hand domain and uses the same comparator as choose_action.
   Ordinary live decisions still compare using an item against keeping it. */
bool choose_item_targets(const Stateg *state, int at, Choice *best) {
    if (at < 0 || at >= tam(&state->items)) return false;
    const Item *item = get(&state->items, at);
    Choice candidate; choice_init(&candidate); candidate.item = at;
    bool found = false;
    if (item_targets(item->effect) == 0)
        current_plays(state, 0, &candidate, false, best, &found, NULL);
    else for (int a = 0; a < tam(&state->cards_in_hand); a++) {
        candidate.lucky_first = a; candidate.lucky_second = -1;
        if (item->effect != ITEM_DEATH)
            current_plays(state, 0, &candidate, false, best, &found, NULL);
        for (int b = a + 1; item_targets(item->effect) == 2 && b < tam(&state->cards_in_hand); b++) {
            candidate.lucky_second = b;
            current_plays(state, 0, &candidate, false, best, &found, NULL);
        }
    }
    choice_clear(&candidate); return found;
}

#ifndef DERRISOR_DISABLE_JOKER_DOMINANCE
/* For this restricted family, per-card effects commute and the global stage
   contains only nonnegative additions and factors >= 1. If every addition
   precedes every factor, moving an addition right cannot improve ANY outcome:
   (m+a)*x >= m*x+a. Chips additions commute. Copiers and overlapping ordered
   card/held Mult activations retain exhaustive evaluation. Unknown effects keep exhaustive swaps.
   This suppresses dominated preparations, including redraw witnesses; it does
   not impose a time budget or change the selection objectives. */
static bool card_joker_phases_commute(const Stateg *state) {
    bool sa=false,sx=false,ha=false,hx=false;
    for (Node *n=state->jockers.start;n;n=n->next) {
        int e=((const Jocker *)n->data)->effect;
        if (copier(e) || e==JOCKER_IDOL) return false;
        sa|=e==JOCKER_SCORED_LEVEL_MULT || e==JOCKER_SCORED_EVEN_MULT || e==JOCKER_SCORED_FACE_MULT || e==JOCKER_SCORED_SUIT_MULT || e==JOCKER_SCORED_RANK_BONUS;
        sx|=e==JOCKER_FIRST_FACE_XMULT || e==JOCKER_SCORED_RANK_XMULT || e==JOCKER_BLOODSTONE;
        ha|=e==JOCKER_HELD_LEVEL_MULT || e==JOCKER_RAISED_FIST;
        hx|=e==JOCKER_HELD_LEVEL_XMULT;
    }
    if(ha&&hx)return false;
    if(sa&&sx) {
        /* Certify disjoint activation domains, e.g. Scholar's Aces and
           Photograph's faces. No card may receive both a Joker addition
           and a Joker multiplier; card enhancements stay in their phase. */
        Choice neutral;choice_init(&neutral);
        for(Node*n=state->cards_in_hand.start;n;n=n->next) {
            const Card*c=n->data;bool adds=false,scales=false;
            if(c->debuffed || c->enchant==ENCHANT_STONE)continue;
            for(Node*j=state->jockers.start;j;j=j->next) {
                const Jocker*v=j->data;
                switch(v->effect) {
                case JOCKER_SCORED_LEVEL_MULT:adds|=v->amount>0&&(!v->level||v->level==c->level);break;
                case JOCKER_SCORED_RANK_BONUS:adds|=v->amount>0&&(v->rank_mask&(1<<c->level));break;
                case JOCKER_SCORED_FACE_MULT:adds|=v->amount>0&&is_face_card(state,&neutral,c);break;
                case JOCKER_SCORED_SUIT_MULT:case JOCKER_SCORED_EVEN_MULT:adds|=v->amount>0;break;
                case JOCKER_FIRST_FACE_XMULT:scales|=is_face_card(state,&neutral,c);break;
                case JOCKER_SCORED_RANK_XMULT:scales|=(v->rank_mask&(1<<c->level))!=0;break;
                case JOCKER_BLOODSTONE:scales=true;break;
                default:break;
                }
            }
            if(adds&&scales) {choice_clear(&neutral);return false;}
        }
        choice_clear(&neutral);
    }
    return true;
}
static bool joker_order_dominates_swaps(const Stateg *state) {
    if (!card_joker_phases_commute(state)) return false;
    bool scaled = false;
    int nonbinary_factors = 0;
    for (int i = 0; i < tam(&state->jockers); i++) {
        const Jocker *j = get(&state->jockers, i);
        if (j->mult < 0 || j->amount < 0 || (j->xmult != 0 && j->xmult < 1)) return false;
        bool adds = j->mult > 0 || j->edit == EDIT_HOLOGRAPHIC;
        switch (j->effect) {
        case JOCKER_COUNT_MULT: case JOCKER_HALF_MULT: case JOCKER_NO_DISCARD_MULT:
        case JOCKER_CONTAINS_MULT: case JOCKER_HAND_GROWTH: case JOCKER_MONEY_MULT:
        case JOCKER_TAROT_MULT: case JOCKER_SWASHBUCKLER_MULT:
            adds = true; break;
        case JOCKER_NONE: case JOCKER_FLAT_CHIPS: case JOCKER_DISCARD_CHIPS:
        case JOCKER_DECK_CHIPS: case JOCKER_MONEY_CHIPS: case JOCKER_CONTAINS_CHIPS:
        case JOCKER_WEE_CHIPS: case JOCKER_HAND_CHIP_GROWTH:
        case JOCKER_SCORED_LEVEL_MULT: case JOCKER_SCORED_EVEN_MULT:
        case JOCKER_SCORED_ODD_CHIPS: case JOCKER_SCORED_FACE_CHIPS:
        case JOCKER_SCORED_FACE_MULT: case JOCKER_SCORED_SUIT_MULT:
        case JOCKER_SCORED_RANK_BONUS: case JOCKER_DISCARD_DECAY_XMULT:
        case JOCKER_FIRST_FACE_XMULT: case JOCKER_SCORED_RANK_XMULT: case JOCKER_BLOODSTONE:
        case JOCKER_SEEING_DOUBLE_MULT:
        case JOCKER_RAISED_FIST: case JOCKER_HELD_LEVEL_MULT: case JOCKER_HELD_LEVEL_XMULT:
        case JOCKER_SPLASH: case JOCKER_PAREIDOLIA: case JOCKER_FOUR_FINGERS:
        case JOCKER_SHORTCUT: case JOCKER_SMEARED: case JOCKER_OOPS_ALL_6S:
        case JOCKER_HELD_RETRIGGER: case JOCKER_LOW_RETRIGGER: case JOCKER_FACE_RETRIGGER:
        case JOCKER_LAST_RETRIGGER: case JOCKER_FIRST_CARD_RETRIGGER:
            break;
        default: return false;
        }
        if (scaled && adds) return false;
        double factors[]={j->xmult>1?j->xmult:1,j->edit==EDIT_POLYCHROME?1.5:1,
                          j->effect==JOCKER_SEEING_DOUBLE_MULT&&j->amount>1?j->amount:1};
        for(int f=0;f<3;f++)if(factors[f]>1) {
            int exponent;nonbinary_factors+=frexp(factors[f],&exponent)!=.5;scaled=true;
        }
        /* Binary exponent shifts commute with one rounded multiplication
           (nonnegative Mult >=1, factors >=1); two general factors retain
           exhaustive evaluation because their rounded products may differ. */
        if(nonbinary_factors>1)return false;
    }
    return true;
}
#endif

bool choose_action_policy(const Stateg *state, bool fewest_cards, Choice *best, FILE *audit,
                          bool allow_sales, bool allow_reorder) {
    Choice candidate;
    choice_init(&candidate);
    bool found = false;
    if (audit) fprintf(audit, "ORDER: P(win), %spermanent_mult, E(money_delta), E(score)\n",
                       fewest_cards ? "fewest cards, " : "");
    current_plays(state, 0, &candidate, fewest_cards, best, &found, audit);
    for (int j = 0; allow_sales && j < tam(&state->jockers); j++) {
        if (((const Jocker *)get(&state->jockers, j))->eternal) continue;
        candidate.sell = j;
        current_plays(state, 0, &candidate, fewest_cards, best, &found, audit);
    }
    candidate.sell = -1;
    for (int at = 0; at < tam(&state->items); at++) {
        const Item *item = get(&state->items, at);
        if (item->effect == ITEM_UNMODELED) continue;
        if (item_targets(item->effect) == 0) {
            candidate.item = at;
            current_plays(state, 0, &candidate, fewest_cards, best, &found, audit);
        } else {
            candidate.item = at;
            for (int a = 0; a < tam(&state->cards_in_hand); a++) {
                candidate.lucky_first = a;
                candidate.lucky_second = -1;
                if (item->effect != ITEM_DEATH)
                    current_plays(state, 0, &candidate, fewest_cards, best, &found, audit);
                for (int b = a + 1; item_targets(item->effect) == 2 && b < tam(&state->cards_in_hand); b++) {
                    candidate.lucky_second = b;
                    current_plays(state, 0, &candidate, fewest_cards, best, &found, audit);
                }
            }
        }
        candidate.item = candidate.lucky_first = candidate.lucky_second = -1;
        if (allow_sales && !item->eternal && item->sell_value > 0) {
            candidate.sell_item = at;
            current_plays(state, 0, &candidate, fewest_cards, best, &found, audit);
            candidate.sell_item = -1;
        }
    }
#ifndef DERRISOR_DISABLE_JOKER_DOMINANCE
    if (allow_reorder && joker_order_dominates_swaps(state)) allow_reorder = false;
#endif
    for (int a = 0; allow_reorder && a < tam(&state->jockers); a++) {
        for (int b = a + 1; b < tam(&state->jockers); b++) {
            bool order_matters = false;
            for (int i = a; i <= b; i++) {
                const Jocker *jocker = get(&state->jockers, i);
                if ((jocker->xmult != 0 && jocker->xmult != 1) ||
                    jocker->edit == EDIT_POLYCHROME || jocker->effect == JOCKER_STENCIL_MULT ||
                    jocker->effect == JOCKER_SEEING_DOUBLE_MULT || jocker->effect == JOCKER_FIRST_FACE_XMULT ||
                    jocker->effect == JOCKER_HELD_LEVEL_XMULT || jocker->effect == JOCKER_SCORED_RANK_XMULT ||
                    jocker->effect == JOCKER_IDOL || jocker->effect==JOCKER_BLOODSTONE)
                    order_matters = true;
            }
            for (int i = 0; i < tam(&state->jockers); i++) {
                if (copier(((const Jocker *)get(&state->jockers, i))->effect)) order_matters = true;
            }
            /* An entirely additive interval commutes exactly. Checking the
               whole interval also covers additions crossing a middle xMult. */
            if (!order_matters) continue;
            candidate.swap_first = a;
            candidate.swap_second = b;
            current_plays(state, 0, &candidate, fewest_cards, best, &found, audit);
        }
    }
    choice_clear(&candidate);
    if (found && audit) print_choice(audit, "SELECTED", best);
    return found;
}

double apply_choice(Stateg *state, Choice *choice, int mult_hits, int money_hits) {
    const Item *preparation = choice->item >= 0 ? get(&state->items, choice->item) : NULL;
    if (state->random_held_discard_count || choice->discard_action || (preparation && preparation->effect > ITEM_PLANET)) return NAN;
    if (!evaluate_action(state, choice) || mult_hits < 0 || money_hits < 0 ||
        mult_hits > choice->stats.lucky_processings ||
        money_hits > choice->stats.lucky_processings) return NAN;
    /* This helper receives Lucky outcomes only. The live API re-observes the
       actual hand levels; never commit an expected Space outcome as fact. */
    if (choice->stats.random_xmult_processings) return NAN;
    if (choice->stats.hand_level_upgrade_trials) return NAN;
    if (choice->item >= 0) {
        const Item *item = get(&state->items, choice->item);
        if (item->effect == ITEM_LUCKY_TWO) {
            ((Card *)get(&state->cards_in_hand, choice->lucky_first))->enchant = ENCHANT_LUCKY;
            if (choice->lucky_second >= 0)
                ((Card *)get(&state->cards_in_hand, choice->lucky_second))->enchant = ENCHANT_LUCKY;
            state->tarot_usage++;
        } else {
            Poker_hands next = current_values(state, item->hand);
            next = poker_values(item->hand, (short)(next.level + 1));
            Poker_hands *stored = NULL;
            for (Node *node = state->poker_hands.start; node; node = node->next) {
                Poker_hands *values = node->data;
                if (values->id == item->hand) { stored = values; break; }
            }
            if (stored) *stored = next;
            else add(&state->poker_hands, &next, sizeof(next));
            for (Node *node = state->jockers.start; node; node = node->next) {
                Jocker *jocker = node->data;
                if (jocker->effect != JOCKER_PLANET_GROWTH) continue;
                if (jocker->target == TARGET_MULT) jocker->mult += jocker->amount;
                else jocker->xmult = (jocker->xmult == 0 ? 1 : jocker->xmult) + jocker->amount;
            }
        }
        add(&state->usage_cards, item, sizeof(Item));
        remove_at(&state->items, choice->item);
    }
    if (choice->sell >= 0) {
        if (state->joker_sale_clears_debuff) {
            for (Node *n=state->cards_in_hand.start;n;n=n->next) ((Card *)n->data)->debuffed=false;
            state->joker_sale_clears_debuff=false;
        }
        remove_at(&state->jockers, choice->sell);
    }
    if (choice->sell_item >= 0) remove_at(&state->items, choice->sell_item);
    if (choice->swap_first >= 0) {
        Jocker *first = get(&state->jockers, choice->swap_first);
        Jocker *second = get(&state->jockers, choice->swap_second);
        Jocker saved = *first;
        *first = *second;
        *second = saved;
    }
    state->money += choice->stats.guaranteed_money + 20 * money_hits;
    for (Node *node = state->jockers.start; node; node = node->next) {
        Jocker *jocker = node->data;
        if (jocker->effect == JOCKER_HAND_GROWTH &&
            contains_hand(choice->stats.hand, jocker->hand))
            jocker->mult += jocker->amount;
    }
    for (int i = tam(&state->cards_in_hand) - 1; i >= 0; i--)
        if (contains(&choice->selected, i)) remove_at(&state->cards_in_hand, i);
    if(state->forbid_repeat_hand_types)state->forbidden_hand_types|=1u<<choice->stats.hand;
    state->hands--;
    return choice->stats.chips * (choice->stats.mult + choice->stats.lucky_step * mult_hits);
}

/* Rank sorting is nondecreasing rank (no assertion about tied suits).
   Suit sorting is lexicographic (nipe, level). */
static bool before_or_equal(const Card *a, const Card *b, SortMode mode) {
    if (mode == SORT_NIPE) {
        if (a->nipe == UINT8_MAX || b->nipe == UINT8_MAX) return true;
        if (a->nipe != b->nipe) return a->nipe < b->nipe;
    }
    return !a->level || !b->level || a->level <= b->level;
}

bool infer_hidden(Stateg *state, int index, SortMode mode,
                  const List *possible, FILE *audit) {
    Card *hidden = get(&state->cards_in_hand, index);
    if (!hidden || hidden->level || (mode != SORT_LEVEL && mode != SORT_NIPE)) return false;
    int survivors = 0;
    Card deduced = {0};
    bool same_level = true, same_nipe = true, same_chips = true;
    for (Node *node = possible->start; node; node = node->next) {
        const Card *candidate = node->data;
        bool valid = candidate->level >= 2 && candidate->level <= 14 &&
                     candidate->nipe < 4 &&
                     (hidden->nipe == UINT8_MAX || candidate->nipe == hidden->nipe);
        int at = 0;
        for (Node *neighbor = state->cards_in_hand.start; neighbor; neighbor = neighbor->next, at++) {
            if (at == index) continue;
            const Card *visible = neighbor->data;
            if (at < index && !before_or_equal(visible, candidate, mode)) valid = false;
            if (at > index && !before_or_equal(candidate, visible, mode)) valid = false;
        }
        if (audit) fprintf(audit, "IDENTITY level=%u nipe=%u compatible=%d\n",
                           candidate->level, candidate->nipe, valid);
        if (!valid) continue;
        if (!survivors) deduced = *candidate;
        else {
            same_level &= candidate->level == deduced.level;
            same_nipe &= candidate->nipe == deduced.nipe;
            same_chips &= candidate->chips == deduced.chips;
        }
        survivors++;
    }
    if (!survivors || !same_level || !same_chips) {
        if (audit) fprintf(audit, "INFERENCE unresolved; feasible identities=%d\n", survivors);
        return false;
    }
    hidden->level = deduced.level;
    hidden->chips = deduced.chips;
    hidden->royal = deduced.royal;
    if (same_nipe) hidden->nipe = deduced.nipe;
    if (audit) fprintf(audit, "INFERENCE feasible=%d P(hidden level=%u)=1 nipe=%s\n",
                       survivors, hidden->level, same_nipe ? "known" : "unknown");
    return true;
}

/* Read-only reuse of the original lexicographic selection for belief inputs. */
bool choice_preferred(const Choice *candidate, const Choice *best, bool fewest) {
    return better(candidate, best, fewest);
}

static unsigned int available_types(const Stateg *state, Choice *choice, int start) {
    unsigned int mask = 0;
    if (tam(&choice->selected)) {
        List scored;
        ini(&scored);
        PokerType hand = classify_choice(state, choice, &scored);
        if ((unsigned)hand < POKER_TYPE_COUNT) mask |= 1u << hand;
        clear(&scored);
    }
    if (tam(&choice->selected) == 5) return mask;
    for (int i = start; i < tam(&state->cards_in_hand); i++) {
        add(&choice->selected, &i, sizeof(i));
        mask |= available_types(state, choice, i + 1);
        remove_at(&choice->selected, tam(&choice->selected) - 1);
    }
    return mask;
}

unsigned int available_hand_mask(const Stateg *state) {
    Choice choice;choice_init(&choice);
    unsigned int mask=available_types(state,&choice,0);
    choice_clear(&choice);return mask;
}

/* A future draw's held-card order is not part of the snapshot contract.
   Products commute and sums commute, but Steel/Baron mixed with held +Mult
   does not. Raised Fist additionally breaks ties by held position. */
bool redraw_order_invariant(const Stateg *state) {
    Choice none;choice_init(&none);
    bool raised=has_effect(state,&none,JOCKER_RAISED_FIST);
    if(!has_effect(state,&none,JOCKER_HELD_LEVEL_MULT)&&!raised)return true;
    if(has_effect(state,&none,JOCKER_HELD_LEVEL_XMULT))return false;
    const List *lists[]={&state->deck,&state->cards_in_hand};
    for(int i=0;i<2;i++)for(Node*n=lists[i]->start;n;n=n->next) {
        const Card*c=n->data;
        if(!c->debuffed && c->enchant==ENCHANT_STEEL)return false;
    }
    /* Raised Fist's rightmost-lowest tie is irrelevant when all copies of a
       rank have equal activation/retrigger status. Ordinary cards qualify. */
    if(raised)for(int a=0;a<2;a++)for(Node*n=lists[a]->start;n;n=n->next) {
        const Card*c=n->data;if(c->enchant==ENCHANT_STONE)continue;
        for(int b=a;b<2;b++)for(Node*m=lists[b]->start;m;m=m->next) {
            const Card*d=m->data;
            if(d->enchant!=ENCHANT_STONE&&c->level==d->level&&
               (c->debuffed!=d->debuffed || (!c->debuffed&&((c->seal==SEAL_RED)!=(d->seal==SEAL_RED)))))return false;
        }
    }
    return true;
}
