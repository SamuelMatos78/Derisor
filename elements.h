#ifndef DECK
#define DECK
#include <stdint.h>
#include <stdbool.h>

/* Enhancement IDs use the compact encoding below. Only these effects are evaluated for now. */
enum { ENCHANT_NONE = 0, ENCHANT_BONUS = 1, ENCHANT_MULT = 2,
       ENCHANT_WILD = 3, ENCHANT_GLASS = 4, ENCHANT_STEEL = 5,
       ENCHANT_STONE = 6, ENCHANT_GOLD = 7, ENCHANT_LUCKY = 8 };
enum { EDIT_NONE, EDIT_FOIL, EDIT_HOLOGRAPHIC, EDIT_POLYCHROME };
enum { SEAL_NONE, SEAL_RED, SEAL_GOLD, SEAL_BLUE, SEAL_PURPLE };


typedef struct {
    uint8_t level;
    int chips;
    uint8_t enchant;
    uint8_t edit;
    uint8_t seal;
    uint8_t nipe;
    bool royal;
    bool scored;
    bool debuffed; /* Classifies normally; no scored or held effects. */

}Card;

typedef struct{
    uint8_t id;
    int chips_base;
    int multi_base;
    short level;
    short increment_chips;
    uint8_t increment_multi;

}Poker_hands;

#endif
