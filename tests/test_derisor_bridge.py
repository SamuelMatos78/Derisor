"""Transport tests for Pairplay's Derisor Bridge HTTP adapter."""
import json
import io
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit

from pairplay.derisor_bridge import BridgeAPIError, DerisorBridgeClient


class _Handler(BaseHTTPRequestHandler):
    received = []
    pending_next = False

    def log_message(self, *_args):
        pass

    def _send(self, status, value):
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        parsed = urlsplit(self.path)
        if parsed.path == "/decision":
            self.received.append(("decision", parse_qs(parsed.query)))
            self._send(200, {"schema_version": 1, "action_revision": 8,
                             "decision": {"bridge_action": {"type": "play_cards", "cards": ["h1"]}}})
        elif parsed.path == "/action/req-1":
            self.received.append(("action_status", parsed.path))
            self._send(200, {"schema_version": 1, "status": "completed",
                             "result": {"status": "completed", "ok": True,
                                        "action": {"type": "play_cards", "cards": ["h1"]}}})
        else:
            self._send(200, {"schema_version": 1, "state": {"phase": "SELECTING_HAND"}})

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        self.received.append(("action", payload, self.headers.get("Idempotency-Key")))
        if self.pending_next:
            self.pending_next = False
            self._send(202, {"schema_version": 1, "request_id": "req-1", "status": "pending"})
            return
        self._send(200, {"schema_version": 1, "status": "completed", "ok": True,
                         "action": payload["action"], "message": "accepted"})


class DerisorBridgeClientTests(unittest.TestCase):
    def setUp(self):
        _Handler.received = []
        _Handler.pending_next = False
        try:self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        except PermissionError:self.skipTest('sandbox prohibits local listening sockets')
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.client = DerisorBridgeClient(f"http://127.0.0.1:{self.server.server_port}")

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_policy_flags_reach_decision_endpoint_and_action_revision_is_used(self):
        response = self.client.decision({"fewest_cards": True, "allow_discard": False})
        self.assertEqual(response["action_revision"], 8)
        self.assertEqual(_Handler.received[0], ("decision", {
            "fewest_cards": ["true"], "allow_discard": ["false"]}))

    def test_action_is_revision_guarded_and_has_idempotency_key(self):
        action = {"type": "play_cards", "cards": ["h1"]}
        result = self.client.dispatch(action, 8)
        self.assertTrue(result["ok"])
        name, payload, key = _Handler.received[-1]
        self.assertEqual(name, "action")
        self.assertEqual(payload, {"schema_version": 1, "expected_revision": 8, "action": action})
        self.assertEqual(len(key), 32)

    def test_rejects_incompatible_policy(self):
        with self.assertRaisesRegex(ValueError, "policy"):
            self.client.decision({"fewest_cards": 1, "allow_discard": False})

    def test_pending_action_is_polled_to_completion(self):
        _Handler.pending_next = True
        result = self.client.dispatch({"type": "play_cards", "cards": ["h1"]}, 8)
        self.assertTrue(result["ok"])
        self.assertIn(("action_status", "/action/req-1"), _Handler.received)


class BridgeErrorResponseTests(unittest.TestCase):
    def test_decision_timeout_is_distinguished_from_connection_refusal(self):
        from urllib.error import URLError
        from pairplay.balatrobot import AdapterError
        for error in (TimeoutError('timed out'), URLError(TimeoutError('timed out'))):
            with self.subTest(error=error), patch('pairplay.derisor_bridge.urlopen',side_effect=error):
                with self.assertRaisesRegex(AdapterError,r'GET /decision.*timed out after 20s'):
                    DerisorBridgeClient().decision({'fewest_cards':False,'allow_discard':True})
        with patch('pairplay.derisor_bridge.urlopen',side_effect=URLError(ConnectionRefusedError())):
            with self.assertRaisesRegex(AdapterError,'Cannot connect'):
                DerisorBridgeClient().health()

    def _reject(self, details):
        body = json.dumps({"schema_version": 1, "error": {
            "code": "engine_rejected_snapshot", "message": "Snapshot rejected",
            "details": details}}).encode()
        error = HTTPError("http://127.0.0.1:8765/decision", 422,
                          "Unprocessable Entity", {}, io.BytesIO(body))
        with patch("pairplay.derisor_bridge.urlopen", side_effect=error):
            DerisorBridgeClient().decision({"fewest_cards": False, "allow_discard": True})

    def test_engine_rejection_includes_the_actual_reason(self):
        with self.assertRaisesRegex(BridgeAPIError,
                "engine_rejected_snapshot: Snapshot rejected: edição de coringa sem suporte: 'foil'"):
            self._reject({"reason": "edição de coringa sem suporte: 'foil'"})

    def test_missing_or_invalid_reason_preserves_the_api_error(self):
        for details in (None, [], "wrong", {}, {"reason": None}, {"reason": 42}, {"reason": " "}):
            with self.subTest(details=details), self.assertRaisesRegex(BridgeAPIError,
                    "^Derisor Bridge engine_rejected_snapshot: Snapshot rejected$"):
                self._reject(details)


if __name__ == "__main__":
    unittest.main()
