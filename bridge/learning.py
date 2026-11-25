"""Local journal and review of public game choices."""
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from hashlib import sha256
import json
import logging
import re
import sqlite3
import time

RUN_ID = re.compile(r"[a-fA-F0-9]{1,64}-[0-9]{1,12}-[0-9]{1,12}")
ANALYSIS_ID = re.compile(r"[a-f0-9]{64}")
RETENTION_DAYS = 14
VERSION = 1
MAX_EVENTS = 6000


class LearningError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


def offers(state):
    if state.get("phase") == "SHOP":
        return [item for area in state.get("shop", {}).values() for item in area]
    return state.get("pack", {}).get("cards", [])


def alternatives(snapshot):
    result = []
    for action in snapshot["actions_available"]:
        kind = action["type"]
        params = action.get("parameters", {})
        if kind in ("buy_item", "buy_and_use_item", "sell_item", "choose_pack_item", "use_consumable"):
            ids = params.get("id", {}).get("item_ids", [])
            for entry in ids:
                identity = entry.get("id") if isinstance(entry, dict) else entry
                checked = snapshot.get("learning_checked", {})
                if kind in ("choose_pack_item", "use_consumable") and identity not in checked.get(kind, []):
                    continue
                result.append({"type": kind, "id": identity})
        elif kind not in ("select_cards", "start_run", "continue_run"):
            result.append({"type": kind, **params})
    return result


def matches(alternative, action):
    return alternative["type"] == action["type"] and all(
        alternative.get(field) == action.get(field) for field in ("id", "blind") if field in action)


def recommendations(snapshot, profile, *, limited=False):
    from Buyer.market import analyze_pack
    from Buyer.purchase import analyze_shop
    from Buyer.skips import decide_skip
    phase = snapshot["state"]["phase"]
    if phase == "BLIND_SELECT":
        return decide_skip(snapshot, profile=profile)
    if phase == "SELECTING_HAND":
        from Buyer.policies import hand_policy, hand_snapshot
        from pairplay.native_bridge import decision
        result = decision(hand_snapshot(snapshot, profile), hand_policy(profile))
        return {key: value for key, value in result["decision"].items()
                if key in ("bridge_action", "evaluation", "uncertainty", "evaluation_scope")}
    limits = {"samples": 16, "formation_samples": 32, "max_native_calls": 1200,
              "max_market_native_calls": 1200, "offer_samples": 32}
    source = {**snapshot, "buyer": {**snapshot.get("buyer", {}), **(limits if limited else {})}}
    if phase == "SHOP":
        report = analyze_shop(source, profile=profile)
        compact = {key: report[key] for key in ("recommended", "recommended_action", "status", "reason", "coverage") if key in report}
        compact["plans"] = [{key: plan[key] for key in (
            "items", "sell_ids", "net_cost", "net_graph_value", "safety_block") if key in plan} | {
            "clearance": plan.get("prediction", {}).get("clear_probability_interval")}
            for plan in report.get("buylist", [])[:8]]
        return compact
    if phase.endswith("_PACK"):
        report = analyze_pack(source, profile=profile)
        return {key: report[key] for key in ("action", "status", "reason") if key in report}
    return {}


