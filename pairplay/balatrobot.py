"""Small, fail-closed adapter for the BalatroBot JSON-RPC API.

Only current player-observable facts are converted to Derrisor's existing
GameState. In particular, the API's seed and ordered draw-pile identities are
never copied into the engine snapshot.
"""
from __future__ import annotations

import json
import re
import unicodedata
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

import derrisor as drs
from . import catalog


class AdapterError(RuntimeError):
    """A connection, API, or action boundary failed; execution must stop."""


class InvalidState(AdapterError):
    """The API snapshot is incomplete or outside the engine's supported scope."""


class InvalidResponse(AdapterError):
    """BalatroBot returned a malformed or incompatible JSON-RPC response."""


class APIError(AdapterError):
    """BalatroBot rejected an API request."""


def _int(value, field, *, minimum=None):
    if type(value) is not int or (minimum is not None and value < minimum):
        raise InvalidState(f"API field {field!r} must be an integer" +
                           (f" >= {minimum}" if minimum is not None else ""))
    return value


def _mapping(value, field):
    if not isinstance(value, dict):
        raise InvalidState(f"API field {field!r} must be an object")
    return value


def _sequence(value, field):
    if not isinstance(value, list):
        raise InvalidState(f"API field {field!r} must be an array")
    return value


def _normalized(value):
    if not isinstance(value, str):
        return ""
    plain = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "", plain.lower())


_HANDS = {
    "highcard": "HIGH_CARD",
    "pair": "PAIR",
    "twopair": "TWO_PAIR",
    "threeofakind": "THREE_OF_A_KIND",
    "straight": "STRAIGHT",
    "flush": "FLUSH",
    "fullhouse": "FULL_HOUSE",
    "fourofakind": "FOUR_OF_A_KIND",
    "straightflush": "STRAIGHT_FLUSH",
    "royalflush": "ROYAL_FLUSH",
    "fiveofakind": "FIVE_OF_A_KIND",
    "flushhouse": "FLUSH_HOUSE",
    "flushfive": "FLUSH_FIVE",
}
_CORE_HANDS = {"HIGH_CARD", "PAIR", "TWO_PAIR", "THREE_OF_A_KIND", "STRAIGHT",
               "FLUSH", "FULL_HOUSE", "FOUR_OF_A_KIND", "STRAIGHT_FLUSH"}
_RANKS = {"2": 2, "3": 3, "4": 4, "5": 5, "6": 6, "7": 7, "8": 8,
          "9": 9, "T": 10, "10": 10, "J": 11, "Q": 12, "K": 13, "A": 14}
_SUIT_INDEX = {"H": 0, "C": 1, "D": 2, "S": 3}
_ENCHANTS = {"BONUS": "ENCHANT_BONUS", "MULT": "ENCHANT_MULT", "WILD": "ENCHANT_WILD",
             "GLASS": "ENCHANT_GLASS", "STEEL": "ENCHANT_STEEL", "STONE": "ENCHANT_STONE",
             "GOLD": "ENCHANT_GOLD", "LUCKY": "ENCHANT_LUCKY"}
_EDITIONS = {"FOIL": "EDIT_FOIL", "HOLO": "EDIT_HOLOGRAPHIC",
             "HOLOGRAPHIC": "EDIT_HOLOGRAPHIC", "POLYCHROME": "EDIT_POLYCHROME"}
_SEALS = {"RED": "SEAL_RED", "GOLD": "SEAL_GOLD", "BLUE": "SEAL_BLUE", "PURPLE": "SEAL_PURPLE"}
_SUIT_BLINDS = {"theclub": 1, "thegoad": 3, "thewindow": 2, "thehead": 0}
_ORDINARY_BLINDS = {
    "smallblind", "bigblind", "thewall", "thewater", "theneedle", "themanacle",
    "violetvessel", "thepsychic", "thewheel", "thehook", "theplant",
    "pingopequeno", "pingogrande", "aparede", "aagua", "aagulha", "aalgema",
    "opsiquico", "ogancho",
}


