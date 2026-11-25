#include <assert.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include "decision.h"

void poker_checks(void);
void extensions_checks(void);

static Card card_of(int level, int nipe) {
    return (Card){ .level = (uint8_t)level, .nipe = (uint8_t)nipe,
                   .chips = level == 14 ? 11 : level >= 10 ? 10 : level,
                   .royal = level >= 11 && level <= 13 };
}

/* Temporary starter deck for TESTS ONLY. Future Python input supplies the
   interpreted state; this is not its initialization path. */
Stateg initial_state(int money, short hands, short discard, bool nipes[4],
                     bool royal, short cards_in_hands_regular) {
    Stateg state = {0};
    ini(&state.deck);
    ini(&state.jockers);
    ini(&state.vouchers);
    ini(&state.cards_in_hand);
    ini(&state.items);
    ini(&state.usage_cards);
    state.money = money;
    state.hands = hands;
    state.discard = discard;
    state.cards_in_hands_regular = cards_in_hands_regular;
    state.max_items = 2;
    int cni = royal ? 13 : 10;
    for (int i = 0; i < 4; i++) {
        if (!nipes[i]) continue;
        Card carta1 = card_of(14, i);
        add(&state.deck, &carta1, sizeof(Card));
        for (int j = 1; j < cni; j++) {
            carta1 = card_of(j + 1, i);
            add(&state.deck, &carta1, sizeof(Card));
        }
    }
    return state;
}

static Stateg scenario_state(double target) {
    bool nipes[4] = {false, false, false, false};
    Stateg state = initial_state(0, 1, 0, nipes, true, 8);
    state.target_score = target;
    return state;
}

static void put_card(Stateg *state, int level, int nipe, int enchant, int seal) {
    Card card = card_of(level, nipe);
    card.enchant = (uint8_t)enchant;
    card.seal = (uint8_t)seal;
    add(&state->cards_in_hand, &card, sizeof(Card));
}

static void select_cards(Choice *choice, int count, ...) {
    clear(&choice->selected);
    va_list args;
    va_start(args, count);
    for (int i = 0; i < count; i++) {
        int index = va_arg(args, int);
        add(&choice->selected, &index, sizeof(index));
    }
    va_end(args);
}

static void close_to(double actual, double expected) {
    if (!isfinite(actual) || fabs(actual - expected) > 1e-9) {
        fprintf(stderr, "Expected %.12f, got %.12f\n", expected, actual);
        assert(false);
    }
}

static void print_state(const char *name, const Stateg *state) {
    printf("\n%s target=%.0f money=%d hands=%d discard=%d items=%d jockers=%d\n",
           name, state->target_score, state->money, state->hands, state->discard,
           tam(&state->items), tam(&state->jockers));
    int index = 0;
    for (Node *node = state->cards_in_hand.start; node; node = node->next, index++) {
        const Card *card = node->data;
        printf("INPUT card[%d] level=%u nipe=%u chips=%d enchant=%u edit=%u seal=%u\n",
               index, card->level, card->nipe, card->chips, card->enchant, card->edit, card->seal);
    }
    index = 0;
    for (Node *node = state->jockers.start; node; node = node->next, index++) {
        const Jocker *j = node->data;
        printf("INPUT jocker[%d] effect=%d sell=%d mult=%.0f amount=%.0f step=%d level=%u hand=%s\n",
               index, j->effect, j->sell_value, j->mult, j->amount,
               j->money_step, j->level, poker_name(j->hand));
    }
}

