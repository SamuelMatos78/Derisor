#define _POSIX_C_SOURCE 200809L
#include <limits.h>
#include <locale.h>
#include <math.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include "decision.h"
#include "derrisor_api.h"
#include "uncertainty.h"

_Static_assert(INT_MAX == 2147483647, "ABI v1 requires 32-bit C int");

/* IDs identify instances; their text never selects effect semantics. */
struct DerrisorSnapshot {
    Stateg state;
    List hand_ids, deck_ids, jocker_ids, item_ids, used_ids, hidden;
    List public_pool;
    BeliefOptions belief_options;
    BeliefReport belief_report;
    char error[256];
    char *result;
};
typedef struct { int slot, mode; List possible; } Hidden;
int drs_version(void) { return 1; }
int drs_symbol(const char *name) {
    if (!name) return -1;
#define SYMBOL(v) if (!strcmp(name, #v)) return v
    SYMBOL(ENCHANT_NONE); SYMBOL(ENCHANT_BONUS); SYMBOL(ENCHANT_MULT);
    SYMBOL(ENCHANT_STEEL); SYMBOL(ENCHANT_LUCKY);
    SYMBOL(ENCHANT_WILD); SYMBOL(ENCHANT_GLASS); SYMBOL(ENCHANT_STONE); SYMBOL(ENCHANT_GOLD);
    SYMBOL(EDIT_NONE); SYMBOL(EDIT_FOIL); SYMBOL(EDIT_HOLOGRAPHIC); SYMBOL(EDIT_POLYCHROME);
    SYMBOL(SEAL_NONE); SYMBOL(SEAL_RED); SYMBOL(SEAL_GOLD); SYMBOL(SEAL_BLUE); SYMBOL(SEAL_PURPLE);
    SYMBOL(ITEM_GENERATE_TAROT); SYMBOL(ITEM_GENERATE_PLANET); SYMBOL(ITEM_RANDOM_EDITION); SYMBOL(ITEM_UNMODELED); SYMBOL(ITEM_COPY_LAST);
    SYMBOL(ITEM_LUCKY_TWO); SYMBOL(ITEM_PLANET);
    SYMBOL(ITEM_BONUS_TWO); SYMBOL(ITEM_MULT_TWO); SYMBOL(ITEM_WILD); SYMBOL(ITEM_GLASS); SYMBOL(ITEM_STEEL); SYMBOL(ITEM_STONE); SYMBOL(ITEM_GOLD); SYMBOL(ITEM_STRENGTH); SYMBOL(ITEM_DEATH); SYMBOL(ITEM_HEARTS); SYMBOL(ITEM_CLUBS); SYMBOL(ITEM_DIAMONDS); SYMBOL(ITEM_SPADES); SYMBOL(ITEM_RED_SEAL); SYMBOL(ITEM_GOLD_SEAL); SYMBOL(ITEM_BLUE_SEAL); SYMBOL(ITEM_PURPLE_SEAL); SYMBOL(ITEM_BLACK_HOLE); SYMBOL(ITEM_HERMIT); SYMBOL(ITEM_TEMPERANCE);
    SYMBOL(JOCKER_NONE); SYMBOL(JOCKER_HAND_GROWTH); SYMBOL(JOCKER_MONEY_MULT);
    SYMBOL(JOCKER_HELD_LEVEL_MULT); SYMBOL(JOCKER_SCORED_LEVEL_MULT);
    SYMBOL(JOCKER_PLANET_GROWTH); SYMBOL(JOCKER_FLAT_CHIPS); SYMBOL(JOCKER_COUNT_MULT); SYMBOL(JOCKER_DISCARD_CHIPS); SYMBOL(JOCKER_DECK_CHIPS); SYMBOL(JOCKER_MONEY_CHIPS); SYMBOL(JOCKER_HALF_MULT); SYMBOL(JOCKER_NO_DISCARD_MULT); SYMBOL(JOCKER_SCORED_EVEN_MULT); SYMBOL(JOCKER_SCORED_ODD_CHIPS); SYMBOL(JOCKER_SCORED_FACE_CHIPS); SYMBOL(JOCKER_SCORED_FACE_MULT); SYMBOL(JOCKER_SCORED_SUIT_MULT); SYMBOL(JOCKER_CONTAINS_MULT); SYMBOL(JOCKER_CONTAINS_CHIPS); SYMBOL(JOCKER_HELD_LEVEL_XMULT); SYMBOL(JOCKER_HELD_RETRIGGER); SYMBOL(JOCKER_LAST_RETRIGGER); SYMBOL(JOCKER_LOW_RETRIGGER); SYMBOL(JOCKER_FACE_RETRIGGER); SYMBOL(JOCKER_FIRST_FACE_XMULT); SYMBOL(JOCKER_CONTAINS_XMULT); SYMBOL(JOCKER_FINAL_HAND_XMULT); SYMBOL(JOCKER_BLACKBOARD_XMULT); SYMBOL(JOCKER_SWASHBUCKLER_MULT); SYMBOL(JOCKER_RAISED_FIST); SYMBOL(JOCKER_SCORED_RANK_BONUS); SYMBOL(JOCKER_GOLD_CARD_MONEY); SYMBOL(JOCKER_PAREIDOLIA); SYMBOL(JOCKER_SEEING_DOUBLE_MULT); SYMBOL(JOCKER_SPLASH); SYMBOL(JOCKER_STENCIL_MULT); SYMBOL(JOCKER_FIRST_CARD_RETRIGGER); SYMBOL(JOCKER_OOPS_ALL_6S); SYMBOL(JOCKER_FOUR_FINGERS); SYMBOL(JOCKER_SHORTCUT); SYMBOL(JOCKER_SMEARED); SYMBOL(JOCKER_BLUEPRINT); SYMBOL(JOCKER_BRAINSTORM); SYMBOL(JOCKER_SCORED_RANK_XMULT); SYMBOL(JOCKER_WEE_CHIPS); SYMBOL(JOCKER_HAND_CHIP_GROWTH); SYMBOL(JOCKER_RANDOM_MULT); SYMBOL(JOCKER_FACE_MONEY); SYMBOL(JOCKER_SPACE_LEVEL_UP); SYMBOL(JOCKER_TAROT_MULT); SYMBOL(JOCKER_DISCARD_DECAY_XMULT); SYMBOL(JOCKER_BLOODSTONE); SYMBOL(JOCKER_IDOL); SYMBOL(TARGET_MULT); SYMBOL(TARGET_XMULT); SYMBOL(TARGET_HEARTS); SYMBOL(TARGET_CLUBS); SYMBOL(TARGET_DIAMONDS); SYMBOL(TARGET_SPADES);
    SYMBOL(HIGH_CARD); SYMBOL(PAIR); SYMBOL(TWO_PAIR); SYMBOL(THREE_OF_A_KIND);
    SYMBOL(STRAIGHT); SYMBOL(FLUSH); SYMBOL(FULL_HOUSE); SYMBOL(FOUR_OF_A_KIND);
    SYMBOL(STRAIGHT_FLUSH); SYMBOL(ROYAL_FLUSH); SYMBOL(FIVE_OF_A_KIND);
    SYMBOL(FLUSH_HOUSE); SYMBOL(FLUSH_FIVE); SYMBOL(POKER_TYPE_COUNT);
    SYMBOL(SORT_LEVEL); SYMBOL(SORT_NIPE);
    SYMBOL(DRS_HAND); SYMBOL(DRS_DECK); SYMBOL(DRS_USED_ITEMS);
#undef SYMBOL
    return -1;
}
static int fail(DerrisorSnapshot *s, const char *message) {
    if (s) snprintf(s->error, sizeof(s->error), "%s", message);
    return 0;
}
const char *drs_error(const DerrisorSnapshot *s) {
    return s ? s->error : "Invalid snapshot parameters or allocation failure";
}
static bool push(List *list, const void *data, size_t size) {
    int before = tam(list);
    if (before == INT_MAX) return false;
    add(list, data, size);
    return tam(list) == before + 1;
}
DerrisorSnapshot *drs_new(int money, int hands, int discard, int regular,
                         int max_items, int tarot_usage, double target) {
    if (hands < 0 || hands > SHRT_MAX || discard < 0 || discard > SHRT_MAX ||
        regular < 0 || regular > SHRT_MAX || max_items < 0 || max_items > SHRT_MAX ||
        tarot_usage < 0 || tarot_usage > SHRT_MAX || !isfinite(target) || target < 0)
        return NULL;
    DerrisorSnapshot *s = calloc(1, sizeof(*s));
    if (!s) return NULL;
    s->state.money = money; s->state.hands = (short)hands;
    s->state.discard = (short)discard; s->state.cards_in_hands_regular = (short)regular;
    s->state.max_items = (short)max_items; s->state.max_jokers = 5;
    s->state.tarot_usage = (short)tarot_usage;
    s->state.target_score = target;
    return s;
}
int drs_tarot_usage(DerrisorSnapshot *s, int count) {
    if (!s || count<0 || count>SHRT_MAX) return fail(s,"Invalid Tarot usage counter");
    s->state.tarot_usage=(short)count;
    return 1;
}
double drs_hand_base_value(int hand,int level) {
    if(hand<0 || hand>=POKER_TYPE_COUNT || level<1 || level>32767)return NAN;
    Poker_hands value=poker_values((PokerType)hand,(short)level);return value.chips_base*value.multi_base;
}
int drs_activation_diagnostics(DerrisorSnapshot*s,int enabled) {
    if(!s || (enabled!=0 && enabled!=1))return fail(s,"invalid diagnostics flag");
    s->state.expose_activation_counts=enabled;return 1;
}
int drs_required_card(DerrisorSnapshot *s, int slot) {
    if (!s || slot<0 || slot>=64) return fail(s,"invalid required card slot");
    s->state.required_card_mask |= UINT64_C(1)<<slot;return 1;
}
int drs_item_copy_generator(DerrisorSnapshot*s,int index,int enabled) {
    if(!s||index<0||index>=tam(&s->state.items)||(enabled!=0&&enabled!=1))return fail(s,"Invalid copy-generator observation");
    Item*i=get(&s->state.items,index);if(i->effect!=ITEM_COPY_LAST)return fail(s,"Copy flag requires Fool item");
    i->copies_tarot_generator=enabled;return 1;
}
int drs_random_held_discard(DerrisorSnapshot*s,int count) {
    if(!s||count<0||count>2)return fail(s,"Invalid public held removal count");
    s->state.random_held_discard_count=count;return 1;
}
int drs_replacement_draw_count(DerrisorSnapshot*s,int count) {
    if(!s||count<0||count>5)return fail(s,"Invalid fixed replacement draw count");
    s->state.replacement_draw_count=count;return 1;
}
int drs_played_card_cost(DerrisorSnapshot *s, int cost) {
    if (!s || cost<0 || cost>1000000) return fail(s,"invalid played card cost");
    s->state.played_card_cost=cost;return 1;
}
int drs_required_play_count(DerrisorSnapshot *s, int count) {
    if (!s || count < 0 || count > 5) return fail(s, "Invalid required play count");
    s->state.required_play_count = count;
    return 1;
}
int drs_halve_hand_base(DerrisorSnapshot *s, int enabled) {
    if (!s || (enabled!=0 && enabled!=1)) return fail(s,"Invalid base-hand reduction rule");
    s->state.halve_hand_base=enabled;
    return 1;
}
int drs_joker_sale_clears_debuff(DerrisorSnapshot *s, int enabled) {
    if (!s || (enabled!=0 && enabled!=1)) return fail(s,"Invalid Joker-sale debuff rule");
    s->state.joker_sale_clears_debuff=enabled;
    return 1;
}
int drs_hand_type_commitment(DerrisorSnapshot *s, int enabled) {
    if (!s || (enabled != 0 && enabled != 1)) return fail(s,"Invalid hand type commitment flag");
    s->state.hand_type_commitment=enabled;return 1;
}
int drs_forbid_repeat_hand_types(DerrisorSnapshot *s, int enabled) {
    if (!s || (enabled!=0 && enabled!=1)) return fail(s,"Invalid repeat hand-type rule");
    s->state.forbid_repeat_hand_types=enabled;return 1;
}
int drs_forbidden_hand_types(DerrisorSnapshot *s, int mask) {
    if (!s || mask < 0 || ((unsigned int)mask >> POKER_TYPE_COUNT))
        return fail(s, "Invalid forbidden hand types");
    s->state.forbidden_hand_types = (unsigned int)mask;
    return 1;
}
int drs_lucky_money_denominator(DerrisorSnapshot *s, int denominator) {
    if (!s || denominator < 1) return fail(s, "Invalid Lucky money denominator");
    s->state.lucky_money_denominator = denominator;
    return 1;
}
int drs_max_jokers(DerrisorSnapshot *s, int slots) {
    if (!s || slots < 1 || slots > SHRT_MAX) return fail(s, "Invalid Joker slot count");
    s->state.max_jokers = (short)slots;
    return 1;
}
void drs_free(DerrisorSnapshot *s) {
    if (!s) return;
    for (Node *n = s->hidden.start; n; n = n->next) clear(&((Hidden *)n->data)->possible);
    clear(&s->hidden); clear(&s->public_pool); state_clear(&s->state);
    clear(&s->hand_ids); clear(&s->deck_ids); clear(&s->jocker_ids);
    clear(&s->item_ids); clear(&s->used_ids);
    free(s->result); free(s);
}
static int add_identified(DerrisorSnapshot *s, List *objects, List *ids,
                          const void *object, size_t size, const char *id) {
    if (!id || !*id) return fail(s, "Missing instance id");
    for (Node *n = ids->start; n; n = n->next)
        if (!strcmp(n->data, id)) return fail(s, "Duplicate instance id in collection");
    if (!push(objects, object, size)) return fail(s, "Allocation failed");
    if (!push(ids, id, strlen(id) + 1)) {
        remove_at(objects, tam(objects) - 1); return fail(s, "Allocation failed");
    }
    return 1;
}
static bool flag(int v) { return v == 0 || v == 1; }
static bool valid_enchant(int v) {
    return v >= ENCHANT_NONE && v <= ENCHANT_LUCKY;
}

