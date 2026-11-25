import unittest
from unittest.mock import patch
import json

import derrisor as drs
from pairplay.balatrobot import (APIError, InvalidResponse, InvalidState,
                                 BalatroBotClient, to_engine_state, translate_action,
                                 validate_rpc_response)


def playing_card(card_id, rank, suit, *, enhancement=None, hidden=False, debuff=False, effect=""):
    return {
        "id": card_id,
        "key": f"{suit}_{rank}",
        "set": "ENHANCED" if enhancement else "DEFAULT",
        "label": f"{rank} of {suit}",
        "value": {"suit": suit, "rank": rank, "effect": effect},
        "modifier": {"enhancement": enhancement} if enhancement else {},
        "state": {"hidden": hidden, "debuff": debuff},
        "cost": {"sell": 1, "buy": 0},
    }


def area(cards, limit):
    return {"count": len(cards), "limit": limit, "cards": cards}


def game_state():
    hands = {
        "High Card": 1, "Pair": 1, "Two Pair": 1, "Three of a Kind": 1,
        "Straight": 1, "Flush": 1, "Full House": 1, "Four of a Kind": 1,
        "Straight Flush": 1,
    }
    return {
        "state": "SELECTING_HAND", "round_num": 1, "ante_num": 1, "money": 7,
        "seed": "secret-run-seed", "hands": {name: {"level": level} for name, level in hands.items()},
        "round": {"hands_left": 4, "discards_left": 3, "chips": 100},
        "blinds": {
            "small": {"type": "SMALL", "status": "CURRENT", "name": "Small Blind", "score": 300},
            "big": {"type": "BIG", "status": "UPCOMING", "name": "Big Blind", "score": 500},
            "boss": {"type": "BOSS", "status": "UPCOMING", "name": "The Psychic", "score": 700},
        },
        "hand": area([playing_card(101, "A", "H"), playing_card(102, "K", "S"),
                       playing_card(103, "Q", "D"), playing_card(104, "J", "C"),
                       playing_card(105, "T", "H")], 8),
        "jokers": area([], 5),
        "consumables": area([], 2),
        "cards": {"count": 42, "limit": 52,
                  "cards": [{"id": 9001, "key": "S_A", "label": "Ace of Spades"}]},
    }


