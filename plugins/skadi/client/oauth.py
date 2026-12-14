"""Browser authorization for the local, shared Skadi public client."""

import base64
import ctypes as c
import hashlib
import hmac
import re
import secrets
import socket
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

from storage import Keychain, locked
from transport import AUTH, Refused, require

LIFETIME = 300
BROWSER = "Skadi opened the default browser on this Mac. Check the account, audits, permissions and policy before allowing. Then call list_engagements."


def open_browser(address):
    # LaunchServices accepts a CFURL in memory. No shell, argv, BROWSER or stdout.
    cf = c.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    services = c.CDLL("/System/Library/Frameworks/CoreServices.framework/CoreServices")
    cf.CFURLCreateWithBytes.restype = c.c_void_p
    data = address.encode("ascii")
    url = c.c_void_p(cf.CFURLCreateWithBytes(None, data, c.c_long(len(data)), 0x08000100, None))
    require(url, "browser_unavailable", "Set the default web browser on this Mac.")
    try:
        require(
            services.LSOpenCFURLRef(url, None) == 0,
            "browser_unavailable",
            "Set the default web browser on this Mac.",
        )
    finally:
        cf.CFRelease(url)


def authorize(service, listener, state, verifier):
    scopes = service.discover()
    redirect = "http://127.0.0.1:%d/callback" % listener.getsockname()[1]
    registration = service.request(
        "/register",
        data={
            "client_name": "Skadi Local",
            "redirect_uris": [redirect],
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "token_endpoint_auth_method": "none",
            "scope": scopes,
        },
    )
    client = registration.get("client_id", "")
    require(
        re.fullmatch(r"[a-zA-Z0-9_-]{8,128}", client)
        and registration.get("redirect_uris") == [redirect]
        and registration.get("token_endpoint_auth_method") == "none"
        and not registration.get("client_secret")
    )
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    url = (
        service.issuer
        + "/authorize?"
        + urlencode(
            {
                "client_id": client,
                "redirect_uri": redirect,
                "resource": service.resource,
                "response_type": "code",
                "scope": scopes,
                "state": state,
                "code_challenge_method": "S256",
                "code_challenge": challenge,
            }
        )
    )
    open_browser(url)
    return client, redirect


def callback(request, host, state, issuer):
    lines = request.decode("ascii").split("\r\n")
    hosts = [
        line.partition(":")[2].strip() for line in lines[1:] if line.partition(":")[0].lower() == "host"
    ]
    match = re.fullmatch(r"GET (/callback\?[^ #]+) HTTP/1\.[01]", lines[0])
    if not match or hosts != [host]:
        return None
    query = parse_qs(
        urlsplit(match[1]).query, strict_parsing=True, keep_blank_values=True, max_num_fields=6
    )
    if (
        any(len(v) != 1 for v in query.values())
        or query.get("iss") != [issuer]
        or not hmac.compare_digest(query.get("state", [""])[0], state)
    ):
        return None
    if set(query) == {"iss", "state", "error"}:
        return ""
    if set(query) == {"iss", "state", "code"} and re.fullmatch(
        r"[A-Za-z0-9_-]{16,256}", query["code"][0]
    ):
        return query["code"][0]
    return None


def respond(connection, ok):
    status = b"200 OK" if ok else b"400 Bad Request"
    body = (
        b"Skadi connected. Close this window and return to your app."
        if ok
        else b"Skadi did not connect. Return to your app and try again."
    )
    connection.sendall(
        b"HTTP/1.1 " + status + b"\r\nCache-Control: no-store\r\nReferrer-Policy: no-referrer\r\n"
        b"Content-Security-Policy: default-src 'none'\r\nContent-Type: text/plain\r\nConnection: close\r\n\r\n"
        + body
    )


def tokens(service, client, **fields):
    reply = service.request("/token", form={"resource": service.resource, "client_id": client, **fields})
    require(
        reply.get("token_type", "").lower() == "bearer"
        and all(
            re.fullmatch(r"[-_A-Za-z0-9]{16,256}", reply.get(k, ""))
            for k in ("refresh_token", "access_token")
        )
        and 0 < reply.get("expires_in", 0) <= 3600
        and fields.get("refresh_token") != reply["refresh_token"]
    )
    return {
        "client": client,
        "access": reply["access_token"],
        "refresh": reply["refresh_token"],
        "expires": time.time() + reply["expires_in"],
    }