def _current_blind(api_state):
    blinds = _mapping(api_state.get("blinds"), "blinds")
    current = [(_mapping(blind, f"blinds.{key}")) for key, blind in blinds.items()
               if isinstance(blind, dict) and blind.get("status") == "CURRENT"]
    if len(current) != 1:
        raise InvalidState(f"Expected exactly one CURRENT blind, got {len(current)}")
    blind = current[0]
    name = blind.get("name")
    if not isinstance(name, str) or not name.strip():
        raise InvalidState("Current blind name is missing")
    normalized_name = _normalized(name)
    if normalized_name not in _ORDINARY_BLINDS and normalized_name not in _SUIT_BLINDS:
        raise InvalidState(f"Blind rules are not mapped: {name!r}")
    score = _int(blind.get("score"), "blinds.current.score", minimum=0)
    return blind, normalized_name, score


def _area(api_state, field, *, cards=True):
    area = _mapping(api_state.get(field), field)
    count = _int(area.get("count"), f"{field}.count", minimum=0)
    limit = _int(area.get("limit"), f"{field}.limit", minimum=0)
    rows = _sequence(area.get("cards"), f"{field}.cards") if cards else None
    if cards and len(rows) != count:
        raise InvalidState(f"{field}.count={count} but {len(rows)} cards were supplied")
    if count > limit:
        raise InvalidState(f"{field}.count exceeds its reported limit")
    return area, count, limit, rows


def _card_from_api(row, slot, config, blind_name):
    row = _mapping(row, f"hand.cards[{slot}]")
    card_state = _mapping(row.get("state"), f"hand.cards[{slot}].state")
    hidden = card_state.get("hidden", False)
    if type(hidden) is not bool:
        raise InvalidState(f"hand.cards[{slot}].state.hidden must be boolean")
    if hidden:
        raise InvalidState(f"Hand card at slot {slot} is face down; its identity is hidden")

    value = _mapping(row.get("value"), f"hand.cards[{slot}].value")
    modifier = row.get("modifier") or {}
    modifier = _mapping(modifier, f"hand.cards[{slot}].modifier")
    effect_text = value.get("effect", "")
    if not isinstance(effect_text, str):
        raise InvalidState(f"hand.cards[{slot}].value.effect must be text")

    enhancement_name = str(modifier.get("enhancement") or "").upper()
    enhancement = _ENCHANTS.get(enhancement_name)
    if enhancement is None and enhancement_name not in ("", "BASE"):
        raise InvalidState(f"Unsupported hand-card enhancement at slot {slot}: {enhancement_name}")
    stone = enhancement == "ENCHANT_STONE"
    rank_token = value.get("rank")
    suit_token = value.get("suit")
    if stone:
        # The C classifier ignores Stone's rank and suit, but its ABI requires
        # a valid placeholder rank; UINT8_MAX is represented by nipe=255.
        rank = 2
        suit = 255
        base_chips = 0
    else:
        if rank_token not in _RANKS or suit_token not in _SUIT_INDEX:
            raise InvalidState(f"Hand card at slot {slot} has no observable rank/suit")
        rank = _RANKS[rank_token]
        suit = _SUIT_INDEX[suit_token]
        base_chips = 11 if rank == 14 else min(rank, 10)

    edition_name = str(modifier.get("edition") or "").upper()
    if edition_name == "NEGATIVE":
        raise InvalidState("NEGATIVE edition is not valid for a playing card")
    edition = _EDITIONS.get(edition_name, "EDIT_NONE")
    if edition_name and edition == "EDIT_NONE":
        raise InvalidState(f"Unsupported hand-card edition at slot {slot}: {edition_name}")
    seal_name = str(modifier.get("seal") or "").upper()
    seal = _SEALS.get(seal_name, "SEAL_NONE")
    if seal_name and seal == "SEAL_NONE":
        raise InvalidState(f"Unsupported hand-card seal at slot {slot}: {seal_name}")

    debuffed = card_state.get("debuff", False)
    if type(debuffed) is not bool:
        raise InvalidState(f"hand.cards[{slot}].state.debuff must be boolean")
    if not stone and not debuffed and blind_name in _SUIT_BLINDS:
        if suit == _SUIT_BLINDS[blind_name] or enhancement == "ENCHANT_WILD":
            debuffed = True
    if not stone and not debuffed and blind_name == "theplant" and rank in (11, 12, 13):
        debuffed = True

    card_id = row.get("id")
    if type(card_id) not in (int, str) or card_id == "":
        raise InvalidState(f"hand.cards[{slot}].id is missing or invalid")
    fields = dict(id=f"hand-{slot}-{card_id}", level=rank, chips=base_chips, nipe=suit,
                  enchant=enhancement or "ENCHANT_NONE", edit=edition, seal=seal,
                  royal=rank in (11, 12, 13), scored=False, debuffed=debuffed)

    # The public API does not expose a numeric perma_bonus field. If its
    # description explicitly states one, use that observable amount; otherwise
    # retain the existing positional override contract for manually known chips.
    permanent = re.search(r"(?:permanent(?:ly)?\s+(?:adds?|gains?)\s*\+?\s*(\d+)\s*chips?|"
                          r"this card has\s*\+?\s*(\d+)\s*permanent\s*chips?)",
                          effect_text, re.IGNORECASE)
    if permanent:
        fields["chips"] += int(next(group for group in permanent.groups() if group is not None))
    elif re.search(r"permanent", effect_text, re.IGNORECASE):
        override = (config.get("cards", {}) or {}).get(str(slot + 1), {})
        if "chips" not in override:
            raise InvalidState(f"Card at slot {slot} describes a permanent chip bonus, but its amount is not exposed; "
                               "API field needed: card.ability.perma_bonus")

    overrides = (config.get("cards", {}) or {}).get(str(slot + 1), {})
    if not isinstance(overrides, dict):
        raise InvalidState(f"config.cards[{slot + 1}] must be an object")
    allowed = {"level", "chips", "nipe", "enchant", "edit", "seal", "royal", "scored", "debuffed"}
    unknown = set(overrides) - allowed
    if unknown:
        raise InvalidState(f"Unsupported config.cards[{slot + 1}] fields: {sorted(unknown)}")
    fields.update(overrides)
    try:
        return drs.Card(**fields)
    except (TypeError, ValueError) as error:
        raise InvalidState(f"Invalid converted card at slot {slot}: {error}") from error


