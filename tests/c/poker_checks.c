#include <assert.h>
#include <stdio.h>
#include "poker.h"

static void check(PokerType expected, const int *ranks, bool same_nipe,
                  int count, unsigned scoring_mask, bool unknown_nipe) {
    List cards, selected, scored;
    ini(&cards);
    ini(&selected);
    ini(&scored);
    for (int i = 0; i < count; i++) {
        Card card = {.level = ranks[i],
                     .nipe = unknown_nipe ? UINT8_MAX : same_nipe ? 0 : i % 4};
        add(&cards, &card, sizeof(card));
        add(&selected, &i, sizeof(i));
    }
    assert(poker_classify(&cards, &selected, &scored) == expected);
    unsigned mask = 0;
    int previous = -1;
    for (Node *node = scored.start; node; node = node->next) {
        int index = *(int *)node->data;
        assert(index > previous);
        previous = index;
        mask |= 1u << index;
    }
    assert(mask == scoring_mask);

    /* Reusing scored must replace its contents and retain the new play order. */
    clear(&selected);
    for (int i = count - 1; i >= 0; i--) add(&selected, &i, sizeof(i));
    assert(poker_classify(&cards, &selected, &scored) == expected);
    previous = count;
    mask = 0;
    for (Node *node = scored.start; node; node = node->next) {
        int index = *(int *)node->data;
        assert(index < previous);
        previous = index;
        mask |= 1u << index;
    }
    assert(mask == scoring_mask);
    clear(&cards);
    clear(&selected);
    clear(&scored);
}

void poker_checks(void) {
    check(HIGH_CARD, (int[]){14,3,8,9,10}, false, 5, 1, false);
    check(PAIR, (int[]){3,14,3,4,7}, false, 5, 5, false);
    check(TWO_PAIR, (int[]){2,2,14,14,7}, false, 5, 15, false);
    check(THREE_OF_A_KIND, (int[]){4,2,4,3,4}, false, 5, 21, false);
    check(STRAIGHT, (int[]){14,2,3,4,5}, false, 5, 31, false);
    check(FLUSH, (int[]){2,5,7,11,14}, true, 5, 31, false);
    check(FULL_HOUSE, (int[]){4,4,5,5,4}, false, 5, 31, false);
    check(FOUR_OF_A_KIND, (int[]){14,9,9,9,9}, false, 5, 30, false);
    check(STRAIGHT_FLUSH, (int[]){2,3,4,5,6}, true, 5, 31, false);
    check(ROYAL_FLUSH, (int[]){10,11,12,13,14}, true, 5, 31, false);
    check(FIVE_OF_A_KIND, (int[]){3,3,3,3,3}, false, 5, 31, false);
    check(FLUSH_HOUSE, (int[]){2,2,3,3,3}, true, 5, 31, false);
    check(FLUSH_FIVE, (int[]){6,6,6,6,6}, true, 5, 31, false);
    check(HIGH_CARD, (int[]){14}, false, 1, 1, false);
    check(TWO_PAIR, (int[]){2,2,14,14}, false, 4, 15, false);
    check(STRAIGHT_FLUSH, (int[]){14,2,3,4,5}, true, 5, 31, false);
    check(STRAIGHT, (int[]){14,2,3,4,5}, true, 5, 31, true);
    check(FULL_HOUSE, (int[]){2,2,3,3,3}, true, 5, 31, true);

    const int chips[] = {5,10,20,30,30,35,40,60,100,100,120,140,160};
    const int mult[] = {1,2,2,3,4,4,4,7,8,8,12,14,16};
    const int inc_chips[] = {10,15,20,20,30,15,25,30,40,40,35,40,50};
    const int inc_mult[] = {1,1,1,2,3,2,2,3,4,4,3,4,3};
    for (int type = 0; type < POKER_TYPE_COUNT; type++) {
        Poker_hands base = poker_values(type, 1);
        assert(base.id == type && base.level == 1);
        assert(base.chips_base == chips[type] && base.multi_base == mult[type]);
        assert(base.increment_chips == inc_chips[type]);
        assert(base.increment_multi == inc_mult[type]);
        Poker_hands upgraded = poker_values(type, 3);
        assert(upgraded.level == 3);
        assert(upgraded.chips_base == chips[type] + 2 * inc_chips[type]);
        assert(upgraded.multi_base == mult[type] + 2 * inc_mult[type]);
    }
    puts("Poker checks: all 13 types/base values/upgrades, scoring order, Ace-low and unknown suits passed.");
}
