from __future__ import annotations

import json
import tempfile
import threading
import time
import unittest
from unittest.mock import ANY, patch
from pathlib import Path
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server import ACTION_TYPES, ApiServer, BridgeError, IPCBridge


def snapshot(session_id: str, *, action_revision: int = 7) -> dict:
    return {
        "schema_version": 1,
        "bridge_version": "1.0.0",
        "session_id": session_id,
        "connected": True,
        "updated_unix": time.time(),
        "state_revision": 11,
        "action_revision": action_revision,
        "state": {"phase": "MENU", "busy": False},
        "actions_available": [{"type": "start_run", "parameters": {}, "preconditions": [], "choices": []}],
        "diagnostics": {"loaded": True, "errors": 0, "last_error": None},
    }


class BridgeApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory(prefix="derisor-bridge-test-")
        self.root = Path(self.temp.name)
        self.bridge = IPCBridge(self.root / "ipc")
        self.server = ApiServer(0, self.bridge)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.base = f"http://127.0.0.1:{self.server.server_port}"

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)
        self.temp.cleanup()

    def publish_snapshot(self, revision: int = 7) -> None:
        data = snapshot(self.bridge.session_id, action_revision=revision)
        (self.bridge.ipc_dir / "state.json").write_text(json.dumps(data), encoding="utf-8")

    def get(self, path: str):
        with urlopen(self.base + path, timeout=2) as response:
            return response.status, json.loads(response.read())

    def post(self, envelope: dict, key: str | None = None):
        headers = {"Content-Type": "application/json"}
        if key:
            headers["Idempotency-Key"] = key
        request = Request(self.base + "/action", data=json.dumps(envelope).encode(), headers=headers, method="POST")
        with urlopen(request, timeout=3) as response:
            return response.status, json.loads(response.read())

    def test_bind_is_only_ipv4_loopback_and_supports_clean_restart(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        self.assertTrue(self.server.allow_reuse_address)
        self.assertEqual(self.bridge.server_port, self.server.server_port)

    def test_health_is_real_server_status_without_game(self):
        status, value = self.get("/health")
        self.assertEqual(status, 200)
        self.assertEqual(value["schema_version"], 1)
        self.assertEqual(value["server"]["host"], "127.0.0.1")
        self.assertEqual(value["balatro"]["connection"], "disconnected")

    def test_health_clears_transient_session_error_after_heartbeat(self):
        self.bridge._last_error = "A ponte Lua ainda não reconheceu esta sessão da API."
        self.publish_snapshot()
        status, value = self.get("/health")
        self.assertEqual(status, 200)
        self.assertEqual(value["balatro"]["connection"], "connected")
        self.assertEqual(value["balatro"]["session_id"], self.bridge.session_id)
        self.assertIsNone(value["diagnostics"]["last_error"])

    def test_state_requires_current_game_heartbeat(self):
        with self.assertRaises(HTTPError) as caught:
            urlopen(self.base + "/state", timeout=2)
        self.assertEqual(caught.exception.code, 503)
        caught.exception.close()
        self.publish_snapshot()
        status, value = self.get("/state")
        self.assertEqual(status, 200)
        self.assertEqual(value["state"]["phase"], "MENU")

    def test_actions_available_exposes_current_revision_and_legal_actions(self):
        self.publish_snapshot()
        status, value = self.get("/actions/available")
        self.assertEqual(status, 200)
        self.assertEqual(value["action_revision"], 7)
        self.assertEqual(value["phase"], "MENU")
        self.assertEqual(value["actions"][0]["type"], "start_run")

    def test_decision_forwards_existing_policy_flags_and_clears_old_engine_error(self):
        self.publish_snapshot()
        self.bridge.engine_root = self.root
        self.bridge._last_error = "Derisor C decision failed: SnapshotError: previous snapshot"
        with patch("engine_adapter.choose", return_value={"bridge_action": {"type": "play_cards", "cards": ["h1"]}}) as choose:
            status, value = self.get("/decision?fewest_cards=true&allow_discard=false")
        self.assertEqual(status, 200)
        self.assertEqual(value["decision"]["bridge_action"]["type"], "play_cards")
        choose.assert_called_once_with(ANY, self.root,
                                       fewest_cards=True, allow_discard=False)
        self.assertIsNone(self.bridge._last_error)

    def test_decision_rejects_invalid_policy_query(self):
        self.publish_snapshot()
        for path in ("/decision?fewest_cards=yes", "/decision?fewest_cards=true&fewest_cards=false",
                     "/decision?unexpected=true"):
            with self.subTest(path=path), self.assertRaises(HTTPError) as caught:
                self.get(path)
            self.assertEqual(caught.exception.code, 400)
            value = json.loads(caught.exception.read())
            caught.exception.close()
            self.assertEqual(value["error"]["code"], "invalid_decision_policy")

    def test_actions_are_rejected_for_unknown_fields_and_stale_revision(self):
        self.publish_snapshot()
        with self.assertRaises(BridgeError) as caught:
            self.bridge.dispatch({"type": "start_run", "lua": "return os.execute('id')"}, 7, None)
        self.assertEqual(caught.exception.code, "unknown_action_fields")
        with self.assertRaises(BridgeError) as caught:
            self.bridge.dispatch({"type": "start_run"}, 6, None)
        self.assertEqual(caught.exception.code, "stale_state")

    def test_instant_purchase_action_uses_the_fixed_id_payload(self):
        action = {"type": "buy_and_use_item", "id": "shop:tarot:1"}
        self.assertIs(IPCBridge._validate_action(action), action)
        with self.assertRaises(BridgeError) as caught:
            IPCBridge._validate_action({**action, "lua": "return true"})
        self.assertEqual(caught.exception.code, "unknown_action_fields")

    def test_published_json_schema_matches_the_server_action_vocabulary(self):
        schema = json.loads((Path(__file__).resolve().parents[1] / "api.schema.json").read_text(encoding="utf-8"))
        variants = schema["$defs"]["action"]["oneOf"]
        action_schemas = [schema["$defs"][variant["$ref"].rsplit("/", 1)[-1]] for variant in variants]
        published = {item["properties"]["type"]["const"] for item in action_schemas}
        self.assertEqual(published, ACTION_TYPES)
        self.assertTrue(all(item["additionalProperties"] is False for item in action_schemas))

    def test_action_dispatch_is_acknowledged_and_idempotent(self):
        self.publish_snapshot()
        envelope = {"schema_version": 1, "expected_revision": 7,
                    "action": {"type": "start_run", "stake": 1}}
        response_box: list[tuple[int, dict]] = []

        def request_action():
            response_box.append(self.post(envelope, "unit-action-001"))

        worker = threading.Thread(target=request_action, daemon=True)
        worker.start()
        deadline = time.monotonic() + 2
        commands = []
        while time.monotonic() < deadline:
            commands = list(self.bridge.inbox.glob("*.json"))
            if commands:
                break
            time.sleep(0.01)
        self.assertEqual(len(commands), 1)
        command = json.loads(commands[0].read_text(encoding="utf-8"))
        ack = {"schema_version": 1, "session_id": self.bridge.session_id,
               "id": command["id"], "ok": True, "http_status": 200,
               "action": command["action"], "message": "test acknowledgement",
               "state_revision_before": 11, "action_revision_before": 7,
               "state_revision_after": 12, "action_revision_after": 8,
               "game_state": {"phase": "BLIND_SELECT"}}
        (self.bridge.outbox / f"{command['id']}.json").write_text(json.dumps(ack), encoding="utf-8")
        worker.join(timeout=2)
        self.assertFalse(worker.is_alive())
        self.assertEqual(response_box[0][0], 200)
        self.assertEqual(response_box[0][1]["ok"], True)
        self.assertEqual(self.bridge._action_count, 1)
        self.assertIsNotNone(self.bridge._last_action_at)

        # A retry with the same key replays the original result without writing
        # a second command, even though a real game would have changed revision.
        status, retry = self.post(envelope, "unit-action-001")
        self.assertEqual(status, 200)
        self.assertEqual(retry["request_id"], command["id"])
        self.assertEqual(len(list(self.bridge.inbox.glob("*.json"))), 1)
        self.assertEqual(self.bridge._action_count, 1)

        changed = {"schema_version": 1, "expected_revision": 7,
                   "action": {"type": "start_run", "stake": 2}}
        with self.assertRaises(HTTPError) as caught:
            self.post(changed, "unit-action-001")
        self.assertEqual(caught.exception.code, 409)
        conflict = json.loads(caught.exception.read())
        caught.exception.close()
        self.assertEqual(conflict["error"]["code"], "idempotency_conflict")

    def test_schema_and_content_type_errors_are_structured(self):
        request = Request(self.base + "/action", data=b"{}", headers={"Content-Type": "text/plain"}, method="POST")
        with self.assertRaises(HTTPError) as caught:
            urlopen(request, timeout=2)
        self.assertEqual(caught.exception.code, 415)
        value = json.loads(caught.exception.read())
        caught.exception.close()
        self.assertEqual(value["error"]["code"], "unsupported_media_type")

        duplicate = (b'{"schema_version":1,"schema_version":1,'
                     b'"expected_revision":7,"action":{"type":"start_run"}}')
        request = Request(self.base + "/action", data=duplicate,
                          headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(HTTPError) as caught:
            urlopen(request, timeout=2)
        self.assertEqual(caught.exception.code, 400)
        value = json.loads(caught.exception.read())
        caught.exception.close()
        self.assertEqual(value["error"]["code"], "invalid_json")


if __name__ == "__main__":
    unittest.main()
