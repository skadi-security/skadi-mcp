"""Synthetic boundary tests. No network, profile writes, or real credentials."""

import concurrent.futures
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/skadi/client"))

import evidence
import main
import oauth
import storage
from transport import Refused, SCOPES, Service, origin

URL = "https://example.org/mcp"
OP = "a" * 32
TOKEN = "b" * 43
GRANT = {"access": TOKEN, "client": "example"}


class FakeService:
    resource = URL

    def __init__(self):
        self.session = dict(
            operation_id=OP,
            kind="evidence_upload",
            engagement_id="sample",
            upload_url=URL + "/uploads/" + OP,
            status="waiting_for_upload",
            expires_at=time.time() + 600,
        )
        self.calls = []
        self.posts = []
        self.deny = False

    def call(self, token, name, args):
        assert token == TOKEN
        self.calls.append((name, args))
        if self.deny and name == "get_evidence_upload":
            return {"structuredContent": {"error": {"code": "insufficient_scope", "message": "private"}}}
        return {"structuredContent": self.session.copy()}

    def request(self, path, token, upload):
        assert token == TOKEN
        self.posts.append((path, upload))
        self.session.update(
            status="complete",
            items=[
                {
                    "status": "captured",
                    "evidence_id": "c" * 32,
                    "intake_status": "processing",
                    "error": "private",
                }
            ],
        )
        raise TimeoutError("private")


