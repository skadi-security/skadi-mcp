"""Single-file transfer. No file path or local retry identifier goes upstream."""

import hashlib
import os
import re
import secrets
import stat
import time
from contextlib import contextmanager
from pathlib import Path

import storage
from storage import digest, private_directory
from transport import Refused, require

LIMIT = 32 * 1024 * 1024
FILE = "Choose one unchanged, regular evidence file directly inside a private Skadi Evidence directory."
CONFLICT = "This retry belongs to a different file, audit or connection. Check the audit and use a fresh explicit key only for an intended new upload."
UNKNOWN = "Check this operation and audit before retrying. Keep the same path and key. Do not restart a partial ZIP."
DENIED = (
    "Verify the audit and Upload evidence permission in Skadi. Disconnect and reconnect to change access."
)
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
    try:
        with private_directory(path.parent) as directory:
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
            require(
                0 < info.st_size <= LIMIT - 1024,
                "file_size",
                "Select a nonempty file below 32 MiB minus 1 KiB.",
            )
            yield directory, info
    except OSError:
        raise Refused("file_refused", FILE) from None


def read_checked(path, directory, expected):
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
        data = handle.read(expected.st_size + 1)
        with source(path) as (current, latest):
            require(
                os.path.samestat(os.fstat(directory), os.fstat(current))
                and fingerprint(expected) == fingerprint(latest) == fingerprint(os.fstat(fd))
                and len(data) == expected.st_size,
                "file_changed",
                FILE,
            )
        return data


def multipart(name, data):
    boundary = secrets.token_hex(32)
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="files"; filename="{name}"\r\n'
        "Content-Type: application/octet-stream\r\n\r\n"
    ).encode("ascii")
    body = head + data + f"\r\n--{boundary}--\r\n".encode()
    require(len(body) <= LIMIT, "file_size", "Select a smaller file.")
    return "multipart/form-data; boundary=" + boundary, body


def operation(value, audit, expected=None):
    require(isinstance(value, dict))
    if value.get("error"):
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


def receipt(value, audit, op):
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
    require(1 <= len(value["items"]) <= 16)
    for row in value["items"]:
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


def upload(service, grant, records, args):
    audit = args.get("engagement_id")
    path = args.get("file_path")
    key = args.get("idempotency_key", "")
    require(
        set(args) <= {"engagement_id", "file_path", "idempotency_key"}
        and isinstance(audit, str)
        and re.fullmatch(r"[A-Za-z0-9_.:@ -]{1,128}", audit)
        and isinstance(path, str)
        and 1 <= len(path) <= 4096
        and (
            "idempotency_key" not in args
            or isinstance(key, str)
            and re.fullmatch(r"[A-Za-z0-9_.:-]{8,128}", key)
        ),
        "invalid_arguments",
        "Provide the audit ID, absolute path and optional stable retry key.",
    )
    path = selection(records, path)
    token = grant["access"]
    slot = digest(service.resource, key or [audit, str(path)])
    binding = digest(grant["client"], audit, str(path))
    saved = records.get(slot)
    if saved is not None:
        require(saved["binding"] == binding, "retry_conflict", CONFLICT)

    def check(op):
        result = service.call(token, "get_evidence_upload", {"engagement_id": audit, "operation_id": op})
        value = result.get("structuredContent", {})
        operation(value, audit, op)
        return value

    with source(path) as (directory, info):
        selected = digest(fingerprint(info))
        if saved is None:
            # A lost create reply can be retried without consuming another
            # session. Namespace remote keys separately from direct tool calls.
            salt = records.get("installation")
            if salt is None:
                salt = secrets.token_hex(32)
                records.put("installation", salt)
            saved = {
                "binding": binding,
                "selected": selected,
                "creation_key": digest(salt, slot, binding, selected),
            }
            # A crash, refusal or malformed reply must not release the original
            # selection. Commit before the first network request, under lock.
            records.put(slot, saved)
        require(saved["selected"] == selected, "retry_conflict", CONFLICT)
        # Confirmed 0.2.0 records already have an operation and no creation key.
        if "operation" not in saved:
            response = service.call(
                token,
                "create_evidence_upload",
                {"engagement_id": audit, "idempotency_key": saved["creation_key"]},
            )
            session = response.get("structuredContent", {})
            op = operation(session, audit)
            require(
                not response.get("isError")
                and session.get("upload_url") == service.resource + "/uploads/" + op,
                "endpoint_mismatch",
                "Skadi returned an unexpected upload endpoint.",
            )
            require(
                session.get("status")
                in ("waiting_for_upload", "running", "complete", "expired", "failed", "outcome_unknown")
                and type(session.get("expires_at")) in (int, float)
            )
            saved["operation"] = op
            records.put(slot, saved)
        op = saved["operation"]
        # Fresh, grant-scoped permission check even on reuse. No file open until
        # the server confirms this operation is still waiting in this audit.
        session = check(op)
        if session["status"] != "waiting_for_upload":
            return receipt(session, audit, op)
        require(session["expires_at"] > time.time() + 5, "expired", UNKNOWN)
        data = read_checked(path, directory, info)
        content = hashlib.sha256(data).hexdigest()
        require(saved.get("content", content) == content, "retry_conflict", CONFLICT)
        saved["content"] = content
        records.put(slot, saved)

    try:
        value = service.request("/mcp/uploads/" + op, token=token, upload=multipart(path.name, data))
        return receipt(value, audit, op)
    except Exception as failure:
        # A dropped reply may already have committed. Never generate a fresh
        # operation or resend bytes automatically.
        try:
            reconciled = receipt(check(op), audit, op)
            if reconciled["status"] == "waiting_for_upload" and isinstance(failure, Refused):
                reconciled["message"] = failure.message + " " + UNKNOWN
            return reconciled
        except Refused as error:
            if error.code in ("authentication_required", "policy_acceptance_required"):
                raise
        except Exception:
            pass
        return {
            "engagement_id": audit,
            "operation_id": op,
            "status": "outcome_unknown",
            "message": UNKNOWN,
        }
