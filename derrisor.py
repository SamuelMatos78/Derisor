"""Describe a current snapshot and ask the actual C engine for one action.

This module marshals data only. Rules, inference, statistics and selection run
in libderrisor; each call builds and frees an independent C snapshot.
"""
from __future__ import annotations

import ctypes as C
from contextlib import contextmanager
from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path


@dataclass
class Card:
    id: str
    level: int
    chips: int
    nipe: int = 255
    enchant: str = "ENCHANT_NONE"
    edit: str = "EDIT_NONE"
    seal: str = "SEAL_NONE"
    royal: bool = False
    scored: bool = False
    debuffed: bool = False


@dataclass
class Jocker:
    id: str
    effect: str = "JOCKER_NONE"
    sell_value: int = 0
    mult: float = 0
    amount: float = 0
    money_step: int = 0
    level: int = 0
    hand: str = "HIGH_CARD"
    xmult: float = 0
    edit: str = "EDIT_NONE"
    eternal: bool = False
    target: str = "TARGET_MULT"
    chips: float = 0
    rank_mask: int = 0


@dataclass
class Item:
    id: str
    effect: str = "ITEM_LUCKY_TWO"
    hand: str = "HIGH_CARD"
    sell_value: int = 0
    eternal: bool = False
    copies_tarot_generator: bool = False


@dataclass
class Hidden:
    slot: int
    sort_mode: str = "SORT_LEVEL"
    possible: list[Card] = field(default_factory=list)


@dataclass
class PublicIdentity:
    card: Card
    count: int = 1
    front_level: int = 0
    front_nipe: int = 255


@dataclass
class SortOrigin:
    slot: int
    level: int
    nipe: int


@dataclass
class HiddenBelief:
    pool: list[PublicIdentity]
    sort_mode: str = "none"
    face_only: bool = False
    samples: int = 128
    max_attempts: int = 1000000
    max_evaluations: int = 1000000
    exact_limit: int = 1024
    seed: int = 0
    visible_origins: list[SortOrigin] = field(default_factory=list)


@dataclass
class GameState:
    target_score: float
    cards_in_hand: list[Card]
    money: int = 0
    hands: int = 1
    discard: int = 0
    cards_in_hands_regular: int = 8
    max_items: int = 2
    tarot_usage: int = 0
    deck: list[Card] = field(default_factory=list)
    jockers: list[Jocker] = field(default_factory=list)
    items: list[Item] = field(default_factory=list)
    usage_cards: list[Item] = field(default_factory=list)
    poker_hands: dict[str, int] = field(default_factory=dict)
    lucky_money_denominator: int = 20
    hidden: list[Hidden] = field(default_factory=list)
    required_play_count: int = 0
    max_jokers: int = 5
    forbidden_hands: list[str] = field(default_factory=list)
    belief: HiddenBelief | None = None
    joker_sale_clears_debuff: bool = False
    hand_type_commitment: bool = False
    halve_hand_base: bool = False
    required_card_slots: list[int] = field(default_factory=list)
    random_held_discard_count: int = 0
    replacement_draw_count: int = 0
    played_card_cost: int = 0
    expose_activation_counts: bool = False
    forbid_repeat_hand_types: bool = False


class Error(RuntimeError):
    """The C interface rejected a snapshot or could not evaluate its action."""


_library = None


