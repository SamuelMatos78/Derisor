#ifndef POKER_H
#define POKER_H

#include "elements.h"
#include "util.h"

typedef enum PokerType {
    HIGH_CARD,
    PAIR,
    TWO_PAIR,
    THREE_OF_A_KIND,
    STRAIGHT,
    FLUSH,
    FULL_HOUSE,
    FOUR_OF_A_KIND,
    STRAIGHT_FLUSH,
    ROYAL_FLUSH,
    FIVE_OF_A_KIND,
    FLUSH_HOUSE,
    FLUSH_FIVE,
    POKER_TYPE_COUNT
} PokerType;

const char *poker_name(PokerType type);

/* The base chips/mult include the requested level's increments (level >= 1). */
Poker_hands poker_values(PokerType type, short level);

/* selected and scored contain int indices into cards, in playing order.
 * selected contains 1–5 distinct current cards; rank 14 is an Ace.
 * An unknown nipe (UINT8_MAX) cannot establish a Flush.
 * scored must be initialized; its previous contents are cleared.
 * Invalid ranks, indices or selection sizes return POKER_TYPE_COUNT.
 */
typedef Card (*CardProjection)(const Card *, int, void *);
typedef struct {
    bool four_fingers;
    bool shortcut;
    bool smeared;
} PokerRules;
PokerType poker_classify_projected_rules(const List *cards, const List *selected,
                                         List *scored, CardProjection project,
                                         void *context, const PokerRules *rules);
PokerType poker_classify_projected(const List *cards, const List *selected, List *scored,
                                  CardProjection project, void *context);
PokerType poker_classify(const List *cards, const List *selected, List *scored);

#endif