int drs_card(DerrisorSnapshot *s, int where, const char *id, int level, int chips,
             int enchant, int edit, int seal, int nipe, int royal, int scored, int debuffed) {
    if (!s) return 0;
    if ((where != DRS_HAND && where != DRS_DECK) ||
        (level != 0 && (level < 2 || level > 14)) || chips < 0 ||
        !valid_enchant(enchant) || edit < EDIT_NONE || edit > EDIT_POLYCHROME ||
        seal < SEAL_NONE || seal > SEAL_PURPLE || (nipe != UINT8_MAX && (nipe < 0 || nipe > 3)) ||
        !flag(royal) || !flag(scored) || !flag(debuffed))
        return fail(s, "Invalid or unsupported Card fields");
    Card card = {.level = (uint8_t)level, .chips = chips, .enchant = (uint8_t)enchant,
                 .edit = (uint8_t)edit, .seal = (uint8_t)seal, .nipe = (uint8_t)nipe,
                 .royal = royal, .scored = scored, .debuffed = debuffed};
    return add_identified(s, where == DRS_HAND ? &s->state.cards_in_hand : &s->state.deck,
                          where == DRS_HAND ? &s->hand_ids : &s->deck_ids,
                          &card, sizeof(card), id);
}
int drs_public_card(DerrisorSnapshot *s,int count,int level,int chips,int enchant,
                    int edit,int seal,int nipe,int royal,int debuffed,int front_level,int front_nipe) {
    if (!s || count<1 || count>BELIEF_POOL_LIMIT-tam(&s->public_pool) ||
        level<2 || level>14 || chips<0 || !valid_enchant(enchant) ||
        edit<EDIT_NONE || edit>EDIT_POLYCHROME || seal<SEAL_NONE || seal>SEAL_PURPLE ||
        (nipe!=UINT8_MAX && (nipe<0 || nipe>3)) || (enchant!=ENCHANT_STONE && nipe==UINT8_MAX) || !flag(royal) || !flag(debuffed) ||
        front_level<2 || front_level>14 || front_nipe<0 || front_nipe>3)
        return fail(s,"Invalid public belief-pool card");
    PublicCard p={.card={.level=(uint8_t)level,.chips=chips,.enchant=(uint8_t)enchant,
        .edit=(uint8_t)edit,.seal=(uint8_t)seal,.nipe=(uint8_t)nipe,.royal=royal,.debuffed=debuffed},
        .front_level=front_level,.front_nipe=front_nipe};
    for (int i=0;i<count;i++) if (!push(&s->public_pool,&p,sizeof(p))) return fail(s,"Allocation failed");
    return 1;
}
int drs_hand_origin(DerrisorSnapshot *s,int slot,int level,int nipe) {
    if (!s || slot<0 || slot>=tam(&s->state.cards_in_hand) || slot>=BELIEF_HAND_LIMIT ||
        level<2 || level>14 || nipe<0 || nipe>3 ||
        !((Card *)get(&s->state.cards_in_hand,slot))->level)
        return fail(s,"Sort origin must describe an already visible hand card");
    s->belief_options.front_level[slot]=level;s->belief_options.front_nipe[slot]=nipe;
    return 1;
}
int drs_belief_config(DerrisorSnapshot *s,int samples,int attempts,int evaluations,
                      int exact_limit,int seed,int sort_mode,int face_only) {
    if (!s || samples<1 || samples>2048 || attempts<samples || attempts>10000000 ||
        evaluations<1 || evaluations>10000000 || exact_limit<1 || exact_limit>4096 ||
        seed<0 || sort_mode<0 || sort_mode>2 || !flag(face_only))
        return fail(s,"Invalid hidden-card computation budget or constraints");
    s->belief_options.samples=samples;s->belief_options.attempts=attempts;
    s->belief_options.evaluations=evaluations;s->belief_options.exact_limit=exact_limit;
    s->belief_options.seed=(unsigned)seed;s->belief_options.sort_mode=sort_mode;
    s->belief_options.face_only=face_only;
    return 1;
}
int drs_jocker(DerrisorSnapshot *s, const char *id, int effect, int sell_value,
               double mult, double amount, int money_step, int level, int hand,
               double xmult, int edit, int eternal, int target) {
    if (!s) return 0;
    if (effect < JOCKER_NONE || effect >= JOCKER_EFFECT_COUNT || sell_value < 0 ||
        !isfinite(mult) || !isfinite(amount) || !isfinite(xmult) ||
        mult < 0 || amount < 0 || xmult < 0 || money_step < 0 ||
        (effect == JOCKER_MONEY_MULT && money_step == 0) ||
        (effect == JOCKER_SPACE_LEVEL_UP && amount < 1) ||
        (effect == JOCKER_IDOL ? (level < 2 || level > 14) :
         effect == JOCKER_SCORED_SUIT_MULT ? (level < 0 || level > 3) :
         (level != 0 && (level < 2 || level > 14))) || hand < 0 || hand >= POKER_TYPE_COUNT ||
        edit < EDIT_NONE || edit > EDIT_POLYCHROME || !flag(eternal) ||
        (effect == JOCKER_IDOL ? (target < TARGET_HEARTS || target > TARGET_SPADES) :
         (target != TARGET_MULT && target != TARGET_XMULT)))
        return fail(s, "Invalid or unsupported Jocker fields");
    Jocker jocker = {.effect = effect, .sell_value = sell_value, .mult = mult,
                     .amount = amount, .money_step = money_step, .level = (uint8_t)level,
                     .hand = (PokerType)hand, .xmult = xmult, .edit = (uint8_t)edit,
                     .eternal = eternal, .target = target};
    return add_identified(s, &s->state.jockers, &s->jocker_ids, &jocker, sizeof(jocker), id);
}
/* Certified separable response family. C owns phase classification and
   constants; callers may reuse current-selection surfaces, then verify the
   finalists with the ordinary native evaluator. No future state is created. */