def _lib():
    global _library
    if _library is None:
        path = os.environ.get("DERRISOR_LIBRARY")
        if path is None:
            path = str(Path(__file__).resolve().parent / ".build" / "libderrisor.so")
        lib = C.CDLL(path)
        ptr, integer, number, string = C.c_void_p, C.c_int, C.c_double, C.c_char_p
        signatures = {
            "drs_version": ([], integer),
            "drs_symbol": ([string], integer),
            "drs_new": ([integer] * 6 + [number], ptr),
            "drs_free": ([ptr], None),
            "drs_activation_diagnostics": ([ptr, integer], integer),
            "drs_hand_base_value": ([integer, integer], number),
            "drs_required_card": ([ptr, integer], integer),
            "drs_item_copy_generator": ([ptr, integer, integer], integer),
            "drs_random_held_discard": ([ptr, integer], integer),
            "drs_played_card_cost": ([ptr, integer], integer),
            "drs_required_play_count": ([ptr, integer], integer),
            "drs_forbidden_hand_types": ([ptr, integer], integer),
            "drs_lucky_money_denominator": ([ptr, integer], integer),
            "drs_max_jokers": ([ptr, integer], integer),
            "drs_error": ([ptr], string),
            "drs_card": ([ptr, integer, string] + [integer] * 9, integer),
            "drs_jocker": ([ptr, string, integer, integer, number, number,
                            integer, integer, integer, number, integer, integer,
                            integer], integer),
            "drs_jocker_extra": ([ptr, integer, number, integer], integer),
            "drs_item": ([ptr, integer, string] + [integer] * 4, integer),
            "drs_hand_level": ([ptr, integer, integer], integer),
            "drs_available_hand_types": ([ptr], integer),
            "drs_possible": ([ptr] + [integer] * 5, integer),
            "drs_decide": ([ptr, integer], string),
            "drs_decide_blind": ([ptr, integer, integer], string),
            "drs_evaluate": ([ptr, C.POINTER(integer)] + [integer] * 8, string),
            "drs_deck_chance": ([ptr, integer, integer, integer], number),
        }
        for name, (arguments, result) in signatures.items():
            function = getattr(lib, name)
            function.argtypes = arguments
            function.restype = result
        optional = {
            "drs_item_targets": ([ptr, integer], string),
            "drs_hand_type_commitment": ([ptr,integer],integer),
            "drs_forbid_repeat_hand_types": ([ptr,integer],integer),
            "drs_halve_hand_base": ([ptr,integer],integer),
            "drs_joker_sale_clears_debuff": ([ptr,integer],integer),
            "drs_replacement_draw_count": ([ptr,integer],integer),
            "drs_public_card": ([ptr] + [integer]*11, integer),
            "drs_hand_origin": ([ptr] + [integer]*3, integer),
            "drs_belief_config": ([ptr] + [integer]*7, integer),
            "drs_decide_hidden": ([ptr, integer], string),
        }
        for name, (arguments, result) in optional.items():
            if hasattr(lib, name):
                function=getattr(lib,name);function.argtypes=arguments;function.restype=result
        if lib.drs_version() != 1:
            raise Error("Unsupported Derrisor interface version; expected version 1")
        _library = lib
    return _library


def _int(value, name):
    if type(value) is not int:
        raise TypeError(f"{name} must be an integer, not a boolean or float")
    if not -(2**31) <= value < 2**31:
        raise ValueError(f"{name} does not fit the C int interface")
    return value


def _bool(value, name):
    if type(value) is not bool:
        raise TypeError(f"{name} must be a boolean")
    return int(value)


def _number(value, name):
    if type(value) not in (int, float):
        raise TypeError(f"{name} must be a finite number")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError(f"{name} does not fit a C double") from error
    if not math.isfinite(result):
        raise ValueError(f"{name} must be finite")
    return result


def _text(value, name):
    if not isinstance(value, str):
        raise TypeError(f"{name} must be a string")
    if "\0" in value:
        raise ValueError(f"{name} contains a NUL byte")
    return value.encode("utf-8")


def _symbol(value, prefix=None):
    encoded = _text(value, "enum name")
    if prefix is not None and not value.startswith(prefix):
        raise ValueError(f"Expected a {prefix} C symbol, got {value}")
    result = _lib().drs_symbol(encoded)
    if result < 0:
        raise ValueError(f"Unknown C symbol: {value}")
    return result


def _hand_symbol(value):
    _text(value, "hand name")
    # PokerType names have no namespace prefix. Reject the other exported
    # enum namespaces instead of duplicating PokerType numbers or names.
    if value.startswith(("ENCHANT_", "EDIT_", "SEAL_", "JOCKER_", "ITEM_",
                         "TARGET_", "SORT_", "DRS_")):
        raise ValueError(f"Expected a PokerType C symbol, got {value}")
    return _symbol(value)


def _rows(value, expected, name):
    if not isinstance(value, (list, tuple)):
        raise TypeError(f"{name} must be a list or tuple")
    for row in value:
        if not isinstance(row, expected):
            raise TypeError(f"Every {name} entry must be {expected.__name__}")
    return value


