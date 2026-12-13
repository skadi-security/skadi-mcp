"""Single-file transfer. No file path or local retry identifier goes upstream."""

import errno
import hashlib
import os
import re
import secrets
import stat
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path

import storage
from storage import digest, private_directory
from transport import CAPACITY, Refused, fits_budget, require, transfer_window

LIMIT = 32 * 1024 * 1024
CHUNK = 64 * 1024
AUTH_ERRORS = ("authentication_required", "policy_acceptance_required")
FILE = "Choose one unchanged, regular evidence file directly inside a private Skadi Evidence directory."
CONFLICT = "This retry belongs to a different file, audit or connection. Check the audit and use a fresh explicit key only for an intended new upload."
UNKNOWN = "Check this operation and audit before retrying. Keep the same path and key. Do not restart a partial ZIP."
DENIED = "Verify the audit and Upload evidence permission in Skadi. Disconnect and reconnect to change access."
ID = r"[0-9a-f]{32}"
NAME = r"[A-Za-z0-9][A-Za-z0-9 ._()-]{0,190}\.(?:png|jpg|jpeg|webp|gif|pdf|docx|pptx|xlsx|csv|tsv|txt|md|zip)"
SENSITIVE = re.compile(
    r"secret|credential|private.?key|password|passwd|token|config|keychain|id_rsa|id_ed25519|"
    r"(?:^|[ ._-])(?:env|ssh|auth|key|keys|pem|cookie|cookies|settings|netrc|kube)(?:[ ._-]|$)",
    re.I,
)


def selection(records, path):
    """A configured root must be a dedicated subdirectory, never an entire desktop or project."""
    home = storage.HOME
    allowed = records.get("roots.json", [])
    require(
        isinstance(allowed, list) and len(allowed) <= 16 and all(isinstance(r, str) for r in allowed),
        "invalid_roots",
        "Use a JSON array of dedicated absolute directory paths in roots.json.",
    )
    p = Path(path)
    require(
        str(p) == path
        and p.is_absolute()
        and str(p.parent) in [str(home / "Skadi Evidence"), *allowed]
        and home in p.parent.parents
        and re.fullmatch(NAME, p.name, re.I | re.ASCII)
        and not SENSITIVE.search(p.name)
        and ".." not in p.name,
        "file_refused",
        FILE,
    )
    parts = p.parent.relative_to(home).parts
    require(
        all(
            re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9 _()-]{0,99}", name) and not SENSITIVE.search(name)
            for name in parts
        )
        and parts[0].lower() not in ("library", "applications", "public")
        and p.parent.name.lower()
        not in ("documents", "downloads", "desktop", "music", "pictures", "movies"),
        "file_refused",
        FILE,
    )
    return p


def fingerprint(info):
    return (info.st_dev, info.st_ino, info.st_ctime_ns, info.st_mtime_ns, info.st_size)


@contextmanager
def source(path):
    with ExitStack() as stack:
        try:
            directory = stack.enter_context(private_directory(path.parent))
            root = os.fstat(directory)
            info = os.stat(path.name, dir_fd=directory, follow_symlinks=False)
            require(
                stat.S_ISREG(info.st_mode)
                and info.st_nlink == 1
                and info.st_uid == os.getuid()
                and info.st_dev == root.st_dev
                and not info.st_mode & 0o7022
                and not info.st_flags & stat.UF_HIDDEN,
                "file_refused",
                FILE,
            )
            _, head, tail = framing(path.name)
            maximum = LIMIT - len(head) - len(tail)
            require(
                0 < info.st_size <= maximum,
                "file_size",
                f"Select a nonempty file up to {maximum} bytes for this filename (32 MiB including multipart framing).",
            )
        except FileNotFoundError:
            raise Refused(
                "file_missing", "Check that the selected file exists in the approved directory."
            ) from None
        except OSError:
            raise Refused("file_refused", FILE) from None
        yield directory, info


