"""Exercise registration changes using two real processes and a shared synthetic store."""

import multiprocessing
from pathlib import Path
import socket
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch
from urllib.parse import urlencode

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/skadi/client"))

import main
import oauth
import storage
from transport import Refused

ISSUER = "https://example.org"


def grant(client):
    return {"client": client, "access": "synthetic", "refresh": "fake", "expires": time.time() + 600}


def session(home, shared, pipe, client):
    """A harness process. Use real callback validation, lock, dispatch and pin transitions."""
    storage.HOME = home
    store = Mock()
    store.get.side_effect = lambda: shared.item
    store.set.side_effect = lambda value: setattr(shared, "item", value)
    service = Mock(issuer=ISSUER)
    service.call.return_value = main.result({"status": "read"})
    server = main.Server()
    with patch.object(oauth, "Keychain", return_value=store):
        server.connection = oauth.Connection(service)

    def authorize(service, listener, state, verifier):
        nonlocal host, nonce
        host, nonce = listener.getsockname(), state
        return client, "http://%s:%d/callback" % host

    host = nonce = None
    guidance = False
    with (
        patch.object(oauth, "authorize", authorize),
        patch.object(oauth, "tokens", return_value=grant(client)),
        patch.object(main, "upload") as upload,
    ):
        while True:
            action = pipe.recv()
            if action == "exit":
                return
            if action in ("allow", "deny"):
                query = urlencode(
                    {
                        "state": nonce,
                        "iss": ISSUER,
                        **({"code": "a" * 32} if action == "allow" else {"error": "access_denied"}),
                    }
                )
                with socket.create_connection(host, timeout=3) as conn:
                    conn.sendall(
                        f"GET /callback?{query} HTTP/1.1\r\nHost: {host[0]}:{host[1]}\r\n\r\n".encode()
                    )
                    ok = conn.recv(2048).startswith(b"HTTP/1.1 200")
                for thread in threading.enumerate():
                    if thread.name.endswith("(listen)") or thread.daemon:
                        thread.join(3)
                pipe.send("allowed" if ok else "denied")
                continue
            if action == "counts":
                pipe.send(
                    (service.call.call_count, service.request.call_count, upload.call_count, guidance)
                )
                continue
            if action in ("authentication_required", "policy_acceptance_required"):
                service.call.side_effect = Refused(action, "Reconnect.")
                action = "list_engagements"
            try:
                value = server.call(action, {})["structuredContent"]
                pipe.send(value["status"])
            except Refused as error:
                if (
                    error.code in ("authentication_required", "policy_acceptance_required")
                    and service.call.side_effect
                ):
                    guidance = "Connected apps" in error.message
                pipe.send(error.code)
            finally:
                service.call.side_effect = None


@unittest.skipUnless(sys.platform == "darwin", "macOS directory locking")
class SessionTests(unittest.TestCase):
    def start(self, context, home, shared, client):
        parent, child = context.Pipe()
        process = context.Process(target=session, args=(home, shared, child, client))
        process.start()
        child.close()

        def stop():
            if process.is_alive():
                parent.send("exit")
            process.join(5)
            parent.close()
            self.assertEqual(process.exitcode, 0)

        self.addCleanup(stop)

        def call(action):
            parent.send(action)
            self.assertTrue(parent.poll(8), action)
            return parent.recv()

        return call

    def test_stale_registration_after_invalidation(self):
        context = multiprocessing.get_context("spawn")
        manager = context.Manager()
        self.addCleanup(manager.shutdown)
        folder = tempfile.TemporaryDirectory(dir="/private/tmp")
        self.addCleanup(folder.cleanup)
        for why, rejected in (
            ("authentication_required", False),
            ("policy_acceptance_required", False),
            ("authentication_required", True),
        ):
            with self.subTest(refusal=why, rejected=rejected):
                shared = manager.Namespace()
                shared.item = grant("first")
                old = self.start(context, Path(folder.name), shared, "denied-client")
                new = self.start(context, Path(folder.name), shared, "second")
                self.assertEqual(old("list_engagements"), "read")
                self.assertEqual(old(why), why)
                self.assertIsNone(shared.item)
                if rejected:
                    self.assertEqual(old("skadi_disconnect"), "signed_out_locally")
                    self.assertEqual(old("skadi_connect"), "pending")
                    self.assertEqual(old("deny"), "denied")
                    self.assertIsNone(shared.item)
                self.assertEqual(new("skadi_connect"), "pending")
                if rejected:
                    self.assertEqual(old("skadi_disconnect"), "grant_changed")
                    self.assertEqual(old("skadi_connect"), "grant_changed")
                self.assertEqual(new("allow"), "allowed")
                self.assertEqual(new("list_engagements"), "read")
                for tool in (
                    "list_engagements",
                    "start_map_build",
                    "upload_local_evidence",
                    "skadi_connect",
                    "skadi_disconnect",
                ):
                    self.assertEqual(old(tool), "grant_changed")
                self.assertEqual(old("counts"), (2, 0, 0, True))
                self.assertEqual(shared.item["client"], "second")
                self.assertEqual(new("skadi_disconnect"), "disconnected")
                self.assertEqual(old("skadi_connect"), "pending")
                self.assertEqual(old("allow"), "allowed")
                self.assertEqual(old("list_engagements"), "read")