def _dynamic_value(name, effect_text, override):
    # These current values are fields in the in-game Joker ability, not a
    # strategic rule. Read the rendered current value when API text includes it;
    # accept an explicit existing config override if the API omits that detail.
    if name == "Spare Trousers":
        values = {float(x.replace(",", ".")) for x in re.findall(
            r"\bcurrent(?:ly)?\s*\+?\s*(\d+(?:[.,]\d+)?)\s*mult\b", effect_text, re.I)}
        field = "mult"
    elif name == "Popcorn":
        values = {float(x) for x in re.findall(r"\+\s*(\d+(?:\.\d+)?)\s*mult\b", effect_text, re.I)}
        field = "mult"
    elif name == "Ice Cream":
        values = {float(x) for x in re.findall(r"\+\s*(\d+(?:\.\d+)?)\s*chips\b", effect_text, re.I)}
        field = "amount"
    else:
        return None
    if len(values) == 1:
        return values.pop()
    if field in override and type(override[field]) in (int, float):
        return override[field]
    missing = {"Popcorn": "jokers.cards[].ability.mult",
               "Spare Trousers": "jokers.cards[].ability.mult",
               "Ice Cream": "jokers.cards[].ability.extra.chips"}[name]
    raise InvalidState(f"API description does not expose {name}'s current value; API field needed: {missing}; "
                       f"set config.jokers[{name!r}].{field} explicitly to continue")


