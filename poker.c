#include "poker.h"

static const Poker_hands base_values[POKER_TYPE_COUNT] = {
    {HIGH_CARD,        5,  1, 1, 10, 1},
    {PAIR,            10, 2, 1, 15, 1},
    {TWO_PAIR,        20, 2, 1, 20, 1},
    {THREE_OF_A_KIND, 30, 3, 1, 20, 2},
    {STRAIGHT,        30, 4, 1, 30, 3},
    {FLUSH,           35, 4, 1, 15, 2},
    {FULL_HOUSE,      40, 4, 1, 25, 2},
    {FOUR_OF_A_KIND,  60, 7, 1, 30, 3},
    {STRAIGHT_FLUSH, 100, 8, 1, 40, 4},
    {ROYAL_FLUSH,    100, 8, 1, 40, 4},
    {FIVE_OF_A_KIND, 120,12, 1, 35, 3},
    {FLUSH_HOUSE,    140,14, 1, 40, 4},
    {FLUSH_FIVE,     160,16, 1, 50, 3}
};

const char *poker_name(PokerType type) {
    static const char *names[POKER_TYPE_COUNT] = {
        "High Card", "Pair", "Two Pair", "Three of a Kind", "Straight",
        "Flush", "Full House", "Four of a Kind", "Straight Flush",
        "Royal Flush", "Five of a Kind", "Flush House", "Flush Five"
    };
    return (unsigned)type < POKER_TYPE_COUNT ? names[type] : "Invalid hand";
}

Poker_hands poker_values(PokerType type, short level) {
    if ((unsigned)type >= POKER_TYPE_COUNT)
        return (Poker_hands){.id = POKER_TYPE_COUNT};

    Poker_hands hand = base_values[type];
    hand.level = level < 1 ? 1 : level;
    hand.chips_base += (hand.level - 1) * hand.increment_chips;
    hand.multi_base += (hand.level - 1) * hand.increment_multi;
    return hand;
}

static int suit_key(int suit, bool smeared) {
    if (!smeared || suit < 0 || suit > 3) return suit;
    return suit == 0 || suit == 2 ? 0 : 1;
}

static bool has_straight_sequence(const int ranks[15], int length, int max_gap) {
    int sequence[15], count = 0;
    if (ranks[14]) sequence[count++] = 1; /* Ace low. */
    for (int rank = 2; rank <= 14; rank++)
        if (ranks[rank]) sequence[count++] = rank;
    for (int start = 0; start + length <= count; start++) {
        bool valid = true;
        for (int i = 1; i < length; i++)
            if (sequence[start + i] - sequence[start + i - 1] > max_gap) valid = false;
        if (valid) return true;
    }
    return false;
}

PokerType poker_classify(const List *cards, const List *selected, List *scored) {
    return poker_classify_projected(cards, selected, scored, NULL, NULL);
}

PokerType poker_classify_projected(const List *cards, const List *selected, List *scored,
                                  CardProjection project, void *context) {
    return poker_classify_projected_rules(cards, selected, scored, project, context, NULL);
}