static void scenario_one(void) {
    Stateg state = scenario_state(3000);
    put_card(&state, 11, 0, ENCHANT_NONE, SEAL_RED);
    put_card(&state, 11, 1, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 14, 2, ENCHANT_NONE, SEAL_RED);
    put_card(&state, 14, 3, ENCHANT_NONE, SEAL_NONE);
    Item item = { .effect = ITEM_LUCKY_TWO };
    add(&state.items, &item, sizeof(item));
    print_state("SCENARIO 1: Lucky + Red Seal", &state);
    puts("Lucky each processing: P(+20 Mult)=1/5, P(+$20)=1/20, independent trials.");
    Choice best, compare;
    choice_init(&best);
    choice_init(&compare);
    assert(choose_action(&state, false, &best, stdout));
    assert(best.item == 0 && best.lucky_first == 0 && best.lucky_second == 2);
    assert(best.stats.hand == TWO_PAIR && best.stats.lucky_processings == 4);
    assert(best.stats.scored_processings == 6 && best.stats.required_hits == 2);
    close_to(best.stats.chips, 83);
    close_to(best.stats.win_probability, 0.1808);
    close_to(best.stats.expected_score, 1494);
    close_to(best.stats.expected_money, 4);
    /* Evaluating alternatives must leave current state untouched. */
    assert(state.money == 0 && state.hands == 1 && tam(&state.items) == 1);
    assert(((Card *)get(&state.cards_in_hand, 0))->enchant == ENCHANT_NONE);
    select_cards(&compare, 4, 0, 1, 2, 3);
    compare.item = 0;
    compare.lucky_first = 1;
    compare.lucky_second = 3;
    assert(evaluate_action(&state, &compare));
    close_to(compare.stats.win_probability, 0.04);
    compare.lucky_first = 0;
    assert(evaluate_action(&state, &compare));
    close_to(compare.stats.win_probability, 0.104);
    puts("SUMMARY 1: normal/normal n=2 P=0.040000; red/normal n=3 P=0.104000;"
         " red/red n=4 P=0.180800; selected Lucky[0,2] + Two Pair.");
    /* Explicitly supplied observed result, never a sampled outcome. */
    double actual = apply_choice(&state, &best, 2, 1);
    close_to(actual, 3486);
    assert(state.money == 20 && state.tarot_usage == 1 && state.hands == 0);
    assert(tam(&state.items) == 0 && tam(&state.usage_cards) == 1);
    assert(tam(&state.cards_in_hand) == 0);
    printf("OBSERVED fixture: mult_hits=2 money_hits=1 actual_score=%.0f money=%d item_consumed=1\n",
           actual, state.money);
    choice_clear(&compare);
    choice_clear(&best);
    state_clear(&state);
}

static void scenario_two(void) {
    Stateg state = scenario_state(100);
    put_card(&state, 2, 0, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 2, 1, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 3, 2, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 3, 3, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 4, 0, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 5, 1, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 6, 2, ENCHANT_NONE, SEAL_NONE);
    Jocker jocker = { .effect = JOCKER_HAND_GROWTH, .hand = TWO_PAIR, .amount = 2 };
    add(&state.jockers, &jocker, sizeof(jocker));
    print_state("SCENARIO 2: Two Pair vs Straight", &state);
    puts("Growth is applied on this play: matching hand gives permanent +2 Mult.");
    Choice best, straight;
    choice_init(&best);
    choice_init(&straight);
    assert(choose_action(&state, false, &best, stdout));
    select_cards(&straight, 5, 0, 2, 4, 5, 6);
    assert(evaluate_action(&state, &straight));
    assert(straight.stats.hand == STRAIGHT && best.stats.hand == TWO_PAIR);
    close_to(straight.stats.win_probability, 1);
    close_to(straight.stats.expected_score, 200);
    close_to(best.stats.win_probability, 1);
    close_to(best.stats.expected_score, 120);
    close_to(best.stats.permanent_mult, 2);
    close_to(((Jocker *)get(&state.jockers, 0))->mult, 0);
    close_to(apply_choice(&state, &best, 0, 0), 120);
    close_to(((Jocker *)get(&state.jockers, 0))->mult, 2);
    puts("SUMMARY 2: Two Pair score=120 P=1 gain=+2; Straight score=200 P=1 gain=0;"
         " selected Two Pair; actual jocker_mult=2.");
    choice_clear(&best);
    choice_clear(&straight);
    state_clear(&state);
}

static void scenario_three(void) {
    Stateg state = scenario_state(500);
    put_card(&state, 14, 0, ENCHANT_NONE, SEAL_NONE);
    Jocker a = { .effect = JOCKER_NONE, .sell_value = 20 };
    Jocker b = { .effect = JOCKER_MONEY_MULT, .amount = 8, .money_step = 5 };
    add(&state.jockers, &a, sizeof(a));
    add(&state.jockers, &b, sizeof(b));
    print_state("SCENARIO 3: sell A to enable B", &state);
    puts("Jocker B: bonus_mult=floor(money/5)*8. A sells for 20.");
    Choice best, no_sale;
    choice_init(&best);
    choice_init(&no_sale);
    select_cards(&no_sale, 1, 0);
    assert(evaluate_action(&state, &no_sale));
    close_to(no_sale.stats.expected_score, 16);
    close_to(no_sale.stats.win_probability, 0);
    assert(choose_action(&state, false, &best, stdout));
    assert(best.sell == 0);
    close_to(best.stats.mult, 33);
    close_to(best.stats.expected_score, 528);
    close_to(best.stats.win_probability, 1);
    assert(state.money == 0 && tam(&state.jockers) == 2);
    close_to(apply_choice(&state, &best, 0, 0), 528);
    assert(state.money == 20 && tam(&state.jockers) == 1);
    assert(((Jocker *)get(&state.jockers, 0))->effect == JOCKER_MONEY_MULT);
    puts("SUMMARY 3: no sale score=16 P=0; sell A money=20 bonus_mult=32 score=528 P=1; selected sell A.");
    choice_clear(&best);
    choice_clear(&no_sale);
    state_clear(&state);
}