def _joker_from_api(row, slot, count, money, config):
    row = _mapping(row, f"jokers.cards[{slot}]")
    name = row.get("label")
    if not isinstance(name, str) or name not in catalog.JOKERS:
        raise InvalidState(f"Joker label is missing or absent from human_data: {name!r}")
    overrides = config.get("jokers", {}) or {}
    if not isinstance(overrides, dict):
        raise InvalidState("config.jokers must be an object")
    override = overrides.get(name)
    joker = catalog.joker(name, f"joker-{slot}-{row.get('id')}", count=count,
                          money=money, override=override)
    value = _mapping(row.get("value"), f"jokers.cards[{slot}].value")
    effect_text = value.get("effect", "")
    if not isinstance(effect_text, str):
        raise InvalidState(f"jokers.cards[{slot}].value.effect must be text")
    dynamic = _dynamic_value(name, effect_text, override or {})
    if dynamic is not None:
        field = "amount" if name == "Ice Cream" else "mult"
        setattr(joker, field, dynamic)

    modifier = row.get("modifier") or {}
    modifier = _mapping(modifier, f"jokers.cards[{slot}].modifier")
    edition_name = str(modifier.get("edition") or "").upper()
    if edition_name == "NEGATIVE":
        # Negative contributes a slot; the API's area.limit already includes it.
        joker.edit = "EDIT_NONE"
    else:
        joker.edit = _EDITIONS.get(edition_name, "EDIT_NONE")
        if edition_name and joker.edit == "EDIT_NONE":
            raise InvalidState(f"Unsupported Joker edition: {edition_name}")
    eternal = modifier.get("eternal", False)
    if type(eternal) is not bool:
        raise InvalidState(f"jokers.cards[{slot}].modifier.eternal must be boolean")
    joker.eternal = eternal
    cost = _mapping(row.get("cost"), f"jokers.cards[{slot}].cost")
    joker.sell_value = _int(cost.get("sell"), f"jokers.cards[{slot}].cost.sell", minimum=0)
    return joker


def _validate_hook_scoring(cards, jokers):
    sensitive = [card.id for card in cards if not card.debuffed and
                 card.enchant in ("ENCHANT_STEEL", "ENCHANT_GOLD")]
    held_effects = {"JOCKER_HELD_LEVEL_MULT", "JOCKER_HELD_LEVEL_XMULT",
                    "JOCKER_HELD_RETRIGGER", "JOCKER_RAISED_FIST", "JOCKER_BLACKBOARD_XMULT"}
    sensitive.extend(joker.id for joker in jokers if joker.effect in held_effects)
    if sensitive:
        raise InvalidState("The Hook can randomly remove held-card scoring effects; "
                           "the current C snapshot cannot aggregate them exactly: " + ", ".join(sensitive))


