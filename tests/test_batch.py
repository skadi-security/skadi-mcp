"""Exercise the local tool with synthetic operations, real files and durable records."""

from contextlib import contextmanager
import json
import multiprocessing
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
import zipfile
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "plugins/skadi/client"))

import evidence
import main
import oauth
import storage
from transport import Refused, Service

URL = "https://example.org/mcp"


class Simulator(Service):
    def __init__(self):
        self.resource = URL
        self.operations = {}
        self.created = []
        self.posts = []
        self.replies = []
        self.checked = []
        self.grant = {"access": "test", "client": "original", "expires": time.time() + 600}

    def call(self, token, name, args):
        assert token == self.grant["access"]
        assert args["engagement_id"] == "example"
        if name == "create_evidence_upload":
            assert set(args) == {"engagement_id", "idempotency_key"}
            key = args["idempotency_key"]
            self.created.append(key)
            op = key[:32]
            self.operations.setdefault(
                op,
                {
                    "operation_id": op,
                    "engagement_id": "example",
                    "kind": "evidence_upload",
                    "status": "waiting_for_upload",
                    "expires_at": time.time() + 600,
                    "upload_url": URL + "/uploads/" + op,
                },
            )
        else:
            assert name == "get_evidence_upload"
            op = args["operation_id"]
            self.checked.append(op)
        return main.result(self.operations[op].copy())

    def request(self, path, *, token, upload):
        assert token == self.grant["access"]
        op = path.split("/")[-1]
        assert op == self.checked[-1]
        mime, length, chunks = upload
        body = b"".join(chunks)
        assert "multipart/form-data" in mime and length == len(body)
        assert str(storage.HOME).encode() not in body
        self.posts.append(body)
        reply = self.replies.pop(0) if self.replies else None
        if isinstance(reply, Exception):
            raise reply
        items = [{"status": "captured", "evidence_id": op, "intake_status": "processing"}]
        if b'.zip"' in body:
            items.append({"status": "rejected", "error": "sensitive diagnostic"})
        self.operations[op].update(status="complete", items=items)
        if reply:
            reply()
        return self.operations[op].copy()


def server(service):
    store = Mock()
    store.get.side_effect = lambda: service.grant
    store.set.side_effect = lambda v: setattr(service, "grant", v)
    with patch.object(oauth, "Keychain", return_value=store):
        result = main.Server()
        result.connection = oauth.Connection(service)
        return result


def crash(home, paths, pipe):
    storage.HOME = home
    service = Simulator()
    original = service.call

    def interrupt(token, name, args):
        value = original(token, name, args)
        if len(service.created) == 2:
            pipe.send((service.operations, service.created))
            os._exit(42)
        return value

    service.call = interrupt
    server(service).call(main.BATCH, {"engagement_id": "example", "file_paths": paths})