PokerType poker_classify_projected_rules(const List *cards, const List *selected,
                                         List *scored, CardProjection project,
                                         void *context, const PokerRules *rules) {
    int count = tam(selected);
    clear(scored);
    if (count < 1 || count > 5)
        return POKER_TYPE_COUNT;

    int ranks[15] = {0};
    int lowest = 14, highest = 2;
    int first_nipe = -1, ranked = 0;
    bool same_nipe = true;
    for (const Node *node = selected->start; node; node = node->next) {
        const Card *card = get(cards, *(const int *)node->data);
        if (!card || card->level < 2 || card->level > 14)
            return POKER_TYPE_COUNT;
        Card projected = project ? project(card, *(const int *)node->data, context) : *card;
        card = &projected;
        if (card->enchant == ENCHANT_STONE) continue;
        ranked++;
        ranks[card->level]++;
        if (card->level < lowest) lowest = card->level;
        if (card->level > highest) highest = card->level;
        if (card->enchant == ENCHANT_WILD && !card->debuffed) continue;
        int nipe = suit_key(card->nipe, rules && rules->smeared);
        if (first_nipe < 0) first_nipe = nipe;
        if (card->nipe == UINT8_MAX || nipe != first_nipe)
            same_nipe = false;
    }

    int pairs = 0, triples = 0, fours = 0, fives = 0, distinct = 0;
    for (int rank = 2; rank <= 14; rank++) {
        distinct += ranks[rank] > 0;
        pairs += ranks[rank] == 2;
        triples += ranks[rank] == 3;
        fours += ranks[rank] == 4;
        fives += ranks[rank] == 5;
    }

    bool four_card_rule = rules && rules->four_fingers && count == 4;
    int required = four_card_rule ? 4 : 5;
    int max_gap = rules && rules->shortcut ? 2 : 1;
    bool flush = ranked == required && same_nipe;
    bool straight = distinct == required && has_straight_sequence(ranks, required, max_gap);
    bool full_house = triples == 1 && pairs == 1;
    PokerType type;
    if (flush && fives) type = FLUSH_FIVE;
    else if (flush && full_house) type = FLUSH_HOUSE;
    else if (fives) type = FIVE_OF_A_KIND;
    else if (flush && straight && lowest == 10 && highest == 14)
        type = ROYAL_FLUSH;
    else if (flush && straight) type = STRAIGHT_FLUSH;
    else if (fours) type = FOUR_OF_A_KIND;
    else if (full_house) type = FULL_HOUSE;
    else if (flush) type = FLUSH;
    else if (straight) type = STRAIGHT;
    else if (triples) type = THREE_OF_A_KIND;
    else if (pairs == 2) type = TWO_PAIR;
    else if (pairs == 1) type = PAIR;
    else type = HIGH_CARD;

    for (const Node *node = selected->start; node; node = node->next) {
        int index = *(const int *)node->data;
        const Card *card = get(cards, index);
        Card projected = project ? project(card, index, context) : *card;
        card = &projected;
        bool scores = true;
        if (type == HIGH_CARD) scores = card->level == highest;
        else if (type == PAIR || type == TWO_PAIR)
            scores = ranks[card->level] == 2;
        else if (type == THREE_OF_A_KIND) scores = ranks[card->level] == 3;
        else if (type == FOUR_OF_A_KIND) scores = ranks[card->level] == 4;
        if (card->enchant == ENCHANT_STONE) scores = true;
        if (scores) add(scored, &index, sizeof(index));
    }

    /* Four Fingers can use any four-card subset of a five-card play. Keep the
       strongest classified subset and its exact scoring-card identities. */
    if (rules && rules->four_fingers && count == 5) {
        PokerType best_type = type;
        List best_scored, straight_scored, flush_scored;
        ini(&best_scored); ini(&straight_scored); ini(&flush_scored);
        for (const Node *n = scored->start; n; n = n->next)
            add(&best_scored, n->data, sizeof(int));
        for (int omit = 0; omit < 5; omit++) {
            List subset, subset_scored;
            ini(&subset); ini(&subset_scored);
            int position = 0;
            for (const Node *n = selected->start; n; n = n->next, position++)
                if (position != omit) add(&subset, n->data, sizeof(int));
            PokerType candidate = poker_classify_projected_rules(
                cards, &subset, &subset_scored, project, context, rules);
            List *pattern = candidate == STRAIGHT ? &straight_scored :
                            candidate == FLUSH ? &flush_scored : NULL;
            if (pattern && !tam(pattern))
                for (const Node *n = subset_scored.start; n; n = n->next)
                    add(pattern, n->data, sizeof(int));
            if (candidate == STRAIGHT_FLUSH || candidate == ROYAL_FLUSH) {
                if (!tam(&straight_scored))
                    for (const Node *n = subset_scored.start; n; n = n->next)
                        add(&straight_scored, n->data, sizeof(int));
                if (!tam(&flush_scored))
                    for (const Node *n = subset_scored.start; n; n = n->next)
                        add(&flush_scored, n->data, sizeof(int));
            }
            if (candidate > best_type) {
                best_type = candidate;
                clear(&best_scored);
                for (const Node *n = subset_scored.start; n; n = n->next)
                    add(&best_scored, n->data, sizeof(int));
            }
            clear(&subset); clear(&subset_scored);
        }
        /* Four-card straight and four-card flush may use different subsets.
           Balatro scores the union when both establish a Straight Flush. */
        if (tam(&straight_scored) && tam(&flush_scored) && best_type < STRAIGHT_FLUSH) {
            best_type = STRAIGHT_FLUSH;
            clear(&best_scored);
            for (const Node *n = selected->start; n; n = n->next) {
                int i = *(int *)n->data;
                bool used = false;
                for (const Node *k = straight_scored.start; k; k = k->next)
                    if (*(int *)k->data == i) used = true;
                for (const Node *k = flush_scored.start; k; k = k->next)
                    if (*(int *)k->data == i) used = true;
                if (used) add(&best_scored, &i, sizeof(i));
            }
        }
        if (best_type > type) {
            clear(scored);
            for (const Node *n = best_scored.start; n; n = n->next)
                add(scored, n->data, sizeof(int));
            type = best_type;
        }
        clear(&best_scored); clear(&straight_scored); clear(&flush_scored);
    }
    return type;
}
