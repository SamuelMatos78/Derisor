#ifndef DECISION_H
#define DECISION_H

#include <stdio.h>
#include <stdint.h>
#include "elements.h"
#include "util.h"
#include "poker.h"
#include "policy.h"

typedef struct Stateg {
    int money;
    List deck;
    List items;
    short max_items;
    List jockers;
    List vouchers;
    short hands;
    short discard;
    short cards_in_hands_regular;
    List cards_in_hand;
    short tarot_usage;
    List usage_cards;
    double target_score;
    int required_play_count; /* 0: normal 1..5 selection; otherwise exactly this many. */
    int lucky_money_denominator; /* Zero preserves the historical 1/20 baseline. */
    List poker_hands; /* Poker_hands; missing types default to level 1. */
    short max_jokers; /* Joker slot capacity; defaulted by the API to five. */
    unsigned int forbidden_hand_types; /* Exact classified types; zero allows all. */
    bool joker_sale_clears_debuff; /* Active public Verdant Leaf rule. */
    bool hand_type_commitment; /* Public boss rule: prioritize scoring before committing. */
    uint64_t required_card_mask; /* Public forced selection, zero when absent. */
    bool expose_activation_counts; /* Optional transport diagnostics only. */
    int random_held_discard_count; /* Public Hook rule; 0..2, no discard charge. */
    int replacement_draw_count; /* Public Serpent rule; zero keeps normal refill. */
    uint64_t omitted_held_mask; /* Internal current-action projection only. */
    int played_card_cost; /* Public blind charge before scoring, per selected card. */
    bool halve_hand_base; /* Active public The Flint rule, before card/Joker effects. */
    bool forbid_repeat_hand_types; /* Active public The Eye rule. */
    bool held_order_floor; /* Internal pure-additive Raised Fist tie certificate. */
} Stateg;

enum { ITEM_LUCKY_TWO, ITEM_PLANET, ITEM_BONUS_TWO, ITEM_MULT_TWO,
       ITEM_WILD, ITEM_GLASS, ITEM_STEEL, ITEM_STONE, ITEM_GOLD, ITEM_STRENGTH,
       ITEM_DEATH, ITEM_HEARTS, ITEM_CLUBS, ITEM_DIAMONDS, ITEM_SPADES,
       ITEM_RED_SEAL, ITEM_GOLD_SEAL, ITEM_BLUE_SEAL, ITEM_PURPLE_SEAL,
       ITEM_BLACK_HOLE, ITEM_HERMIT, ITEM_TEMPERANCE, ITEM_GENERATE_TAROT, ITEM_GENERATE_PLANET, ITEM_RANDOM_EDITION, ITEM_UNMODELED, ITEM_COPY_LAST, ITEM_EFFECT_COUNT };
typedef struct { int effect; PokerType hand; int sell_value; bool eternal; bool copies_tarot_generator; } Item;

enum { JOCKER_NONE, JOCKER_HAND_GROWTH, JOCKER_MONEY_MULT,
       JOCKER_HELD_LEVEL_MULT, JOCKER_SCORED_LEVEL_MULT, JOCKER_PLANET_GROWTH,
       JOCKER_FLAT_CHIPS, JOCKER_COUNT_MULT, JOCKER_DISCARD_CHIPS, JOCKER_DECK_CHIPS, JOCKER_MONEY_CHIPS, JOCKER_HALF_MULT, JOCKER_NO_DISCARD_MULT, JOCKER_SCORED_EVEN_MULT, JOCKER_SCORED_ODD_CHIPS, JOCKER_SCORED_FACE_CHIPS, JOCKER_SCORED_FACE_MULT, JOCKER_SCORED_SUIT_MULT, JOCKER_CONTAINS_MULT, JOCKER_CONTAINS_CHIPS, JOCKER_HELD_LEVEL_XMULT, JOCKER_HELD_RETRIGGER, JOCKER_LAST_RETRIGGER, JOCKER_LOW_RETRIGGER, JOCKER_FACE_RETRIGGER, JOCKER_FIRST_FACE_XMULT, JOCKER_CONTAINS_XMULT, JOCKER_FINAL_HAND_XMULT, JOCKER_BLACKBOARD_XMULT, JOCKER_SWASHBUCKLER_MULT, JOCKER_RAISED_FIST, JOCKER_SCORED_RANK_BONUS, JOCKER_GOLD_CARD_MONEY, JOCKER_PAREIDOLIA, JOCKER_SEEING_DOUBLE_MULT, JOCKER_SPLASH, JOCKER_STENCIL_MULT, JOCKER_FIRST_CARD_RETRIGGER, JOCKER_OOPS_ALL_6S, JOCKER_FOUR_FINGERS, JOCKER_SHORTCUT, JOCKER_SMEARED, JOCKER_BLUEPRINT, JOCKER_BRAINSTORM, JOCKER_SCORED_RANK_XMULT, JOCKER_WEE_CHIPS, JOCKER_HAND_CHIP_GROWTH, JOCKER_RANDOM_MULT, JOCKER_FACE_MONEY, JOCKER_SPACE_LEVEL_UP, JOCKER_TAROT_MULT, JOCKER_DISCARD_DECAY_XMULT, JOCKER_BLOODSTONE, JOCKER_IDOL, JOCKER_EFFECT_COUNT };
enum { TARGET_MULT, TARGET_XMULT, TARGET_HEARTS, TARGET_CLUBS, TARGET_DIAMONDS, TARGET_SPADES };
typedef struct {
    int effect;
    int sell_value;
    double mult;
    double amount;
    int money_step;
    uint8_t level; /* 0 matches every rank for card effects. */
    PokerType hand;
    double xmult; /* Zero is neutral for existing initializers. */
    uint8_t edit;
    bool eternal;
    int target; /* PLANET_GROWTH target or JOCKER_IDOL target suit. */
    double chips; /* Per-scored-card chips for rank-bonus effects. */
    int rank_mask; /* Bit N enables rank N for JOCKER_SCORED_RANK_BONUS. */
} Jocker;