def read_checked(path, directory, expected, snapshot):
    # Pin the directory before authority lookup, compare the opened descriptor
    # with that original selection, and re-resolve both after the bounded read.
    with source(path) as (current, latest):
        require(
            os.path.samestat(os.fstat(directory), os.fstat(current))
            and fingerprint(expected) == fingerprint(latest),
            "file_changed",
            FILE,
        )
    fd = os.open(path.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
    with os.fdopen(fd, "rb") as handle:
        opened = os.fstat(fd)
        require(
            fingerprint(opened) == fingerprint(expected)
            and stat.S_ISREG(opened.st_mode)
            and opened.st_nlink == 1
            and storage.mac_private(fd),
            "file_refused",
            FILE,
        )
        hasher = hashlib.sha256()
        remaining = expected.st_size
        while remaining:
            chunk = handle.read(min(CHUNK, remaining))
            require(chunk, "file_changed", FILE)
            remaining -= len(chunk)
            hasher.update(chunk)
            try:
                snapshot.write(chunk)
            except OSError:
                raise Refused("snapshot_failed", SPACE) from None
        require(not handle.read(1), "file_changed", FILE)
        with source(path) as (current, latest):
            require(
                os.path.samestat(os.fstat(directory), os.fstat(current))
                and fingerprint(expected) == fingerprint(latest) == fingerprint(os.fstat(fd)),
                "file_changed",
                FILE,
            )
        return hasher.hexdigest()


SPACE = "Check local free space and private storage. Retry the same arguments."


def framing(name):
    boundary = secrets.token_hex(32)
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("ascii")
    tail = f"\r\n--{boundary}--\r\n".encode("ascii")
    return "multipart/form-data; boundary=" + boundary, head, tail


def multipart(name, snapshot, size):
    mime, head, tail = framing(name)
    length = len(head) + size + len(tail)
    require(length <= LIMIT)

    def chunks():
        yield head
        remaining = size
        while remaining:
            chunk = snapshot.read(min(CHUNK, remaining))
            require(chunk, "snapshot_failed", SPACE)
            remaining -= len(chunk)
            yield chunk
        yield tail

    return mime, length, chunks()


def operation(value, audit, expected=None):
    require(isinstance(value, dict))
    if value.get("error"):
        code = value["error"].get("code")
        if code == "capacity":
            raise Refused("capacity", CAPACITY)
        if code == "not_found" and expected is not None:
            raise Refused("receipt_missing", UNKNOWN)
        raise Refused("upload_denied", DENIED + " " + UNKNOWN)
    op = value.get("operation_id", "")
    require(
        re.fullmatch(ID, op)
        and (expected is None or op == expected)
        and value.get("engagement_id") == audit
        and value.get("kind") == "evidence_upload",
        "operation_mismatch",
        UNKNOWN,
    )
    return op


def receipt(value, audit, op, path):
    operation(value, audit, op)
    status = value["status"]
    require(
        status in ("complete", "failed", "running", "waiting_for_upload", "expired", "outcome_unknown")
    )
    result = {"engagement_id": audit, "operation_id": op, "status": status}
    if status != "complete":
        result["message"] = UNKNOWN
        return result
    items = []
    require(isinstance(value.get("items"), list) and len(value["items"]) <= 16)
    if not value["items"]:
        require(path.suffix.lower() == ".zip")
        return {
            **result,
            "status": "failed",
            "operation_status": "complete",
            "items": [],
            "code": "empty_zip",
            "message": "No files were captured. Check the ZIP contents before selecting a new upload.",
        }
    for row in value["items"]:
        require(isinstance(row, dict))
        evidence = row.get("evidence_id")
        intake = row.get("intake_status")
        require(
            (evidence is None or re.fullmatch(ID, evidence))
            and intake in ("processing", "ready", "failed", "legacy", None)
            and row["status"] in ("captured", "already_captured", "parse_degraded", "rejected")
        )
        items.append(
            {
                "index": len(items),
                "evidence_id": evidence,
                "status": row["status"],
                "intake_status": intake,
            }
        )
    result["items"] = items
    if any(not item["evidence_id"] for item in items):
        result["message"] = "Some items were refused. Inspect Evidence in Skadi before retrying."
    return result


def arguments(args, field):
    audit = args.get("engagement_id")
    key = args.get("idempotency_key", "")
    require(
        set(args) <= {"engagement_id", field, "idempotency_key"}
        and isinstance(audit, str)
        and re.fullmatch(r"[A-Za-z0-9_.:@ -]{1,128}", audit)
        and (
            "idempotency_key" not in args
            or isinstance(key, str)
            and re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", key)
        ),
        "invalid_arguments",
        "Provide the audit ID, absolute path and optional stable retry key.",
    )
    return audit, key


def installation(records):
    salt = records.get("installation")
    if salt is None:
        salt = secrets.token_hex(32)
        records.put("installation", salt)
    return salt


def upload(service, grant, records, args):
    audit, key = arguments(args, "file_path")
    path = args.get("file_path")
    require(isinstance(path, str) and 1 <= len(path) <= 4096, "invalid_arguments", FILE)
    path = selection(records, path)
    slot = digest(service.resource, key or [audit, str(path)])
    binding = digest(grant["client"], audit, str(path))
    saved = records.get(slot)
    if saved is None:
        with source(path) as (_, info):
            selected = digest(fingerprint(info))
        saved = {
            "binding": binding,
            "selected": selected,
            "creation_key": digest(installation(records), slot, binding, selected),
        }
        records.put(slot, saved)
    require(saved["binding"] == binding, "retry_conflict", CONFLICT)
    return transfer(service, grant, records, audit, path, saved, lambda: records.put(slot, saved))


def create(service, token, audit, key, siblings):
    response = service.call(
        token,
        "create_evidence_upload",
        {"engagement_id": audit, "idempotency_key": key},
    )
    session = response.get("structuredContent", {})
    op = operation(session, audit)
    require(not any(row.get("operation") == op for row in siblings), "operation_mismatch", UNKNOWN)
    require(
        not response.get("isError") and session.get("upload_url") == service.resource + "/uploads/" + op,
        "endpoint_mismatch",
        "Skadi returned an unexpected upload endpoint.",
    )
    require(
        session.get("status")
        in ("waiting_for_upload", "running", "complete", "expired", "failed", "outcome_unknown")
        and type(session.get("expires_at")) in (int, float)
    )
    return op


def check_lifetime(session, grant, window):
    require(session["expires_at"] > time.time() + window, "expired", UNKNOWN)
    require(
        grant.get("expires", float("inf")) > time.time() + window,
        "token_expiring",
        "Retry unchanged to refresh access.",
    )


def lookup(service, token, audit, op):
    result = service.call(token, "get_evidence_upload", {"engagement_id": audit, "operation_id": op})
    value = result.get("structuredContent", {})
    operation(value, audit, op)
    require(not result.get("isError"))
    return value


def deferred(session, audit, op, path):
    result = receipt(session, audit, op, path)
    result.update(
        code="time_limit", message="No POST sent. Retry unchanged for a fresh transfer window."
    )
    return result


def transfer(service, grant, records, audit, path, saved, commit, siblings=()):
    """Use only the reserved selection. Never turn a missing receipt into a fresh create."""
    token = grant["access"]
    with ExitStack() as stack:
        try:
            directory, info = stack.enter_context(source(path))
            require(saved["selected"] == digest(fingerprint(info)), "retry_conflict", CONFLICT)
        except Refused as error:
            # Resolve an interrupted POST even if the source has since changed.
            # Never turn a still-waiting receipt into permission to substitute.
            if "operation" not in saved or not (
                error.code == "file_missing" or (siblings and "content" in saved)
            ):
                raise
            op = saved["operation"]
            session = lookup(service, token, audit, op)
            if session["status"] == "waiting_for_upload":
                raise
            return receipt(session, audit, op, path)

        if "operation" not in saved:
            saved["operation"] = create(service, token, audit, saved["creation_key"], siblings)
            commit()
        op = saved["operation"]
        session = lookup(service, token, audit, op)
        if session["status"] != "waiting_for_upload":
            return receipt(session, audit, op, path)
        _, head, tail = framing(path.name)
        length = len(head) + info.st_size + len(tail)
        window = transfer_window(length) if siblings else 5
        check_lifetime(session, grant, window)
        if not fits_budget(service, length):
            return deferred(session, audit, op, path)
        try:
            snapshot = stack.enter_context(records.snapshot())
            try:
                content = read_checked(path, directory, info, snapshot)
            except OSError as error:
                if error.errno == errno.ENOSPC:
                    raise Refused("snapshot_failed", SPACE) from None
                raise Refused("file_refused", FILE) from None
            snapshot.flush()
            os.fsync(snapshot.fileno())
            require(snapshot.tell() == info.st_size, "snapshot_failed", SPACE)
            snapshot.seek(0)
        except OSError:
            raise Refused("snapshot_failed", SPACE) from None
        require(saved.get("content", content) == content, "retry_conflict", CONFLICT)
        saved["content"] = content
        commit()
        check_lifetime(session, grant, window)
        if not fits_budget(service, length):
            return deferred(session, audit, op, path)
        try:
            value = service.request(
                "/mcp/uploads/" + op, token=token, upload=multipart(path.name, snapshot, info.st_size)
            )
            return receipt(value, audit, op, path)
        except Refused as failure:
            if failure.code == "time_limit":
                return deferred(session, audit, op, path)
            if failure.code in AUTH_ERRORS:
                raise
            reason = failure
        except Exception:
            reason = Refused("network_error", UNKNOWN)

    # Reconcile once after a dropped reply. Never resend during this call.
    try:
        reconciled = receipt(lookup(service, token, audit, op), audit, op, path)
    except Refused as error:
        if error.code in AUTH_ERRORS or error.code in ("upload_denied", "capacity"):
            raise
        reconciled = None
    except Exception:
        reconciled = None
    if reconciled is None:
        reconciled = {"engagement_id": audit, "operation_id": op, "status": "outcome_unknown"}
    if reconciled["status"] != "complete" and reconciled.get("code") != "empty_zip":
        reconciled.update(code=reason.code, message=reason.message + " " + UNKNOWN)
    return reconciled