static void scenario_four(void) {
    Stateg state = scenario_state(900);
    for (int i = 0; i < 3; i++) put_card(&state, 12, i, ENCHANT_STEEL, SEAL_NONE);
    put_card(&state, 14, 3, ENCHANT_NONE, SEAL_NONE);
    Jocker jocker = { .effect = JOCKER_HELD_LEVEL_MULT, .level = 12, .amount = 13 };
    add(&state.jockers, &jocker, sizeof(jocker));
    print_state("SCENARIO 4: keep Steel Queens", &state);
    puts("Each held Queen: Steel x1.5, then jocker +13; hand order. Mult: 1 -> 14.5 -> 34.75 -> 65.125.");
    Choice best, compare;
    choice_init(&best);
    choice_init(&compare);
    assert(choose_action(&state, false, &best, stdout));
    assert(tam(&best.selected) == 1 && *(int *)get(&best.selected, 0) == 3);
    assert(best.stats.held_queens == 3);
    close_to(best.stats.mult, 65.125);
    close_to(best.stats.expected_score, 1042);
    close_to(best.stats.win_probability, 1);
    select_cards(&compare, 2, 0, 3);
    assert(evaluate_action(&state, &compare));
    close_to(compare.stats.expected_score, 556);
    close_to(compare.stats.win_probability, 0);
    close_to(apply_choice(&state, &best, 0, 0), 1042);
    assert(tam(&state.cards_in_hand) == 3);
    for (Node *node = state.cards_in_hand.start; node; node = node->next)
        assert(((Card *)node->data)->level == 12);
    puts("SUMMARY 4: hold 3 Queens + play Ace score=1042 P=1; play Ace+Queen score=556 P=0; selected Ace only.");
    choice_clear(&best);
    choice_clear(&compare);
    state_clear(&state);
}

static void scenario_five(void) {
    Stateg state = scenario_state(250);
    put_card(&state, 4, 0, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 0, UINT8_MAX, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 4, 3, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 7, 0, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 7, 1, ENCHANT_NONE, SEAL_NONE);
    List possible;
    ini(&possible);
    for (int rank = 3; rank <= 5; rank++) {
        Card card = card_of(rank, 1);
        add(&possible, &card, sizeof(card));
    }
    Card other_four = card_of(4, 2);
    add(&possible, &other_four, sizeof(other_four));
    print_state("SCENARIO 5: hidden card in rank order", &state);
    puts("Known possible CURRENT identities: (3,1),(4,1),(5,1),(4,2). Sorted neighbors: 4 <= hidden <= 4.");
    Choice best;
    choice_init(&best);
    assert(infer_hidden(&state, 1, SORT_LEVEL, &possible, stdout));
    const Card *hidden = get(&state.cards_in_hand, 1);
    assert(hidden->level == 4 && hidden->chips == 4 && hidden->nipe == UINT8_MAX);
    assert(choose_action(&state, false, &best, stdout));
    assert(best.stats.hand == FULL_HOUSE && tam(&best.selected) == 5);
    close_to(best.stats.chips, 66);
    close_to(best.stats.expected_score, 264);
    close_to(best.stats.win_probability, 1);
    close_to(apply_choice(&state, &best, 0, 0), 264);
    puts("SUMMARY 5: P(hidden rank=4)=1; suit still unknown; Full House chips=66 mult=4 score=264 P=1; selected Full House.");
    clear(&possible);
    choice_clear(&best);
    state_clear(&state);
}

