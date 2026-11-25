"""Temporary local Eye history and C legality constraint; API stays unchanged."""
import copy
import json
import os
from pathlib import Path
import time

import derrisor as drs
from .balatrobot import InvalidState
from .native_bridge import converter, runtime

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_HISTORY = ROOT / ".build/pairplay-hand-history.json"


def active(snapshot):
    blind = snapshot.get("state", {}).get("blind", {})
    return isinstance(blind, dict) and blind.get("name") == "The Eye" and not blind.get("disabled")


def canonical(name):
    return "Straight Flush" if name == "Royal Flush" else name


class EyeHistory:
    def __init__(self, path, endpoint):
        self.path = Path(path)
        self.endpoint = endpoint.rstrip("/")
        try:
            self.data = json.loads(self.path.read_text()) if self.path.exists() else None
        except (OSError, json.JSONDecodeError) as error:
            raise InvalidState(f"Cannot read Eye history {self.path}: {error}") from error
        if self.data is not None and (not isinstance(self.data, dict) or self.data.get("schema_version") != 1):
            raise InvalidState(f"Invalid Eye history file: {self.path}")

    def _save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(self.path.suffix + ".tmp")
            temporary.write_text(json.dumps(self.data, ensure_ascii=False, indent=2) + "\n")
            os.replace(temporary, self.path)
        except OSError as error:
            raise InvalidState(f"Cannot save Eye history {self.path}: {error}") from error

    def observe(self, snapshot):
        state = snapshot["state"]
        count = state.get("hands_played")
        if type(count) is not int or count < 0:
            raise InvalidState("The Eye requires a valid public hands_played counter")
        context = [self.endpoint, snapshot.get("session_id"), state.get("ante"), "The Eye"]
        if not isinstance(context[1], str) or type(context[2]) is not int:
            raise InvalidState("The Eye requires the current API session and ante")
        # The boss reward advances the ante before the last acknowledged play
        # is necessarily polled. Finalize it under the original blind scope.
        previous = (self.data or {}).get("context")
        if (state.get("phase") in ("ROUND_EVAL", "SHOP") and (self.data or {}).get("pending")
                and isinstance(previous, list) and len(previous) == 4
                and previous[:2] == context[:2] and type(previous[2]) is int
                and context[2] in (previous[2], previous[2] + 1)):
            context = previous
        hand_ids = sorted(row["id"] for row in state.get("hand", []))
        if (self.data is None or self.data.get("context") != context or
                (count == 0 and (self.data.get("confirmed_count", 0) > 0 or
                                self.data.get("initial_hand_ids") != hand_ids))):
            if count:
                raise InvalidState("The Eye history is missing for hands already played; cannot reconstruct it safely")
            self.data = {"schema_version": 1, "context": context, "confirmed_count": 0,
                         "initial_hand_ids": hand_ids, "hands": [], "pending": None}
            self._save()
        data = self.data
        if (type(data.get("confirmed_count")) is not int or not isinstance(data.get("hands"), list)
                or len(data["hands"]) != data["confirmed_count"]
                or any(not isinstance(name, str) for name in data["hands"])):
            raise InvalidState("The Eye history is incomplete or incompatible")
        pending = data.get("pending")
        if pending is not None:
            if (not isinstance(pending, dict) or not isinstance(pending.get("hand"), str)
                    or type(pending.get("acknowledged")) is not bool
                    or type(pending.get("created")) not in (int, float)):
                raise InvalidState("The Eye pending play is invalid")
            if count == data["confirmed_count"] + 1:
                if not pending["acknowledged"]:
                    raise InvalidState("The Eye play outcome is ambiguous: no API acknowledgement was recorded")
                score = state.get("hand_score") or {}
                if not isinstance(score, dict):
                    raise InvalidState("The Eye observed hand score is invalid")
                actual = score.get("name")
                if actual and canonical(actual) != pending["hand"]:
                    raise InvalidState("The Eye observed hand differs from the C decision; history not guessed")
                data["hands"].append(pending["hand"])
                data["confirmed_count"] = count
                data["pending"] = None
                self._save()
            elif count == data["confirmed_count"]:
                if not pending["acknowledged"]:
                    raise InvalidState("The Eye has an unacknowledged pending play; inspect the history before resuming")
                if time.time() - pending["created"] > 30 and not state.get("busy"):
                    raise InvalidState("The Eye acknowledged play did not advance hands_played")
                return False
        if count != data["confirmed_count"]:
            raise InvalidState("The Eye hands_played changed outside the recorded actions; history not guessed")
        return True

    @property
    def hands(self):
        return list(dict.fromkeys(self.data["hands"]))

    def prepare(self, decision):
        name = canonical(decision["evaluation"]["hand"])
        if name in self.hands:
            raise InvalidState("The Eye: C selected a previously played hand")
        self.data["pending"] = {"hand": name, "acknowledged": False, "created": time.time()}
        self._save()

    def acknowledge(self):
        self.data["pending"]["acknowledged"] = True
        self._save()

    def cancel_rejected(self):
        self.data["pending"] = None
        self._save()