def _error(handle):
    message = _lib().drs_error(handle)
    return Error(message.decode("utf-8") if message else "C rejected the snapshot/action")


def _check(handle, success):
    if not success:
        raise _error(handle)


@contextmanager
def _snapshot(state):
    if not isinstance(state, GameState):
        raise TypeError("state must be GameState")
    lib = _lib()
    handle = lib.drs_new(
        _int(state.money, "money"), _int(state.hands, "hands"),
        _int(state.discard, "discard"),
        _int(state.cards_in_hands_regular, "cards_in_hands_regular"),
        _int(state.max_items, "max_items"), _int(state.tarot_usage, "tarot_usage"),
        _number(state.target_score, "target_score"),
    )
    if not handle:
        raise _error(None)
    try:
        repeated=_bool(state.forbid_repeat_hand_types,"forbid_repeat_hand_types")
        if repeated:
            if not hasattr(lib,"drs_forbid_repeat_hand_types"):raise Error("Rebuild C for The Eye rule")
            _check(handle,lib.drs_forbid_repeat_hand_types(handle,repeated))
        if state.hand_type_commitment:
            if not hasattr(lib,"drs_hand_type_commitment"):raise Error("Rebuild C for hand-type commitment")
            _check(handle,lib.drs_hand_type_commitment(handle,_bool(state.hand_type_commitment,"hand_type_commitment")))
        halved=_bool(state.halve_hand_base,'halve_hand_base')
        if halved:
            if not hasattr(lib,'drs_halve_hand_base'):raise Error('Rebuild C for The Flint base-hand rule')
            _check(handle,lib.drs_halve_hand_base(handle,halved))
        clears=_bool(state.joker_sale_clears_debuff,'joker_sale_clears_debuff')
        if clears:
            if not hasattr(lib,'drs_joker_sale_clears_debuff'):raise Error('Rebuild C for the Joker-sale debuff rule')
            _check(handle,lib.drs_joker_sale_clears_debuff(handle,clears))
        if state.expose_activation_counts:
            _check(handle,lib.drs_activation_diagnostics(handle,_bool(state.expose_activation_counts,"expose_activation_counts")))
        if state.random_held_discard_count:
            _check(handle,lib.drs_random_held_discard(handle,_int(state.random_held_discard_count,"random_held_discard_count")))
        if state.replacement_draw_count:
            if not hasattr(lib,"drs_replacement_draw_count"):
                raise Error("Rebuild C for The Serpent fixed replacement rule")
            _check(handle,lib.drs_replacement_draw_count(handle,_int(state.replacement_draw_count,"replacement_draw_count")))
        for slot in state.required_card_slots:
            _check(handle, lib.drs_required_card(handle, _int(slot,"required_card_slot")))
        _check(handle, lib.drs_played_card_cost(handle, _int(state.played_card_cost,"played_card_cost")))
        _check(handle, lib.drs_required_play_count(handle, _int(state.required_play_count, "required_play_count")))
        if not isinstance(state.forbidden_hands, (list, tuple)):
            raise TypeError("forbidden_hands must be a list of PokerType names")
        mask = 0
        for hand in state.forbidden_hands:
            symbol = _hand_symbol(hand)
            if not 0 <= symbol < _lib().drs_symbol(b"POKER_TYPE_COUNT"):
                raise ValueError("forbidden_hands contains an invalid PokerType")
            mask |= 1 << symbol
        _check(handle, lib.drs_forbidden_hand_types(handle, mask))
        _check(handle, lib.drs_lucky_money_denominator(handle, _int(state.lucky_money_denominator, "lucky_money_denominator")))
        _check(handle, lib.drs_max_jokers(handle, _int(state.max_jokers, "max_jokers")))
        for name, symbol in (("cards_in_hand", "DRS_HAND"), ("deck", "DRS_DECK")):
            for card in _rows(getattr(state, name), Card, name):
                _check(handle, lib.drs_card(
                    handle, _symbol(symbol), _text(card.id, "card.id"),
                    _int(card.level, "card.level"), _int(card.chips, "card.chips"),
                    _symbol(card.enchant, "ENCHANT_"), _symbol(card.edit, "EDIT_"), _symbol(card.seal, "SEAL_"),
                    _int(card.nipe, "card.nipe"), _bool(card.royal, "card.royal"),
                    _bool(card.scored, "card.scored"), _bool(card.debuffed, "card.debuffed"),
                ))
        for index, jocker in enumerate(_rows(state.jockers, Jocker, "jockers")):
            _check(handle, lib.drs_jocker(
                handle, _text(jocker.id, "jocker.id"), _symbol(jocker.effect, "JOCKER_"),
                _int(jocker.sell_value, "jocker.sell_value"),
                _number(jocker.mult, "jocker.mult"), _number(jocker.amount, "jocker.amount"),
                _int(jocker.money_step, "jocker.money_step"), _int(jocker.level, "jocker.level"),
                _hand_symbol(jocker.hand), _number(jocker.xmult, "jocker.xmult"),
                _symbol(jocker.edit, "EDIT_"), _bool(jocker.eternal, "jocker.eternal"),
                _symbol(jocker.target, "TARGET_"),
            ))
            _check(handle, lib.drs_jocker_extra(
                handle, index, _number(jocker.chips, "jocker.chips"),
                _int(jocker.rank_mask, "jocker.rank_mask"),
            ))
        for used, name in ((0, "items"), (1, "usage_cards")):
            for item_index,item in enumerate(_rows(getattr(state, name), Item, name)):
                _check(handle, lib.drs_item(
                    handle, used, _text(item.id, "item.id"), _symbol(item.effect, "ITEM_"),
                    _hand_symbol(item.hand), _int(item.sell_value, "item.sell_value"),
                    _bool(item.eternal, "item.eternal"),
                ))
                if not used and item.copies_tarot_generator:_check(handle,lib.drs_item_copy_generator(handle,item_index,_bool(item.copies_tarot_generator,'copies_tarot_generator')))
        if not isinstance(state.poker_hands, dict):
            raise TypeError("poker_hands must map C hand names to current levels")
        for hand, level in state.poker_hands.items():
            _check(handle, lib.drs_hand_level(handle, _hand_symbol(hand), _int(level, "hand.level")))
        for hidden in _rows(state.hidden, Hidden, "hidden"):
            possible = _rows(hidden.possible, Card, "hidden.possible")
            if not possible:
                raise ValueError("hidden.possible must contain observed feasible identities")
            for card in possible:
                _check(handle, lib.drs_possible(
                    handle, _int(hidden.slot, "hidden.slot"), _symbol(hidden.sort_mode, "SORT_"),
                    _int(card.level, "possible.level"), _int(card.chips, "possible.chips"),
                    _int(card.nipe, "possible.nipe"),
                ))
        if state.belief is not None:
            belief=state.belief
            if not isinstance(belief,HiddenBelief):raise TypeError("belief must be HiddenBelief")
            if state.hidden:raise ValueError("Certain inferences and hidden distributions are mutually exclusive")
            if not hasattr(lib,"drs_decide_hidden"):raise Error("Hidden-card API unavailable; rebuild with make")
            modes={"none":0,"rank":1,"suit":2}
            if belief.sort_mode not in modes:raise ValueError("Invalid verified hand ordering")
            _check(handle,lib.drs_belief_config(handle,
                _int(belief.samples,"samples"),_int(belief.max_attempts,"max_attempts"),
                _int(belief.max_evaluations,"max_evaluations"),_int(belief.exact_limit,"exact_limit"),
                _int(belief.seed,"synthetic seed"),modes[belief.sort_mode],_bool(belief.face_only,"face_only")))
            for row in _rows(belief.pool,PublicIdentity,"public identity pool"):
                card=row.card
                if not isinstance(card,Card):raise TypeError("public identity must contain a Card")
                _check(handle,lib.drs_public_card(handle,_int(row.count,"count"),
                    _int(card.level,"level"),_int(card.chips,"chips"),_symbol(card.enchant,"ENCHANT_"),
                    _symbol(card.edit,"EDIT_"),_symbol(card.seal,"SEAL_"),_int(card.nipe,"nipe"),
                    _bool(card.royal,"royal"),_bool(card.debuffed,"debuffed"),
                    _int(row.front_level or card.level,"front_level"),
                    _int(row.front_nipe if row.front_level else card.nipe,"front_nipe")))
            for row in _rows(belief.visible_origins,SortOrigin,"visible sort origins"):
                _check(handle,lib.drs_hand_origin(handle,_int(row.slot,"origin slot"),
                    _int(row.level,"origin rank"),_int(row.nipe,"origin suit")))
        yield handle
    finally:
        lib.drs_free(handle)