def report_choices(events, profile):
    from Buyer.context_graph import mechanics, rules
    from Buyer.profiles import snapshot as strategy_snapshot
    outcomes = {row["choice"]: row for row in events if row["kind"] == "result"}
    exposure = {}
    comparisons, support, connections, skips = [], defaultdict(list), defaultdict(list), defaultdict(list)
    compatible_opportunities = defaultdict(set)
    replay_budget = 8
    for row in events:
        if row["kind"] not in ("opportunity", "choice"):
            continue
        before = row["snapshot"]
        state = before["state"]
        visible = offers(state)
        viable = alternatives(before)
        for item in visible:
            identity = item["id"]
            if identity not in exposure:
                exposure[identity] = {**item, "first_seen": row["sequence"], "viable_at_least_once": False}
            if any(option.get("id") == identity for option in viable):
                exposure[identity]["viable_at_least_once"] = True
        if row["kind"] != "choice":
            continue
        chosen = row["action"]
        outcome = outcomes.get(row["sequence"], {})
        selected = next((item for item in [*visible, *state.get("consumables", []), *state.get("jokers", [])]
                         if item["id"] == chosen.get("id")), None)
        status = outcome.get("status", "unconfirmed")
        after = outcome.get("snapshot", {}).get("state", {})
        result_data = {key: after[key] for key in ("phase", "money", "blind", "hands_played",
                       "discards_used", "deck_count", "tarot_usage", "poker_hand_levels") if key in after}
        if status == "confirmed" and chosen["type"] == "play_cards":
            old_score, new_score = state.get("blind", {}).get("score"), after.get("blind", {}).get("score")
            if type(old_score) in (int, float) and type(new_score) in (int, float) and new_score >= old_score:
                result_data["points_awarded"] = new_score - old_score
        comparison = {"sequence": row["sequence"], "phase": state["phase"], "ante": state.get("ante"),
                      "money": state.get("money"), "chosen": chosen, "source": row["source"], "status": status,
                      "strategy": row.get("strategy"),
                      "item": selected, "offered": visible, "viable": viable,
                      "result": result_data}
        comparisons.append(comparison)
        if (row["source"] != "human" or status != "confirmed"
                or not any(matches(candidate, chosen) for candidate in viable)):
            continue
        distinct = [option for option in viable if not matches(option, chosen)]
        if replay_budget and distinct:
            replay_budget -= 1
            try:
                comparison["replay"] = recommendations(before, profile, limited=True)
            except (ValueError, RuntimeError, TypeError, KeyError, OSError) as error:
                comparison["replay"] = {"status": "unavailable", "reason": str(error)}
            recorded = row.get("strategy")
            if isinstance(recorded, dict) and recorded.get("hash") != profile["hash"]:
                try:
                    historical = strategy_snapshot(recorded["name"], revision=recorded["revision"])
                    if historical["hash"] == recorded["hash"]:
                        comparison["historical_replay"] = recommendations(before, historical, limited=True)
                except (ValueError, RuntimeError, TypeError, KeyError, OSError):
                    comparison["historical_replay"] = {"status": "unavailable"}
        if selected and selected.get("name") and distinct and chosen["type"] in ("buy_item", "buy_and_use_item"):
            key = (selected["name"], state["ante"], selected.get("cost", 0))
            support[key].append(row["sequence"])
        if chosen["type"] in ("select_blind", "skip_blind") and any(
                option.get("blind") == chosen.get("blind") and option["type"] in ("select_blind", "skip_blind")
                for option in distinct):
            current = next((blind for blind in state.get("skip_context", {}).get("blinds", [])
                            if blind.get("current")), {})
            if tag := (current.get("tag") or {}).get("key"):
                key = (tag, chosen["blind"], state["ante"], chosen["type"] == "skip_blind")
                skips[key].append(row["sequence"])
        if (not selected or not selected.get("name") or chosen["type"] not in
                ("buy_item", "buy_and_use_item", "choose_pack_item", "use_consumable")):
            continue
        producer = mechanics({**selected, "kind": selected.get("set")})
        for consumer in state.get("jokers", []):
            uses = mechanics(consumer)["uses"]
            after_owned = next((item for item in after.get("jokers", []) if item["id"] == consumer["id"]), {})
            for provides in producer["provides"]:
                channel = provides["channel"]
                if provides.get("timing") != "once" or not any(term["channel"] == channel for term in uses):
                    continue
                increment = next(term for term in uses if term["channel"] == channel)
                field = {"xmult": "x_mult", "chips": "chips", "mult": "mult"}.get(increment.get("unit"))
                old = consumer.get("visible_properties", {}).get(field)
                new = after_owned.get("visible_properties", {}).get(field)
                if channel == "cards_added":
                    old_deck = state.get("shop_analysis", {}).get("full_deck")
                    new_deck = after.get("shop_analysis", {}).get("full_deck")
                    if not old_deck or not new_deck:
                        continue
                    added = sum(card["count"] for card in new_deck) - sum(card["count"] for card in old_deck)
                elif channel == "planets_used":
                    old_levels = state.get("poker_hand_levels", {})
                    new_levels = after.get("poker_hand_levels", {})
                    added = sum(value - old_levels.get(hand, value) for hand, value in new_levels.items())
                elif channel == "tarots_used" and consumer["name"] == "Fortune Teller" and after_owned:
                    old, new = state.get("tarot_usage"), after.get("tarot_usage")
                    added = 1
                else:
                    continue
                if (added > 0 and type(old) in (int, float)
                        and type(new) in (int, float) and abs(new - old - increment["delta"] * added) < 1e-6):
                    key = (selected["name"], consumer["name"], channel, state["ante"])
                    connections[key].append(row["sequence"])
                    candidates = {option.get("id") for option in distinct if option["type"] == chosen["type"]}
                    for item in visible:
                        if item["id"] in candidates and item.get("name"):
                            compatible_opportunities[(key, item["name"])].add(row["sequence"])
    suggestions = []
    for (item, ante, price), evidence in support.items():
        suggestions.append({"type": "priority", "item": item, "ante": ante, "price": price,
                            "amount": 1, "evidence": evidence})
    for (tag, blind, ante, take), evidence in skips.items():
        if (tag, blind, ante, not take) not in skips:
            suggestions.append({"type": "skip", "tag": tag, "blind": blind, "ante": ante,
                                "amount": 0.25 if take else -0.25, "evidence": evidence})
    existing = {frozenset((edge["source"], edge["target"])) for edge in profile["graph_edits"]["edges"]}
    configured = {(edge["source"], edge["target"], edge["channel"], edge.get("min_ante"))
                  for edge in profile["graph_edits"].get("channel_adjustments", [])}
    proposed = set(connections)
    for (source, target, channel, ante), evidence in connections.items():
        source_terms = [term for term in rules()["items"].get(source, {}).get("provides", []) if term["channel"] == channel]
        observed_key = (source, target, channel, ante)
        candidates = [(source, False)] + [(name, True) for name, meta in rules()["items"].items()
            if name != source and (observed_key, name) in compatible_opportunities
            and source_terms and any(term in source_terms for term in meta.get("provides", []))]
        for name, hypothesis in candidates:
            key = (name, target, channel, ante)
            if name == target or frozenset((name, target)) in existing or key in configured:
                continue
            if hypothesis and key in proposed:
                continue
            proposed.add(key)
            suggestions.append({"type": "connection", "source": name, "target": target, "channel": channel,
                                "ante": ante, "amount": 0.10 if hypothesis else 0.25,
                                "evidence": sorted(compatible_opportunities[(observed_key, name)]) if hypothesis else evidence,
                                "based_on": source, "hypothesis": hypothesis})
    for suggestion in suggestions:
        suggestion["id"] = digest(suggestion)[:24]
    item_rules = {rule["id"] for rule in profile["policies"]["rules"]}
    suggestions = [item for item in suggestions if "learning-" + item["id"] not in item_rules]
    return {"items": list(exposure.values()), "choices": comparisons, "suggestions": suggestions,
            "coverage": {"events": len(events), "missing_events": max(0, events[-1]["sequence"] - len(events)),
                         "partial": events[0]["kind"] != "start" or bool(events[0].get("partial"))}}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False).encode()).hexdigest()


