"""Run paired play over Derisor Bridge: python -m pairplay --live."""
import argparse
from dataclasses import asdict
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import time

import derrisor as drs
from .balatrobot import (AdapterError, BalatroBotClient, InvalidState,
                        to_engine_state, translate_action)
from .catalog import state_from_dict
from .derisor_bridge import BridgeAPIError, DerisorBridgeClient
from . import eye


class EventLog:
    """Optional JSONL record containing only the filtered engine snapshot."""
    def __init__(self, destination):
        self.stream = None
        if destination is not None:
            target = Path(destination)
            if target.suffix:
                target.parent.mkdir(parents=True, exist_ok=True)
                self.stream = target.open("a", encoding="utf-8", buffering=1)
            else:
                target.mkdir(parents=True, exist_ok=True)
                self.stream = (target / "events.jsonl").open("a", encoding="utf-8", buffering=1)

    def event(self, kind, **data):
        row = {"time": datetime.now(timezone.utc).isoformat(), "kind": kind, **data}
        rendered = json.dumps(row, ensure_ascii=False, allow_nan=False)
        if self.stream:
            self.stream.write(rendered + "\n")
        if kind in ("buyer_decision","shop_advice") and isinstance(data.get("report"),dict):
            report=data["report"]
            def prediction(values):
                return {k:values[k] for k in ("mean_round_score","clear_probability_interval",
                    "clearance_margin","surplus_reinvestment_gain","terminal_cash","horizon_targets","samples") if k in values}
            compact={k:report[k] for k in ("status","reason","recommended","excluded","coverage","reroll","shop_policy") if k in report}
            compact["baseline"]=prediction(report.get("baseline",{}))
            compact["buylist"]=[{**{k:p[k] for k in ("plan_id","action","items","sell_ids","net_cost","delta_score") if k in p},
                "prediction":prediction(p.get("prediction",{}))} for p in report.get("buylist",[])[:5]]
            row={**row,"report":compact}
            rendered=json.dumps(row,ensure_ascii=False,allow_nan=False)
        print(rendered, flush=True)

    def close(self):
        if self.stream:
            self.stream.close()

    def snapshot(self, snapshot):
        """Keep public decision inputs in an explicit --record file, off stdout."""
        if self.stream:
            self.stream.write(json.dumps({"time":datetime.now(timezone.utc).isoformat(),
                "kind":"snapshot","snapshot":snapshot},ensure_ascii=False,allow_nan=False)+"\n")


def _load_config(path):
    if not path:
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise InvalidState(f"Cannot read config {path}: {error}") from error
    if not isinstance(data, dict):
        raise InvalidState("Config root must be a JSON object")
    return data


def _offline(args, policy):
    row = json.loads((args.replay or args.state).read_text(encoding="utf-8"))
    state = state_from_dict(row["state"] if args.replay else row)
    if args.replay:
        policy = row.get("config", {}).get("policy", policy)
    result = drs.decide_blind(state, **policy)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if args.replay and result != row["decision"]:
        raise SystemExit("REPLAY MISMATCH: current engine differs from the recorded decision")