def _result(handle, payload):
    if payload is None:
        raise _error(handle)
    result = json.loads(payload)
    if not isinstance(result, dict) or result.get("protocol_version") != 1:
        raise Error("Invalid decision envelope from C")
    return result


def decide(state: GameState, fewest_cards: bool = False) -> dict:
    """Ask C for the next immediate action; do not execute or predict a state."""
    fewest = _bool(fewest_cards, "fewest_cards")
    with _snapshot(state) as handle:
        return _result(handle, _lib().drs_decide(handle, fewest))


def item_targets(state: GameState, item: int = 0) -> dict:
    """Native mandatory-use projection for a revealed pack, without executing."""
    if type(item) is not int or not 0 <= item < len(state.items):
        raise ValueError("invalid item index")
    lib = _lib()
    if not hasattr(lib, "drs_item_targets"):
        raise Error("Native pack targeting unavailable; rebuild with make")
    with _snapshot(state) as handle:
        return _result(handle, lib.drs_item_targets(handle, item))


def evaluate(state: GameState, selected: list[int], *, item: int = -1,
             lucky_first: int = -1, lucky_second: int = -1, sell: int = -1,
             sell_item: int = -1, swap_first: int = -1, swap_second: int = -1) -> dict:
    """Audit a supplied current action with the same C evaluator used by decide."""
    if not isinstance(selected, (list, tuple)):
        raise TypeError("selected must be a list or tuple of slots")
    slots = [_int(slot, "selected slot") for slot in selected]
    arguments = [_int(value, name) for name, value in (
        ("item", item), ("lucky_first", lucky_first), ("lucky_second", lucky_second),
        ("sell", sell), ("sell_item", sell_item), ("swap_first", swap_first),
        ("swap_second", swap_second),
    )]
    array = (C.c_int * len(slots))(*slots)
    with _snapshot(state) as handle:
        return _result(handle, _lib().drs_evaluate(handle, array, len(slots), *arguments))


