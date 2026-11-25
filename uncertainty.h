#ifndef DERRISOR_UNCERTAINTY_H
#define DERRISOR_UNCERTAINTY_H
#include "decision.h"

enum { BELIEF_HAND_LIMIT = 12, BELIEF_POOL_LIMIT = 1024 };
typedef struct { Card card; int front_level, front_nipe; } PublicCard;
typedef struct {
    int samples, attempts, evaluations, exact_limit, sort_mode;
    unsigned int seed;
    bool face_only;
    int front_level[BELIEF_HAND_LIMIT], front_nipe[BELIEF_HAND_LIMIT];
} BeliefOptions;
typedef struct {
    bool active, exact;
    int outcomes, attempts, candidates, evaluations, public_pool_count;
    double sample_minimum, sample_maximum, probability_estimate, probability_error;
    double candidate_universe_bound;
    double hand_probability[POKER_TYPE_COUNT];
    double rank_probability[BELIEF_HAND_LIMIT][15];
    double suit_probability[BELIEF_HAND_LIMIT][4];
    double scoring_probability[BELIEF_HAND_LIMIT];
} BeliefReport;

/* Samples alternative identities of the CURRENT hand; no successor states,
   future draw order or real-game RNG are read. Each action stays fixed. */
bool choose_hidden_action(const Stateg *, const List *public_pool,
                          const BeliefOptions *, bool fewest, Choice *,
                          BeliefReport *, char *error, size_t error_size);
#endif