@unittest.skipUnless(sys.platform == "darwin", "macOS volume and ACL checks")
class BatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory(dir="/private/tmp")
        self.addCleanup(folder.cleanup)
        home = Path(folder.name)
        replace = patch.object(storage, "HOME", home)
        replace.start()
        self.addCleanup(replace.stop)
        self.root = home / "Skadi Evidence"
        self.root.mkdir(mode=0o700)
        self.paths = [str(self.root / f"Item{i}.txt") for i in range(4)]
        for path in self.paths:
            Path(path).write_bytes(b"synthetic evidence")
        self.service = Simulator()
        self.server = server(self.service)

    def batch(self, paths, **args):
        request = {
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": main.BATCH,
                "arguments": {"engagement_id": "example", "file_paths": paths, **args},
            },
        }
        result = self.server.handle(request)["result"]
        self.assertNotIn(str(storage.HOME), json.dumps(result))
        return result["structuredContent"]

    def test_partial_zip_and_mixed_inputs(self):
        first, second, missing, _ = self.paths
        bundle = str(Path(second).rename(self.root / "Bundle.zip"))
        Path(missing).unlink()
        paths = [first, missing, first, bundle]
        result = self.batch(paths)
        rows = result["results"]
        self.assertEqual([row["status"] for row in rows], ["complete", "failed", "duplicate", "partial"])
        self.assertEqual(rows[1]["code"], "file_missing")
        self.assertEqual(rows[2]["duplicate_of"], 0)
        self.assertEqual(rows[3]["items"][1]["status"], "rejected")
        self.assertEqual(result["totals"]["captured"], 2)
        self.assertNotIn("sensitive diagnostic", json.dumps(result))
        Path(missing).write_bytes(b"new file")
        Path(first).unlink()
        with patch.object(evidence, "read_checked") as read:
            self.assertEqual(self.batch(paths), result)
            read.assert_not_called()
        self.assertEqual(len(self.service.posts), 2)

    def test_exact_limit_and_invalid_files_do_not_prevent_independent_upload(self):
        large, link, good, _ = self.paths
        _, head, tail = evidence.framing(Path(large).name)
        maximum = evidence.LIMIT - len(head) - len(tail)
        os.truncate(large, maximum + 1)
        Path(link).unlink()
        Path(link).symlink_to(good)
        result = self.batch([large, link, "relative.txt", good])
        self.assertIn(str(maximum), result["results"][0]["message"])
        self.assertEqual(result["totals"]["failed"], 3)
        self.assertEqual(len(self.service.created), 1)
        self.assertEqual(len(self.service.posts), 1)
        for paths in ([], self.paths + [good]):
            self.assertEqual(self.batch(paths)["error"]["code"], "invalid_arguments")

    def test_crash_during_second_create_binds_later_selections_and_preserves_success(self):
        ctx = multiprocessing.get_context("spawn")
        rx, tx = ctx.Pipe(duplex=False)
        with rx, tx:
            child = ctx.Process(target=crash, args=(storage.HOME, self.paths, tx))
            child.start()
            child.join(10)
            self.assertEqual(child.exitcode, 42)
            self.service.operations, keys = rx.recv()
        Path(self.paths[0]).unlink()
        Path(self.paths[2]).write_bytes(b"replacement")
        result = self.batch(self.paths)
        self.assertEqual(result["results"][2]["code"], "retry_conflict")
        self.assertEqual(self.service.created[0], keys[1])
        self.assertEqual(result["totals"]["complete"], 3)
        self.assertEqual(len(self.service.posts), 2)
        for path in (storage.HOME / ".skadi-mcp").iterdir():
            self.assertNotIn("replacement", path.read_text())
            self.assertNotIn("Item", path.read_text())

    def test_capacity_and_lost_post_recovery_after_restart(self):
        def lost():
            raise TimeoutError

        self.service.replies = [lost, Refused("capacity", "Wait a minute.")]
        result = self.batch(self.paths)
        self.assertEqual(result["totals"]["pending"], 3)
        self.assertEqual(result["results"][1]["code"], "capacity")
        self.assertEqual(len(self.service.posts), 2)
        self.server = server(self.service)
        Path(self.paths[0]).unlink()
        result = self.batch(self.paths)
        self.assertEqual(result["totals"]["complete"], 4)
        self.assertEqual(len(self.service.created), 4)
        self.assertEqual(len(self.service.posts), 5)

    def test_authority_loss_and_replacement_registration(self):
        args = {"idempotency_key": "original-batch"}
        self.service.replies = [None, Refused("authentication_required", "Reconnect.")]
        result = self.batch(self.paths, **args)
        self.assertIsNone(self.service.grant)
        self.assertEqual(result["totals"]["pending"], 3)
        self.assertEqual(result["error"]["code"], "authentication_required")
        self.service.grant = {"client": "other", "access": "new", "expires": time.time() + 600}
        self.assertEqual(self.batch(self.paths, **args)["error"]["code"], "grant_changed")
        self.server = server(self.service)
        self.assertEqual(self.batch(self.paths, **args)["error"]["code"], "retry_conflict")
        self.service.grant["client"] = "original"
        self.server = server(self.service)
        self.assertEqual(self.batch(self.paths[::-1], **args)["error"]["code"], "retry_conflict")
        self.assertEqual(
            self.batch(self.paths, engagement_id="another", **args)["error"]["code"], "retry_conflict"
        )
        self.assertEqual(len(self.service.created), 2)

    def test_denied_check_stops_before_read(self):
        original = self.service.call

        def deny(token, name, args):
            if name == "get_evidence_upload":
                return main.result({"error": {"code": "insufficient_scope"}})
            return original(token, name, args)

        self.service.call = deny
        with patch.object(evidence, "read_checked") as read:
            result = self.batch(self.paths)
            self.assertEqual(result["results"][0]["code"], "upload_denied")
            self.assertEqual(result["totals"]["pending"], 4)
            read.assert_not_called()

    def test_size_refusal_is_not_resubmitted(self):
        self.service.replies = [Refused("too_large", "Inspect size.")]
        self.assertEqual(self.batch(self.paths)["totals"]["failed"], 1)
        self.assertEqual(self.batch(self.paths)["totals"]["complete"], 3)
        self.assertEqual(len(self.service.posts), 4)

    def test_anonymous_snapshot_and_disk_failure_before_post(self):
        def fail(path, directory, info, snapshot):
            self.assertEqual(os.fstat(snapshot.fileno()).st_nlink, 0)
            raise OSError(28, "No space")

        with patch.object(evidence, "read_checked", side_effect=fail):
            result = self.batch(self.paths)
        self.assertEqual(result["results"][0]["code"], "snapshot_failed")
        self.assertFalse(self.service.posts)
        self.assertEqual(self.batch(self.paths)["totals"]["complete"], 4)

    def test_exhausted_budget_and_unchanged_resume(self):
        self.service.replies = [lambda: setattr(self.service, "deadline", time.monotonic())]
        result = self.batch(self.paths)
        self.assertEqual(result["results"][1]["code"], "time_limit")
        self.assertEqual(len(self.service.posts), 1)
        self.assertEqual(self.batch(self.paths)["totals"]["complete"], 4)
        self.assertEqual(len(self.service.posts), 4)

    def test_replacement_during_copy_never_reaches_transport(self):
        # Change a same-sized source after a chunk is copied but before revalidation.
        snapshot = storage.Records.snapshot
        first = Path(self.paths[0])
        original = first.read_bytes()

        def substitute(records):
            with snapshot(records) as file:
                write = file.write

                def replace(chunk):
                    count = write(chunk)
                    if first.exists():
                        first.rename(self.root / "Earlier.txt")
                        first.write_bytes(b"x" * len(original))
                    return count

                file.write = replace
                yield file

        with patch.object(storage.Records, "snapshot", contextmanager(substitute)):
            result = self.batch([str(first)])
        self.assertEqual(result["results"][0]["code"], "file_changed")
        self.assertFalse(self.service.posts)

    def test_unknown_post_pauses_until_operation_confirmed_even_if_source_changed(self):
        def interrupt():
            self.service.operations[self.service.checked[-1]].update(status="running")
            raise TimeoutError

        self.service.replies = [interrupt]
        result = self.batch(self.paths)
        self.assertEqual(result["results"][0]["operation_status"], "running")
        self.assertEqual(len(self.service.posts), 1)
        Path(self.paths[0]).write_bytes(b"replacement")
        self.assertEqual(self.batch(self.paths)["totals"]["pending"], 4)
        self.assertEqual(len(self.service.posts), 1)
        self.service.operations[self.service.checked[-1]].update(status="complete")
        self.assertEqual(self.batch(self.paths)["totals"]["complete"], 4)
        self.assertEqual(len(self.service.posts), 4)
        self.assertNotIn(b"replacement", b"".join(self.service.posts))

    def test_rotation_between_files_uses_new_access_and_same_registration(self):
        def expire():
            self.service.grant.update(expires=0, refresh="old")

        self.service.replies = [expire]
        with patch.object(
            oauth,
            "tokens",
            return_value={"access": "rotated", "client": "original", "expires": time.time() + 600},
        ) as rotate:
            result = self.batch(self.paths)
        self.assertEqual(result["totals"]["complete"], 4)
        rotate.assert_called_once_with(
            self.service, "original", grant_type="refresh_token", refresh_token="old"
        )

    def test_existing_single_reservation_with_creation_key_and_no_operation(self):
        path = self.paths[0]
        key = "from-previous-version"
        creation = "a" * 64
        with storage.locked() as records:
            records.put(
                storage.digest(URL, key),
                {
                    "binding": storage.digest("original", "example", path),
                    "selected": storage.digest(evidence.fingerprint(Path(path).stat())),
                    "creation_key": creation,
                },
            )
        args = {"engagement_id": "example", "file_path": path, "idempotency_key": key}
        completed = self.server.call("upload_local_evidence", args)
        self.assertEqual(self.service.created, [creation])
        Path(path).unlink()
        self.assertEqual(self.server.call("upload_local_evidence", args), completed)
        self.assertEqual(self.batch(self.paths, idempotency_key=key)["error"]["code"], "retry_conflict")
        self.assertEqual(len(self.service.posts), 1)

    def test_late_preflight_does_not_claim_the_waiting_operation(self):
        large = Path(self.paths[1])
        os.truncate(large, evidence.LIMIT - 241 - len(large.name))
        original = self.service.call

        def slow_lookup(token, name, args):
            result = original(token, name, args)
            if len(self.service.checked) == 2:
                # Enough for a small file, insufficient for a maximum body.
                self.service.deadline = time.monotonic() + 14
            return result

        self.service.call = slow_lookup
        with patch.object(evidence, "read_checked", wraps=evidence.read_checked) as read:
            paused = self.batch(self.paths[:2])
            self.assertEqual(read.call_count, 1)
        waiting = paused["results"][1]
        self.assertEqual(waiting["operation_status"], "waiting_for_upload")
        self.assertEqual(waiting["code"], "time_limit")
        self.assertEqual(len(self.service.posts), 1)
        self.server = server(self.service)

        def consume(path, token, upload):
            mime, length, chunks = upload
            self.assertEqual(sum(map(len, chunks)), length)
            self.assertEqual(length, evidence.LIMIT)
            op = path.split("/")[-1]
            self.assertEqual(op, waiting["operation_id"])
            self.service.operations[op].update(
                status="complete",
                items=[{"status": "captured", "evidence_id": op, "intake_status": "processing"}],
            )
            return self.service.operations[op]

        self.service.request = consume
        self.assertEqual(self.batch(self.paths[:2])["status"], "complete")
        self.assertEqual(len(self.service.created), 2)

    def test_slow_disk_or_tls_connect_never_sends_headers(self):
        original = evidence.read_checked

        def slow_copy(*args):
            digest = original(*args)
            self.service.deadline = time.monotonic() + 1
            return digest

        with patch.object(evidence, "read_checked", slow_copy):
            first = self.batch(self.paths[:1])["results"][0]
        self.assertEqual(first["code"], "time_limit")
        self.assertFalse(self.service.posts)
        self.service.host = "example.org"
        self.service.tls = Mock()

        def connected():
            self.service.deadline = time.monotonic() + 1

        with (
            patch("http.client.HTTPSConnection") as connection,
            patch.object(self.service, "request", Service.request.__get__(self.service)),
        ):
            conn = connection.return_value
            conn.connect.side_effect = connected
            second = self.batch(self.paths[:1])["results"][0]
            conn.connect.assert_called_once()
            conn.request.assert_not_called()
            conn.close.assert_called_once()
        self.assertEqual(second, first)
        self.assertEqual(self.batch(self.paths[:1])["status"], "complete")
        self.assertEqual(len(self.service.posts), 1)
        self.assertEqual(len(self.service.created), 1)

    def test_three_slow_prior_lookups_cannot_starve_last_file_on_restart(self):
        self.service.replies = [None, None, lambda: setattr(self.service, "deadline", time.monotonic())]
        paused = self.batch(self.paths)
        self.assertEqual(paused["totals"]["complete"], 3)
        original = self.service.call

        def slow(*args):
            result = original(*args)
            self.service.deadline -= 14.1
            return result

        self.service.call = slow
        self.service.checked.clear()
        seen = set()
        for _ in range(3):
            self.server = server(self.service)
            result = self.batch(self.paths)
            self.assertEqual(result["totals"]["complete"], 4)
            self.assertEqual(result["totals"]["captured"], 4)
            self.assertEqual([row["index"] for row in result["results"]], list(range(4)))
            for row in result["results"]:
                if "items" not in row:
                    self.assertEqual(row["code"], "details_deferred")
                    self.assertNotIn("operation_id", row)
            seen.update(row["index"] for row in result["results"] if "items" in row)
        self.assertEqual(seen, set(range(4)))
        self.assertEqual(self.service.checked[0], self.service.created[3][:32])
        self.assertEqual(len(self.service.posts), 4)
        self.assertEqual(len(self.service.created), 4)

    def test_resume_denied_does_not_emit_cached_receipts_or_switch_grants(self):
        self.service.replies = [lambda: setattr(self.service, "deadline", time.monotonic())]
        first = self.batch(self.paths)["results"][0]
        self.server = server(self.service)
        with patch.object(
            self.service, "call", side_effect=Refused("policy_acceptance_required", "Review policy.")
        ):
            denied = self.batch(self.paths)
        self.assertEqual(denied["results"][0]["status"], "recorded")
        self.assertNotIn(first["operation_id"], json.dumps(denied))
        self.assertNotIn("items", denied["results"][0])
        self.assertIsNone(self.service.grant)
        self.service.grant = {"client": "other", "access": "changed", "expires": time.time() + 600}
        self.server = server(self.service)
        self.assertEqual(self.batch(self.paths)["error"]["code"], "retry_conflict")
        self.assertEqual(len(self.service.posts), 1)

    def test_terminal_receipts_do_not_reopen_when_missing_or_waiting_again(self):
        self.batch(self.paths[:1])
        op = self.service.checked[0]
        self.service.operations[op].update(status="waiting_for_upload")
        self.assertEqual(self.batch(self.paths[:1])["results"][0]["code"], "operation_mismatch")
        with patch.object(
            self.service, "call", return_value=main.result({"error": {"code": "not_found"}})
        ):
            self.assertEqual(self.batch(self.paths[:1])["results"][0]["code"], "receipt_missing")
        self.assertEqual(len(self.service.created), 1)
        self.assertEqual(len(self.service.posts), 1)

    def test_empty_and_directory_only_archives_are_terminal_no_capture(self):
        archives = []
        for i in range(2):
            archive = self.root / f"Archive{i}.ZIP"
            with zipfile.ZipFile(archive, "w") as z:
                if i:
                    z.writestr("Folder/", b"")
            archives.append(str(archive))

        def empty():
            self.service.operations[self.service.checked[-1]]["items"] = []

        def lost():
            empty()
            raise TimeoutError

        self.service.replies = [empty, lost, None, empty]
        paths = archives + [self.paths[2]]
        result = self.batch(paths)
        self.assertEqual([r.get("code") for r in result["results"]], ["empty_zip", "empty_zip", None])
        self.assertEqual(result["totals"]["captured"], 1)
        self.assertEqual(result["totals"]["failed"], 2)
        self.assertEqual(self.batch(paths), result)
        args = {"engagement_id": "example", "file_path": archives[0]}
        single = self.server.call("upload_local_evidence", args)["structuredContent"]
        self.assertEqual(single["status"], "failed")
        self.assertEqual(single["operation_status"], "complete")
        self.assertEqual(single["code"], "empty_zip")
        self.assertEqual(single["items"], [])
        self.assertEqual(len(self.service.posts), 4)
        value = self.service.operations[self.service.checked[-1]]
        with self.assertRaises(Refused):
            evidence.receipt(value, "example", value["operation_id"], Path(self.paths[2]))
        with self.assertRaises(Refused):
            evidence.receipt({**value, "items": {}}, "example", value["operation_id"], Path(archives[0]))

    def test_four_full_zip_receipts_keep_state_bounded_and_reuse_operations(self):
        def full():
            self.service.operations[self.service.checked[-1]]["items"] = [
                {
                    "status": "already_captured",
                    "evidence_id": f"{index:032x}",
                    "intake_status": "processing",
                }
                for index in range(16)
            ]

        self.service.replies = [full] * 4
        paths = [str(Path(p).rename(Path(p).with_suffix(".zip"))) for p in self.paths]
        result = self.batch(paths)
        self.assertEqual(result["totals"]["captured"], 64)
        state = storage.HOME / ".skadi-mcp" / storage.digest(URL, ["example", paths])
        self.assertLess(state.stat().st_size, 4096)
        self.assertNotIn("evidence_id", state.read_text())
        self.server = server(self.service)
        self.assertEqual(self.batch(paths), result)
        self.assertEqual(len(self.service.posts), 4)

    def test_repeated_case_alias_points_to_original_index(self):
        alias = self.root / "item0.txt"
        if not alias.exists() or not alias.samefile(self.paths[0]):
            self.skipTest("case-sensitive filesystem")
        rows = self.batch([self.paths[0], str(alias), str(alias), self.paths[0]])["results"]
        self.assertEqual([r.get("duplicate_of") for r in rows], [None, 0, 0, 0])
        self.assertEqual(len(self.service.posts), 1)