def deck_chance(state: GameState, draws: int, level: int = 0, nipe: int = -1) -> float:
    """Read C's aggregate remaining-deck probability without enumerating draws."""
    values = [_int(value, name) for name, value in
              (("draws", draws), ("level", level), ("nipe", nipe))]
    with _snapshot(state) as handle:
        result = _lib().drs_deck_chance(handle, *values)
        if not math.isfinite(result):
            raise _error(handle)
        return result


def decide_blind(state: GameState, *, fewest_cards: bool = False, allow_discard: bool = True) -> dict:
    """Native play, guarded discards/swaps, and observed Leaf-clearing sales."""
    fewest = _bool(fewest_cards, "fewest_cards")
    discard = _bool(allow_discard, "allow_discard")
    with _snapshot(state) as handle:
        result=_result(handle, _lib().drs_decide_blind(handle, fewest, discard))
    if result.get('decision_context',{}).get('discard_reason') in ('restore_locked_rank_type_from_public_pool','restore_locked_flush_suit_from_public_pool'):
        result['evaluation_scope']='legal_type_recovery_probability'
        result['win_probability_scope']='not_estimated_for_type_recovery'
        result['decision_context']['type_recovery_probability']=result.get('discard_rank_completion_probability')
        result['decision_context']['redraw_model']='rank_occupancy_hypergeometric'
        result['discard_rank_completion_probability']=None
        result['discard_rank_completion_probability_remaining']=None
        result['evaluation']['hand']='Unresolved';result['evaluation']['hand_id']=None
        if result['decision_context'].get('discard_reason')=='restore_locked_flush_suit_from_public_pool':
            result['evaluation_scope']='necessary_suit_completion_probability'
            result['decision_context']['suit_completion_probability']=result['decision_context'].pop('type_recovery_probability')
            result['decision_context']['redraw_model']='suit_occupancy_hypergeometric_necessary_condition'
        for key in ('minimum_score','maximum_score','expected_score','expected_awarded_score','win_probability','chips','mult'):
            result['evaluation'][key]=None
    return result