int drs_response_components(DerrisorSnapshot *s, double *out) {
    if (!s || !out) return 0;
    for (Node *n=s->state.cards_in_hand.start;n;n=n->next)
        if (((Card *)n->data)->enchant==ENCHANT_LUCKY) return 0;
    double chips=0,mult=0,scale=1;
    int at=0, count=tam(&s->state.jockers);
    for (Node *n=s->state.jockers.start;n;n=n->next,at++) {
        const Jocker *j=n->data;
        if (j->mult<0 || j->amount<0 || j->chips<0) return 0;
        if (j->edit==EDIT_POLYCHROME) return 0;
        if (j->xmult!=0 && j->xmult!=1) {
            if (j->xmult<1 || at!=count-1 || (j->effect!=JOCKER_NONE && j->effect!=JOCKER_PLANET_GROWTH && j->effect!=JOCKER_DISCARD_DECAY_XMULT)) return 0;
            scale=j->xmult;
        }
        if (j->edit==EDIT_FOIL) chips+=50;
        if (j->edit==EDIT_HOLOGRAPHIC) mult+=10;
        mult+=j->mult;
        switch (j->effect) {
        case JOCKER_NONE: case JOCKER_HAND_GROWTH: case JOCKER_DISCARD_DECAY_XMULT: break;
        case JOCKER_RAISED_FIST: case JOCKER_SPLASH:
        case JOCKER_SCORED_LEVEL_MULT: case JOCKER_HELD_LEVEL_MULT:
        case JOCKER_SCORED_EVEN_MULT: case JOCKER_SCORED_ODD_CHIPS:
        case JOCKER_SCORED_FACE_CHIPS: case JOCKER_SCORED_FACE_MULT:
        case JOCKER_SCORED_SUIT_MULT: case JOCKER_SCORED_RANK_BONUS:
        case JOCKER_CONTAINS_CHIPS: case JOCKER_CONTAINS_MULT: case JOCKER_HALF_MULT:
        case JOCKER_FOUR_FINGERS: case JOCKER_SHORTCUT: case JOCKER_SMEARED:
        case JOCKER_PAREIDOLIA: case JOCKER_LOW_RETRIGGER: case JOCKER_FACE_RETRIGGER:
            break; /* Retain these action-dependent terms in the response key. */
        case JOCKER_PLANET_GROWTH: if (at!=count-1) return 0; break;
        case JOCKER_FLAT_CHIPS: chips+=j->amount; break;
        case JOCKER_COUNT_MULT: mult+=j->amount*count; break;
        case JOCKER_DISCARD_CHIPS: chips+=j->amount*s->state.discard; break;
        case JOCKER_DECK_CHIPS: chips+=j->amount*tam(&s->state.deck); break;
        case JOCKER_NO_DISCARD_MULT: if (!s->state.discard) mult+=j->amount; break;
        case JOCKER_TAROT_MULT: mult+=j->amount*s->state.tarot_usage; break;
        case JOCKER_HAND_CHIP_GROWTH: case JOCKER_WEE_CHIPS: chips+=j->chips; break;
        case JOCKER_SWASHBUCKLER_MULT:
            for (Node *other=s->state.jockers.start;other;other=other->next)
                if (other!=n) mult+=((Jocker *)other->data)->sell_value;
            break;
        default: return 0;
        }
    }
    out[0]=chips;out[1]=mult;out[2]=scale;
    return 1;
}