def to_engine_state(api_state, config=None):
    """Convert one BalatroBot GameState to (GameState, action context).

    The context contains only current hand/consumable indices needed to translate
    the engine's action back to the API. Raw future-card and seed data are not
    retained.
    """
    config = config or {}
    api_state = _mapping(api_state, "gamestate result")
    if api_state.get("state") != "SELECTING_HAND":
        raise InvalidState(f"Engine snapshot requires SELECTING_HAND, got {api_state.get('state')!r}")

    blind, blind_name, blind_score = _current_blind(api_state)
    round_data = _mapping(api_state.get("round"), "round")
    current_chips = _int(round_data.get("chips"), "round.chips", minimum=0)
    money = _int(api_state.get("money"), "money")
    hands_left = _int(round_data.get("hands_left"), "round.hands_left", minimum=1)
    discards_left = _int(round_data.get("discards_left"), "round.discards_left", minimum=0)

    hand_area, hand_count, hand_limit, hand_rows = _area(api_state, "hand")
    jokers_area, joker_count, joker_limit, joker_rows = _area(api_state, "jokers")
    consumables_area, _, consumable_limit, consumable_rows = _area(api_state, "consumables")
    deck_area, deck_count, _, _ = _area(api_state, "cards", cards=False)

    cards = [_card_from_api(row, slot, config, blind_name)
             for slot, row in enumerate(hand_rows)]
    jokers = [_joker_from_api(row, slot, joker_count, money, config)
              for slot, row in enumerate(joker_rows)]
    if blind_name in ("thehook", "ogancho"):
        _validate_hook_scoring(cards, jokers)

    items, item_slots = [], []
    for slot, row in enumerate(consumable_rows):
        row = _mapping(row, f"consumables.cards[{slot}]")
        name = row.get("label")
        if not isinstance(name, str):
            raise InvalidState(f"Consumable label is missing at slot {slot}")
        try:
            item = catalog.item(name, f"item-{slot}-{name}")
        except ValueError as error:
            raise InvalidState(str(error)) from error
        if item is not None:
            items.append(item)
            item_slots.append(slot)

    hands_data = _mapping(api_state.get("hands"), "hands")
    poker_hands = {}
    for api_name, details in hands_data.items():
        hand = _HANDS.get(_normalized(api_name))
        if hand is None:
            raise InvalidState(f"Poker hand is not supported by the C engine: {api_name!r}")
        details = _mapping(details, f"hands.{api_name}")
        poker_hands[hand] = _int(details.get("level"), f"hands.{api_name}.level", minimum=1)
    missing = _CORE_HANDS - set(poker_hands)
    if missing:
        raise InvalidState(f"API omitted current poker-hand levels: {sorted(missing)}")
    poker_hands.setdefault("ROYAL_FLUSH", poker_hands["STRAIGHT_FLUSH"])

    state_config = config.get("state", {}) or {}
    if not isinstance(state_config, dict):
        raise InvalidState("config.state must be an object")
    unsupported = set(state_config) - {"lucky_money_denominator", "tarot_usage"}
    if unsupported:
        raise InvalidState("Live API values cannot be overridden in config.state: " +
                           ", ".join(sorted(unsupported)))
    required_play_count = 5 if blind_name in ("thepsychic", "opsiquico") else 0
    values = dict(target_score=max(0, blind_score - current_chips),
                  cards_in_hand=cards, money=money, hands=hands_left,
                  discard=discards_left, cards_in_hands_regular=hand_limit,
                  max_items=consumable_limit, tarot_usage=0, deck=[], jockers=jokers,
                  items=items, poker_hands=poker_hands, lucky_money_denominator=15,
                  required_play_count=required_play_count, max_jokers=joker_limit)
    values.update(state_config)
    if any(j.effect == "JOCKER_TAROT_MULT" for j in jokers):
        if "tarot_usage" not in state_config:
            raise InvalidState("BalatroBot does not expose the run-wide Tarot count for Fortune Teller; "
                               "set config.state.tarot_usage explicitly")
        values["tarot_usage"] = _int(values["tarot_usage"], "config.state.tarot_usage", minimum=0)

    # Preserve only the count of the remaining deck. The cards array can contain
    # ordered future identities; its contents and API seed are deliberately
    # discarded before the C boundary.
    values["deck"] = [drs.Card(f"deck-unknown-{i}", level=0, chips=0)
                      for i in range(deck_count)]
    try:
        state = drs.GameState(**values)
    except (TypeError, ValueError) as error:
        raise InvalidState(f"Could not build Derrisor GameState: {error}") from error
    context = {
        "item_slots": item_slots,
        "blind_name": blind.get("name"),
        "blind_score": blind_score,
        "current_chips": current_chips,
        "hand_ids": [card.id for card in cards],
        "item_ids": [item.id for item in items],
        "deck_count": deck_count,
        "round_num": _int(api_state.get("round_num"), "round_num", minimum=0),
    }
    return state, context


