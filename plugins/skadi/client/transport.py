"""Fixed Skadi HTTPS routes. No proxy, redirects, cookies or HTTP traces."""

import http.client
import json
import os
import re
import socket
import ssl
import threading
import time
from contextlib import contextmanager
from urllib.parse import urlencode, urlsplit


class Refused(Exception):
    """Only fixed messages constructed here may reach the harness."""

    def __init__(self, code, message):
        self.code = code
        self.message = message
        self.partial = {}
        super().__init__(message)


def require(
    condition,
    code="invalid_response",
    message="Unexpected Skadi response. Check the installation and endpoint.",
):
    if not condition:
        raise Refused(code, message)


def origin(url):
    label = r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?"
    if (
        not re.fullmatch(rf"https://{label}(?:\.{label})*(?::[1-9][0-9]{{0,4}})?/mcp", url)
        or urlsplit(url).port == 443
        or len(urlsplit(url).hostname) > 253
    ):
        raise ValueError("Use a canonical HTTPS endpoint ending in /mcp.")
    return url[:-4]


VERSION = "0.4.1"


SCOPES = (
    "audits:read evidence:read evidence:write assessment:read assessment:write "
    "map:confirm cpa:read cpa:submit responses:write"
)
MAP_EDIT_SCOPE = "map:write"
AUTH = "Call skadi_connect to sign in and review audit access and the current policy in your browser."
NETWORK = "Check the Skadi service and TLS trust. Check existing operations before retrying a write."
CAPACITY = "Wait a minute and check the existing operation before retrying."
TIME_LIMIT = "Check the existing operation, then retry with exactly the same arguments."


MAP_TOOLS = frozenset({
    "get_enterprise_map", "get_enterprise_map_overview", "list_enterprise_map_items",
    "get_enterprise_map_item", "preview_enterprise_map_change", "apply_enterprise_map_change",
    "update_enterprise_map_statement",
})
MAP_ERRORS = {
    "access_denied": "Skadi denied the action.",
    "authorization_changed": "Verify the audit's current permissions in Skadi.",
    "capacity": CAPACITY,
    "conflict": "Read current state before trying again.",
    "engagement_archived": "This audit is archived.",
    "idempotency_conflict": "This key already identifies a different action.",
    "insufficient_scope": "Reconnect in Skadi with the required permission.",
    "invalid_input": "Check the tool arguments.",
    "map_edit_already_withdrawn": "This edit was already undone.",
    "map_edit_depended_on": "A later map edit depends on this change.",
    "map_edit_invalid": "Check the indicated change against the current map.",
    "map_legacy_edit_unsupported": "This edit exceeds the existing key or field limits. Only replace text the user wants changed.",
    "map_edit_not_found": "This edit is outside the current map history.",
    "map_edit_stale": "Read the current map position and preview the change again.",
    "map_match_requires_browser": "Review doubtful matches in Skadi.",
    "map_operation_expired": "This write claim expired. Check its operation before starting another action.",
    "map_preview_required": "Preview this exact change under current access before applying it.",
    "map_rebuild_required": "Open the Enterprise Map in Skadi to check its build.",
    "map_statement_stale": "Read the current company statement and its revision.",
    "map_v2_not_enabled": "Open the Enterprise Map in Skadi to check availability.",
    "not_found": "Skadi could not find the selected record.",
    "response_too_large": "Open the audit in Skadi to view this record.",
    "unavailable": "Skadi could not complete the action.",
}


def map_result(value, error=None):
    # Keep map fields verbatim as structured data. Render one matching text representation.
    if error is not None:
        code = error.get("code")
        if not isinstance(code, str) or code not in MAP_ERRORS:
            code = "unavailable"
        clean = {"code": code, "message": MAP_ERRORS[code]}
        step = error.get("step")
        if type(step) is int and 0 <= step < 20:
            clean["step"] = step
        safe = {}
        if isinstance(operation := value.get("operation_id"), str) and re.fullmatch(r"[a-f0-9]{32}", operation):
            safe["operation_id"] = operation
        if value.get("status") == "failed":
            safe["status"] = "failed"
        if value.get("kind") in ("map_edit", "map_statement"):
            safe["kind"] = value["kind"]
        value = {**safe, "error": clean}
    return {
        "structuredContent": value,
        "content": [{"type": "text", "text": json.dumps(value)}],
        "isError": error is not None,
    }