static void statistics_checks(void) {
    bool nipes[4] = { true, true, true, true };
    Stateg state = initial_state(0, 1, 0, nipes, true, 8);
    assert(tam(&state.deck) == 52);
    close_to(deck_chance(&state.deck, 1, 2, 0), 1.0 / 52);
    close_to(deck_chance(&state.deck, 1, 2, -1), 4.0 / 52);
    close_to(deck_chance(&state.deck, 2, 2, -1), 1 - (48.0 * 47) / (52.0 * 51));
    remove_at(&state.deck, 1);
    close_to(deck_chance(&state.deck, 1, 2, 0), 0);
    close_to(deck_chance(&state.deck, 1, 2, -1), 3.0 / 51);
    close_to(deck_chance(&state.deck, 60, 2, -1), 1);
    close_to(deck_chance(&state.deck, 0, 2, -1), 0);
    Card extra = card_of(2, 0);
    for (int i = 0; i < 30; i++) add(&state.deck, &extra, sizeof(extra));
    assert(tam(&state.deck) == 81);
    close_to(deck_chance(&state.deck, 1, 2, -1), 33.0 / 81);
    state_clear(&state);
    close_to(deck_chance(&state.deck, 1, 2, -1), 0);
    close_to(binomial_at_least(4, 2, 0.2), 0.1808);
    close_to(binomial_at_least(2, 1, 0.2), 0.36);
    close_to(binomial_at_least(0, 0, 0.2), 1);
    close_to(binomial_at_least(0, 1, 0.2), 0);
    close_to(binomial_at_least(4, 1, 0), 0);
    close_to(binomial_at_least(4, 4, 1), 1);
    puts("CHECK counts: exact2=1/52; any2=4/52; two draws=1-C(48,2)/C(52,2); after removal=3/51; expanded deck=33/81.");
}

static void resolution_checks(void) {
    Stateg state = scenario_state(0);
    put_card(&state, 11, 0, ENCHANT_BONUS, SEAL_NONE);
    Card *card = get(&state.cards_in_hand, 0);
    card->edit = EDIT_FOIL;
    Jocker jocker = { .effect = JOCKER_SCORED_LEVEL_MULT, .level = 11, .amount = 3 };
    add(&state.jockers, &jocker, sizeof(jocker));
    Choice choice;
    choice_init(&choice);
    select_cards(&choice, 1, 0);
    assert(evaluate_action(&state, &choice));
    close_to(choice.stats.chips, 95);
    close_to(choice.stats.mult, 4);
    card->seal = SEAL_RED;
    assert(evaluate_action(&state, &choice));
    close_to(choice.stats.chips, 185);
    close_to(choice.stats.mult, 7);
    card->enchant = ENCHANT_LUCKY;
    card->edit = EDIT_HOLOGRAPHIC;
    assert(evaluate_action(&state, &choice));
    close_to(choice.stats.chips, 25);
    close_to(choice.stats.mult, 27);
    close_to(choice.stats.expected_money, 2);
    assert(choice.stats.lucky_processings == 2);
    card->seal = SEAL_GOLD;
    assert(evaluate_action(&state, &choice));
    close_to(choice.stats.expected_money, 4);
    assert(choice.stats.guaranteed_money == 3);
    state_clear(&state);
    state = scenario_state(0);
    put_card(&state, 12, 0, ENCHANT_STEEL, SEAL_RED);
    put_card(&state, 14, 1, ENCHANT_NONE, SEAL_NONE);
    jocker = (Jocker){ .effect = JOCKER_HELD_LEVEL_MULT, .level = 12, .amount = 13 };
    add(&state.jockers, &jocker, sizeof(jocker));
    select_cards(&choice, 1, 1);
    assert(evaluate_action(&state, &choice));
    close_to(choice.stats.expected_score, 556);
    /* A played but non-scoring card is neither scored nor held. */
    ((Card *)get(&state.cards_in_hand, 0))->enchant = ENCHANT_LUCKY;
    select_cards(&choice, 2, 0, 1);
    assert(evaluate_action(&state, &choice));
    assert(choice.stats.lucky_processings == 0 && choice.stats.held_queens == 0);
    close_to(choice.stats.expected_score, 16);
    Choice best;
    choice_init(&best);
    assert(choose_action(&state, true, &best, NULL));
    assert(tam(&best.selected) == 1);
    choice_clear(&best);
    choice_clear(&choice);
    state_clear(&state);
    puts("CHECK full Red resolution: normal chips=95 mult=4; red chips=185 mult=7; red Lucky+holo mult=27 n=2 E($)=2; held red Queen score=556.");
}