def available_hand_types(state: GameState) -> list[str]:
    """Exact classified types obtainable from any 1..5 held-card subset, in C.

    Formation only: no draw probability or score is implied by this query.
    """
    names = ("HIGH_CARD", "PAIR", "TWO_PAIR", "THREE_OF_A_KIND", "STRAIGHT",
             "FLUSH", "FULL_HOUSE", "FOUR_OF_A_KIND", "STRAIGHT_FLUSH",
             "ROYAL_FLUSH", "FIVE_OF_A_KIND", "FLUSH_HOUSE", "FLUSH_FIVE")
    with _snapshot(state) as handle:
        mask = _lib().drs_available_hand_types(handle)
        if mask < 0:
            raise _error(handle)
        return [name for name in names if mask & (1 << _hand_symbol(name))]


def decide_hidden(state: GameState, *, fewest_cards: bool = False) -> dict:
    """C selects ONE fixed action over a public model of the current backs.

    This does not observe real hidden cards or average world-local actions.
    Sample extrema are not presented as guaranteed score bounds.
    """
    if not isinstance(state,GameState) or state.belief is None:
        raise TypeError("decide_hidden requires a GameState with a HiddenBelief")
    fewest=_bool(fewest_cards,"fewest_cards")
    with _snapshot(state) as handle:
        result=_result(handle,_lib().drs_decide_hidden(handle,fewest))
    report=result["uncertainty"];stats=result["evaluation"]
    result["evaluation_scope"]="current_action_under_public_hidden_distribution"
    result["win_probability_scope"]="conditional_current_play; estimated unless enumeration is exact"
    if not report["exact_over_public_model"]:stats["maximum_score"]=None
    if len(report["hand_probabilities"])!=1:
        stats["hand"]="Unresolved";stats["hand_id"]=None
    for key in ("held_queens","scored_processings","lucky_processings","random_mult_processings","required_hits"):
        stats[key]=None
    stats["score_components_scope"]="means over current hidden hypotheses; chips times mult is not expected score"
    return result


def hand_base_value(hand: str, level: int = 1) -> float:
    value=_lib().drs_hand_base_value(_hand_symbol(hand),_int(level,"hand level"))
    if not math.isfinite(value):raise ValueError("invalid hand base query")
    return value


def redraw_distribution(state: GameState, discarded: list[int], *, class_limit: int = 4096) -> dict:
    """Exact conditional native-response law from state.deck, without replacement.

    Type masses describe the chosen post-draw play, hence are exclusive. This
    is one redraw, not a full-blind win probability. Unknown identities and
    unsupported constraints raise Error instead of assuming a vanilla deck.
    """
    slots=[_int(i,'discard slot') for i in discarded]
    if not slots or len(slots)>5 or len(set(slots))!=len(slots) or any(i<0 or i>=len(state.cards_in_hand) for i in slots):
        raise ValueError('discard needs 1..5 distinct held slots')
    limit=_int(class_limit,'class limit')
    if limit<1:raise ValueError('class limit must be positive')
    lib=_lib();fn=lib.drs_redraw_law
    fn.argtypes=[C.c_void_p,C.c_uint64,C.c_int,C.POINTER(C.c_double)];fn.restype=C.c_int
    output=(C.c_double*31)()
    with _snapshot(state) as handle:
        if not fn(handle,sum(1<<i for i in slots),limit,output):raise Error(_error(handle))
    names=('High Card','Pair','Two Pair','Three of a Kind','Straight','Flush','Full House',
           'Four of a Kind','Straight Flush','Royal Flush','Five of a Kind','Flush House','Flush Five')
    return dict(expected_capped_score=output[0],closure_probability=output[1],pace_probability=output[2],
                no_legal_play_probability=output[3],class_outcomes=int(output[4]),
                hand_probabilities=dict(zip(names,output[5:18])),
                availability=dict(zip(names,output[18:])),exact=True)
