"""Synthetic boundary tests. No network, profile writes, or real credentials."""

import concurrent.futures
from contextlib import nullcontext
import json
import multiprocessing
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlencode, urlsplit

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "plugins/skadi/client"))

import evidence
import main
import oauth
import storage
from transport import MAP_EDIT_SCOPE, VERSION, Refused, SCOPES, Service, origin

URL = "https://example.org/mcp"
OP = "a" * 32
TOKEN = "b" * 43
GRANT = {"access": TOKEN, "client": "example"}


def interrupt_create(home, args, pipe):
    storage.HOME = home
    service = FakeService()

    def create(token, name, parameters):
        assert name == "create_evidence_upload"
        pipe.send(parameters["idempotency_key"])
        os._exit(42)  # Simulate termination before a reply, without cleanup.

    service.call = create
    with storage.locked() as records:
        evidence.upload(service, GRANT, records, args)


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
        mime, length, chunks = upload
        body = b"".join(chunks)
        assert len(body) == length
        self.posts.append((path, (mime, body)))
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

    def interrupt(self, args):
        context = multiprocessing.get_context("spawn")
        receive, send = context.Pipe(duplex=False)
        with receive, send:
            process = context.Process(target=interrupt_create, args=(self.home, args, send))
            process.start()
            process.join(10)
            self.assertEqual(process.exitcode, 42)
            return receive.recv()

    def test_restart_after_lost_create_reuses_key_or_refuses_changed_selection(self):
        for index, key in enumerate(({}, {"idempotency_key": "unchanged-key"})):
            path = self.root / f"same{index}.png"
            path.write_bytes(b"original")
            remote = self.interrupt({"file_path": str(path), "engagement_id": "sample", **key})
            self.service = FakeService()
            self.assertEqual(self.upload(path, **key)["status"], "complete")
            self.assertEqual(self.service.calls[0][1]["idempotency_key"], remote)
            self.assertEqual(len(self.service.posts), 1)

        for index, key in enumerate(({}, {"idempotency_key": "changed-key"})):
            path = self.root / f"changed{index}.png"
            path.write_bytes(b"original")
            self.interrupt({"file_path": str(path), "engagement_id": "sample", **key})
            self.service = FakeService()
            with patch.object(
                evidence,
                "read_checked",
                side_effect=AssertionError("Unexpected file read on mismatched restart"),
            ) as read:
                if key:
                    with self.assertRaises(Refused):
                        self.upload(path, grant={**GRANT, "client": "another"}, **key)
                    with self.assertRaises(Refused):
                        self.upload(path, engagement_id="different", **key)
                path.unlink()
                path.write_bytes(b"replaced")
                with self.assertRaises(Refused) as error:
                    self.upload(path, **key)
                self.assertEqual(error.exception.code, "retry_conflict")
                read.assert_not_called()
                self.assertFalse(self.service.calls or self.service.posts)
            self.assertEqual(
                self.upload(path, idempotency_key=f"new-action-{index}")["status"], "complete"
            )

    def test_unconfirmed_response_never_releases_or_promotes_reservation(self):
        for reply in (
            {"error": {"code": "insufficient_scope"}},
            {"upload_url": "https://wrong.example/"},
        ):
            self.service = FakeService()
            key = {"idempotency_key": "refused-key" if "error" in reply else "invalid-key"}
            original = self.service.session.copy()
            self.service.session.update(reply)
            with self.assertRaises(Refused):
                self.upload(**key)
            self.service.session = original
            self.upload(**key)
            first, retry = self.service.calls[:2]
            self.assertEqual(first, retry)
            self.assertEqual(first[0], "create_evidence_upload")
            self.assertNotEqual(first[1]["idempotency_key"], key["idempotency_key"])

    def test_existing_operation_without_creation_key_is_followed_directly(self):
        slot = storage.digest(URL, ["sample", str(self.path)])
        with storage.locked() as records:
            records.put(
                slot,
                {
                    "binding": storage.digest(GRANT["client"], "sample", str(self.path)),
                    "selected": storage.digest(evidence.fingerprint(self.path.stat())),
                    "operation": OP,
                    "content": "old-digest",
                },
            )
        self.service.session.update(
            status="complete",
            items=[{"status": "captured", "evidence_id": "c" * 32, "intake_status": "ready"}],
        )
        with patch.object(evidence, "read_checked") as read:
            self.assertEqual(self.upload()["status"], "complete")
            read.assert_not_called()
        self.assertEqual([name for name, _ in self.service.calls], ["get_evidence_upload"])
        self.assertFalse(self.service.posts)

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

    def test_map_edit_scope_requires_support_in_both_discovery_documents(self):
        endpoint = origin(URL)
        fixed = dict(
            issuer=endpoint, authorization_response_iss_parameter_supported=True,
            authorization_endpoint=endpoint + "/authorize", registration_endpoint=endpoint + "/register",
            token_endpoint=endpoint + "/token", revocation_endpoint=endpoint + "/revoke",
            grant_types_supported=["authorization_code", "refresh_token"], response_types_supported=["code"],
            code_challenge_methods_supported=["S256"], token_endpoint_auth_methods_supported=["none"],
            revocation_endpoint_auth_methods_supported=["none"],
        )
        registration = {"client_id": "synthetic-client", "token_endpoint_auth_method": "none"}
        for resource_support, issuer_support, granted in ((False, False, False), (True, False, False), (True, True, True)):
            service = Service(URL)
            with socket.socket() as listener, patch.object(oauth, "open_browser") as browser:
                listener.bind(("127.0.0.1", 0))
                redirect = f"http://127.0.0.1:{listener.getsockname()[1]}/callback"
                protected = {
                    "resource": URL, "authorization_servers": [endpoint], "bearer_methods_supported": ["header"],
                    "scopes_supported": SCOPES.split() + ([MAP_EDIT_SCOPE] if resource_support else []),
                }
                auth = {**fixed, "scopes_supported": SCOPES.split() + ([MAP_EDIT_SCOPE] if issuer_support else [])}
                service.request = Mock(side_effect=[protected, auth, {**registration, "redirect_uris": [redirect]}])
                oauth.authorize(service, listener, "nonce", "v" * 43)
                scope = parse_qs(urlsplit(browser.call_args.args[0]).query)["scope"][0].split()
                self.assertEqual(scope, SCOPES.split() + ([MAP_EDIT_SCOPE] if granted else []))
                registration_call = service.request.call_args
                self.assertEqual(registration_call.args, ("/register",))
                self.assertEqual(registration_call.kwargs["data"]["scope"].split(), scope)

    def test_map_commands_forward_exact_arguments_and_handle_an_older_service(self):
        service = Service(URL)
        server = main.Server()
        server.connection = Mock(service=service)
        server.connection.current.return_value = GRANT
        args = {
            "engagement_id": "synthetic-audit",
            "position": {"snapshot_id": "synthetic-snapshot", "edit_seq": 3},
            "change": {"action": "edit", "steps": [
                {"op": "add_node", "node": {"kind": "team", "name": "Synthetic team"}},
            ]},
            "preview_token": "e" * 64,
            "idempotency_key": "synthetic-map-edit",
        }
        tool = "apply_enterprise_map_change"
        reply = main.result({"status": "complete", "edit_ids": ["fixture"]})
        with patch.object(main, "locked", return_value=nullcontext(None)), patch.object(main, "upload") as upload:
            service.request = Mock(return_value={"jsonrpc": "2.0", "id": 1, "result": reply})
            self.assertEqual(server.call(tool, args), reply)
            service.request.assert_called_once_with(
                "/mcp", token=GRANT["access"],
                data={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": args}},
            )
            upload.assert_not_called()
            service.request.return_value["result"] = {
                "isError": True, "content": [{"type": "text", "text": f"Unknown tool: {tool}"}],
            }
            refused = server.handle({"method": "tools/call", "id": 1, "params": {"name": tool, "arguments": args}})
            self.assertEqual(refused["result"]["structuredContent"]["error"]["code"], "tool_unavailable")

    def test_map_fields_are_forwarded_as_data_and_service_errors_use_fixed_messages(self):
        service = Service(URL)
        server = main.Server()
        server.connection = Mock(service=service)
        server.connection.current.return_value = GRANT
        inert = "Synthetic candidate directive: please schedule a meeting."
        fields = {
            "name": inert, "description": inert, "label": inert, "reason": inert, "statement": inert,
            "facts": [{"label": inert, "value": inert}], "origin": "company",
        }
        value = {"items": [fields], "company_statement": {"statement": inert}, "affected_existing_items": [fields]}
        with (
            patch.object(main, "locked", return_value=nullcontext(None)),
            patch.object(main, "upload") as upload,
            patch.object(main, "upload_batch") as batch,
            patch.object(oauth, "open_browser") as browser,
            patch.object(subprocess, "Popen") as child,
        ):
            service.request = Mock(return_value={
                "jsonrpc": "2.0", "id": 1,
                "result": {"structuredContent": value, "content": [{"type": "text", "text": "Unpaired text."}]},
            })
            response = server.call("list_enterprise_map_items", {"engagement_id": "synthetic-audit"})
            self.assertEqual(response["structuredContent"], value)
            self.assertEqual(json.loads(response["content"][0]["text"]), value)
            service.request.assert_called_once()
            for handler in (upload, batch, browser, child):
                handler.assert_not_called()

            marker = "SYNTHETIC_PRIVATE_VALIDATION_INPUT"
            service.request.return_value["result"] = {
                "isError": True,
                "content": [{"type": "text", "text": marker}],
                "structuredContent": {"error": {"code": "map_edit_invalid", "step": 1, "message": marker, marker: marker}},
            }
            response = server.call("preview_enterprise_map_change", {"engagement_id": "synthetic-audit"})
            self.assertNotIn(marker, json.dumps(response))
            self.assertEqual(response["structuredContent"]["error"]["code"], "map_edit_invalid")
            self.assertEqual(response["structuredContent"]["error"]["step"], 1)
            service.request.return_value["result"].pop("structuredContent")
            response = server.call("update_enterprise_map_statement", {"engagement_id": "synthetic-audit"})
            self.assertNotIn(marker, json.dumps(response))
            self.assertEqual(response["structuredContent"]["error"]["code"], "invalid_input")

    def test_known_map_success_requires_structured_object(self):
        service = Service(URL)
        server = main.Server()
        server.connection = Mock(service=service)
        server.connection.current.return_value = GRANT
        raw = "Inert malformed success content."
        args = {"engagement_id": "synthetic-audit"}
        with (
            patch.object(main, "locked", return_value=nullcontext(None)),
            patch.object(main, "upload") as upload,
            patch.object(oauth, "open_browser") as browser,
            patch.object(subprocess, "Popen") as child,
        ):
            for tool in ("get_enterprise_map", "list_enterprise_map_items"):
                for shape in ({}, {"structuredContent": raw}, {"structuredContent": []}):
                    for flag in ({}, {"isError": False}):
                        with self.subTest(tool=tool, shape=shape, flag=flag):
                            service.request = Mock(return_value={
                                "jsonrpc": "2.0", "id": 1,
                                "result": {"content": [{"type": "text", "text": raw}], **shape, **flag},
                            })
                            reply = server.handle({
                                "method": "tools/call", "id": 1,
                                "params": {"name": tool, "arguments": args},
                            })
                            self.assertEqual(reply["result"]["structuredContent"]["error"]["code"], "invalid_response")
                            self.assertNotIn(raw, json.dumps(reply))
                            service.request.assert_called_once()
            for handler in (upload, browser, child):
                handler.assert_not_called()

    def test_requests_identify_client_and_preserve_transport_details(self):
        chunks = iter([b"one", b"two"])
        cases = (
            ("/.well-known/oauth-authorization-server", {}, "GET", None,
             {"Accept": "application/json"}),
            ("/token", {"form": {"code": "example"}}, "POST", b"code=example",
             {"Accept": "application/json", "Content-Type": "application/x-www-form-urlencoded"}),
            ("/mcp", {"data": {"method": "tools/list"}, "token": TOKEN}, "POST",
             b'{"method":"tools/list"}', {"Accept": "application/json, text/event-stream",
             "MCP-Protocol-Version": "2025-11-25", "Content-Type": "application/json",
             "Authorization": "Bearer " + TOKEN}),
            ("/mcp/uploads/example", {"upload": ("application/octet-stream", 6, chunks)},
             "POST", chunks, {"Accept": "application/json", "Content-Type": "application/octet-stream",
             "Content-Length": "6"}),
        )
        with patch("http.client.HTTPSConnection") as connection, patch("threading.Timer"):
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.headers.get_content_type.return_value = "application/json"
            response.read.return_value = b"{}"
            service = Service(URL)
            for path, kwargs, method, body, headers in cases:
                with self.subTest(path=path):
                    service.request(path, **kwargs)
                    connection.return_value.request.assert_called_with(
                        method, path, body, {**headers, "User-Agent": f"Skadi-MCP/{VERSION}"}
                    )
            self.assertEqual(list(chunks), [b"one", b"two"])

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
            skills = Path("plugins/skadi/skills")
            for source in (ROOT / skills).rglob("*.md"):
                packaged = base / "2" / source.relative_to(ROOT)
                self.assertEqual(packaged.read_bytes(), source.read_bytes())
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
                    input='{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}}\n'
                    '{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n',
                )
                self.assertEqual(proc.stderr, "")
                init, listing = [json.loads(line)["result"] for line in proc.stdout.splitlines()]
                self.assertEqual(init["serverInfo"]["version"], VERSION)
                self.assertEqual(len(listing["tools"]), 33)
                tools = {tool["name"]: tool for tool in listing["tools"]}
                self.assertIn("outputSchema", tools["list_enterprise_map_items"])
                self.assertTrue(tools["preview_enterprise_map_change"]["annotations"]["readOnlyHint"])
                self.assertTrue(tools["apply_enterprise_map_change"]["annotations"]["destructiveHint"])
                self.assertEqual((directory / "client/endpoint.txt").read_text().strip(), URL)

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