int drs_jocker_extra(DerrisorSnapshot *s, int index, double chips, int rank_mask) {
    if (!s || index < 0 || index >= tam(&s->state.jockers) ||
        !isfinite(chips) || chips < 0 || rank_mask < 0 ||
        rank_mask >= (1 << 15) || (rank_mask & 3))
        return fail(s, "Invalid extended Jocker fields");
    Jocker *jocker = get(&s->state.jockers, index);
    if ((chips || rank_mask) && jocker->effect != JOCKER_SCORED_RANK_BONUS &&
        jocker->effect != JOCKER_SCORED_RANK_XMULT && jocker->effect != JOCKER_WEE_CHIPS &&
        jocker->effect != JOCKER_HAND_CHIP_GROWTH)
        return fail(s, "Extended chips/ranks require a compatible scoring or growth effect");
    jocker->chips = chips;
    jocker->rank_mask = rank_mask;
    return 1;
}
int drs_item(DerrisorSnapshot *s, int used, const char *id, int effect,
             int hand, int sell_value, int eternal) {
    if (!s) return 0;
    if (!flag(used) || (effect < 0 || effect >= ITEM_EFFECT_COUNT) ||
        hand < 0 || hand >= POKER_TYPE_COUNT || sell_value < 0 || !flag(eternal))
        return fail(s, "Invalid or unsupported Item fields");
    Item item = {.effect = effect, .hand = (PokerType)hand,
                 .sell_value = sell_value, .eternal = eternal};
    return add_identified(s, used ? &s->state.usage_cards : &s->state.items,
                          used ? &s->used_ids : &s->item_ids, &item, sizeof(item), id);
}
int drs_hand_level(DerrisorSnapshot *s, int hand, int level) {
    if (!s) return 0;
    if (hand < 0 || hand >= POKER_TYPE_COUNT || level < 1 || level >= SHRT_MAX)
        return fail(s, "Invalid hand type or level (must allow one Planet increment)");
    for (Node *n = s->state.poker_hands.start; n; n = n->next)
        if (((Poker_hands *)n->data)->id == hand) return fail(s, "Duplicate hand level");
    Poker_hands values = poker_values((PokerType)hand, (short)level);
    return push(&s->state.poker_hands, &values, sizeof(values)) || fail(s, "Allocation failed");
}
int drs_possible(DerrisorSnapshot *s, int slot, int mode, int level, int chips, int nipe) {
    if (!s) return 0;
    const Card *card = get(&s->state.cards_in_hand, slot);
    if (!card || card->level != 0 || (mode != SORT_LEVEL && mode != SORT_NIPE) ||
        level < 2 || level > 14 || chips < 0 || nipe < 0 || nipe > 3)
        return fail(s, "Invalid hidden-card constraint");
    Hidden *hidden = NULL;
    for (Node *n = s->hidden.start; n; n = n->next) {
        Hidden *h = n->data;
        if (h->slot == slot) hidden = h;
    }
    if (hidden && hidden->mode != mode) return fail(s, "Conflicting sorting modes");
    if (!hidden) {
        Hidden h = {.slot = slot, .mode = mode};
        if (!push(&s->hidden, &h, sizeof(h))) return fail(s, "Allocation failed");
        hidden = get(&s->hidden, tam(&s->hidden) - 1);
    }
    Card candidate = {.level = (uint8_t)level, .chips = chips, .nipe = (uint8_t)nipe,
                      .royal = level >= 11 && level <= 13};
    return push(&hidden->possible, &candidate, sizeof(candidate)) || fail(s, "Allocation failed");
}
static int prepare(DerrisorSnapshot *s) {
    if (!s) return 0;
    s->error[0] = '\0';
    s->belief_report.active=false;
    for (Node *n = s->hidden.start; n; n = n->next) {
        Hidden *hidden = n->data;
        const Card *card = get(&s->state.cards_in_hand, hidden->slot);
        if (!card->level && !infer_hidden(&s->state, hidden->slot, (SortMode)hidden->mode,
                                          &hidden->possible, NULL))
            return fail(s, "Hidden rank unresolved or contradictory; no decision guessed");
    }
    for (Node *n = s->state.cards_in_hand.start; n; n = n->next)
        if (!((Card *)n->data)->level) return fail(s, "Hidden rank needs current identity constraints");
    return 1;
}

