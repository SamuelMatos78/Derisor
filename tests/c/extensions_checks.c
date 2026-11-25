#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "decision.h"

static void close_to(double actual, double expected) {
    assert(isfinite(actual) && fabs(actual - expected) < 1e-8);
}

static Card *put_card(Stateg *state, int level) {
    Card card = {.level = level, .chips = level == 14 ? 11 : level > 10 ? 10 : level,
                 .nipe = tam(&state->cards_in_hand) % 4};
    add(&state->cards_in_hand, &card, sizeof(card));
    return get(&state->cards_in_hand, tam(&state->cards_in_hand) - 1);
}

static void select_one(Choice *choice, int index) {
    choice_init(choice);
    add(&choice->selected, &index, sizeof(index));
}

static void debuff_checks(void) {
    Stateg state = {.hands = 1, .target_score = 100};
    Card *card = put_card(&state, 11);
    card->debuffed = true;
    card->scored = true;
    card->enchant = ENCHANT_LUCKY;
    card->edit = EDIT_HOLOGRAPHIC;
    card->seal = SEAL_RED;
    put_card(&state, 11);
    Card *queen = put_card(&state, 12);
    queen->debuffed = true;
    queen->enchant = ENCHANT_STEEL;
    queen->seal = SEAL_RED;
    Jocker scored = {.effect = JOCKER_SCORED_LEVEL_MULT, .level = 11, .amount = 3};
    Jocker held = {.effect = JOCKER_HELD_LEVEL_MULT, .level = 12, .amount = 13};
    add(&state.jockers, &scored, sizeof(scored));
    add(&state.jockers, &held, sizeof(held));
    Choice choice;
    select_one(&choice, 0);
    int index = 1;
    add(&choice.selected, &index, sizeof(index));
    assert(evaluate_action(&state, &choice));
    assert(choice.stats.hand == PAIR && choice.stats.scored_processings == 1);
    assert(choice.stats.lucky_processings == 0 && choice.stats.guaranteed_money == 0);
    close_to(choice.stats.chips, 20);
    close_to(choice.stats.mult, 5);
    close_to(choice.stats.expected_score, 100);
    queen->debuffed = false;
    assert(evaluate_action(&state, &choice));
    close_to(choice.stats.mult, 43.75);
    close_to(choice.stats.expected_score, 875);
    puts("CHECK debuff: Pair still classified; debuffed Lucky+holo+red and held Steel+red trigger nothing; score100 vs held Queen restored875.");
    choice_clear(&choice);
    state_clear(&state);
}

static void sale_checks(void) {
    Stateg state = {.hands = 1, .target_score = 500};
    put_card(&state, 14);
    Jocker money = {.effect = JOCKER_MONEY_MULT, .amount = 8, .money_step = 5};
    Jocker sale = {.sell_value = 20, .eternal = true};
    add(&state.jockers, &money, sizeof(money));
    add(&state.jockers, &sale, sizeof(sale));
    Item item = {.effect = ITEM_LUCKY_TWO, .sell_value = 20, .eternal = true};
    add(&state.items, &item, sizeof(item));
    Choice direct, best;
    select_one(&direct, 0);
    choice_init(&best);
    direct.sell = 1;
    assert(!evaluate_action(&state, &direct));
    direct.sell = -1;
    direct.sell_item = 0;
    assert(!evaluate_action(&state, &direct));
    assert(choose_action(&state, false, &best, NULL));
    assert(best.sell == -1 && best.sell_item == -1);
    close_to(best.stats.win_probability, 0);
    ((Jocker *)get(&state.jockers, 1))->eternal = false;
    assert(choose_action(&state, false, &best, NULL));
    assert(best.sell == 1);
    close_to(best.stats.expected_score, 528);
    ((Jocker *)get(&state.jockers, 1))->eternal = true;
    ((Item *)get(&state.items, 0))->eternal = false;
    assert(choose_action(&state, false, &best, NULL));
    assert(best.sell_item == 0 && best.sell == -1);
    close_to(best.stats.expected_score, 528);
    assert(state.money == 0 && tam(&state.items) == 1);
    close_to(apply_choice(&state, &best, 0, 0), 528);
    assert(state.money == 20 && state.hands == 0 && tam(&state.items) == 0);
    assert(tam(&state.jockers) == 2 && tam(&state.usage_cards) == 0);
    puts("CHECK eternal/sale: protected Joker and consumable cannot sell; enabling either $20 sale changes score16 ->528; observed item sale applied.");
    choice_clear(&direct);
    choice_clear(&best);
    state_clear(&state);
}

