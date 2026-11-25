#!/usr/bin/env python3
"""Loopback HTTP adapter for the Derisor Bridge.

The game side communicates through small JSON files in Balatro's own save
directory. The HTTP threads may wait for an acknowledgement; the LÖVE update
loop never waits for HTTP or for the Python process.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import logging
import math
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit
if __package__:
    from .learning import Journal, LearningError
else:
    from learning import Journal, LearningError

API_VERSION = "1.0.0"
SCHEMA_VERSION = 1
HOST = "127.0.0.1"
MAX_BODY = 16 * 1024
MAX_SNAPSHOT = 64 * 1024
MAX_WAIT_SECONDS = 15.0
ACTION_TYPES = {
    "start_run", "continue_run", "select_blind", "play_cards", "discard_cards",
    "select_cards", "skip_blind", "buy_item", "buy_and_use_item", "sell_item", "reroll_shop",
    "use_consumable", "sort_hand", "reorder_cards", "reorder_jokers", "cash_out",
    "choose_pack_item", "skip_pack", "return_to_menu",
}


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def default_ipc_dir() -> Path:
    configured = os.environ.get("DERISOR_IPC_DIR")
    if configured:
        return Path(configured).expanduser()
    home = Path.home()
    for steam in (home / ".local/share/Steam", home / ".steam/steam"):
        if (steam / "steamapps").is_dir():
            return steam / "steamapps/compatdata/2379780/pfx/drive_c/users/steamuser/AppData/Roaming/Balatro/derisor_bridge"
    return home / ".local/share/Steam/steamapps/compatdata/2379780/pfx/drive_c/users/steamuser/AppData/Roaming/Balatro/derisor_bridge"


def json_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")


def strict_json_loads(source: str) -> object:
    def object_from_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON field: {key}")
            result[key] = value
        return result

    def reject_constant(value):
        raise ValueError(f"non-finite JSON number: {value}")

    return json.loads(source, object_pairs_hook=object_from_pairs, parse_constant=reject_constant)


class BridgeError(Exception):
    def __init__(self, status: int, code: str, message: str, details: object | None = None):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.details = details


class IPCBridge:
    def __init__(self, ipc_dir: Path, engine_root: Path | None = None):
        self.ipc_dir = ipc_dir
        self.inbox = ipc_dir / "inbox"
        self.outbox = ipc_dir / "outbox"
        self.session_id = secrets.token_hex(16)
        self._guard = threading.RLock()
        self._pending_id: str | None = None
        self._pending_key: str | None = None
        self._records: dict[str, dict] = {}
        self._keys: dict[str, tuple[str, str]] = {}
        self._request_count = 0
        self._action_count = 0
        self._last_error: str | None = None
        self._last_action_at: str | None = None
        self._last_snapshot_read: float | None = None
        self._closed = False
        self.engine_root = engine_root
        self._ensure_dirs()
        self.learning = Journal(self.ipc_dir)
        self._started_at = utc_now()
        self._learning_heartbeat = 0.0
        self._publish_session()

    def _publish_session(self) -> None:
        enabled = self.learning.capture()["enabled"]
        strategy = None
        if enabled:
            try:
                from Buyer.profiles import snapshot
                strategy = snapshot()
                strategy = {key: strategy[key] for key in ("name", "revision", "hash")}
            except (ImportError, OSError, ValueError):
                logging.exception("Unable to read strategy provenance")
        self._write_atomic(self.ipc_dir / "session.json", {
            "schema_version": SCHEMA_VERSION,
            "session_id": self.session_id,
            "api_version": API_VERSION,
            "started_at": self._started_at,
            "learning_enabled": enabled,
            "learning_until": int(time.time()) + 15 if enabled else 0,
            "strategy": strategy,
        })
        self._learning_heartbeat = time.monotonic()

    def set_capture(self, enabled: bool) -> dict:
        with self._guard:
            result = self.learning.capture(enabled)
            self._publish_session()
            return result

    def _ensure_dirs(self) -> None:
        self.inbox.mkdir(parents=True, exist_ok=True)
        self.outbox.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def _write_atomic(path: Path, payload: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(path.name + ".tmp-" + secrets.token_hex(5))
        try:
            temporary.write_bytes(json_bytes(payload))
            os.replace(temporary, path)
        finally:
            try:
                temporary.unlink()
            except FileNotFoundError:
                pass

    def snapshot(self, *, require_fresh: bool = True) -> dict:
        path = self.ipc_dir / "state.json"
        try:
            if path.exists() and path.stat().st_size > MAX_SNAPSHOT:
                raise BridgeError(502, "invalid_game_snapshot", "O snapshot Lua excede o limite de 64 KiB.")
            # Wine may briefly remove the destination before renaming the
            # fully-written snapshot. Retry briefly, never reuse old state.
            for attempt in range(51):
                try:
                    raw = path.read_text(encoding="utf-8")
                    break
                except FileNotFoundError:
                    if attempt == 50:
                        raise
                    time.sleep(0.02)
            if len(raw.encode("utf-8")) > MAX_SNAPSHOT:
                raise BridgeError(502, "invalid_game_snapshot", "O snapshot Lua excede o limite de 64 KiB.")
            data = strict_json_loads(raw)
        except BridgeError:
            raise
        except FileNotFoundError:
            raise BridgeError(503, "game_not_connected", "A ponte Lua ainda não publicou estado.")
        except (OSError, UnicodeError, ValueError) as exc:
            self._last_error = f"state.json: {exc}"
            raise BridgeError(503, "state_unavailable", "Não foi possível ler o estado da partida.") from exc
        if (not isinstance(data, dict) or type(data.get("schema_version")) is not int
                or data.get("schema_version") != SCHEMA_VERSION):
            raise BridgeError(502, "invalid_game_snapshot", "A ponte Lua publicou um schema incompatível.")
        required = {"schema_version", "bridge_version", "session_id", "connected", "updated_unix",
                    "state_revision", "action_revision", "state", "actions_available", "diagnostics"}
        if set(data) - (required | {"updated_at"}) or not required <= set(data):
            raise BridgeError(502, "invalid_game_snapshot", "O envelope do snapshot contém campos ausentes ou desconhecidos.")
        if data.get("session_id") != self.session_id:
            raise BridgeError(503, "game_session_mismatch", "A ponte Lua ainda não reconheceu esta sessão da API.")
        stamp = data.get("updated_unix")
        if type(stamp) not in (int, float) or not math.isfinite(stamp):
            raise BridgeError(502, "invalid_game_snapshot", "O heartbeat Lua não contém timestamp válido.")
        if (not isinstance(data.get("bridge_version"), str) or data["bridge_version"] == ""
                or data.get("connected") is not True
                or type(data.get("state_revision")) is not int or data["state_revision"] < 0
                or type(data.get("action_revision")) is not int or data["action_revision"] < 0
                or not isinstance(data.get("state"), dict)
                or not isinstance(data["state"].get("phase"), str)
                or not data["state"]["phase"]
                or type(data["state"].get("busy")) is not bool
                or not isinstance(data.get("actions_available"), list)
                or not isinstance(data.get("diagnostics"), dict)
                or ("updated_at" in data and not isinstance(data["updated_at"], str))):
            raise BridgeError(502, "invalid_game_snapshot", "O snapshot Lua contém tipos incompatíveis.")
        for action in data["actions_available"]:
            if (not isinstance(action, dict) or set(action) != {"type", "parameters", "preconditions", "choices"}
                    or not isinstance(action.get("type"), str) or action["type"] not in ACTION_TYPES
                    or not isinstance(action.get("parameters"), dict)
                    or not isinstance(action.get("preconditions"), list)
                    or not isinstance(action.get("choices"), list)):
                raise BridgeError(502, "invalid_game_snapshot", "A lista actions_available contém um formato incompatível.")
        age = max(0.0, time.time() - float(stamp))
        if require_fresh and age > 4.0:
            raise BridgeError(503, "game_not_connected", "O heartbeat de Balatro expirou.", {"age_seconds": round(age, 3)})
        self._last_snapshot_read = time.time()
        return data

    def health(self) -> dict:
        data = None
        age = None
        status = "disconnected"
        try:
            data = self.snapshot(require_fresh=False)
            age = max(0.0, time.time() - float(data["updated_unix"]))
            if age <= 4.0:
                status = "connected"
            else:
                status = "stale"
        except BridgeError as exc:
            self._last_error = exc.message
        with self._guard:
            if (status == "connected" and
                    self._last_error == "A ponte Lua ainda não reconheceu esta sessão da API."):
                self._last_error = None
            pending = self._pending_id
            requests = self._request_count
            actions = self._action_count
            last_error = self._last_error
            last_action_at = self._last_action_at
        proton = Path(os.environ.get("DERISOR_PROTON_VERSION", ""))
        proton_version = proton.read_text(encoding="utf-8", errors="replace").strip() if proton.is_file() else None
        return {
            "schema_version": SCHEMA_VERSION,
            "api_version": API_VERSION,
            "learning": {"schema_version": 1, **self.learning.capture(),
                         "game_capture_supported": (data or {}).get("diagnostics", {}).get("learning_schema_version") == 1},
            "server": {"status": "running", "host": HOST, "port": self.server_port},
            "balatro": {
                "connection": status,
                "last_heartbeat_age_seconds": round(age, 3) if age is not None else None,
                "session_id": (data or {}).get("session_id") if data else None,
                "phase": ((data or {}).get("state") or {}).get("phase") if data else None,
                "bridge_version": (data or {}).get("bridge_version") if data else None,
                "session_match": bool(data and data.get("session_id") == self.session_id),
            },
            "diagnostics": {
                "ipc_directory": str(self.ipc_dir),
                "proton_version": proton_version,
                "requests_seen": requests,
                "actions_dispatched": actions,
                "pending_action_id": pending,
                "last_action_at": last_action_at,
                "last_error": last_error,
            },
        }

    @staticmethod
    def _validate_action(value: object) -> dict:
        if not isinstance(value, dict):
            raise BridgeError(400, "invalid_action", "action deve ser um objeto JSON.")
        kind = value.get("type")
        if not isinstance(kind, str) or kind not in ACTION_TYPES:
            raise BridgeError(400, "invalid_action_type", "Tipo de ação desconhecido.", {"allowed": sorted(ACTION_TYPES)})
        # Reject executable payloads and fields that are not part of the small
        # action vocabulary. Game-specific identifiers are data only.
        allowed = {
            "start_run": {"type", "stake", "deck", "seed", "replace_saved"},
            "continue_run": {"type"},
            "select_blind": {"type", "blind"},
            "skip_blind": {"type", "blind"},
            "play_cards": {"type", "cards"},
            "discard_cards": {"type", "cards"},
            "select_cards": {"type", "cards"},
            "buy_item": {"type", "id"},
            "buy_and_use_item": {"type", "id"},
            "sell_item": {"type", "id"},
            "reroll_shop": {"type"},
            "use_consumable": {"type", "id", "cards"},
            "reorder_cards": {"type", "area", "order"},
            "sort_hand": {"type", "mode"},
            "reorder_jokers": {"type", "order"},
            "cash_out": {"type"},
            "choose_pack_item": {"type", "id", "cards"},
            "skip_pack": {"type"},
            "return_to_menu": {"type", "run_id", "abandon"},
        }[kind]
        extra = sorted(set(value) - allowed)
        if extra:
            raise BridgeError(400, "unknown_action_fields", "A ação contém campos não permitidos.", {"fields": extra})
        if kind in {"play_cards", "discard_cards", "select_cards"}:
            cards = value.get("cards")
            if not isinstance(cards, list) or len(cards) > 20 or any(not isinstance(card, str) or len(card) > 160 for card in cards):
                raise BridgeError(400, "invalid_card_ids", "cards deve ser uma lista de IDs de cartas.")
            if len(set(cards)) != len(cards):
                raise BridgeError(400, "duplicate_card_ids", "A lista cards não pode repetir IDs.")
        if kind in {"use_consumable", "choose_pack_item"} and "cards" in value:
            cards = value["cards"]
            if not isinstance(cards, list) or len(cards) > 20 or any(not isinstance(card, str) or len(card) > 160 for card in cards):
                raise BridgeError(400, "invalid_card_ids", "cards deve ser uma lista de IDs de cartas.")
            if len(set(cards)) != len(cards):
                raise BridgeError(400, "duplicate_card_ids", "A lista cards não pode repetir IDs.")
        if kind in {"buy_item", "buy_and_use_item", "sell_item", "use_consumable", "choose_pack_item"}:
            if not isinstance(value.get("id"), str) or not value["id"] or len(value["id"]) > 160:
                raise BridgeError(400, "invalid_item_id", "A ação exige um ID de item válido.")
        if kind in {"select_blind", "skip_blind"} and value.get("blind") not in ("Small", "Big", "Boss"):
            raise BridgeError(400, "invalid_blind", "blind deve ser Small, Big ou Boss.")
        if kind == "start_run":
            if "stake" in value and (type(value["stake"]) is not int or not 1 <= value["stake"] <= 8):
                raise BridgeError(400, "invalid_stake", "stake deve ser um inteiro entre 1 e 8.")
            if "deck" in value and (not isinstance(value["deck"], str) or len(value["deck"]) > 80):
                raise BridgeError(400, "invalid_deck", "deck deve ser um identificador curto.")
        if kind == 'start_run':
            seed=value.get('seed')
            if 'seed' in value and (not isinstance(seed,str) or len(seed)!=8 or not seed.isascii() or not seed.isalnum() or seed.upper()!=seed):
                raise BridgeError(400,'invalid_seed','seed must contain exactly eight uppercase ASCII letters/digits')
            if 'replace_saved' in value and (type(value['replace_saved']) is not bool or seed is None):
                raise BridgeError(400,'invalid_replace_saved','replace_saved requires an explicit seed and boolean')
        if kind == 'return_to_menu':
            if 'run_id' in value and (not isinstance(value['run_id'],str) or not value['run_id'] or len(value['run_id'])>200):
                raise BridgeError(400,'invalid_run_id','run_id is invalid')
            if 'abandon' in value and (type(value['abandon']) is not bool or not value.get('run_id')):
                raise BridgeError(400,'invalid_abandon','abandon requires the current API-started run_id')
        if kind == "sort_hand" and value.get("mode") not in ("rank", "suit"):
            raise BridgeError(400,"invalid_sort_mode","mode deve ser rank ou suit.")
        if kind == "reorder_cards":
            if value.get("area") != "hand":
                raise BridgeError(400, "invalid_area", "area deve ser hand.")
            order = value.get("order")
            if not isinstance(order, list) or len(order) > 20 or any(not isinstance(x, str) or len(x) > 160 for x in order):
                raise BridgeError(400, "invalid_order", "order deve ser uma lista de IDs.")
            if len(set(order)) != len(order):
                raise BridgeError(400, "duplicate_order_ids", "order não pode repetir IDs.")
        if kind == "reorder_jokers":
            order = value.get("order")
            if not isinstance(order, list) or len(order) > 20 or any(not isinstance(x, str) or len(x) > 160 for x in order):
                raise BridgeError(400, "invalid_order", "order deve ser uma lista de IDs.")
            if len(set(order)) != len(order):
                raise BridgeError(400, "duplicate_order_ids", "order não pode repetir IDs.")
        return value

    def _read_result(self, request_id: str) -> dict | None:
        path = self.outbox / f"{request_id}.json"
        try:
            if path.exists() and path.stat().st_size > MAX_SNAPSHOT:
                raise ValueError("result file exceeds the 64 KiB IPC limit")
            raw = path.read_text(encoding="utf-8")
            if len(raw.encode("utf-8")) > MAX_SNAPSHOT:
                raise ValueError("result file exceeds the 64 KiB IPC limit")
            data = strict_json_loads(raw)
        except FileNotFoundError:
            return None
        except (OSError, UnicodeError, ValueError) as exc:
            self._last_error = f"{path.name}: {exc}"
            return None
        if not isinstance(data, dict) or data.get("id") != request_id or data.get("session_id") != self.session_id:
            return None
        try:
            path.unlink()
        except OSError:
            pass
        return data

    def _refresh_pending(self) -> None:
        with self._guard:
            request_id = self._pending_id
        if not request_id:
            return
        result = self._read_result(request_id)
        if result is None:
            return
        with self._guard:
            record = self._records.get(request_id)
            if record is not None:
                record["result"] = result
                record["status"] = "completed"
            if self._pending_id == request_id:
                self._pending_id = None
                self._pending_key = None

    def action_status(self, request_id: str) -> dict:
        if not request_id or len(request_id) > 96:
            raise BridgeError(400, "invalid_request_id", "ID de solicitação inválido.")
        self._refresh_pending()
        with self._guard:
            record = self._records.get(request_id)
            if record is None:
                raise BridgeError(404, "action_not_found", "A solicitação não está nesta sessão da API.")
            return {"schema_version": SCHEMA_VERSION, "request_id": request_id,
                    "status": record["status"], "result": record.get("result")}

    def dispatch(self, action: dict, expected_revision: object, idempotency_key: str | None) -> tuple[int, dict]:
        if type(expected_revision) is not int or expected_revision < 0:
            raise BridgeError(400, "invalid_revision", "expected_revision deve ser um inteiro não negativo.")
        action = self._validate_action(action)
        key = idempotency_key or secrets.token_urlsafe(18)
        if not isinstance(key, str) or not 1 <= len(key) <= 128 or any(ord(ch) < 33 or ord(ch) > 126 for ch in key):
            raise BridgeError(400, "invalid_idempotency_key", "Idempotency-Key deve conter de 1 a 128 caracteres imprimíveis.")
        fingerprint = hashlib.sha256(json_bytes({"revision": expected_revision, "action": action})).hexdigest()
        self._refresh_pending()
        with self._guard:
            prior = self._keys.get(key)
            if prior:
                prior_fingerprint, prior_id = prior
                if prior_fingerprint != fingerprint:
                    raise BridgeError(409, "idempotency_conflict", "A mesma chave foi usada com outro conteúdo.")
                rec = self._records[prior_id]
                result = rec.get("result")
                if result:
                    return self._http_result(result)
                return 202, {"schema_version": SCHEMA_VERSION, "request_id": prior_id, "status": "pending"}
            if self._pending_id:
                raise BridgeError(409, "action_pending", "Uma ação anterior ainda está aguardando resposta do jogo.", {
                    "request_id": self._pending_id,
                })
            snap = self.snapshot()
            if snap.get("action_revision") != expected_revision:
                raise BridgeError(409, "stale_state", "O estado mudou desde a consulta de ações.", {
                    "expected_revision": expected_revision, "current_revision": snap.get("action_revision"),
                })
            self._request_count += 1
            request_id = secrets.token_hex(16)
            command = {
                "schema_version": SCHEMA_VERSION,
                "session_id": self.session_id,
                "id": request_id,
                "expected_revision": expected_revision,
                "action": action,
                "created_unix": time.time(),
                "expires_unix": time.time() + 60.0,
            }
            self._write_atomic(self.inbox / f"{request_id}.json", command)
            self._action_count += 1
            self._last_action_at = utc_now()
            self._pending_id = request_id
            self._pending_key = key
            self._records[request_id] = {"status": "pending", "fingerprint": fingerprint}
            self._keys[key] = (fingerprint, request_id)
        deadline = time.monotonic() + MAX_WAIT_SECONDS
        while time.monotonic() < deadline:
            self._refresh_pending()
            with self._guard:
                rec = self._records[request_id]
                result = rec.get("result")
            if result is not None:
                return self._http_result(result)
            time.sleep(0.05)
        return 202, {"schema_version": SCHEMA_VERSION, "request_id": request_id, "status": "pending",
                     "poll": f"/action/{request_id}"}

    @staticmethod
    def _http_result(result: dict) -> tuple[int, dict]:
        status = result.get("http_status")
        if type(status) is not int or not 200 <= status <= 599:
            status = 200 if result.get("ok") else 409
        body = {"schema_version": SCHEMA_VERSION, "request_id": result.get("id"),
                "status": "completed", "ok": bool(result.get("ok")),
                "action": result.get("action"), "message": result.get("message"),
                "state_revision_before": result.get("state_revision_before"),
                "action_revision_before": result.get("action_revision_before"),
                "state_revision_after": result.get("state_revision_after"),
                "action_revision_after": result.get("action_revision_after"),
                "game_state": result.get("game_state")}
        if not body["ok"]:
            body["error"] = {"code": result.get("code", "action_rejected"),
                             "message": result.get("message", "Balatro rejeitou a ação.")}
        return status, body

    def get_decision(self, **overrides) -> dict:
        snap = self.snapshot()
        if self.engine_root is None:
            raise BridgeError(503, "engine_unavailable", "DERRISOR_ROOT não aponta para o motor C.")
        try:
            from engine_adapter import choose
            from Buyer.policies import hand_policy, hand_snapshot
            from Buyer.profiles import snapshot
            profile = snapshot()
            response = choose(hand_snapshot(snap, profile), self.engine_root, **hand_policy(profile, overrides))
        except Exception as exc:  # Keep engine diagnostics structured; never fall back to Python logic.
            with self._guard:
                self._last_error = f"Derisor C decision failed: {type(exc).__name__}: {exc}"
            raise BridgeError(422, "engine_rejected_snapshot", "O motor C não aceitou este snapshot observado.", {
                "reason": str(exc),
            }) from exc
        with self._guard:
            if self._last_error and self._last_error.startswith("Derisor C decision failed:"):
                self._last_error = None
        return {"schema_version": SCHEMA_VERSION, "state_revision": snap.get("state_revision"),
                "action_revision": snap.get("action_revision"), "decision": response}

    def stop(self) -> None:
        with self._guard:
            self._closed = True


class ApiServer(ThreadingHTTPServer):
    address_family = socket.AF_INET
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, port: int, bridge: IPCBridge):
        self.bridge = bridge
        super().__init__((HOST, port), RequestHandler)
        self.server_port = self.server_address[1]
        bridge.server_port = self.server_port

    def service_actions(self):
        try:
            self.bridge.learning.ingest()
            if time.monotonic() - self.bridge._learning_heartbeat > 5:
                with self.bridge._guard:
                    self.bridge._publish_session()
        except (OSError, RuntimeError, sqlite3.Error):
            logging.exception("Learning journal ingestion failed")

    def server_close(self):
        self.bridge.learning.worker.shutdown(wait=False, cancel_futures=True)
        super().server_close()


class RequestHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "DerisorBridge/" + API_VERSION
    sys_version = ""

    @property
    def bridge(self) -> IPCBridge:
        return self.server.bridge  # type: ignore[attr-defined]

    def log_message(self, fmt: str, *args) -> None:
        logging.info("%s %s", self.client_address[0], fmt % args)

    def _send(self, status: int, value: object) -> None:
        payload = json_bytes(value)
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(payload)

    def _error(self, exc: BridgeError) -> None:
        self._send(exc.status, {"schema_version": SCHEMA_VERSION,
                               "error": {"code": exc.code, "message": exc.message, "details": exc.details}})

    def _learning(self):
        journal = self.bridge.learning
        url = urlsplit(self.path)
        route = url.path.removeprefix("/learning/v1/").split("/")
        method = self.command
        try:
            if method != "GET":
                origin = self.headers.get("Origin")
                if origin and origin != f"http://127.0.0.1:{self.server.server_port}":
                    raise LearningError(403, "Origem não autorizada.")
            if method in ("POST", "PUT"):
                if self.headers.get_content_type() != "application/json":
                    raise LearningError(415, "Envie Content-Type: application/json.")
                length = self.headers.get("Content-Length", "")
                if not length.isdigit() or not 0 < int(length) <= MAX_BODY:
                    raise LearningError(413, "Corpo ausente ou maior que 16 KiB.")
                body = strict_json_loads(self.rfile.read(int(length)).decode("utf-8"))
                if not isinstance(body, dict):
                    raise LearningError(400, "Envie um objeto JSON.")
            if route == ["capture"] and method == "GET":
                value = journal.capture()
            elif route == ["capture"] and method == "PUT":
                if set(body) != {"enabled"} or type(body["enabled"]) is not bool:
                    raise LearningError(400, "Informe enabled como booleano.")
                value = self.bridge.set_capture(body["enabled"])
            elif route == ["runs"] and method == "GET":
                value = {"runs": journal.runs()}
            elif len(route) == 2 and route[0] == "runs" and method == "GET":
                journal.events(route[1], limit=1)
                value = {"run": next((row for row in journal.runs() if row["id"] == route[1]), None)}
            elif len(route) == 3 and route[0] == "runs" and route[2] == "events" and method == "GET":
                params = parse_qs(url.query)
                after, limit = int(params.get("after", ["0"])[0]), int(params.get("limit", ["25"])[0])
                if not 0 <= after <= 2**31 or not 1 <= limit <= 50:
                    raise LearningError(400, "Cursor ou limite inválido.")
                events = journal.events(route[1], after, limit)
                value = {"events": events, "next_cursor": events[-1]["sequence"] if events else None}
            elif len(route) == 2 and route[0] == "runs" and method == "DELETE":
                value = journal.discard(route[1])
            elif len(route) == 3 and route[0] == "runs" and route[2] == "analyze" and method == "POST":
                value = journal.analyze(route[1], body.get("profile"))
            elif len(route) == 2 and route[0] == "analyses" and method == "GET":
                value = journal.analysis(route[1])
            elif len(route) == 3 and route[0] == "analyses" and route[2] == "incorporate" and method == "POST":
                value = journal.incorporate(route[1], body, self.headers.get("Idempotency-Key"))
            else:
                raise LearningError(404, "Rota de aprendizagem desconhecida.")
            self._send(202 if value.get("status") == "pending" else 200,
                       {"schema_version": 1, **value})
        except LearningError as exc:
            self._error(BridgeError(exc.status, "learning_error", str(exc)))
        except (ValueError, TypeError, KeyError) as exc:
            self._error(BridgeError(409 if type(exc).__name__ == "RevisionConflict" else 400,
                                    "learning_request_invalid", str(exc)))

    def do_PUT(self):
        self._learning()

    def do_DELETE(self):
        self._learning()

    def do_GET(self) -> None:  # noqa: N802
        path = urlsplit(self.path).path
        try:
            if path.startswith("/learning/v1/"):
                self._learning()
            elif path == "/health":
                self._send(200, self.bridge.health())
            elif path == "/state":
                self._send(200, self.bridge.snapshot())
            elif path == "/actions/available":
                snap = self.bridge.snapshot()
                self._send(200, {"schema_version": SCHEMA_VERSION,
                                 "state_revision": snap.get("state_revision"),
                                 "action_revision": snap.get("action_revision"),
                                 "phase": (snap.get("state") or {}).get("phase"),
                                 "actions": snap.get("actions_available", [])})
            elif path == "/decision":
                try:
                    query = parse_qs(urlsplit(self.path).query, keep_blank_values=True, strict_parsing=True)
                except ValueError as exc:
                    raise BridgeError(400, "invalid_decision_policy", "Parâmetros de política inválidos.") from exc
                if set(query) - {"fewest_cards", "allow_discard"}:
                    raise BridgeError(400, "invalid_decision_policy", "Parâmetro de política desconhecido.",
                                      {"fields": sorted(set(query) - {"fewest_cards", "allow_discard"})})
                if any(len(values) != 1 or values[0] not in ("true", "false")
                       for values in query.values()):
                    raise BridgeError(400, "invalid_decision_policy", "Políticas devem ser true ou false.")
                policy = {key: values[0] == "true" for key, values in query.items()}
                self._send(200, self.bridge.get_decision(**policy))
            elif path.startswith("/action/"):
                self._send(200, self.bridge.action_status(path.rsplit("/", 1)[-1]))
            else:
                self._send(404, {"schema_version": SCHEMA_VERSION,
                                 "error": {"code": "not_found", "message": "Endpointo não encontrado."}})
        except BridgeError as exc:
            self._error(exc)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            logging.exception("Unhandled GET error")
            self._send(500, {"schema_version": SCHEMA_VERSION,
                             "error": {"code": "internal_error", "message": "Erro interno do adaptador."}})

    def do_POST(self) -> None:  # noqa: N802
        if urlsplit(self.path).path.startswith("/learning/v1/"):
            self._learning()
            return
        if urlsplit(self.path).path != "/action":
            self._send(404, {"schema_version": SCHEMA_VERSION,
                             "error": {"code": "not_found", "message": "Endpointo não encontrado."}})
            return
        try:
            if self.headers.get_content_type() != "application/json":
                raise BridgeError(415, "unsupported_media_type", "Envie Content-Type: application/json.")
            length = self.headers.get("Content-Length")
            if length is None or not length.isdigit() or int(length) > MAX_BODY:
                raise BridgeError(413, "invalid_content_length", "Corpo ausente ou maior que 16 KiB.")
            raw = self.rfile.read(int(length))
            try:
                value = strict_json_loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, ValueError) as exc:
                raise BridgeError(400, "invalid_json", "Corpo não contém JSON UTF-8 válido.") from exc
            if (not isinstance(value, dict) or type(value.get("schema_version")) is not int
                    or value.get("schema_version") != SCHEMA_VERSION):
                raise BridgeError(400, "invalid_schema", "schema_version deve ser 1.")
            unknown = set(value) - {"schema_version", "expected_revision", "action"}
            if unknown:
                raise BridgeError(400, "unknown_request_fields", "O envelope contém campos não permitidos.", {"fields": sorted(unknown)})
            status, result = self.bridge.dispatch(value.get("action"), value.get("expected_revision"),
                                                  self.headers.get("Idempotency-Key"))
            self._send(status, result)
        except BridgeError as exc:
            self._error(exc)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            logging.exception("Unhandled POST error")
            self._send(500, {"schema_version": SCHEMA_VERSION,
                             "error": {"code": "internal_error", "message": "Erro interno do adaptador."}})


def serve(port: int, ipc_dir: Path, engine_root: Path | None, log_file: Path | None) -> int:
    if not 1 <= port <= 65535:
        raise SystemExit("Porta deve estar entre 1 e 65535.")
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        logging.basicConfig(filename=log_file, level=logging.INFO,
                            format="%(asctime)s %(levelname)s %(message)s")
    else:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    bridge = IPCBridge(ipc_dir, engine_root)
    server = ApiServer(port, bridge)
    print(f"Derisor Bridge API em http://{HOST}:{server.server_port}", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        bridge.stop()
        server.server_close()
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve", action="store_true", help="inicia a API local")
    parser.add_argument("--port", type=int, default=int(os.environ.get("DERISOR_BRIDGE_PORT", "8765")))
    parser.add_argument("--ipc-dir", type=Path, default=Path(os.environ.get("DERISOR_IPC_DIR", default_ipc_dir())))
    parser.add_argument("--engine-root", type=Path, default=Path(os.environ.get("DERRISOR_ROOT", "")) if os.environ.get("DERRISOR_ROOT") else None)
    parser.add_argument("--log-file", type=Path, default=Path(os.environ["DERISOR_BRIDGE_LOG"]) if os.environ.get("DERISOR_BRIDGE_LOG") else None)
    args = parser.parse_args()
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    if not args.serve:
        parser.error("use --serve")
    return serve(args.port, args.ipc_dir, args.engine_root, args.log_file)


if __name__ == "__main__":
    raise SystemExit(main())