/* Result-only JSON writer: no parser/content database in the C engine. */
typedef struct { char *data; size_t length, capacity; bool failed; } Text;
static void append(Text *out, const char *format, ...) {
    if (out->failed) return;
    va_list args, copy;
    va_start(args, format); va_copy(copy, args);
    int n = vsnprintf(NULL, 0, format, copy);
    va_end(copy);
    if (n < 0) { out->failed = true; va_end(args); return; }
    size_t needed = out->length + (size_t)n + 1;
    if (needed > out->capacity) {
        size_t capacity = needed + 512;
        char *data = realloc(out->data, capacity);
        if (!data) { out->failed = true; va_end(args); return; }
        out->data = data; out->capacity = capacity;
    }
    vsnprintf(out->data + out->length, out->capacity - out->length, format, args);
    out->length += (size_t)n;
    va_end(args);
}
static void quoted(Text *out, const char *value) {
    append(out, "\"");
    for (const unsigned char *p = (const unsigned char *)value; *p; p++) {
        if (*p == '"' || *p == '\\') append(out, "\\%c", *p);
        else if (*p < 32) append(out, "\\u%04x", (unsigned)*p);
        else append(out, "%c", *p);
    }
    append(out, "\"");
}
static void reference(Text *out, const List *ids, int slot) {
    append(out, "{\"slot\":%d,\"id\":", slot);
    quoted(out, get(ids, slot));
    append(out, "}");
}
static void belief_json(Text *out,const DerrisorSnapshot *s) {
    const BeliefReport *r=&s->belief_report;
    append(out,",\"uncertainty\":{\"exact_over_public_model\":%s,\"outcomes\":%d,\"attempts\":%d,"
        "\"candidates\":%d,\"evaluations\":%d,\"public_pool_count\":%d,"
        "\"sample_minimum_score\":%.17g,\"sample_maximum_score\":%.17g,"
        "\"win_probability_estimate\":%.17g,\"simultaneous_probability_error_95\":%.17g,"
        "\"candidate_universe_bound\":%.17g,\"hand_probabilities\":{",
        r->exact ? "true":"false",r->outcomes,r->attempts,r->candidates,r->evaluations,r->public_pool_count,
        r->sample_minimum,r->sample_maximum,r->probability_estimate,r->probability_error,r->candidate_universe_bound);
    bool first=true;
    for (int i=0;i<POKER_TYPE_COUNT;i++) if (r->hand_probability[i]) {
        append(out,"%s",first ? "":",");quoted(out,poker_name((PokerType)i));
        append(out,":%.17g",r->hand_probability[i]);first=false;
    }
    append(out,"},\"slots\":[");first=true;
    for (int i=0;i<tam(&s->state.cards_in_hand);i++) {
        if (((Card *)get(&s->state.cards_in_hand,i))->level) continue;
        append(out,"%s{\"slot\":%d,\"rank_probabilities\":{",first ? "":",",i);first=false;
        bool rank_first=true;
        for (int j=2;j<15;j++) if (r->rank_probability[i][j]) {
            append(out,"%s\"%d\":%.17g",rank_first ? "":",",j,r->rank_probability[i][j]);rank_first=false;
        }
        append(out,"},\"suit_probabilities\":{");bool suit_first=true;
        for (int j=0;j<4;j++) if (r->suit_probability[i][j]) {
            append(out,"%s\"%d\":%.17g",suit_first ? "":",",j,r->suit_probability[i][j]);suit_first=false;
        }
        append(out,"},\"scoring_probability\":%.17g}",r->scoring_probability[i]);
    }
    append(out,"],\"win_probability_interval_95\":[%.17g,%.17g],"
        "\"evaluation_count_scope\":\"fixed-action aggregation; up to eight additional native proposal queries\"}",
        fmax(0,r->probability_estimate-r->probability_error),fmin(1,r->probability_estimate+r->probability_error));
}
static void stats_json(Text *out, const Choice *choice, const BeliefReport *belief, bool activations) {
    const Statistics *v = &choice->stats;
    append(out, "{\"hand\":"); quoted(out, poker_name(v->hand));
    append(out, ",\"hand_id\":%d,\"play_slots\":[", v->hand);
    if (choice->discard_action) {
        for (int i = 0; i < choice->evaluated_count; i++)
            append(out, "%d%s", choice->evaluated_slots[i], i+1 < choice->evaluated_count ? "," : "");
    } else {
        for (Node *n = choice->selected.start; n; n = n->next)
            append(out, "%d%s", *(int *)n->data, n->next ? "," : "");
    }
    append(out, "],\"minimum_score\":%.17g,\"maximum_score\":",v->minimum_score);
    if (belief && !belief->exact) append(out,"null");
    else append(out,"%.17g",v->maximum_score);
    append(out,",\"random_mult_processings\":");
    if (belief) append(out,"null");else append(out,"%d",v->random_mult_processings);
    if (v->random_xmult_processings && !belief) append(out,",\"random_xmult_processings\":%d",v->random_xmult_processings);
    if (choice->filler_count) append(out,",\"non_scoring_fillers\":%d,\"filler_pair_probability_before\":%.17g,\"filler_pair_probability_after\":%.17g",choice->filler_count,choice->filler_pair_before,choice->filler_pair_after);
    if(choice->redraw_growth_lower_bound>0) append(out,",\"protected_redraw_permanent_mult_lower_bound\":%.17g",choice->redraw_growth_lower_bound);
    if(choice->rank_recovery_pace_probability>0 || choice->rank_recovery_closure_lower>0)append(out,",\"rank_recovery_closure_lower\":%.17g,\"rank_recovery_pace_probability\":%.17g",choice->rank_recovery_closure_lower,choice->rank_recovery_pace_probability);
    if(choice->recovery_retained_minimum>0) append(out,",\"recovery_known_retained_minimum\":%.17g,\"recovery_known_retained_mean\":%.17g",choice->recovery_retained_minimum,choice->recovery_retained_mean);
    append(out,",\"expected_awarded_score\":%.17g",v->expected_awarded_score);
    if(activations)append(out,",\"scored_suit_processings\":[%d,%d,%d,%d]",v->scored_suit_processings[0],v->scored_suit_processings[1],v->scored_suit_processings[2],v->scored_suit_processings[3]);
    append(out, ",\"guaranteed_money\":%d,\"scored_rank_processings\":{", v->guaranteed_money);
    bool first_rank = true;
    for (int rank = 2; rank <= 14; rank++) if (v->scored_rank_processings[rank]) {
        append(out, "%s\"%d\":%d", first_rank ? "" : ",", rank, v->scored_rank_processings[rank]);
        first_rank = false;
    }
    append(out, "},\"scored_card_slots\":[");
    bool first_slot = true;
    for (int slot = 0; slot < 64; slot++) if (v->scored_card_mask & (UINT64_C(1) << slot)) {
        append(out, "%s%d", first_slot ? "" : ",", slot);
        first_slot = false;
    }
    append(out, "]");
    if (v->hand_level_upgrade_trials)
        append(out, ",\"hand_level_upgrade_trials\":%d,\"minimum_hand_level_upgrades\":%d,"
               "\"expected_hand_level_upgrades\":%.17g,"
               "\"score_components_scope\":\"conditioned_on_minimum_hand_level_upgrades\"",
               v->hand_level_upgrade_trials, v->minimum_hand_level_upgrades,
               v->expected_hand_level_upgrades);
    if(v->held_removal_outcomes)append(out,",\"held_removal_outcomes\":%d,\"held_removed_count\":%d,\"expected_held_queens\":%.17g,\"held_removal_scope\":\"uniform current unplayed-card subsets before scoring; discard counter unchanged\"",v->held_removal_outcomes,v->held_removed_count,v->expected_held_queens);
    append(out, ",\"chips\":%.17g,\"mult\":%.17g,",v->chips,v->mult);
    if(v->held_removal_outcomes)append(out,"\"lucky_step\":null,\"score_components_scope\":\"means over current held-removal outcomes; chips times mult is not expected score\",");
    else append(out,"\"lucky_step\":%.17g,",v->lucky_step);
    if (belief) append(out,"\"lucky_processings\":null,\"scored_processings\":null,\"held_queens\":null,\"required_hits\":null,");
    else if(v->held_removal_outcomes)append(out,"\"lucky_processings\":%d,\"scored_processings\":%d,\"held_queens\":null,\"required_hits\":null,",v->lucky_processings,v->scored_processings);
    else append(out,"\"lucky_processings\":%d,\"scored_processings\":%d,\"held_queens\":%d,\"required_hits\":%d,",
                v->lucky_processings,v->scored_processings,v->held_queens,v->required_hits);
    append(out,"\"win_probability\":%.17g,\"expected_score\":%.17g,\"expected_money\":%.17g,"
               "\"permanent_mult\":%.17g,\"permanent_xmult\":%.17g",
               v->win_probability,v->expected_score,v->expected_money,v->permanent_mult,v->permanent_xmult);
    if (belief) append(out,",\"score_components_scope\":\"means over current hidden hypotheses; chips times mult is not expected score\"");
    append(out,"}");
}
static const char *result_json(DerrisorSnapshot *s, const Choice *choice) {
    const Statistics *v = &choice->stats;
    if (!isfinite(v->chips) || !isfinite(v->mult) || !isfinite(v->lucky_step) ||
        !isfinite(v->expected_score) || !isfinite(v->expected_money) ||
        !isfinite(v->permanent_mult) || !isfinite(v->permanent_xmult) ||
        !isfinite(v->win_probability) || !isfinite(v->minimum_score) || !isfinite(v->maximum_score) ||
        !isfinite(v->expected_awarded_score)) {
        fail(s, "Effect arithmetic exceeds finite statistics range"); return NULL;
    }
    /* JSON decimal points must not depend on the embedding process locale. */
    locale_t numeric = newlocale(LC_NUMERIC_MASK, "C", (locale_t)0);
    if (!numeric) { fail(s, "Cannot create JSON numeric locale"); return NULL; }
    locale_t previous = uselocale(numeric);
    if (!previous) { freelocale(numeric); fail(s, "Cannot select JSON numeric locale"); return NULL; }
    Text out = {0};
    append(&out, "{\"protocol_version\":1,\"action\":{");
    if (choice->item >= 0) {
        const Item *item = get(&s->state.items, choice->item);
        append(&out, "\"type\":\"%s\",\"slot\":%d,\"id\":",
               item->effect == ITEM_PLANET ? "USE_PLANET" : "USE_CONSUMABLE", choice->item);
        quoted(&out, get(&s->item_ids, choice->item));
        append(&out, ",\"targets\":[");
        if (choice->lucky_first >= 0) {
            reference(&out, &s->hand_ids, choice->lucky_first);
            if (choice->lucky_second >= 0) {
                append(&out, ","); reference(&out, &s->hand_ids, choice->lucky_second);
            }
        }
        append(&out, "]");
        if (item->effect == ITEM_PLANET) {
            append(&out, ",\"hand_id\":%d,\"hand\":", item->hand);
            quoted(&out, poker_name(item->hand));
        }
    } else if (choice->sell >= 0 || choice->sell_item >= 0) {
        bool jocker = choice->sell >= 0;
        int slot = jocker ? choice->sell : choice->sell_item;
        append(&out, "\"type\":\"%s\",\"slot\":%d,\"id\":",
               jocker ? "SELL_JOKER" : "SELL_ITEM", slot);
        quoted(&out, get(jocker ? &s->jocker_ids : &s->item_ids, slot));
    } else if (choice->swap_first >= 0) {
        append(&out, "\"type\":\"REORDER_JOKERS\",\"order\":[");
        for (int i = 0; i < tam(&s->state.jockers); i++) {
            int slot = i == choice->swap_first ? choice->swap_second :
                       i == choice->swap_second ? choice->swap_first : i;
            if (i) append(&out, ",");
            reference(&out, &s->jocker_ids, slot);
        }
        append(&out, "]");
    } else {
        append(&out, "\"type\":\"%s\",\"targets\":[", choice->discard_action ? "DISCARD_CARDS" : "PLAY_CARDS");
        for (Node *n = choice->selected.start; n; n = n->next) {
            reference(&out, &s->hand_ids, *(int *)n->data);
            if (n->next) append(&out, ",");
        }
        append(&out, "]");
    }
    append(&out, "},\"win_probability_scope\":\"%s\","
           "\"decision_context\":{\"hands_remaining\":%d,\"discards_remaining\":%d,"
           "\"remaining_score\":%.17g,\"score_per_remaining_hand\":%.17g,"
           "\"discard_probability_floor\":null,\"discard_reason\":",
           choice->sell>=0 && s->state.joker_sale_clears_debuff ? "post_sale_current_play_closes_blind" :
           s->belief_report.active ? "conditional_current_play_under_public_hidden_model" : "current_play_closes_blind",
           s->state.hands, s->state.discard, s->state.target_score,
           s->state.hands > 0 ? s->state.target_score / s->state.hands : 0);
    quoted(&out, choice->discard_reason);
    append(&out,",\"discard_continuation_scope\":\"%s\"",
        s->state.forbid_repeat_hand_types ? "dynamic_hand_types_one_draw_only" :
        s->state.hand_type_commitment && !s->state.forbidden_hand_types ? "uncommitted_hand_type_one_draw_only" :
        "stationary_score_law_when_available");
    if(choice->discard_resource_model) {
        append(&out,",\"discard_resource_model\":\"conditional_refill_score_renewal\",\"resource_score_bins\":%d,"
            "\"play_model_clearance\":%.17g,\"play_model_hands\":%.17g,\"play_model_residual_score\":%.17g,"
            "\"resource_model_scope\":\"downward score bins; exact/certified one-draw scores; stationary continuation estimate, not full-Blind probability\"",
            REDRAW_SCORE_BINS,choice->play_model_clearance,choice->play_model_hands,choice->play_model_residual);
        if(choice->discard_model_clearance<0)append(&out,
            ",\"discard_model_clearance\":null,\"discard_model_hands\":null,\"discard_model_discards\":null,\"discard_model_residual_score\":null");
        else append(&out,",\"discard_model_clearance\":%.17g,\"discard_model_hands\":%.17g,\"discard_model_discards\":%.17g,\"discard_model_residual_score\":%.17g",
            choice->discard_model_clearance,choice->discard_model_hands,choice->discard_model_discards,choice->discard_model_residual);
    }
    append(&out,",\"redraw_information_scope\":\"conditional on observable replacement cards; current hidden cards use separate marginalization\"");
    append(&out, ",\"discard_pace_target\":");
    if(choice->discard_pace_target<0)append(&out,"null");
    else append(&out,"%.17g",choice->discard_pace_target);
    append(&out, ",\"current_play_pace_probability\":");
    if(choice->discard_current_pace_probability<0)append(&out,"null");
    else append(&out,"%.17g",choice->discard_current_pace_probability);
    append(&out, ",\"redraw_pace_probability_lower_bound\":");
    if(!choice->redraw_bound_available || choice->redraw_pace_probability_lower_bound<0)append(&out,"null");
    else append(&out,"%.17g",choice->redraw_pace_probability_lower_bound);
    append(&out, ",\"redraw_expected_score_gain_lower_bound\":");
    if(!choice->redraw_bound_available)append(&out,"null");
    else append(&out,"%.17g",choice->discard_expected_score_gain);
    append(&out, ",\"redraw_bound_available\":%s,\"redraw_score_scope\":\"achievable_native_selection\"",choice->redraw_bound_available?"true":"false");
    append(&out, ",\"redraw_model\":\"%s\","
           "\"redraw_improvement_probability\":%.17g,\"redraw_expected_capped_score_lower_bound\":%.17g,"
           "\"redraw_closure_probability_lower_bound\":%.17g,\"redraw_favorable_cards\":%d",
           choice->redraw_exact?"native_class_combination_exact":s->state.required_card_mask?"native_forced_slot_public_pool_lower_bound":choice->redraw_growth_lower_bound>0?"native_protected_action_public_pool_lower_bound":"native_single_card_witness_hypergeometric_lower_bound",
           choice->redraw_improvement_probability, choice->redraw_expected_score_lower_bound,
           choice->redraw_closure_probability_lower_bound, choice->redraw_favorable_cards);
    append(&out, "},\"discard_rank_completion_probability\":");
    if (choice->improvement_probability < 0) append(&out, "null");
    else append(&out, "%.17g", choice->improvement_probability);
    append(&out, ",\"discard_rank_completion_probability_remaining\":");
    if (choice->improvement_budget_probability < 0) append(&out, "null");
    else append(&out, "%.17g", choice->improvement_budget_probability);
    append(&out, ",\"evaluation_scope\":\"%s\",\"evaluation\":",
           s->belief_report.active ? "current_action_under_public_hidden_distribution" :
           choice->discard_action ? "best_current_play_before_discard" :
           choice->sell>=0 && s->state.joker_sale_clears_debuff ? "post_sale_current_play_projection" : "current_action");
    stats_json(&out, choice, s->belief_report.active ? &s->belief_report : NULL, s->state.expose_activation_counts);
    append(&out, ",\"inferences\":[");
    for (Node *n = s->hidden.start; n; n = n->next) {
        const Hidden *h = n->data;
        const Card *card = get(&s->state.cards_in_hand, h->slot);
        append(&out, "{\"slot\":%d,\"id\":", h->slot); quoted(&out, get(&s->hand_ids, h->slot));
        append(&out, ",\"level\":%u,\"nipe\":%u,\"probability\":1}%s",
               card->level, card->nipe, n->next ? "," : "");
    }
    append(&out, "]");
    if (s->belief_report.active) belief_json(&out,s);
    append(&out,"}");
    uselocale(previous);
    freelocale(numeric);
    if (out.failed) { free(out.data); fail(s, "Allocation failed"); return NULL; }
    free(s->result); s->result = out.data;
    return s->result;
}

