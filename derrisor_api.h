#ifndef DERRISOR_API_H
#define DERRISOR_API_H
#include <stdint.h>
/* Scalar ABI. ctypes never mirrors C structs/Lists. Returned text is borrowed. */
typedef struct DerrisorSnapshot DerrisorSnapshot;
enum { DRS_HAND, DRS_DECK, DRS_USED_ITEMS };
int drs_version(void);
int drs_symbol(const char *name);
DerrisorSnapshot *drs_new(int money, int hands, int discard, int regular,
                         int max_items, int tarot_usage, double target);
double drs_hand_base_value(int hand, int level);
int drs_activation_diagnostics(DerrisorSnapshot *s, int enabled);
int drs_required_card(DerrisorSnapshot *s, int slot);
int drs_item_copy_generator(DerrisorSnapshot*s,int index,int enabled);
int drs_random_held_discard(DerrisorSnapshot *s, int count);
int drs_replacement_draw_count(DerrisorSnapshot *s, int count);
int drs_played_card_cost(DerrisorSnapshot *s, int cost);
int drs_required_play_count(DerrisorSnapshot *s, int count);
/* Current-deal counter scenarios; never changes the live game. */
int drs_tarot_usage(DerrisorSnapshot *s, int count);
int drs_halve_hand_base(DerrisorSnapshot *s, int enabled);
int drs_joker_sale_clears_debuff(DerrisorSnapshot *s, int enabled);
int drs_hand_type_commitment(DerrisorSnapshot *s, int enabled);
int drs_forbid_repeat_hand_types(DerrisorSnapshot *s, int enabled);
int drs_forbidden_hand_types(DerrisorSnapshot *s, int mask);
int drs_lucky_money_denominator(DerrisorSnapshot *s, int denominator);
int drs_max_jokers(DerrisorSnapshot *s, int slots);
void drs_free(DerrisorSnapshot *s);
const char *drs_error(const DerrisorSnapshot *s);
int drs_card(DerrisorSnapshot *s, int where, const char *id, int level, int chips,
             int enchant, int edit, int seal, int nipe, int royal, int scored, int debuffed);
int drs_jocker(DerrisorSnapshot *s, const char *id, int effect, int sell_value,
               double mult, double amount, int money_step, int level, int hand,
               double xmult, int edit, int eternal, int target);
/* No-preparation current scoring only; zero means uncertified family. */
int drs_response_components(DerrisorSnapshot *, double *out);
int drs_jocker_extra(DerrisorSnapshot *s, int index, double chips, int rank_mask);
int drs_item(DerrisorSnapshot *s, int used, const char *id, int effect,
             int hand, int sell_value, int eternal);
int drs_hand_level(DerrisorSnapshot *s, int hand, int level);
/* Bit mask of exact types obtainable by selecting 1..5 current cards. */
int drs_available_hand_types(DerrisorSnapshot *s);
int drs_possible(DerrisorSnapshot *s, int slot, int mode, int level, int chips, int nipe);
/* NULL means error. Output is one immediate action, never a predicted state.
   JSON lives until the next decide/evaluate or drs_free on this handle. */
const char *drs_decide_blind(DerrisorSnapshot *s, int fewest_cards, int allow_discard);
const char *drs_item_targets(DerrisorSnapshot *, int item);
const char *drs_decide(DerrisorSnapshot *s, int fewest_cards);
const char *drs_evaluate(DerrisorSnapshot *s, const int *slots, int count, int item,
                         int first, int second, int sell, int sell_item,
                         int swap_first, int swap_second);
const char *drs_evaluate_best(DerrisorSnapshot *s, const int *slots, int count, int item,
                         int first, int second, int sell, int sell_item,
                         int swap_first, int swap_second);
/* Optional ABI-v1 transport query, no action execution or policy change.
   rows: count records of 6 ints: length, then up to 5 current-card slots.
   scores: count records of 9 doubles: supported, hand_id, min, max, awarded,
   guaranteed money, chips, mult, scored twos. Unsupported effect combinations
   have supported=0; malformed arguments fail the whole query. Ignore all
   output on return 0. */
int drs_evaluate_many(DerrisorSnapshot *s, const int *rows, int count, double *scores);
/* Same columns as above, allowing the native scorer to reorder each selection. */
int drs_evaluate_best_many(DerrisorSnapshot *s, const int *rows, int count, double *scores);
/* Same current-action records; output pairs are native hand ID and scored
   current-card bit mask. This is classification only, not a scoring policy. */
int drs_classify_many(DerrisorSnapshot *s, const int *rows, int count, uint64_t *keys);
/* Public anonymous multiset and verified ordering for uncertain CURRENT cards. */
int drs_public_card(DerrisorSnapshot *, int count, int level, int chips, int enchant,
                    int edit, int seal, int nipe, int royal, int debuffed,
                    int front_level, int front_nipe);
int drs_hand_origin(DerrisorSnapshot *, int slot, int front_level, int front_nipe);
int drs_belief_config(DerrisorSnapshot *, int samples, int attempts, int evaluations,
                      int exact_limit, int seed, int sort_mode, int face_only);
const char *drs_decide_hidden(DerrisorSnapshot *, int fewest_cards);
double drs_deck_chance(DerrisorSnapshot *s, int draws, int level, int nipe);
/* Output: capped mean, closure, pace, no-play mass, class count, 13 type masses, 13 overlapping type availabilities.
   Returns 0 for invalid/unknown states or a class budget exceeded. */
int drs_redraw_law(DerrisorSnapshot *, uint64_t discard_mask, int class_limit, double *output);

#endif
