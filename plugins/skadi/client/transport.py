"""Fixed Skadi HTTPS routes. No proxy, redirects, cookies or HTTP traces."""

import http.client
import json
import os
import re
import ssl
from urllib.parse import urlencode, urlsplit


class Refused(Exception):
    """Only fixed messages constructed here may reach the harness."""

    def __init__(self, code, message):
        self.code = code
        self.message = message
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


SCOPES = (
    "audits:read evidence:read evidence:write assessment:read assessment:write "
    "map:confirm cpa:read cpa:submit responses:write"
)
AUTH = "Call skadi_connect to sign in and review audit access and the current policy in your browser."
NETWORK = "Check the Skadi service and TLS trust. Check existing operations before retrying a write."


class Service:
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
        headers = {"Accept": "application/json"}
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
            headers["Content-Type"], body = upload
        conn = http.client.HTTPSConnection(self.host, timeout=85 if upload else 20, context=self.tls)
        try:
            conn.request("POST" if body is not None else "GET", path, body, headers)
            response = conn.getresponse()
            if response.status == 401:
                raise Refused("authentication_required", AUTH)
            if response.status == 429:
                raise Refused(
                    "capacity", "Wait a minute and check the existing operation before retrying."
                )
            if response.status == 413:
                raise Refused("too_large", "Select a smaller file or ZIP.")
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
            and set(SCOPES.split())
            <= set(auth.get("scopes_supported", [])) & set(protected.get("scopes_supported", [])),
            "metadata_mismatch",
            "OAuth metadata does not match this Skadi installation. Check the endpoint.",
        )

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
        detail = (result.get("structuredContent") or {}).get("error") or {}
        if detail.get("code") in ("authentication_required", "policy_acceptance_required"):
            raise Refused(detail["code"], AUTH)
        return result