const char *drs_decide_hidden(DerrisorSnapshot *s,int fewest_cards) {
    if (!s || !flag(fewest_cards) || tam(&s->hidden)) {
        fail(s,"Hidden distributions and certain legacy inferences cannot be combined");return NULL;
    }
    s->error[0]='\0';
    Choice best;choice_init(&best);
    const char *result=NULL;
    if (choose_hidden_action(&s->state,&s->public_pool,&s->belief_options,fewest_cards,&best,
        &s->belief_report,s->error,sizeof(s->error))) result=result_json(s,&best);
    choice_clear(&best);
    return result;
}
const char *drs_decide_blind(DerrisorSnapshot *s, int fewest_cards, int allow_discard) {
    if (!flag(fewest_cards) || !flag(allow_discard) || !prepare(s)) return NULL;
    Choice best;
    choice_init(&best);
    const char *result = NULL;
    if (choose_blind_action(&s->state, fewest_cards, allow_discard, &best)) result = result_json(s, &best);
    else fail(s, "No supported blind action; unresolved or unsupported scoring effect");
    choice_clear(&best);
    return result;
}
const char *drs_decide(DerrisorSnapshot *s, int fewest_cards) {
    if (!flag(fewest_cards)) { fail(s, "fewest_cards must be 0 or 1"); return NULL; }
    if (!prepare(s)) return NULL;
    Choice best;
    choice_init(&best);
    const char *result = NULL;
    if (choose_action(&s->state, fewest_cards, &best, NULL)) result = result_json(s, &best);
    else fail(s, "No valid action: no hands/cards or unsupported effect combination");
    choice_clear(&best);
    return result;
}
const char *drs_item_targets(DerrisorSnapshot *s, int item) {
    if (!prepare(s)) return NULL;
    Choice choice; choice_init(&choice);
    const char *result = NULL;
    if (choose_item_targets(&s->state, item, &choice)) result = result_json(s, &choice);
    else fail(s, "No legal native targets for this item");
    choice_clear(&choice); return result;
}
static const char *evaluate_selected(DerrisorSnapshot *s, const int *slots, int count, int item,
                         int first, int second, int sell, int sell_item,
                         int swap_first, int swap_second, bool optimize) {
    if (!prepare(s)) return NULL;
    if (!slots || count < 1 || count > 5) { fail(s, "A play needs 1..5 card slots"); return NULL; }
    Choice choice;
    choice_init(&choice);
    choice.item = item; choice.lucky_first = first; choice.lucky_second = second;
    choice.sell = sell; choice.sell_item = sell_item;
    choice.swap_first = swap_first; choice.swap_second = swap_second;
    for (int i = 0; i < count; i++) {
        if (!push(&choice.selected, &slots[i], sizeof(int))) {
            choice_clear(&choice); fail(s, "Allocation failed"); return NULL;
        }
    }
    const char *result = NULL;
    if (optimize ? optimize_play_order(&s->state, &choice, false) : evaluate_action(&s->state, &choice)) result = result_json(s, &choice);
    else fail(s, "Invalid current action or unsupported effect combination");
    choice_clear(&choice);
    return result;
}
const char *drs_evaluate(DerrisorSnapshot *s, const int *slots, int count, int item,
                         int first, int second, int sell, int sell_item, int a, int b) {
    return evaluate_selected(s,slots,count,item,first,second,sell,sell_item,a,b,false);
}
const char *drs_evaluate_best(DerrisorSnapshot *s, const int *slots, int count, int item,
                         int first, int second, int sell, int sell_item, int a, int b) {
    return evaluate_selected(s,slots,count,item,first,second,sell,sell_item,a,b,true);
}
int drs_classify_many(DerrisorSnapshot *s, const int *rows, int count, uint64_t *keys) {
    if (!s || !rows || !keys || count<1 || count>16384)
        return fail(s,"Invalid current-classification batch buffers or count");
    if (!prepare(s)) return 0;
    if (tam(&s->state.cards_in_hand)>64) return fail(s,"Current classification mask exceeds 64 cards");
    for (int row=0;row<count;row++) {
        const int *record=rows+6*row;
        if (record[0]<1 || record[0]>5) return fail(s,"A batch play needs 1..5 card slots");
        Choice choice;choice_init(&choice);
        for (int i=0;i<record[0];i++) {
            if (record[i+1]<0 || record[i+1]>=tam(&s->state.cards_in_hand)) {
                choice_clear(&choice);return fail(s,"Invalid batch card slot");
            }
            for (int j=0;j<i;j++) if (record[i+1]==record[j+1]) {
                choice_clear(&choice);return fail(s,"Duplicate batch card slot");
            }
            if (!push(&choice.selected,&record[i+1],sizeof(int))) {
                choice_clear(&choice);return fail(s,"Allocation failed");
            }
        }
        List scored;ini(&scored);
        keys[2*row]=classify_choice(&s->state,&choice,&scored);keys[2*row+1]=0;
        for (Node *n=scored.start;n;n=n->next) keys[2*row+1]|=UINT64_C(1)<<*(int *)n->data;
        clear(&scored);choice_clear(&choice);
    }
    return 1;
}
static int evaluate_many(DerrisorSnapshot *s, const int *rows, int count, double *scores, bool optimize) {
    if (!s || !rows || !scores || count < 1 || count > 16384)
        return fail(s, "Invalid current-action batch buffers or count");
    for (int row = 0; row < count; row++) {
        if (!prepare(s)) return 0;
        const int *record = rows + 6*row;
        if (record[0] < 1 || record[0] > 5)
            return fail(s, "A batch play needs 1..5 card slots");
        for (int i=0;i<record[0];i++) {
            if (record[i+1]<0 || record[i+1]>=tam(&s->state.cards_in_hand))
                return fail(s, "Invalid batch card slot");
            for (int j=0;j<i;j++) if (record[i+1]==record[j+1])
                return fail(s, "Duplicate batch card slot");
        }
        double *out = scores + 9*row;
        for (int i=0;i<9;i++) out[i]=0;
        Choice choice;
        choice_init(&choice);
        for (int i = 0; i < record[0]; i++) {
            if (!push(&choice.selected, &record[i+1], sizeof(int))) {
                choice_clear(&choice); return fail(s, "Allocation failed");
            }
        }
        if (!(optimize ? optimize_play_order(&s->state, &choice, false) : evaluate_action(&s->state, &choice))) {
            choice_clear(&choice); continue;
        }
        const Statistics *v = &choice.stats;
        if (!isfinite(v->chips) || !isfinite(v->mult) || !isfinite(v->lucky_step) ||
            !isfinite(v->expected_score) || !isfinite(v->expected_money) ||
            !isfinite(v->permanent_mult) || !isfinite(v->permanent_xmult) ||
            !isfinite(v->win_probability) || !isfinite(v->minimum_score) ||
            !isfinite(v->maximum_score) || !isfinite(v->expected_awarded_score)) {
            choice_clear(&choice); return fail(s, "Effect arithmetic exceeds finite statistics range");
        }
        out[0]=1;out[1]=v->hand;out[2]=v->minimum_score;out[3]=v->maximum_score;
        out[4]=v->expected_awarded_score;out[5]=v->guaranteed_money;
        out[6]=v->chips;out[7]=v->mult;out[8]=v->scored_rank_processings[2];
        choice_clear(&choice);
    }
    return 1;
}
int drs_evaluate_many(DerrisorSnapshot *s, const int *rows, int count, double *scores) {
    return evaluate_many(s, rows, count, scores, false);
}
int drs_evaluate_best_many(DerrisorSnapshot *s, const int *rows, int count, double *scores) {
    return evaluate_many(s, rows, count, scores, true);
}
double drs_deck_chance(DerrisorSnapshot *s, int draws, int level, int nipe) {
    if (!s || draws < 0 || (level != 0 && (level < 2 || level > 14)) || nipe < -1 || nipe > 3) {
        fail(s, "Invalid count query"); return NAN;
    }
    for (Node *n = s->state.deck.start; n; n = n->next) {
        const Card *card = n->data;
        if (!card->level || (nipe >= 0 && card->nipe == UINT8_MAX)) {
            fail(s, "Deck query requires known relevant identities"); return NAN;
        }
    }
    return deck_chance(&s->state.deck, draws, level, nipe);
}

int drs_available_hand_types(DerrisorSnapshot *s) {
    if (!prepare(s)) return -1;
    /* This is a formation query over current cards, not future draws. */
    if (tam(&s->state.cards_in_hand) > 16) {
        fail(s, "Formation query supports at most sixteen current cards"); return -1;
    }
    return (int)available_hand_mask(&s->state);
}

int drs_redraw_law(DerrisorSnapshot *s,uint64_t mask,int limit,double *output) {
    if(!output || !prepare(s))return 0;
    RedrawLaw law;
    if(!redraw_law(&s->state,mask,limit,&law))return fail(s,"Exact redraw unavailable: unknown identities, unsupported constraint, or class budget");
    output[0]=law.mean;output[1]=law.closure;output[2]=law.pace;output[3]=law.no_play;output[4]=law.outcomes;
    for(int h=0;h<POKER_TYPE_COUNT;h++) {output[5+h]=law.hand_probability[h];output[18+h]=law.availability[h];}
    return 1;
}