def _run_bridge(args, config, policy, log):
    unsupported = set(config) - {"fewest_cards", "allow_discard"}
    if unsupported:
        raise InvalidState("Derisor Bridge owns live snapshot conversion; these config sections are not supported "
                           "by this transport: " + ", ".join(sorted(unsupported)))
    client = DerisorBridgeClient(args.endpoint)
    health = client.health()
    balatro = health.get("balatro")
    if (health.get("server", {}).get("status") != "running" or not isinstance(balatro, dict)
            or balatro.get("connection") != "connected" or balatro.get("session_match") is not True):
        raise AdapterError("Derisor Bridge is reachable but Balatro is not connected to its current API session")
    log.event("connected", endpoint=args.endpoint, health=health,
              transport="Derisor Bridge HTTP API with existing C engine")

    actions = plays = 0
    last_state = None
    eye_history = None
    performance = None
    if getattr(args,"performance_history",None) is not None:
        from Buyer.history import HistoryObserver
        performance=HistoryObserver(args.performance_history)
    last_shop_advice=None
    shopping = None
    if getattr(args,"auto_buy",False):
        from .shopping import AutoBuyer
        shopping=AutoBuyer()
    while True:
        snapshot = client.state()
        game = snapshot.get("state")
        if not isinstance(game, dict) or not isinstance(game.get("phase"), str):
            raise InvalidState("Derisor Bridge state has no valid state.phase")
        phase = game["phase"]
        if type(snapshot.get("action_revision")) is not int or snapshot["action_revision"] < 0:
            raise InvalidState("Derisor Bridge state has no valid action_revision")
        if type(game.get("busy")) is not bool:
            raise InvalidState("Derisor Bridge state has no valid state.busy flag")
        log.snapshot(snapshot)
        if performance:performance.observe(snapshot)
        if phase != last_state:
            blind = game.get("blind") if isinstance(game.get("blind"), dict) else {}
            log.event("state", game_state=phase, ante=game.get("ante"),
                      blind=blind.get("name"), score=blind.get("score"),
                      target_score=blind.get("target_score"))
            last_state = phase

        eye_active = eye.active(snapshot) and phase not in ("ROUND_EVAL", "SHOP", "GAME_OVER")
        if eye_history is None and (eye_active or
                (phase in ("ROUND_EVAL", "SHOP") and args.hand_history.exists())):
            eye_history = eye.EyeHistory(args.hand_history, args.endpoint)
            log.event("eye_history", path=str(args.hand_history), scope="current_blind",
                      decision_source="local C; API unchanged")
        if (eye_history is not None and (not game["busy"] or phase == "ROUND_EVAL")
                and (eye_active or (eye_history.data or {}).get("pending"))
                and phase in ("SELECTING_HAND", "ROUND_EVAL", "SHOP")):
            ready = eye_history.observe(snapshot)
            if eye_active and not ready:
                if args.observe:
                    log.event("waiting", reason="The Eye play is awaiting hands_played confirmation")
                    break
                time.sleep(args.poll_interval)
                continue

        if phase == "GAME_OVER":
            log.event("stopped", reason="game over")
            break
        if (phase=="SHOP" and not game["busy"] and getattr(args,"shop_advice",False)
                and last_shop_advice!=snapshot["action_revision"]):
            from Buyer.purchase import analyze_shop
            advice=analyze_shop({**snapshot,"history":performance.history.events if performance else []})
            log.event("shop_advice",report=advice)
            last_shop_advice=snapshot["action_revision"]
        if args.stop_at_shop and phase in ("SHOP", "ROUND_EVAL"):
            log.event("stopped", reason="stop-at-shop", game_state=phase)
            break
        if shopping and not game["busy"]:
            shop_action=shopping.next_action(snapshot,log,performance.history.events if performance else [])
            if shop_action:
                log.event("buyer_action",action=shop_action,action_revision=snapshot["action_revision"])
                if args.observe:break
                current=client.state()
                if current.get("session_id")!=snapshot.get("session_id"):
                    raise InvalidState("Auto-buy API session changed before execution")
                if current.get("action_revision")!=snapshot["action_revision"] or current.get("state",{}).get("busy"):
                    log.event("state_changed",reason="shop changed while computing Buyer plan")
                    continue
                result=client.dispatch(shop_action,snapshot["action_revision"])
                shopping.sent(snapshot)
                log.event("api_action",action=shop_action,message=result.get("message"))
                actions+=1
                if args.max_actions and actions>=args.max_actions:
                    log.event("stopped",reason="max-actions",actions=actions)
                    break
                continue
            if shopping.pending:
                if args.observe:break
                time.sleep(args.poll_interval)
                continue
        if phase != "SELECTING_HAND" or game["busy"]:
            if args.observe:
                break
            time.sleep(args.poll_interval)
            continue

        if game.get("blind",{}).get("block_play"):
            log.event("waiting",reason="blind intro temporarily blocks play")
            if args.observe:break
            time.sleep(args.poll_interval)
            continue

        response = (eye.decision(snapshot, eye_history, policy) if eye_active
                    else client.decision(policy))
        if response.get("action_revision") != snapshot["action_revision"]:
            log.event("state_changed", reason="action revision changed while computing decision",
                      before=snapshot["action_revision"], after=response.get("action_revision"))
            continue
        decision = response.get("decision")
        if not isinstance(decision, dict):
            raise InvalidState("Derisor Bridge decision response has no decision object")
        action = decision.get("bridge_action")
        if not isinstance(action, dict):
            raise InvalidState("The C engine did not return an immediately executable Bridge action")
        kind = action.get("type")
        if kind not in ("play_cards", "discard_cards", "use_consumable", "reorder_jokers"):
            raise InvalidState(f"C engine returned an unsupported Bridge action: {kind!r}")
        if kind in ("play_cards", "discard_cards"):
            cards = action.get("cards")
            if not isinstance(cards, list) or not cards or any(type(card_id) not in (str, int) for card_id in cards):
                raise InvalidState("C engine returned invalid Bridge card IDs")
        elif kind == "reorder_jokers":
            order = action.get("order")
            if (not isinstance(order, list) or not order
                    or any(not isinstance(identity, str) or not identity for identity in order)
                    or len(set(order)) != len(order)):
                raise InvalidState("C engine returned an invalid Joker order")
        elif not isinstance(action.get("id"), (str, int)):
            raise InvalidState("C engine returned an invalid Bridge consumable ID")

        log.event("decision", action=decision.get("action"), bridge_action=action,
                  evaluation=decision.get("evaluation"),
                  information_boundary=decision.get("information_boundary"),
                  decision_context=decision.get("decision_context"),
                  win_probability_scope=decision.get("win_probability_scope"),
                  evaluation_scope=decision.get("evaluation_scope"),
                  orchestrator_rules=decision.get("orchestrator_rules"),
                  discard_rank_completion_probability=decision.get("discard_rank_completion_probability"),
                  discard_rank_completion_probability_remaining=decision.get("discard_rank_completion_probability_remaining"))
        if args.observe:
            break
        eye_play = eye_active and kind == "play_cards"
        if eye_play:
            eye_history.prepare(decision)
        if kind=="play_cards" and performance:performance.prepare(snapshot,decision)
        try:
            result = client.dispatch(action, snapshot["action_revision"])
        except BridgeAPIError:
            if eye_play:
                eye_history.cancel_rejected()
            if kind=="play_cards" and performance:performance.cancel_rejected()
            raise
        if eye_play:
            eye_history.acknowledge()
        if kind=="play_cards" and performance:performance.acknowledge()
        ack_state = result.get("game_state")
        if isinstance(ack_state, dict):
            blind = ack_state.get("blind") if isinstance(ack_state.get("blind"), dict) else {}
            ack_state = {"phase": ack_state.get("phase"), "score": blind.get("score"),
                         "target_score": blind.get("target_score"),
                         "hands_left": ack_state.get("hands_left"),
                         "discards_left": ack_state.get("discards_left")}
        log.event("api_action", action=result.get("action"), message=result.get("message"),
                  game_state=ack_state)
        actions += 1
        if kind == "play_cards":
            plays += 1
            if args.max_plays and plays >= args.max_plays:
                log.event("stopped", reason="max-plays", plays=plays)
                break
        if args.max_actions and actions >= args.max_actions:
            log.event("stopped", reason="max-actions", actions=actions)
            break


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--live", action="store_true", help="Execute C decisions through the selected game API")
    mode.add_argument("--observe", action="store_true", help="Read API state and propose one action")
    mode.add_argument("--replay", type=Path, help="Recompute a recorded C case offline")
    mode.add_argument("--state", type=Path, help="Decide from a supplied GameState JSON")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--record", type=Path, help="Optional JSONL file or directory for filtered decision records")
    parser.add_argument("--hand-history", type=Path, default=eye.DEFAULT_HISTORY,
                        help="Temporary local Eye history (default: .build/pairplay-hand-history.json)")
    parser.add_argument("--transport", choices=("derisor-bridge", "balatrobot"),
                        default=os.environ.get("PAIRPLAY_TRANSPORT", "derisor-bridge"),
                        help="Live API transport (default: Derisor Bridge)")
    parser.add_argument("--endpoint", help="Override the selected API endpoint")
    parser.add_argument("--poll-interval", type=float, default=2.0)
    parser.add_argument("--max-actions", type=int, default=0, help="0 keeps watching; positive value stops after that many API actions")
    parser.add_argument("--max-plays", type=int, default=0, help="0 is unlimited; otherwise stop after this many play actions")
    parser.add_argument("--stop-at-shop", action="store_true")
    parser.add_argument("--shop-advice",action="store_true",help="Print mathematical shop advice; never auto-buy")
    parser.add_argument("--auto-buy",action="store_true",help="Execute Buyer shop plans and advance through payouts and blinds (Derisor Bridge)")
    parser.add_argument("--performance-history",type=Path,
                        default=Path(__file__).resolve().parents[1]/"Buyer/results/performance.json",
                        help="Persistent observed hand scores and scoring-version markers")
    parser.add_argument("--fewest-cards", action="store_true")
    parser.add_argument("--no-discard", action="store_true")
    args = parser.parse_args()
    if not math.isfinite(args.poll_interval) or args.poll_interval <= 0:
        parser.error("--poll-interval must be a finite positive number")
    if args.max_actions < 0 or args.max_plays < 0:
        parser.error("--max-actions and --max-plays cannot be negative")
    if args.auto_buy and (args.stop_at_shop or args.transport!="derisor-bridge" or args.replay or args.state):
        parser.error("--auto-buy requires the Derisor Bridge live/observe mode without --stop-at-shop")
    if args.replay or args.state:
        config = _load_config(args.config)
        policy = dict(fewest_cards=args.fewest_cards or config.get("fewest_cards", False),
                      allow_discard=not args.no_discard and config.get("allow_discard", True))
        _offline(args, policy)
        return

    config = _load_config(args.config)
    policy = dict(fewest_cards=args.fewest_cards or config.get("fewest_cards", False),
                  allow_discard=not args.no_discard and config.get("allow_discard", True))
    if any(type(value) is not bool for value in policy.values()):
        parser.error("fewest_cards and allow_discard must be booleans in config")
    if args.endpoint:
        endpoint = args.endpoint
    elif args.transport == "derisor-bridge":
        endpoint = os.environ.get("DERISOR_BRIDGE_URL", "http://127.0.0.1:8765")
    else:
        endpoint = os.environ.get("BALATROBOT_URL", "http://127.0.0.1:12346")
    args.endpoint = endpoint
    log = EventLog(args.record)
    if args.transport == "derisor-bridge":
        try:
            _run_bridge(args, config, policy, log)
        except (AdapterError, drs.Error, TypeError, ValueError, KeyError, OSError) as error:
            log.event("paused", reason=str(error), error_type=type(error).__name__)
            raise SystemExit(2) from error
        except KeyboardInterrupt:
            log.event("stopped", reason="Ctrl+C")
        finally:
            log.close()
        return

    client = BalatroBotClient(args.endpoint)
    actions = 0
    plays = 0
    last_state = None
    try:
        health = client.health()
        log.event("connected", endpoint=args.endpoint, health=health,
                  transport="BalatroBot JSON-RPC over HTTP")
        api_state = client.gamestate()
        while True:
            game_state = api_state.get("state")
            if not isinstance(game_state, str):
                raise InvalidState("API gamestate has no string state")
            if game_state != last_state:
                log.event("state", game_state=game_state,
                          round=api_state.get("round_num"), ante=api_state.get("ante_num"))
                last_state = game_state

            if game_state == "GAME_OVER":
                log.event("stopped", reason="game over")
                break
            if args.stop_at_shop and game_state in ("SHOP", "ROUND_EVAL"):
                log.event("stopped", reason="stop-at-shop", game_state=game_state)
                break
            if game_state != "SELECTING_HAND":
                if args.observe:
                    break
                time.sleep(args.poll_interval)
                api_state = client.gamestate()
                continue

            state, context = to_engine_state(api_state, config)
            decision = drs.decide_blind(state, **policy)
            log.event("decision", blind=context["blind_name"], target_score=state.target_score,
                      hands=state.hands, discards=state.discard,
                      cards=[{"slot": i, "id": card.id, "rank": card.level,
                              "suit": card.nipe, "chips": card.chips,
                              "enhancement": card.enchant, "edition": card.edit,
                              "seal": card.seal, "debuffed": card.debuffed}
                             for i, card in enumerate(state.cards_in_hand)],
                      action=decision.get("action"), evaluation=decision.get("evaluation"),
                      evaluation_scope=decision.get("evaluation_scope"),
                      discard_rank_completion_probability=decision.get("discard_rank_completion_probability"),
                      filtered_state=asdict(state))
            if args.observe:
                break
            method, params = translate_action(decision, state, context)
            log.event("api_action", method=method, params=params)
            api_state = client.call(method, params)
            if not isinstance(api_state, dict) or not isinstance(api_state.get("state"), str):
                raise AdapterError("BalatroBot action response has no valid GameState")
            actions += 1
            if method == "play":
                plays += 1
                if args.max_plays and plays >= args.max_plays:
                    log.event("stopped", reason="max-plays", plays=plays)
                    break
            if args.max_actions and actions >= args.max_actions:
                log.event("stopped", reason="max-actions", actions=actions)
                break
    except (AdapterError, drs.Error, TypeError, ValueError, KeyError, OSError) as error:
        log.event("paused", reason=str(error), error_type=type(error).__name__)
        raise SystemExit(2) from error
    except KeyboardInterrupt:
        log.event("stopped", reason="Ctrl+C")
    finally:
        log.close()


if __name__ == "__main__":
    main()