def translate_action(decision, state, context):
    """Translate one C decision to a documented BalatroBot operation."""
    if not isinstance(decision, dict) or not isinstance(decision.get("action"), dict):
        raise InvalidState("C returned no action object")
    action = decision["action"]
    kind = action.get("type")
    if kind not in ("PLAY_CARDS", "DISCARD_CARDS", "USE_CONSUMABLE", "USE_PLANET"):
        raise InvalidState(f"C action is not enabled in paired play: {kind!r}")

    targets = action.get("targets")
    if not isinstance(targets, list):
        raise InvalidState("C action targets must be an array")
    card_slots = []
    for target in targets:
        if not isinstance(target, dict) or type(target.get("slot")) is not int:
            raise InvalidState("C action contains an invalid card reference")
        slot = target["slot"]
        if not 0 <= slot < len(state.cards_in_hand) or target.get("id") != state.cards_in_hand[slot].id:
            raise InvalidState("C action references a stale or invalid hand card")
        card_slots.append(slot)
    if len(card_slots) != len(set(card_slots)):
        raise InvalidState("C action repeats a hand-card index")

    if kind in ("PLAY_CARDS", "DISCARD_CARDS"):
        if not card_slots or (kind == "PLAY_CARDS" and len(card_slots) > 5) or len(card_slots) > 5:
            raise InvalidState(f"Invalid number of cards for {kind}: {len(card_slots)}")
        if kind == "PLAY_CARDS" and state.required_play_count and len(card_slots) != state.required_play_count:
            raise InvalidState(f"Current blind requires exactly {state.required_play_count} played cards")
        if kind == "DISCARD_CARDS" and state.discard <= 0:
            raise InvalidState("C selected discard but no discard charges remain")
        return ("play" if kind == "PLAY_CARDS" else "discard", {"cards": card_slots})

    item_slot = action.get("slot")
    if type(item_slot) is not int or not 0 <= item_slot < len(state.items):
        raise InvalidState("C action references an invalid consumable slot")
    if action.get("id") != state.items[item_slot].id:
        raise InvalidState("C action references a stale consumable id")
    item_slots = context.get("item_slots")
    if not isinstance(item_slots, list) or len(item_slots) != len(state.items):
        raise InvalidState("Consumable/API slot mapping is incomplete")
    api_item_slot = item_slots[item_slot]
    params = {"consumable": api_item_slot}
    if card_slots:
        params["cards"] = card_slots
    return "use", params


def validate_rpc_response(response, request_id):
    if not isinstance(response, dict) or response.get("jsonrpc") != "2.0" or response.get("id") != request_id:
        raise InvalidResponse("Invalid JSON-RPC envelope or mismatched request id")
    if "error" in response:
        error = response["error"]
        if not isinstance(error, dict) or not isinstance(error.get("message"), str):
            raise InvalidResponse("BalatroBot returned a malformed error response")
        details = error.get("data")
        name = details.get("name") if isinstance(details, dict) else "API_ERROR"
        raise APIError(f"BalatroBot {name}: {error['message']}")
    if "result" not in response:
        raise InvalidResponse("BalatroBot response has no result")
    return response["result"]


class BalatroBotClient:
    def __init__(self, endpoint="http://127.0.0.1:12346", timeout=10):
        if not isinstance(endpoint, str) or not endpoint.startswith(("http://", "https://")):
            raise ValueError("BalatroBot endpoint must be an http(s) URL")
        self.endpoint = endpoint
        self.timeout = timeout
        self._request_id = 0

    def call(self, method, params=None):
        self._request_id += 1
        request_id = self._request_id
        payload = {"jsonrpc": "2.0", "method": method, "id": request_id}
        if params is not None:
            payload["params"] = params
        body = json.dumps(payload).encode("utf-8")
        request = Request(self.endpoint, data=body, headers={"Content-Type": "application/json"},
                          method="POST")
        try:
            with urlopen(request, timeout=self.timeout) as response:
                raw = response.read()
        except HTTPError as error:
            raise APIError(f"BalatroBot HTTP {error.code}") from error
        except (URLError, TimeoutError, OSError) as error:
            raise AdapterError(f"Cannot connect to BalatroBot at {self.endpoint}: {error}") from error
        try:
            decoded = json.loads(raw)
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise InvalidResponse("BalatroBot response is not valid JSON") from error
        return validate_rpc_response(decoded, request_id)

    def health(self):
        result = self.call("health")
        if not isinstance(result, dict) or result.get("status") != "ok":
            raise InvalidResponse("BalatroBot health response is not {status: 'ok'}")
        return result

    def gamestate(self):
        result = self.call("gamestate")
        if not isinstance(result, dict) or not isinstance(result.get("state"), str):
            raise InvalidResponse("BalatroBot gamestate result has no state field")
        return result