class Journal:
    def __init__(self, ipc_dir):
        self.inbox = ipc_dir / "learning-inbox"
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.path = ipc_dir / "learning.sqlite3"
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS runs(id TEXT PRIMARY KEY, seen INTEGER NOT NULL,
                    deleted INTEGER NOT NULL DEFAULT 0, outcome TEXT);
                CREATE TABLE IF NOT EXISTS events(run TEXT REFERENCES runs(id) ON DELETE CASCADE,
                    sequence INTEGER, body TEXT NOT NULL, PRIMARY KEY(run, sequence));
                CREATE TABLE IF NOT EXISTS analyses(id TEXT PRIMARY KEY,
                    run TEXT REFERENCES runs(id) ON DELETE CASCADE,
                    body TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS settings(name TEXT PRIMARY KEY, value INTEGER NOT NULL);
            """)
            db.execute("DELETE FROM runs WHERE seen < ?", (time.time() - RETENTION_DAYS * 86400,))
            for row in db.execute("SELECT id,body FROM analyses").fetchall():
                result = json.loads(row["body"])
                if result["status"] == "pending":
                    db.execute("DELETE FROM analyses WHERE id = ?", (row["id"],))
        self.worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="derisor-learning")

    @contextmanager
    def connection(self):
        db = sqlite3.connect(self.path)
        db.execute("PRAGMA foreign_keys = ON")
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    def capture(self, enabled=None):
        with self.connection() as db:
            if enabled is not None:
                if type(enabled) is not bool:
                    raise LearningError(400, "Informe enabled como booleano.")
                db.execute("INSERT OR REPLACE INTO settings VALUES ('capture', ?)", (enabled,))
            value = db.execute("SELECT value FROM settings WHERE name = 'capture'").fetchone()
        return {"enabled": bool(value and value["value"]), "retention_days": RETENTION_DAYS}

    def ingest(self):
        # Bounded batches keep the HTTP server responsive even after a reconnect.
        def order(path):
            identity, _, sequence = path.stem.rpartition("-")
            return identity, int(sequence) if sequence.isdecimal() and len(sequence) < 12 else 0
        files = sorted(self.inbox.glob("*.json"), key=order)[:64]
        if not files:
            return
        paths = []
        with self.connection() as db:
            for path in files:
                try:
                    if path.stat().st_size > 196608:
                        raise ValueError("event too large")
                    body = path.read_text(encoding="utf-8")
                    row = json.loads(body)
                    identity, sequence, kind = row["run_id"], row["sequence"], row["kind"]
                    if (not RUN_ID.fullmatch(identity) or type(sequence) is not int or sequence < 1
                            or path.stem != f"{identity}-{sequence}"
                            or kind not in ("start", "opportunity", "choice", "result", "finish")):
                        raise ValueError("event envelope")
                except (ValueError, TypeError, KeyError, OSError):
                    logging.warning("Ignoring invalid learning event %s", path.name)
                    paths.append(path)
                    continue
                db.execute("INSERT OR IGNORE INTO runs(id,seen) VALUES (?,?)", (identity, time.time()))
                active = db.execute("SELECT deleted FROM runs WHERE id = ?", (identity,)).fetchone()
                if not active["deleted"]:
                    if sequence <= MAX_EVENTS or kind == "finish":
                        db.execute("INSERT OR IGNORE INTO events VALUES (?,?,?)", (identity, sequence, body))
                    if kind == "finish":
                        db.execute("UPDATE runs SET outcome = ? WHERE id = ?", (row.get("outcome"), identity))
                paths.append(path)
        for path in paths:
            path.unlink(missing_ok=True)

    def runs(self):
        with self.connection() as db:
            return [dict(row) for row in db.execute("""SELECT r.id,r.seen,r.outcome,
                (SELECT COUNT(*) FROM events e WHERE e.run = r.id) AS events
                FROM runs r WHERE r.deleted = 0 ORDER BY r.seen DESC LIMIT 200""")]

    def events(self, identity, after=0, limit=50):
        if not RUN_ID.fullmatch(identity):
            raise LearningError(404, "Partida desconhecida.")
        with self.connection() as db:
            if not db.execute("SELECT 1 FROM runs WHERE id = ? AND deleted = 0", (identity,)).fetchone():
                raise LearningError(404, "Partida desconhecida.")
            return [json.loads(row["body"]) for row in db.execute("""SELECT body FROM events
                WHERE run = ? AND sequence > ? ORDER BY sequence LIMIT ?""", (identity, after, limit))]

    def discard(self, identity):
        self.events(identity, limit=1)
        with self.connection() as db:
            db.execute("UPDATE runs SET deleted = 1 WHERE id = ?", (identity,))
            db.execute("DELETE FROM analyses WHERE run = ?", (identity,))
            db.execute("DELETE FROM events WHERE run = ?", (identity,))
        return {"deleted": True}

    def analyze(self, identity, name=None):
        from Buyer.profiles import snapshot
        events = self.events(identity, limit=MAX_EVENTS + 1)
        if not events or events[-1]["kind"] != "finish":
            raise LearningError(409, "Encerre a captura da partida antes de analisar.")
        profile = snapshot(name)
        analysis = digest([identity, events[-1]["sequence"], profile["name"], profile["revision"], profile["hash"], VERSION])
        result = {"id": analysis, "run": identity, "status": "pending",
                  "profile": profile["name"], "revision": profile["revision"],
                  "profile_hash": profile["hash"], "analyzer_version": VERSION}
        with self.connection() as db:
            created = db.execute("INSERT OR IGNORE INTO analyses VALUES (?,?,?)",
                                 (analysis, identity, json.dumps(result))).rowcount
        if created:
            self.worker.submit(self._analyze, result, events, profile)
        return self.analysis(analysis)

    def _analyze(self, result, events, profile):
        try:
            result = {**result, **report_choices(events, profile), "status": "ready"}
        except Exception:
            logging.exception("Learning analysis failed")
            result = {**result, "status": "failed", "reason": "Não foi possível analisar o registro."}
        with self.connection() as db:
            db.execute("UPDATE analyses SET body = ? WHERE id = ?", (json.dumps(result), result["id"]))

    def analysis(self, identity):
        with self.connection() as db:
            row = db.execute("SELECT body FROM analyses WHERE id = ?", (identity,)).fetchone() if ANALYSIS_ID.fullmatch(identity) else None
        if not row:
            raise LearningError(404, "Análise desconhecida.")
        return json.loads(row["body"])

    def incorporate(self, identity, body, idempotency_key):
        from Buyer.profiles import RevisionConflict, publish, snapshot, store
        if not idempotency_key or len(idempotency_key) > 160:
            raise LearningError(400, "Informe uma chave de idempotência.")
        if set(body) != {"profile", "expected_revision", "suggestions"}:
            raise LearningError(400, "Campos de incorporação inválidos.")
        result = self.analysis(identity)
        if result["status"] != "ready":
            raise LearningError(409, "A análise ainda está em processamento.")
        name, revision, selected = body.get("profile"), body.get("expected_revision"), body.get("suggestions")
        if (name != result["profile"] or type(revision) is not int or revision != result["revision"]
                or not isinstance(selected, list) or not selected or len(selected) > 128):
            raise LearningError(400, "Seleção de sugestões ou revisão inválida.")
        request = digest([identity, idempotency_key])
        receipt = store().get("receipts", {}).get(request)
        fingerprint = digest(body)
        if receipt:
            if receipt["fingerprint"] != fingerprint:
                raise LearningError(409, "A chave já foi usada com outra seleção.")
            return receipt
        profile = snapshot(name)
        if profile["revision"] != revision:
            raise RevisionConflict("O perfil mudou. Gere uma análise para a revisão atual.")
        suggestions = {item["id"]: item for item in result["suggestions"]}
        seen = set()
        for selection in selected:
            if not isinstance(selection, dict) or set(selection) - {"id", "amount"}:
                raise LearningError(400, "Ajuste de sugestão inválido.")
            key = selection.get("id")
            if not isinstance(key, str) or key not in suggestions or key in seen:
                raise LearningError(400, "Sugestão desconhecida ou repetida.")
            seen.add(key)
            suggestion = suggestions[key]
            amount = selection.get("amount", suggestion["amount"])
            if type(amount) not in (int, float) or not -5 <= amount <= 5 or amount == 0:
                raise LearningError(400, "Use uma intensidade entre -5 e 5, diferente de zero.")
            if suggestion["type"] == "priority":
                profile["policies"]["rules"].append({
                    "id": "learning-" + key, "item": suggestion["item"], "decision": "buy" if amount > 0 else "reject",
                    "priority": abs(amount), "definitive": amount < 0, "value": abs(amount),
                    "conditions": [{"field": "ante", "op": "==", "value": suggestion["ante"]},
                                   {"field": "price", "op": "<=", "value": suggestion["price"]}]})
            elif suggestion["type"] == "skip":
                profile["policies"]["skips"].setdefault("rules", []).append({
                    "tag": suggestion["tag"], "blind": suggestion["blind"], "bias": amount,
                    "min_ante": suggestion["ante"], "max_ante": suggestion["ante"]})
            else:
                profile["graph_edits"].setdefault("channel_adjustments", []).append({
                    "source": suggestion["source"], "target": suggestion["target"], "channel": suggestion["channel"],
                    "weight": amount, "min_ante": suggestion["ante"], "max_ante": suggestion["ante"],
                    "reason": f'análise {identity[:12]} · {suggestion["based_on"]}'})
        return publish(name, revision, profile, activate=False, receipt=request, fingerprint=fingerprint)