class Connection:
    """The caller holds the storage lock except while waiting for the browser."""

    def __init__(self, service):
        self.service = service
        self.store = Keychain(service.resource)
        self.bound = None
        self.pending = None
        self.cancel = threading.Event()

    def connect(self):
        item = self.store.get()
        if item and "pending" in item and item["expires"] > time.time():
            if self.bound is not None:
                self.check_pending(item)
            return {"status": "pending", "message": BROWSER}
        if item and "access" in item:
            item = self.current()
            self.service.request(
                "/mcp",
                token=item["access"],
                data={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            )
            return {
                "status": "connected",
                "message": "Call list_engagements. To change access, call skadi_disconnect first.",
            }
        if item and "client" in item:
            self.bind(item)
        listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        pending = {"pending": secrets.token_hex(16), "expires": time.time() + LIFETIME}
        try:
            listener.bind(("127.0.0.1", 0))
            listener.listen(4)
            state = secrets.token_urlsafe(32)
            verifier = secrets.token_urlsafe(48)
            self.store.set(pending)
            client, redirect = authorize(self.service, listener, state, verifier)
            # Only a successful callback from this process may replace a pin.
            # Pin a first login attempt too, even if the user later denies it.
            if self.bound is None:
                self.bound = client
            self.pending = pending
            self.cancel = threading.Event()
            threading.Thread(
                target=self.listen,
                args=(listener, pending, state, verifier, client, redirect, self.cancel),
                daemon=True,
            ).start()
        except Exception:
            listener.close()
            if self.store.get() == pending:
                self.store.set(None)
            raise
        return {"status": "pending", "message": BROWSER}

    def listen(self, listener, pending, state, verifier, client, redirect, cancel):
        try:
            with listener:
                listener.settimeout(1)
                deadline = time.monotonic() + LIFETIME
                while (
                    not cancel.is_set()
                    and time.monotonic() < deadline
                    and time.time() < pending["expires"]
                ):
                    try:
                        sock, peer = listener.accept()
                    except socket.timeout:
                        continue
                    with sock:
                        try:
                            sock.settimeout(2)
                            raw = b""
                            end = time.monotonic() + 2
                            while b"\r\n\r\n" not in raw and len(raw) < 8192 and time.monotonic() < end:
                                part = sock.recv(8192 - len(raw))
                                if not part:
                                    break
                                raw += part
                            code = None
                            if peer[0] == "127.0.0.1" and raw.endswith(b"\r\n\r\n"):
                                code = callback(
                                    raw, urlsplit(redirect).netloc, state, self.service.issuer
                                )
                        except (OSError, ValueError, TypeError):
                            continue
                        if code is None:
                            try:
                                respond(sock, False)
                            except OSError:
                                pass
                            continue
                        with locked():
                            if (
                                not code
                                or self.store.get() != pending
                                or time.time() >= pending["expires"]
                            ):
                                respond(sock, False)
                                return
                            updated = tokens(
                                self.service,
                                client,
                                grant_type="authorization_code",
                                code=code,
                                code_verifier=verifier,
                                redirect_uri=redirect,
                            )
                            self.store.set(updated)
                            self.bound = client
                        respond(sock, True)
                        return
        except Exception:
            # Exceptions here can include callback parameters or OAuth responses.
            pass
        finally:
            try:
                with locked():
                    if self.store.get() == pending:
                        self.store.set(None)
            except Exception:
                pass

    def check_pending(self, item):
        require(
            item == self.pending,
            "grant_changed",
            "Another session is signing in. Finish there and start a new harness session.",
        )

    def bind(self, item):
        require(
            self.bound in (None, item["client"]),
            "grant_changed",
            "Another session changed Skadi access. Start a new harness session and verify the audit.",
        )
        self.bound = item["client"]

    def current(self):
        item = self.store.get()
        if item and "pending" in item and self.bound is not None and item["expires"] > time.time():
            self.check_pending(item)
        if not item or "access" not in item:
            raise Refused("authentication_required", AUTH)
        self.bind(item)
        if item["expires"] < time.time() + 90:
            # Mark the refresh spent BEFORE sending. A crash or lost reply must
            # never cause a second process to replay it and revoke the family.
            self.store.set({"uncertain": True, "client": item["client"], "refresh": item["refresh"]})
            try:
                item = tokens(
                    self.service,
                    item["client"],
                    grant_type="refresh_token",
                    refresh_token=item["refresh"],
                )
                self.store.set(item)
            except Exception:
                raise Refused(
                    "refresh_interrupted", "Disconnect in Connected apps, then call skadi_connect again."
                ) from None
        return item

    def disconnect(self):
        item = self.store.get()
        if not item:
            return {
                "status": "signed_out_locally",
                "message": "Verify disconnection in Skadi Connected apps.",
            }
        if "pending" in item:
            self.check_pending(item)
            self.cancel.set()
            self.store.set(None)
            return {
                "status": "sign_in_cancelled",
                "message": "Verify previous connections in Skadi Connected apps.",
            }
        self.bind(item)
        if "refresh" not in item:
            self.store.set(None)
            return {
                "status": "signed_out_locally",
                "message": "Verify disconnection in Skadi Connected apps.",
            }
        try:
            self.service.request(
                "/revoke",
                form={
                    "token": item["refresh"],
                    "client_id": item["client"],
                    "resource": self.service.resource,
                },
            )
            require(not item.get("uncertain"), "revocation_uncertain", "")
        except Exception:
            self.store.set(None)
            raise Refused(
                "revocation_uncertain",
                "Signed out locally. Disconnect in Skadi Connected apps to ensure access is revoked.",
            ) from None
        self.cancel.set()
        self.store.set(None)
        return {"status": "disconnected"}