typedef struct {
    PokerType hand;
    double chips, mult, lucky_step;
    int lucky_processings, scored_processings, held_queens;
    int required_hits;
    double win_probability, expected_score, expected_money;
    double permanent_mult;
    int guaranteed_money;
    double minimum_score, maximum_score, expected_awarded_score;
    double expected_capped_score; /* E[min(floor(score), remaining target)]. */
    int held_removal_outcomes, held_removed_count;
    double expected_held_queens;
    int random_mult_processings;
    int random_xmult_processings;
    double permanent_xmult; /* Audited separately; tie order is unchanged. */
    int hand_level_upgrade_trials, minimum_hand_level_upgrades;
    double expected_hand_level_upgrades;
    int scored_suit_processings[4];
    int scored_rank_processings[15]; /* Observed processing counts for projection/audits. */
    uint64_t scored_card_mask; /* Hand slots already selected by the native classifier. */
} Statistics;

/* One immediate preparation (or none), followed by a current-card play.
   These are action arguments, never copies of hypothetical game states. */
typedef struct {
    List selected; /* int indices into cards_in_hand, in hand order */
    int item, lucky_first, lucky_second, sell; /* -1 means none */
    Statistics stats;
    int sell_item, swap_first, swap_second; /* -1 means none */
    int evaluated_slots[5], evaluated_count; /* Original play when action is a discard. */
    double redraw_growth_lower_bound; /* Safely attainable extra persistent Mult. */
    double rank_recovery_closure_lower, rank_recovery_pace_probability;
    double recovery_retained_minimum, recovery_retained_mean; /* Known-card tie-break only. */
    int filler_count;
    double filler_pair_before, filler_pair_after; /* Public next-deal type opportunity only. */
    bool score_commitment;
    bool discard_action;
    bool redraw_bound_available;
    bool redraw_exact;
    double redraw_improvement_probability, redraw_expected_score_lower_bound;
    double redraw_closure_probability_lower_bound;
    double discard_pace_target, discard_current_pace_probability;
    double redraw_pace_probability_lower_bound, discard_expected_score_gain;
    int redraw_favorable_cards;
    bool discard_resource_model;
    double play_model_clearance,discard_model_clearance;
    double play_model_hands,discard_model_hands;
    double discard_model_discards;
    double play_model_residual,discard_model_residual;
    const char *discard_reason;
    double improvement_probability; /* Rank-completion event, NOT P(win). */
    double improvement_budget_probability; /* Fixed current ranks, remaining discard draws. */
} Choice;

void state_clear(Stateg *state);
void choice_init(Choice *choice);
void choice_clear(Choice *choice);
/* Requires resolved ranks. Unsupported effects/combinations return false. */
bool evaluate_action(const Stateg *state, Choice *choice);
/* Same physical selection, best scoring order; no draws or future states. */
bool optimize_play_order(const Stateg *state, Choice *choice, bool fewest);
bool choose_action(const Stateg *state, bool fewest_cards, Choice *best, FILE *audit);
bool choose_item_targets(const Stateg *state, int item, Choice *best);
bool choose_action_policy(const Stateg *state, bool fewest_cards, Choice *best,
                          FILE *audit, bool allow_sales, bool allow_reorder);
bool choose_debuff_clearing_sale(const Stateg *state, bool fewest_cards, Choice *best);
bool choose_blind_action(const Stateg *state, bool fewest_cards, bool allow_discard,
                         Choice *best);
typedef struct {
    int outcomes; /* Distinct class combinations, weighted by multiplicity. */
    double mean,closure,pace,no_play;
    double hand_probability[POKER_TYPE_COUNT]; /* Mutually exclusive chosen types. */
    double availability[POKER_TYPE_COUNT]; /* Overlapping formation events. */
    double score_mass[REDRAW_SCORE_BINS+1]; /* Quantized current response score law. */
} RedrawLaw;
bool redraw_law(const Stateg *,uint64_t discard_mask,int class_limit,RedrawLaw *);
unsigned int available_hand_mask(const Stateg *);
bool redraw_order_invariant(const Stateg *);
/* Numerical score-law resource model; output pairs: clearance, residual score
   bins, hands used, discards used (play now versus discard now). */
bool score_resource_comparison(const double *future,const double *current,const double *redraw,
                               int hands,int discards,double *out);
int item_targets(int effect);
PokerType classify_choice(const Stateg *, const Choice *, List *scored);
bool valuable_held_card(const Stateg *, const Choice *, int index);
void print_choice(FILE *out, const char *label, const Choice *choice);
bool choice_preferred(const Choice *, const Choice *, bool fewest);

/* Call only with actual Lucky outcomes supplied by the environment.
   Space-level outcomes are not parameters of this helper; it returns NAN
   without mutation when they are needed. Live play re-observes the API.
   This never substitutes expectations for realized score or money. */
double apply_choice(Stateg *state, Choice *choice, int mult_hits, int money_hits);

double binomial_at_least(int trials, int hits, double probability);
/* level=0 and nipe=-1 are wildcards; deck contains remaining cards only. */
double deck_chance(const List *deck, int draws, int level, int nipe);

typedef enum { SORT_LEVEL, SORT_NIPE } SortMode;
/* level=0 marks hidden rank; UINT8_MAX marks unknown nipe.
   possible contains known feasible CURRENT identities, not future draws. */
bool infer_hidden(Stateg *state, int index, SortMode mode,
                  const List *possible, FILE *audit);

#endif