def interrupt(sock):
    # Socket timeouts apply to individual writes/reads only. Also bound the
    # entire transfer if the peer is making slow progress.
    try:
        sock.shutdown(socket.SHUT_RDWR)
    except OSError:
        pass


def transfer_window(length):
    # Allow response time plus a 2 MiB/s transfer within a fresh 45 s call.
    return 8 + length / (2 * 1024 * 1024)


def fits_budget(service, length):
    deadline = getattr(service, "deadline", None)
    return deadline is None or deadline - time.monotonic() >= transfer_window(length)


class Service:
    deadline = None
    next_request = 0

    @contextmanager
    def batch_budget(self):
        self.deadline = time.monotonic() + 45
        try:
            yield
        finally:
            self.deadline = None

    def remaining(self, timeout):
        if self.deadline is None:
            return timeout
        left = self.deadline - time.monotonic()
        require(left > 0, "time_limit", TIME_LIMIT)
        return min(left, timeout)

    def __init__(self, resource):
        self.resource = resource
        self.issuer = origin(resource)
        self.host = urlsplit(resource).netloc
        # Never let an inherited debugging variable write TLS secrets to disk.
        os.environ.pop("SSLKEYLOGFILE", None)
        ca = os.environ.get("SSL_CERT_FILE") if urlsplit(resource).hostname == "localhost" else None
        self.tls = ssl.create_default_context(
            cafile=ca if ca and os.path.isabs(ca) else "/private/etc/ssl/cert.pem"
        )

    def request(self, path, *, data=None, form=None, token=None, upload=None):
        headers = {"Accept": "application/json", "User-Agent": f"Skadi-MCP/{VERSION}"}
        body = None
        if token is not None:
            headers["Authorization"] = "Bearer " + token
        if data is not None:
            body = json.dumps(data, separators=(",", ":"), ensure_ascii=False).encode()
            require(len(body) <= 65536, "too_large", "Reduce the size of the tool arguments.")
            headers["Content-Type"] = "application/json"
        if path == "/mcp":
            headers.update(
                {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}
            )
        if form is not None:
            body = urlencode(form).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        if upload:
            headers["Content-Type"], length, body = upload
            headers["Content-Length"] = str(length)
        if self.deadline is not None:
            # The preview shares a three-request/s source limit across routes.
            delay = self.next_request - time.monotonic()
            if delay > 0:
                require(self.remaining(1) > delay, "time_limit", TIME_LIMIT)
                time.sleep(delay)
        if upload:
            require(fits_budget(self, length), "time_limit", TIME_LIMIT)
        timeout = self.remaining(85 if upload else 20)
        conn = http.client.HTTPSConnection(self.host, timeout=timeout, context=self.tls)
        timer = None
        try:
            if upload or self.deadline is not None:
                conn.connect()
                timer = threading.Timer(self.remaining(timeout), interrupt, (conn.sock,))
                timer.daemon = True
                timer.start()
            # DNS and TLS can consume the remaining margin. The server can
            # claim the operation as soon as headers arrive, before any bytes.
            if upload:
                require(fits_budget(self, length), "time_limit", TIME_LIMIT)
            if self.deadline is not None:
                self.next_request = time.monotonic() + 0.35
            try:
                conn.request("POST" if body is not None else "GET", path, body, headers)
            except BrokenPipeError:
                # A proxy can reject a large body before consuming it.
                if not upload:
                    raise
            response = conn.getresponse()
            if response.status == 401:
                raise Refused("authentication_required", AUTH)
            if response.status == 429:
                raise Refused("capacity", CAPACITY)
            if response.status == 413:
                raise Refused(
                    "too_large",
                    "Skadi refused this size. Inspect Evidence and ZIP expansion limits before selecting a smaller file.",
                )
            if response.status == 200 and path == "/revoke":
                return {}
            require(response.headers.get_content_type() == "application/json")
            raw = response.read(2_097_153)
            require(len(raw) <= 2_097_152)
            value = json.loads(raw)
            require(isinstance(value, dict))
            if response.status not in (200, 201):
                if (
                    value.get("code") == "policy_acceptance_required"
                    or value.get("error") == "policy_acceptance_required"
                ):
                    raise Refused("policy_acceptance_required", AUTH)
                if path == "/token" and response.status == 400:
                    raise Refused("authentication_required", AUTH)
                raise Refused("service_error", NETWORK)
            return value
        except (OSError, http.client.HTTPException, ValueError):
            raise Refused("network_error", NETWORK) from None
        finally:
            if timer is not None:
                timer.cancel()
            conn.close()

    def discover(self):
        protected = self.request("/.well-known/oauth-protected-resource/mcp")
        auth = self.request("/.well-known/oauth-authorization-server")
        for document, key in (
            (protected, "scopes_supported"),
            (auth, "scopes_supported"),
            (auth, "grant_types_supported"),
            (auth, "response_types_supported"),
            (auth, "code_challenge_methods_supported"),
        ):
            require(
                isinstance(document.get(key), list) and all(isinstance(x, str) for x in document[key])
            )
        shared_scopes = set(auth["scopes_supported"]) & set(protected["scopes_supported"])
        require(
            protected.get("resource") == self.resource
            and protected.get("authorization_servers") == [self.issuer]
            and protected.get("bearer_methods_supported") == ["header"]
            and auth.get("issuer") == self.issuer
            and auth.get("authorization_response_iss_parameter_supported") is True
            and auth.get("authorization_endpoint") == self.issuer + "/authorize"
            and auth.get("registration_endpoint") == self.issuer + "/register"
            and auth.get("token_endpoint") == self.issuer + "/token"
            and auth.get("revocation_endpoint") == self.issuer + "/revoke"
            and auth.get("token_endpoint_auth_methods_supported") == ["none"]
            and auth.get("revocation_endpoint_auth_methods_supported") == ["none"]
            and "S256" in auth.get("code_challenge_methods_supported", [])
            and "code" in auth.get("response_types_supported", [])
            and {"authorization_code", "refresh_token"} <= set(auth.get("grant_types_supported", []))
            and set(SCOPES.split()) <= shared_scopes,
            "metadata_mismatch",
            "OAuth metadata does not match this Skadi installation. Check the endpoint.",
        )
        return f"{SCOPES} {MAP_EDIT_SCOPE}" if MAP_EDIT_SCOPE in shared_scopes else SCOPES

    def call(self, token, name, arguments):
        reply = self.request(
            "/mcp",
            token=token,
            data={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            },
        )
        result = reply.get("result")
        require(reply.get("jsonrpc") == "2.0" and reply.get("id") == 1 and isinstance(result, dict))
        if result.get("isError") is True and result.get("content") == [
            {"type": "text", "text": f"Unknown tool: {name}"},
        ]:
            raise Refused("tool_unavailable", "This Skadi service does not offer the requested tool. Open the audit in Skadi.")
        value = result.get("structuredContent")
        detail = value.get("error") if isinstance(value, dict) else None
        if isinstance(detail, dict) and detail.get("code") in ("authentication_required", "policy_acceptance_required"):
            raise Refused(detail["code"], AUTH)
        is_map = name in MAP_TOOLS or (
            name == "get_operation" and isinstance(value, dict) and value.get("kind") in ("map_edit", "map_statement")
        )
        if name in MAP_TOOLS and not result.get("isError"):
            require(isinstance(value, dict))
        if is_map and isinstance(value, dict):
            if detail is None and not result.get("isError"):
                return map_result(value)
            return map_result(value, detail if isinstance(detail, dict) else {"code": "invalid_input"})
        if result.get("isError"):
            data = value if isinstance(value, dict) else {}
            error = detail if isinstance(detail, dict) else {"code": "invalid_input"}
            return map_result(data, error)

        return result
