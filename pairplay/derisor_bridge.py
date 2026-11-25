"""Small HTTP client for the local Derisor Bridge API."""
from __future__ import annotations

import json
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from .balatrobot import AdapterError, InvalidResponse


class BridgeAPIError(AdapterError):
    """The Derisor Bridge rejected a request or returned an API error."""


class DerisorBridgeClient:
    def __init__(self, endpoint="http://127.0.0.1:8765", timeout=20):
        if not isinstance(endpoint, str) or not endpoint.startswith(("http://", "https://")):
            raise ValueError("Derisor Bridge endpoint must be an http(s) URL")
        self.endpoint = endpoint.rstrip("/")
        self.timeout = timeout

    def _request(self, method, path, payload=None, headers=None):
        body = None if payload is None else json.dumps(payload, allow_nan=False).encode("utf-8")
        request_headers = {"Accept": "application/json"}
        if body is not None:
            request_headers["Content-Type"] = "application/json"
        if headers:
            request_headers.update(headers)
        request = Request(self.endpoint + path, data=body, headers=request_headers, method=method)
        try:
            with urlopen(request, timeout=self.timeout) as response:
                status = response.status
                raw = response.read()
        except HTTPError as error:
            raw = error.read()
            try:
                value = json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise BridgeAPIError(f"Derisor Bridge HTTP {error.code}: invalid error response") from error
            detail = value.get("error") if isinstance(value, dict) else None
            code = detail.get("code") if isinstance(detail, dict) else "api_error"
            message = detail.get("message") if isinstance(detail, dict) else None
            details = detail.get("details") if isinstance(detail, dict) else None
            reason = details.get("reason") if isinstance(details, dict) else None
            if isinstance(reason, str) and reason.strip():
                message = f"{message or error.reason}: {reason}"
            raise BridgeAPIError(f"Derisor Bridge {code}: {message or error.reason}") from error
        except (URLError, TimeoutError, OSError) as error:
            if isinstance(error, TimeoutError) or (isinstance(error, URLError) and
                                                   isinstance(error.reason, TimeoutError)):
                raise AdapterError(f"Derisor Bridge {method} {path} timed out after {self.timeout}s "
                                   f"at {self.endpoint}; no response was received") from error
            raise AdapterError(f"Cannot connect to Derisor Bridge at {self.endpoint}: {error}") from error
        try:
            value = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise InvalidResponse("Derisor Bridge returned invalid JSON") from error
        if not isinstance(value, dict) or value.get("schema_version") != 1:
            raise InvalidResponse("Derisor Bridge returned an incompatible response envelope")
        return status, value

    def health(self):
        return self._request("GET", "/health")[1]

    def state(self):
        return self._request("GET", "/state")[1]

    def decision(self, policy, *, snapshot=None):
        """An observed snapshot uses local C; omitted snapshots retain the RPC API."""
        if set(policy) != {"fewest_cards", "allow_discard"} or any(type(v) is not bool for v in policy.values()):
            raise ValueError("Bridge policy requires boolean fewest_cards and allow_discard")
        if snapshot is not None:
            from .native_bridge import decision
            return decision(snapshot, policy)
        query = urlencode({key: "true" if value else "false" for key, value in policy.items()})
        return self._request("GET", "/decision?" + query)[1]

    def dispatch(self, action, expected_revision):
        if type(expected_revision) is not int or expected_revision < 0:
            raise InvalidResponse("Bridge action revision is missing or invalid")
        status, response = self._request(
            "POST", "/action",
            {"schema_version": 1, "expected_revision": expected_revision, "action": action},
            {"Idempotency-Key": uuid.uuid4().hex},
        )
        if status == 202:
            request_id = response.get("request_id")
            if not isinstance(request_id, str) or not request_id:
                raise InvalidResponse("Pending Bridge action has no request_id")
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                time.sleep(0.25)
                _, status_response = self._request("GET", "/action/" + request_id)
                state = status_response.get("status")
                if state == "completed":
                    response = status_response.get("result")
                    if not isinstance(response, dict):
                        raise InvalidResponse("Completed Bridge action has no result")
                    break
                if state != "pending":
                    raise InvalidResponse(f"Unexpected Bridge action status: {state!r}")
            else:
                raise AdapterError(f"Bridge action {request_id} did not complete within 60 seconds")
        if response.get("status") != "completed" or response.get("ok") is not True:
            error = response.get("error")
            message = error.get("message") if isinstance(error, dict) else "action was not acknowledged"
            raise BridgeAPIError(f"Derisor Bridge rejected the action: {message}")
        return response