def _targets(rows, targets):
    if not isinstance(targets, list):
        raise InvalidState("C action has no target list")
    ids = []
    for row in targets:
        slot = row.get("slot") if isinstance(row, dict) else None
        if (type(slot) is not int or not 0 <= slot < len(rows)
                or row.get("id") != rows[slot].get("id") or row["id"] in ids):
            raise InvalidState("C action has an invalid, duplicate or stale target")
        ids.append(row["id"])
    return ids


def decide(snapshot, history):
    """Reuse the installed public-data converter, then apply Eye legality in C."""
    if not active(snapshot):
        raise InvalidState("Local Eye handling requires an active The Eye blind")
    adapter = converter()
    converted = copy.deepcopy(snapshot)
    # The adapter's old Eye guard is handled here by native forbidden_hands.
    # Only its already-handled blind rule is disabled during conversion; the
    # actual public snapshot and the game's boss remain untouched.
    converted["state"]["blind"]["disabled"] = True
    _, game, hand, items = adapter._make_state(converted, ROOT)
    game.forbidden_hands = [adapter.POKER_HAND_SYMBOLS[name] for name in history.hands]
    game.forbid_repeat_hand_types = True
    return game, hand, items


def decision(snapshot, history, policy):
    provenance = runtime()
    game, hand, items = decide(snapshot, history)
    result = drs.decide_blind(game, **policy)
    result["engine_runtime"] = dict(provenance)
    action = result["action"]
    kind = action["type"]
    if kind in ("PLAY_CARDS", "DISCARD_CARDS"):
        ids = _targets(hand, action.get("targets"))
        if not ids:
            raise InvalidState("C action has no cards")
        mapped = {"type": "play_cards" if kind == "PLAY_CARDS" else "discard_cards", "cards": ids}
    elif kind in ("USE_CONSUMABLE", "USE_PLANET"):
        ids = _targets(items, [{"slot": action.get("slot"), "id": action.get("id")}])
        mapped = {"type": "use_consumable", "id": ids[0], "cards": _targets(hand, action.get("targets", []))}
    elif kind == "REORDER_JOKERS":
        rows = snapshot["state"].get("jokers", [])
        ids = _targets(rows, action.get("order"))
        if len(ids) != len(rows):
            raise InvalidState("C returned an incomplete Joker order")
        mapped = {"type": "reorder_jokers", "order": ids}
    else:
        raise InvalidState(f"Unsupported Eye C action: {kind}")
    return {"action_revision": snapshot["action_revision"], "decision": {
        **result, "bridge_action": mapped,
        "orchestrator_rules": {"blind": "The Eye", "played_hand_types": history.hands},
        "information_boundary": {"draw_pile_cards_read": False, "rng_or_seed_read": False,
                                 "public_deck_histogram_read": bool(snapshot["state"].get("remaining_deck_counts"))}}}