static void planet_checks(void) {
    Stateg state = {.hands = 1, .target_score = 900};
    put_card(&state, 14);
    Poker_hands current = poker_values(HIGH_CARD, 2);
    add(&state.poker_hands, &current, sizeof(current));
    Item pluto = {.effect = ITEM_PLANET, .hand = HIGH_CARD, .eternal = true};
    add(&state.items, &pluto, sizeof(pluto));
    Jocker additive = {.effect = JOCKER_PLANET_GROWTH, .mult = 12,
                       .amount = 2, .target = TARGET_MULT};
    Jocker multiplicative = {.effect = JOCKER_PLANET_GROWTH, .xmult = 1.5,
                            .amount = 0.1, .target = TARGET_XMULT};
    add(&state.jockers, &additive, sizeof(additive));
    add(&state.jockers, &multiplicative, sizeof(multiplicative));
    Choice direct, best;
    select_one(&direct, 0);
    choice_init(&best);
    assert(evaluate_action(&state, &direct));
    close_to(direct.stats.expected_score, 546);
    assert(choose_action(&state, false, &best, NULL));
    assert(best.item == 0 && best.lucky_first == -1 && best.lucky_second == -1);
    close_to(best.stats.expected_score, 979.2);
    close_to(best.stats.win_probability, 1);
    close_to(best.stats.permanent_mult, 2);
    close_to(best.stats.permanent_xmult, 0.1);
    assert(((Poker_hands *)get(&state.poker_hands, 0))->level == 2);
    close_to(((Jocker *)get(&state.jockers, 0))->mult, 12);
    close_to(((Jocker *)get(&state.jockers, 1))->xmult, 1.5);
    print_choice(stdout, "CHECK Planet", &best);
    close_to(apply_choice(&state, &best, 0, 0), 979.2);
    assert(tam(&state.poker_hands) == 1);
    assert(((Poker_hands *)get(&state.poker_hands, 0))->level == 3);
    close_to(((Jocker *)get(&state.jockers, 0))->mult, 14);
    close_to(((Jocker *)get(&state.jockers, 1))->xmult, 1.6);
    assert(tam(&state.items) == 0 && tam(&state.usage_cards) == 1);
    assert(state.tarot_usage == 0 && state.hands == 0);
    puts("CHECK Planet observation: hand level2->3, current mult12->14, xmult1.5->1.6; item consumed only by apply_choice.");
    choice_clear(&direct);
    choice_clear(&best);
    state_clear(&state);
}

static void order_checks(void) {
    Stateg state = {.hands = 1, .target_score = 150};
    put_card(&state, 14);
    Jocker times = {.xmult = 2, .eternal = true};
    Jocker plus = {.mult = 4, .eternal = true};
    add(&state.jockers, &times, sizeof(times));
    add(&state.jockers, &plus, sizeof(plus));
    Choice direct, best;
    select_one(&direct, 0);
    choice_init(&best);
    assert(evaluate_action(&state, &direct));
    close_to(direct.stats.expected_score, 96);
    assert(choose_action(&state, false, &best, NULL));
    assert(best.swap_first == 0 && best.swap_second == 1);
    close_to(best.stats.expected_score, 160);
    close_to(best.stats.lucky_step, 40);
    close_to(((Jocker *)get(&state.jockers, 0))->xmult, 2);
    print_choice(stdout, "CHECK ordered Jokers", &best);
    Jocker *plus_live = get(&state.jockers, 1);
    plus_live->edit = EDIT_HOLOGRAPHIC;
    assert(evaluate_action(&state, &best));
    close_to(best.stats.expected_score, 480);
    plus_live->edit = EDIT_FOIL;
    assert(evaluate_action(&state, &best));
    close_to(best.stats.expected_score, 660);
    plus_live->edit = EDIT_POLYCHROME;
    assert(evaluate_action(&state, &best));
    close_to(best.stats.expected_score, 240);
    close_to(best.stats.lucky_step, 60);
    plus_live->edit = EDIT_NONE;
    close_to(apply_choice(&state, &best, 0, 0), 160);
    close_to(((Jocker *)get(&state.jockers, 0))->mult, 4);
    close_to(((Jocker *)get(&state.jockers, 1))->xmult, 2);
    assert(state.hands == 0);
    choice_clear(&direct);
    choice_clear(&best);
    state_clear(&state);
    puts("CHECK order/editions: x2 then+4 score96; swap score160; Holographic480, Foil660, Polychrome240; observed order applied.");
}