static void inference_checks(void) {
    Stateg state = scenario_state(0);
    put_card(&state, 3, 0, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 0, UINT8_MAX, ENCHANT_NONE, SEAL_NONE);
    put_card(&state, 5, 2, ENCHANT_NONE, SEAL_NONE);
    List possible;
    ini(&possible);
    for (int rank = 3; rank <= 5; rank++) {
        Card card = card_of(rank, 1);
        add(&possible, &card, sizeof(card));
    }
    assert(!infer_hidden(&state, 1, SORT_LEVEL, &possible, NULL));
    assert(((Card *)get(&state.cards_in_hand, 1))->level == 0);
    ((Card *)get(&state.cards_in_hand, 0))->level = 4;
    ((Card *)get(&state.cards_in_hand, 2))->level = 4;
    assert(!infer_hidden(&state, 1, SORT_NIPE, &possible, NULL));
    remove_at(&possible, 1);
    assert(!infer_hidden(&state, 1, SORT_LEVEL, &possible, NULL));
    Card four = card_of(4, 1);
    add(&possible, &four, sizeof(four));
    ((Card *)get(&state.cards_in_hand, 0))->nipe = 1;
    ((Card *)get(&state.cards_in_hand, 2))->nipe = 1;
    assert(infer_hidden(&state, 1, SORT_NIPE, &possible, NULL));
    assert(((Card *)get(&state.cards_in_hand, 1))->level == 4);
    clear(&possible);
    state_clear(&state);
    puts("CHECK inference: ambiguity stays hidden; empty compatible domain fails; suit ordering respects suit boundaries; same-suit bounds deduce 4.");
}

static void model_checks(void) {
    Stateg state = scenario_state(500);
    put_card(&state, 14, 0, ENCHANT_NONE, SEAL_NONE);
    Jocker jocker = { .effect = JOCKER_MONEY_MULT, .money_step = 5, .amount = 8 };
    add(&state.jockers, &jocker, sizeof(jocker));
    Choice choice;
    choice_init(&choice);
    select_cards(&choice, 1, 0);
    const int money[] = {4, 5, 19, 20};
    const int scores[] = {16, 144, 400, 528};
    for (int i = 0; i < 4; i++) {
        state.money = money[i];
        assert(evaluate_action(&state, &choice));
        close_to(choice.stats.expected_score, scores[i]);
    }
    Card *card = get(&state.cards_in_hand, 0);
    card->enchant = ENCHANT_LUCKY;
    assert(!evaluate_action(&state, &choice)); /* unimplemented joint income model */
    card->enchant = ENCHANT_NONE;
    ((Jocker *)get(&state.jockers, 0))->effect = 99;
    assert(!evaluate_action(&state, &choice));
    ((Jocker *)get(&state.jockers, 0))->effect = JOCKER_NONE;
    put_card(&state, 0, UINT8_MAX, ENCHANT_NONE, SEAL_NONE);
    assert(!evaluate_action(&state, &choice));
    remove_at(&state.cards_in_hand, 1);
    /* Lists remain usable beyond the usual item/joker/hand capacities. */
    for (int i = 0; i < 10; i++) {
        Item item = {.effect = ITEM_LUCKY_TWO};
        Jocker inert = {0};
        add(&state.items, &item, sizeof(item));
        add(&state.jockers, &inert, sizeof(inert));
        put_card(&state, 2, 1, ENCHANT_NONE, SEAL_NONE);
    }
    assert(tam(&state.items) == 10 && tam(&state.jockers) == 11);
    assert(tam(&state.cards_in_hand) == 11);
    assert(evaluate_action(&state, &choice));
    close_to(choice.stats.expected_score, 16);
    choice_clear(&choice);
    state_clear(&state);
    puts("CHECK scope: cash floors 4/5/19/20 -> scores16/144/400/528; unsupported effects, unresolved ranks and joint random-income model rejected; dynamic capacities preserved.");
}

int main(void) {
    poker_checks();
    extensions_checks();
    statistics_checks();
    resolution_checks();
    inference_checks();
    model_checks();
    scenario_one();
    scenario_two();
    scenario_three();
    scenario_four();
    scenario_five();
    puts("\nPASS: five scenarios + classification, statistics, full retriggers, state updates and inference checks.");
    puts("No future-state search, rollouts, Monte Carlo, MCTS, minimax, pruning, or future branch enumeration.");
    return 0;
}