@unittest.skipUnless(sys.platform == "darwin", "macOS volume and ACL checks")
class UploadTests(unittest.TestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory(dir="/private/tmp")
        self.addCleanup(home.cleanup)
        self.home = Path(home.name)
        changed = patch.object(storage, "HOME", self.home)
        changed.start()
        self.addCleanup(changed.stop)
        self.root = self.home / "Skadi Evidence"
        self.root.mkdir(mode=0o700)
        self.path = self.root / "Example.png"
        self.path.write_bytes(b"synthetic")
        self.service = FakeService()

    def upload(self, path=None, grant=GRANT, **kwargs):
        with storage.locked() as records:
            args = {"engagement_id": "sample", "file_path": str(path or self.path), **kwargs}
            return evidence.upload(self.service, grant, records, args)

    def test_parallel_lost_reply_reconciles_once_without_leaking_paths_or_server_error(self):
        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            first, second = pool.map(lambda _: self.upload(), range(2))
        self.assertEqual(first, second)
        self.assertEqual(first["items"][0]["evidence_id"], "c" * 32)
        self.assertNotIn("private", json.dumps(first))
        self.assertEqual(len(self.service.posts), 1)
        path, (mime, body) = self.service.posts[0]
        self.assertEqual(path, "/mcp/uploads/" + OP)
        self.assertIn("multipart/form-data", mime)
        self.assertIn(b'name="files"; filename="Example.png"', body)
        self.assertIn(b"synthetic", body)
        self.assertNotIn(str(self.root).encode(), body)
        self.assertNotIn(str(self.path), str(self.service.calls))
        self.assertEqual(
            [n for n, _ in self.service.calls], ["create_evidence_upload"] + ["get_evidence_upload"] * 3
        )

    def test_cannot_reuse_key_across_grant_audit_or_replaced_file(self):
        key = {"idempotency_key": "example-action"}
        self.upload(**key)
        with self.assertRaises(Refused):
            self.upload(grant={**GRANT, "client": "other"}, **key)
        with self.assertRaises(Refused):
            self.upload(engagement_id="other", **key)
        self.path.unlink()
        self.path.write_bytes(b"replacement")
        with self.assertRaises(Refused):
            self.upload(**key)
        self.assertEqual(len(self.service.posts), 1)

    def test_lost_create_retry_uses_same_private_reservation(self):
        original = self.service.call
        keys = []

        def interrupt(token, name, args):
            if name == "create_evidence_upload":
                keys.append(args["idempotency_key"])
                if len(keys) == 1:
                    raise Refused("network_error", "Try again.")
            return original(token, name, args)

        self.service.call = interrupt
        with self.assertRaises(Refused):
            self.upload(idempotency_key="chosen-key")
        self.upload(idempotency_key="chosen-key")
        self.assertEqual(keys[0], keys[1])
        self.assertNotEqual(keys[0], "chosen-key")

    def test_no_read_on_revoked_permission_or_changed_target(self):
        with patch.object(evidence, "read_checked") as read:
            self.service.session.update(upload_url="https://other.example/mcp/uploads/" + OP)
            with self.assertRaises(Refused):
                self.upload()
            self.service = FakeService()
            self.service.session["engagement_id"] = "wrong"
            with self.assertRaises(Refused):
                self.upload()
            self.service = FakeService()
            self.service.deny = True
            with self.assertRaises(Refused):
                self.upload()
            self.service.deny = False
            self.service.session.update(status="outcome_unknown")
            self.assertEqual(self.upload()["status"], "outcome_unknown")
            read.assert_not_called()

    def test_file_swapped_during_permission_check(self):
        original = self.service.call

        def swap(token, name, args):
            if name == "get_evidence_upload":
                self.path.rename(self.root / "Earlier.png")
                self.path.write_bytes(b"different")
            return original(token, name, args)

        self.service.call = swap
        with self.assertRaises(Refused):
            self.upload()
        self.assertFalse(self.service.posts)

    def test_only_one_private_direct_child(self):
        for name in (
            "../elsewhere.png",
            ".env.txt",
            "credentials.txt",
            "key.pem",
            "sub/f.png",
            "config.csv",
        ):
            with self.assertRaises(Refused):
                self.upload(self.root / name)
        with self.assertRaises(Refused):
            self.upload(str(self.root) + "/./Example.png")
        for change in ("symlink", "hardlink", "fifo", "large"):
            path = self.root / (change + ".txt")
            if change == "symlink":
                path.symlink_to(self.path)
            elif change == "hardlink":
                os.link(self.path, path)
            elif change == "fifo":
                os.mkfifo(path)
            else:
                with path.open("wb") as handle:
                    handle.truncate(evidence.LIMIT)
            with self.assertRaises(Refused):
                self.upload(path)
            path.unlink()
        self.root.chmod(0o755)
        with self.assertRaises(Refused):
            self.upload()
        self.root.rename(self.home / "Other")
        self.root.symlink_to(self.home / "Other")
        with self.assertRaises(Refused):
            self.upload()
        self.assertFalse(self.service.calls)

    def test_opt_in_outside_tool_arguments(self):
        folder = self.home / "Team Evidence"
        folder.mkdir(mode=0o700)
        path = self.path.rename(folder / "Copy.png")
        with self.assertRaises(Refused):
            self.upload(path, roots=[str(folder)])
        with self.assertRaises(Refused):
            self.upload(path)
        with storage.locked() as records:
            records.put("roots.json", [str(folder)])
        self.assertEqual(self.upload(path)["status"], "complete")

    def test_parallel_refresh_and_lost_rotation(self):
        state = {"client": "client", "access": "a" * 43, "refresh": "r" * 43, "expires": 0}
        store = Mock()
        store.get.side_effect = lambda: state.copy()

        def save(value):
            state.clear()
            state.update(value)

        store.set.side_effect = save
        service = Mock(resource=URL)
        service.request.return_value = dict(
            access_token=TOKEN, refresh_token="s" * 43, expires_in=600, token_type="Bearer"
        )

        def current(_):
            with storage.locked(), patch.object(oauth, "Keychain", return_value=store):
                return oauth.Connection(service).current()

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(current, range(2)))
        self.assertEqual(results[0], results[1])
        service.request.assert_called_once()
        state["expires"] = 0
        service.request.side_effect = TimeoutError
        for _ in range(2):
            with self.assertRaises(Refused):
                current(None)
        self.assertEqual(service.request.call_count, 2)