class BalatroBotAdapterTests(unittest.TestCase):
    def test_fortune_legacy_transport_requires_explicit_tarot_total(self):
        api=game_state()
        api["jokers"]=area([{"id":18,"label":"Fortune Teller","set":"JOKER",
            "value":{"effect":"+5 Mult"},"modifier":{},"cost":{"sell":3}}],5)
        with self.assertRaisesRegex(InvalidState,"tarot_usage"):
            to_engine_state(api)
        state,_=to_engine_state(api,{"state":{"tarot_usage":5}})
        self.assertEqual(state.tarot_usage,5)
        with self.assertRaises(InvalidState):
            to_engine_state(api,{"state":{"tarot_usage":True}})
    def test_state_conversion_filters_seed_future_blinds_and_ordered_deck(self):
        api = game_state()
        state, context = to_engine_state(api)
        self.assertEqual(state.target_score, 200)
        self.assertEqual((state.money, state.hands, state.discard), (7, 4, 3))
        self.assertEqual((state.cards_in_hand[0].level, state.cards_in_hand[0].chips,
                          state.cards_in_hand[0].nipe), (14, 11, 0))
        self.assertEqual(len(state.deck), 42)
        self.assertTrue(all(card.level == 0 and card.chips == 0 for card in state.deck))
        self.assertNotIn("secret-run-seed", repr(state))
        self.assertNotIn("9001", repr(state))
        self.assertEqual(context["blind_name"], "Small Blind")
        self.assertEqual(context["blind_score"], 300)
        self.assertEqual(state.required_play_count, 0)

    def test_hidden_current_hand_card_is_rejected(self):
        api = game_state()
        api["hand"]["cards"][0]["state"]["hidden"] = True
        with self.assertRaisesRegex(InvalidState, "face down"):
            to_engine_state(api)

    def test_psychic_requires_exactly_five_cards(self):
        api = game_state()
        api["blinds"]["small"]["status"] = "DEFEATED"
        api["blinds"]["boss"]["status"] = "CURRENT"
        state, _ = to_engine_state(api)
        self.assertEqual(state.required_play_count, 5)
        slots = list(range(4))
        decision = {"action": {"type": "PLAY_CARDS", "targets": [
            {"slot": slot, "id": state.cards_in_hand[slot].id} for slot in slots]}}
        with self.assertRaisesRegex(InvalidState, "requires exactly 5"):
            translate_action(decision, state, {"item_slots": []})

    def test_hook_rejects_held_effects_its_random_discards_can_change(self):
        api = game_state()
        api["blinds"]["small"]["name"] = "The Hook"
        api["hand"]["cards"][0]["modifier"] = {"enhancement": "STEEL"}
        with self.assertRaisesRegex(InvalidState, "randomly remove held-card scoring effects"):
            to_engine_state(api)

    def test_action_translation_uses_documented_zero_based_hand_indices(self):
        state, context = to_engine_state(game_state())
        decision = {"action": {"type": "PLAY_CARDS", "targets": [
            {"slot": 0, "id": state.cards_in_hand[0].id},
            {"slot": 2, "id": state.cards_in_hand[2].id}]}}
        self.assertEqual(translate_action(decision, state, context),
                         ("play", {"cards": [0, 2]}))

    def test_api_snapshot_reaches_existing_c_decision_engine(self):
        state, context = to_engine_state(game_state())
        decision = drs.decide_blind(state)
        self.assertIn(decision["action"]["type"], ("PLAY_CARDS", "DISCARD_CARDS"))
        method, params = translate_action(decision, state, context)
        self.assertIn(method, ("play", "discard"))
        self.assertTrue(params["cards"])

    def test_consumable_translation_preserves_api_slot_when_catalog_filters_items(self):
        api = game_state()
        api["consumables"] = area([
            {"id": 21, "label": "The Fool"},
            {"id": 22, "label": "The Magician"},
        ], 2)
        state, context = to_engine_state(api)
        self.assertEqual(context["item_slots"], [0,1])
        self.assertEqual(state.items[0].effect,'ITEM_COPY_LAST')
        item = state.items[1]
        decision = {"action": {"type": "USE_CONSUMABLE", "slot": 1, "id": item.id,
                                "targets": [{"slot": 0, "id": state.cards_in_hand[0].id},
                                            {"slot": 1, "id": state.cards_in_hand[1].id}]}}
        self.assertEqual(translate_action(decision, state, context),
                         ("use", {"consumable": 1, "cards": [0, 1]}))

    def test_unknown_blind_and_unobservable_card_identity_fail_closed(self):
        api = game_state()
        api["blinds"]["small"]["name"] = "Unmapped Mod Blind"
        with self.assertRaisesRegex(InvalidState, "not mapped"):
            to_engine_state(api)
        api = game_state()
        api["hand"]["cards"][0]["value"]["rank"] = None
        with self.assertRaisesRegex(InvalidState, "no observable rank/suit"):
            to_engine_state(api)

    def test_invalid_c_action_is_rejected(self):
        state, context = to_engine_state(game_state())
        with self.assertRaisesRegex(InvalidState, "not enabled"):
            translate_action({"action": {"type": "SELL_JOKER", "targets": []}}, state, context)

    def test_invalid_json_rpc_responses_are_rejected(self):
        with self.assertRaises(InvalidResponse):
            validate_rpc_response({"jsonrpc": "2.0", "result": {}, "id": 8}, 7)
        with self.assertRaises(InvalidResponse):
            validate_rpc_response({"jsonrpc": "2.0", "id": 7}, 7)
        with self.assertRaises(APIError):
            validate_rpc_response({"jsonrpc": "2.0", "error": {
                "message": "bad card index", "data": {"name": "BAD_REQUEST"}}, "id": 7}, 7)

    def test_client_sends_json_rpc_post_with_translated_payload(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return b'{"jsonrpc":"2.0","result":{"state":"SELECTING_HAND"},"id":1}'

        with patch("pairplay.balatrobot.urlopen", return_value=Response()) as open_url:
            result = BalatroBotClient().call("play", {"cards": [0, 2]})
        request = open_url.call_args.args[0]
        self.assertEqual(request.full_url, "http://127.0.0.1:12346")
        self.assertEqual(request.method, "POST")
        self.assertEqual(request.get_header("Content-type"), "application/json")
        self.assertEqual(json.loads(request.data)["method"], "play")
        self.assertEqual(json.loads(request.data)["params"], {"cards": [0, 2]})
        self.assertEqual(result, {"state": "SELECTING_HAND"})

    def test_read_only_calls_omit_undocumented_empty_params(self):
        class Response:
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

            def read(self):
                return b'{"jsonrpc":"2.0","result":{"status":"ok"},"id":1}'

        with patch("pairplay.balatrobot.urlopen", return_value=Response()) as open_url:
            BalatroBotClient().call("health")
        payload = json.loads(open_url.call_args.args[0].data)
        self.assertNotIn("params", payload)

    def test_card_with_explicit_permanent_chip_bonus_is_converted(self):
        api = game_state()
        api["hand"]["cards"][0]["value"]["effect"] = "This card has +7 permanent chips"
        state, _ = to_engine_state(api)
        self.assertEqual(state.cards_in_hand[0].chips, 18)

    def test_api_joker_value_modifier_and_sale_value_are_converted(self):
        api = game_state()
        api["jokers"] = area([{
            "id": 17, "label": "Joker", "set": "JOKER",
            "value": {"effect": "+4 Mult"},
            "modifier": {"edition": "HOLO", "eternal": True},
            "cost": {"sell": 3, "buy": 0},
        }], 5)
        state, _ = to_engine_state(api)
        joker = state.jockers[0]
        self.assertEqual((joker.mult, joker.edit, joker.sell_value, joker.eternal),
                         (4, "EDIT_HOLOGRAPHIC", 3, True))

    def test_dynamic_joker_value_uses_api_description(self):
        api = game_state()
        api["jokers"] = area([{
            "id": 18, "label": "Spare Trousers", "set": "JOKER",
            "value": {"effect": "Currently +8 Mult. Gains +2 Mult if hand contains Two Pair."},
            "modifier": {}, "cost": {"sell": 4, "buy": 0},
        }], 5)
        state, _ = to_engine_state(api)
        self.assertEqual(state.jockers[0].mult, 8)
        self.assertEqual(state.jockers[0].amount, 2)

    def test_config_can_supply_missing_chip_total_without_overriding_live_counters(self):
        api = game_state()
        state, _ = to_engine_state(api, {"cards": {"1": {"chips": 18}}})
        self.assertEqual(state.cards_in_hand[0].chips, 18)
        with self.assertRaisesRegex(InvalidState, "cannot be overridden"):
            to_engine_state(api, {"state": {"money": 1000}})


if __name__ == "__main__":
    unittest.main()
