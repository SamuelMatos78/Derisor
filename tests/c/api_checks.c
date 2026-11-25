#include <assert.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "derrisor_api.h"
#include "decision.h"

/* Native ABI/lifetime checks let ASan instrument both caller and facade. */
int main(void) {
    assert(drs_version() == 1);
    assert(!drs_halve_hand_base(NULL, 1));
    assert(drs_symbol("SEAL_RED") == SEAL_RED);
    assert(drs_symbol("UNKNOWN") == -1);
    assert(drs_new(0, 1, 0, 8, 2, 0, NAN) == NULL);
    assert(drs_decide(NULL, 0) == NULL);
    assert(drs_available_hand_types(NULL) < 0);
    assert(!drs_forbidden_hand_types(NULL,0));
    for (int i = 0; i < 100; i++) {
        DerrisorSnapshot *s = drs_new(0, 1, 0, 8, 2, 0, 170);
        assert(s);
        assert(!drs_halve_hand_base(s, -1));
        assert(!drs_halve_hand_base(s, 2));
        assert(drs_halve_hand_base(s, 1));
        assert(drs_halve_hand_base(s, 0));
        assert(drs_card(s, DRS_HAND, "ace\"\\\n", 14, 11, ENCHANT_NONE,
                        EDIT_NONE, SEAL_NONE, 0, 0, 0, 0));
        assert(!drs_forbidden_hand_types(s,-1));
        assert(!drs_forbidden_hand_types(s,1 << POKER_TYPE_COUNT));
        assert(!drs_card(s, DRS_HAND, "ace\"\\\n", 14, 11, ENCHANT_NONE,
                         EDIT_NONE, SEAL_NONE, 0, 0, 0, 0));
        assert(strstr(drs_error(s), "Duplicate"));
        assert(drs_jocker(s, "constellation", JOCKER_PLANET_GROWTH, 0,
                          0, 0.1, 0, 0, HIGH_CARD, 1.2, EDIT_NONE, 0, TARGET_XMULT));
        assert(drs_jocker(s, "joker", JOCKER_NONE, 0,
                          4, 0, 0, 0, HIGH_CARD, 0, EDIT_NONE, 1, TARGET_MULT));
        assert(drs_available_hand_types(s) == (1 << HIGH_CARD));
        assert(drs_item(s, 0, "pluto", ITEM_PLANET, HIGH_CARD, 0, 0));
        assert(!drs_item(s, 0, "bad", 999, HIGH_CARD, 0, 0));
        int slot = 0;
        assert(drs_evaluate(s, &slot, 1, -1, -1, -1, 1, -1, -1, -1) == NULL);
        const char *json = drs_decide(s, 0);
        assert(json && strstr(json, "USE_PLANET") && strstr(json, "pluto"));
        assert(strstr(json, "permanent_xmult"));
        json = drs_decide(s, 0); /* same snapshot: no hypothetical continuation */
        assert(json && strstr(json, "USE_PLANET"));
        json = drs_evaluate(s, &slot, 1, -1, -1, -1, -1, -1, -1, -1);
        assert(json && strstr(json, "PLAY_CARDS") && strstr(json, "\\u000a"));
        assert(drs_forbidden_hand_types(s,1 << HIGH_CARD));
        assert(!drs_evaluate(s,&slot,1,-1,-1,-1,-1,-1,-1,-1));
        assert(drs_forbidden_hand_types(s,0));
        assert(drs_evaluate(s,&slot,1,-1,-1,-1,-1,-1,-1,-1));
        drs_free(s);
    }
    DerrisorSnapshot *s = drs_new(0, 1, 0, 8, 2, 0, 0);
    assert(s);
    assert(drs_card(s, DRS_HAND, "left", 4, 4, 0, 0, 0, 0, 0, 0, 0));
    assert(drs_card(s, DRS_HAND, "hidden", 0, 0, 0, 0, 0, 255, 0, 0, 0));
    assert(drs_card(s, DRS_HAND, "right", 4, 4, 0, 0, 0, 3, 0, 0, 0));
    assert(drs_decide(s, 0) == NULL);
    assert(drs_possible(s, 1, SORT_LEVEL, 3, 3, 1));
    assert(drs_possible(s, 1, SORT_LEVEL, 4, 4, 1));
    const char *json = drs_decide(s, 0);
    assert(json && strstr(json, "inferences") && strstr(json, "\"probability\":1"));
    drs_free(s);
    /* Exercise the new model's full ownership lifecycle under ASan too. */
    for (int iteration=0;iteration<20;iteration++) {
        s=drs_new(0,1,0,2,2,0,16);assert(s);
        assert(drs_required_play_count(s,1));
        assert(drs_card(s,DRS_HAND,"back0",0,0,0,0,0,255,0,0,0));
        assert(drs_card(s,DRS_HAND,"back1",0,0,0,0,0,255,0,0,0));
        assert(!drs_hand_origin(s,0,14,0)); /* Cannot label a back as observed. */
        assert(drs_public_card(s,1,14,11,0,0,0,0,0,0,14,0));
        assert(drs_public_card(s,1,2,2,0,0,0,1,0,0,2,1));
        assert(drs_belief_config(s,32,1000,10000,1024,0,0,0));
        json=drs_decide_hidden(s,0);
        assert(json && strstr(json,"\"win_probability\":0.5") && strstr(json,"\"outcomes\":2"));
        assert(drs_decide_hidden(s,0));
        /* Evaluating hypotheses never assigns an actual hidden identity. */
        assert(!drs_decide(s,0));
        drs_free(s);
    }
    drs_free(NULL);
    puts("API checks: scalar ABI, validation, identity escaping, repeated snapshots and ownership passed.");
    return 0;
}