class AuthorizationTests(unittest.TestCase):
    def test_redirect_binding_and_parameter_pollution(self):
        host = "127.0.0.1:12345"

        def callback(extra="", **changes):
            query = urlencode({"state": "nonce", "iss": origin(URL), "code": TOKEN, **changes})
            request = f"GET /callback?{query}{extra} HTTP/1.1\r\nHost: {host}\r\n\r\n"
            return oauth.callback(request.encode(), host, "nonce", origin(URL))

        self.assertEqual(callback(), TOKEN)
        self.assertIsNone(callback(state="other"))
        self.assertIsNone(callback(iss="https://elsewhere.example"))
        self.assertIsNone(callback("&state=nonce"))
        self.assertIsNone(callback("&error=denied"))
        self.assertIsNone(callback(" HTTP/1.1\r\nHost: evil.example\r\nX:"))

    def test_session_drops_stale_policy_and_never_switches_live_grants(self):
        server = main.Server()
        service = Mock(resource=URL)
        keychain = Mock()
        keychain.get.return_value = {**GRANT, "expires": time.time() + 600}
        with patch.object(oauth, "Keychain", return_value=keychain), patch.object(main, "locked"):
            server.connection = oauth.Connection(service)
            service.call.side_effect = Refused("policy_acceptance_required", "Reconnect.")
            with self.assertRaises(Refused) as error:
                server.call("list_engagements", {})
            self.assertEqual(error.exception.code, "policy_acceptance_required")
            keychain.set.assert_called_once_with(None)
            server.connection.bound = "previous"
            with self.assertRaises(Refused) as changed:
                server.call("list_engagements", {})
            self.assertEqual(changed.exception.code, "grant_changed")
            service.call.assert_called_once()

    def test_dcr_never_reached_on_cross_origin_metadata(self):
        service = Service(URL)
        auth = dict(
            issuer=origin(URL),
            authorization_response_iss_parameter_supported=True,
            authorization_endpoint=origin(URL) + "/authorize",
            registration_endpoint=origin(URL) + "/register",
            token_endpoint="https://elsewhere.example/token",
            revocation_endpoint=origin(URL) + "/revoke",
            grant_types_supported=["authorization_code", "refresh_token"],
            response_types_supported=["code"],
            code_challenge_methods_supported=["S256"],
            token_endpoint_auth_methods_supported=["none"],
            revocation_endpoint_auth_methods_supported=["none"],
            scopes_supported=SCOPES.split(),
        )
        protected = dict(
            resource=URL,
            authorization_servers=[origin(URL)],
            bearer_methods_supported=["header"],
            scopes_supported=SCOPES.split(),
        )
        service.request = Mock(side_effect=[protected, auth])
        with socket.socket() as listener, self.assertRaises(Refused):
            oauth.authorize(service, listener, "state", "v" * 43)
        self.assertEqual(service.request.call_count, 2)

    def test_no_redirect_follow_or_pass_through_of_response_body(self):
        with patch("http.client.HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 307
            response.headers.get_content_type.return_value = "application/json"
            response.read.return_value = b'{"error":"confidential"}'
            with self.assertRaises(Refused) as failure:
                Service(URL).request("/token", form={"code": TOKEN})
            self.assertNotIn("confidential", str(failure.exception))
            connection.return_value.request.assert_called_once()

    def test_tool_boundary_and_fail_closed(self):
        server = main.Server()
        with patch.object(main, "locked") as lock:
            for name in ("other", "list_engagements", "skadi_connect"):
                with self.assertRaises(Refused):
                    server.call(name, {"file_path": "private"})
            lock.assert_not_called()
        with patch.object(sys, "platform", "linux"), self.assertRaises(Refused):
            server.call("skadi_connect", {})


class Packaging(unittest.TestCase):
    def test_reproducible_installs_and_untrusted_project(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            (base / "oauth.py").write_text("raise Exception('project imported')")
            (base / "sitecustomize.py").write_text("raise Exception('project imported')")
            for i, url in enumerate(("https://mcp.skadi.ai/mcp", URL, URL)):
                target = base / str(i)
                subprocess.run(
                    [
                        sys.executable,
                        "-I",
                        "-B",
                        ROOT / "scripts/package-skadi-plugins.py",
                        target,
                        "--url",
                        url,
                    ],
                    check=True,
                    cwd=base,
                )
                for file in target.rglob("*"):
                    if file.is_file() and i != 1:
                        expected = (ROOT if i == 0 else base / "1") / file.relative_to(target)
                        self.assertEqual(file.read_bytes(), expected.read_bytes())
            directory = base / "2/plugins/skadi"
            for manifest in ("codex.mcp.json", ".mcp.json"):
                settings = json.loads((directory / manifest).read_text())["mcpServers"]["skadi"]
                args = [
                    arg.replace("$" + "{CLAUDE_PLUGIN_ROOT}", str(directory)) for arg in settings["args"]
                ]
                proc = subprocess.run(
                    [settings["command"], *args],
                    cwd=directory if "cwd" in settings else base,
                    env={"PYTHONPATH": str(base)},
                    capture_output=True,
                    text=True,
                    check=True,
                    input='{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n',
                )
                self.assertEqual(proc.stderr, "")
                self.assertEqual(len(json.loads(proc.stdout)["result"]["tools"]), 26)

    def test_endpoint_canonicalization(self):
        for bad in (
            "http://example.org/mcp",
            URL + "?",
            URL + "#x",
            URL + "/",
            "https://user@example.org/mcp",
            "https://example.org:0/mcp",
            "https://example.org:443/mcp",
            "https://example.org\\@evil/mcp",
            "https://example.org/../mcp",
        ):
            with self.assertRaises(ValueError):
                origin(bad)