static void middle_multiplier_checks(void) {
    Stateg state = {.hands = 1, .target_score = 110};
    put_card(&state, 14);
    Jocker first = {.mult = 1, .eternal = true};
    Jocker middle = {.xmult = 2, .eternal = true};
    Jocker last = {.mult = 2, .eternal = true};
    add(&state.jockers, &first, sizeof(first));
    add(&state.jockers, &middle, sizeof(middle));
    add(&state.jockers, &last, sizeof(last));
    Choice direct, best;
    select_one(&direct, 0);
    choice_init(&best);
    direct.swap_first = 0;
    direct.swap_second = 2;
    assert(evaluate_action(&state, &direct));
    close_to(direct.stats.expected_score, 112);
    FILE *audit = tmpfile();
    assert(audit);
    assert(choose_action(&state, false, &best, audit));
    rewind(audit);
    char line[512];
    bool evaluated = false;
    while (fgets(line, sizeof(line), audit))
        if (strstr(line, "CANDIDATE prep=swap_jockers(0,2)")) evaluated = true;
    assert(evaluated);
    fclose(audit);
    close_to(best.stats.expected_score, 128);
    assert(best.swap_first == 1 && best.swap_second == 2);
    Item planet = {.effect = ITEM_PLANET, .hand = HIGH_CARD};
    add(&state.items, &planet, sizeof(planet));
    direct.item = 0;
    assert(!evaluate_action(&state, &direct)); /* Cannot combine preparations. */
    direct.item = -1;
    direct.swap_second = -1;
    assert(!evaluate_action(&state, &direct));
    puts("CHECK swap completeness: additive endpoints across x2 are evaluated (score112); swapping x2 last is better (score128); multiple preparations rejected.");
    choice_clear(&direct);
    choice_clear(&best);
    state_clear(&state);
}

static void default_planet_checks(void) {
    Stateg state = {.hands = 1, .target_score = 50};
    put_card(&state, 14);
    Item planet = {.effect = ITEM_PLANET, .hand = HIGH_CARD};
    Jocker growth = {.effect = JOCKER_PLANET_GROWTH, .amount = 0.1,
                     .target = TARGET_XMULT};
    add(&state.items, &planet, sizeof(planet));
    add(&state.jockers, &growth, sizeof(growth));
    Choice best;
    choice_init(&best);
    assert(choose_action(&state, false, &best, NULL));
    assert(best.item == 0 && tam(&state.poker_hands) == 0);
    close_to(best.stats.expected_score, 57.2);
    close_to(apply_choice(&state, &best, 0, 0), 57.2);
    assert(tam(&state.poker_hands) == 1);
    assert(((Poker_hands *)get(&state.poker_hands, 0))->level == 2);
    close_to(((Jocker *)get(&state.jockers, 0))->xmult, 1.1);
    puts("CHECK defaults: absent hand value starts at level1; neutral xmult0 means x1; Planet produces level2 and x1.1, score57.2.");
    choice_clear(&best);
    state_clear(&state);
}

static void space_checks(void) {
    Stateg state = {.hands = 1, .target_score = 40};
    put_card(&state, 14);
    Jocker space = {.effect = JOCKER_SPACE_LEVEL_UP, .amount = 4};
    add(&state.jockers, &space, sizeof(space));
    Choice choice;
    select_one(&choice, 0);
    assert(evaluate_action(&state, &choice));
    close_to(choice.stats.expected_score, 25);
    close_to(choice.stats.win_probability, .25);
    assert(isnan(apply_choice(&state, &choice, 0, 0)));
    assert(state.hands == 1 && tam(&state.cards_in_hand) == 1 && tam(&state.poker_hands) == 0);
    space.amount = 0;
    *(Jocker *)get(&state.jockers, 0) = space;
    assert(!evaluate_action(&state, &choice));
    choice_clear(&choice);
    state_clear(&state);
    puts("CHECK Space: joint level outcomes give score25 and P=.25; unresolved outcomes never mutate state.");
}

void extensions_checks(void) {
    debuff_checks();
    sale_checks();
    planet_checks();
    order_checks();
    middle_multiplier_checks();
    default_planet_checks();
    space_checks();
    Stateg fortune = {.hands=1,.tarot_usage=5};
    put_card(&fortune,14);
    Jocker teller = {.effect=JOCKER_TAROT_MULT,.amount=1};
    Item magician = {.effect=ITEM_LUCKY_TWO};
    add(&fortune.jockers,&teller,sizeof(teller));
    add(&fortune.items,&magician,sizeof(magician));
    Choice use;
    select_one(&use,0);use.item=0;use.lucky_first=0;
    assert(evaluate_action(&fortune,&use));
    close_to(use.stats.expected_score,176);
    close_to(apply_choice(&fortune,&use,0,0),112);
    assert(fortune.tarot_usage==6);
    choice_clear(&use);state_clear(&fortune);
}
