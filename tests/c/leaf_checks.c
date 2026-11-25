#include <assert.h>
#include <math.h>
#include <stdio.h>
#include "decision.h"

int main(void) {
    Stateg s={.hands=2,.discard=1,.cards_in_hands_regular=2,.max_jokers=5,
              .target_score=300,.joker_sale_clears_debuff=true};
    Card ace={.level=14,.chips=11,.nipe=0,.debuffed=true};
    Card two={.level=2,.chips=2,.nipe=1,.debuffed=true};
    Jocker strong={.mult=20,.sell_value=5},neutral={.sell_value=1};
    add(&s.cards_in_hand,&ace,sizeof ace);add(&s.cards_in_hand,&two,sizeof two);
    add(&s.jockers,&strong,sizeof strong);add(&s.jockers,&neutral,sizeof neutral);
    Choice choice;choice_init(&choice);
    assert(choose_blind_action(&s,false,true,&choice));
    assert(choice.sell==1 && choice.stats.minimum_score==336);
    assert(((Card *)get(&s.cards_in_hand,0))->debuffed); /* read-only projection */
    assert(apply_choice(&s,&choice,0,0)==336);
    assert(!s.joker_sale_clears_debuff && tam(&s.jockers)==1 && s.hands==1);
    assert(tam(&s.cards_in_hand)==1 && !((Card *)get(&s.cards_in_hand,0))->debuffed);
    choice_clear(&choice);state_clear(&s);
    puts("Verdant Leaf: native legal sale, conditional restoration, and commit passed.");
    return 0;
}
