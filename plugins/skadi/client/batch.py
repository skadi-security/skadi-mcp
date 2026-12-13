"""One ordered, durable intent over independent single-file operations."""

import time

from evidence import (
    AUTH_ERRORS,
    CONFLICT,
    SPACE,
    UNKNOWN,
    arguments,
    fingerprint,
    installation,
    lookup,
    receipt,
    selection,
    source,
    transfer,
)
from storage import digest
from transport import Refused, TIME_LIMIT, require

MAX_FILES = 4
LOCAL_ERRORS = {
    "file_missing",
    "file_refused",
    "file_size",
    "unsafe_directory",
    "file_changed",
    "retry_conflict",
}
RETRY = "Check existing operations. Retry temporary pauses with the same audit, ordered paths and key. If pauses repeat, inspect Evidence in Skadi. Never restart a partial ZIP."


def reserve(records, slot, binding, paths):
    saved = records.get(slot)
    if saved is not None:
        require(saved["binding"] == binding, "retry_conflict", CONFLICT)
        return saved

    # Reserve even absent/invalid entries. They cannot silently become eligible
    # later. Deduplicate both literal paths and aliases on case-insensitive Macs.
    salt = installation(records)
    entries = []
    seen = {}
    for index, raw in enumerate(paths):
        if raw in seen:
            entries.append({"duplicate_of": seen[raw]})
            continue
        seen[raw] = index
        try:
            path = selection(records, raw)
            with source(path) as (_, info):
                identity = (info.st_dev, info.st_ino)
                if identity in seen:
                    seen[raw] = seen[identity]
                    entries.append({"duplicate_of": seen[identity]})
                    continue
                seen[identity] = index
                selected = digest(fingerprint(info))
                entries.append(
                    {
                        "selected": selected,
                        "creation_key": digest(salt, slot, binding, index, selected),
                    }
                )
        except Refused as error:
            if error.code not in LOCAL_ERRORS:
                raise
            entries.append({"code": error.code, "message": error.message})
    saved = {"binding": binding, "entries": entries}
    records.put(slot, saved)
    return saved


def classify(row, receipt, entry, commit):
    status = receipt["status"]
    row.update(
        operation_id=receipt["operation_id"], operation_status=receipt.get("operation_status", status)
    )
    if receipt.get("code") == "empty_zip":
        row.update(status="failed", code="empty_zip", items=[], message=receipt["message"])
        return False
    if status == "complete":
        items = receipt["items"]
        captured = sum(bool(item["evidence_id"]) for item in items)
        row.update(items=items, status="complete")
        if captured != len(items):
            row.update(
                status="partial" if captured else "failed",
                code="item_refused",
                message=receipt["message"],
            )
        return False
    row.update(code=receipt.get("code", status), message=receipt["message"])
    if status in ("expired", "failed"):
        row["status"] = "failed"
        return False
    if status == "waiting_for_upload" and row["code"] == "too_large":
        # A definite size refusal is independent. Do not resubmit on resume.
        entry.update(code=row["code"], message=row["message"])
        commit()
        row["status"] = "failed"
        return False
    return True


def upload_batch(session, grant, records, args):
    audit, key = arguments(args, "file_paths")
    paths = args.get("file_paths")
    require(
        isinstance(paths, list)
        and 1 <= len(paths) <= MAX_FILES
        and all(isinstance(p, str) and 1 <= len(p) <= 4096 for p in paths),
        "invalid_arguments",
        f"Provide 1 to {MAX_FILES} explicit absolute file paths.",
    )
    slot = digest(session.service.resource, key or [audit, paths])
    binding = digest(grant["client"], audit, paths)
    saved = reserve(records, slot, binding, paths)
    entries = saved["entries"]

    def commit():
        records.put(slot, saved)

    rows = [{"index": i, "status": "pending"} for i in range(len(entries))]
    outstanding = []
    recorded = []
    for index, entry in enumerate(entries):
        row = rows[index]
        if "duplicate_of" in entry:
            row.update(status="duplicate", duplicate_of=entry["duplicate_of"])
        elif "code" in entry:
            row.update(status="failed", code=entry["code"], message=entry["message"])
        elif "terminal" in entry:
            # Only live lookups may expose operation and evidence IDs.
            row.update(
                status="recorded", message="Prior result recorded. Check access and retry for details."
            )
            recorded.append(index)
        else:
            outstanding.append(index)

    # If even a receipt-only call cannot fit all queries, rotate which are first.
    cursor = saved.get("next_lookup", 0)
    recorded.sort(key=lambda i: (i - cursor) % len(entries))
    stop = False
    auth = None
    verified = False
    deferred = False
    for index in outstanding + recorded:
        row, entry = rows[index], entries[index]
        prior = entry.get("terminal")
        try:
            path = selection(records, paths[index])
            remaining = session.service.deadline - time.monotonic()
            if prior and verified and remaining < 16:
                # A call confirmed access to this audit. Do not start another
                # 15-second lookup or token rotation with little time left.
                active = session.store.get()
                require(
                    active
                    and active.get("client") == grant["client"]
                    and "access" in active
                    and active["expires"] > time.time(),
                    "grant_changed",
                    CONFLICT,
                )
                saved["next_lookup"] = index
                commit()
                deferred = True
                break
            require(remaining > 3, "time_limit", TIME_LIMIT)
            current = session.current()
            require(current["client"] == grant["client"], "grant_changed", CONFLICT)
            if prior:
                op = entry["operation"]
                live = lookup(session.service, current["access"], audit, op)
                result = receipt(live, audit, op, path)
                require(
                    result["status"] in ("complete", "failed", "expired"), "operation_mismatch", UNKNOWN
                )
            else:
                result = transfer(session.service, current, records, audit, path, entry, commit, entries)
            details = {"name": path.name}
            stop = classify(details, result, entry, commit)
            if not stop:
                verified = True
                if "code" not in entry:
                    summary = {
                        "status": details["status"],
                        "operation_status": details["operation_status"],
                        "captured": sum(bool(i["evidence_id"]) for i in details.get("items", [])),
                    }
                    if prior:
                        require(summary == prior, "operation_mismatch", UNKNOWN)
                    else:
                        entry["terminal"] = summary
                        commit()
            row.pop("message", None)
            row.update(details)
        except Refused as error:
            row.update(code=error.code, message=error.message)
            stop = bool(prior) or error.code not in LOCAL_ERRORS
            if not stop:
                row["status"] = "failed"
            elif error.code in AUTH_ERRORS:
                auth = error
        except OSError:
            row.update(code="storage_unavailable", message=SPACE)
            stop = True
        except Exception:
            row.update(code="request_failed", message=UNKNOWN)
            stop = True
        if stop:
            break

    if deferred:
        for index in recorded:
            if rows[index]["status"] == "recorded":
                summary = entries[index]["terminal"]
                rows[index].update(
                    status=summary["status"],
                    captured=summary["captured"],
                    code="details_deferred",
                    message="Previously confirmed. Retry unchanged for receipt details.",
                )
    return report(audit, rows, stop, auth)


def report(audit, rows, stop, auth):
    totals = {
        status: sum(r["status"] == status for r in rows)
        for status in ("complete", "partial", "failed", "pending", "duplicate", "recorded")
    }
    totals["inputs"] = len(rows)
    totals["captured"] = sum(r.get("captured", 0) for r in rows) + sum(
        bool(i["evidence_id"]) for r in rows for i in r.get("items", [])
    )
    result = {"engagement_id": audit, "results": rows, "totals": totals}
    if stop:
        result.update(status="paused", message=RETRY)
    elif totals["failed"] or totals["partial"]:
        result.update(
            status="partial" if totals["captured"] else "failed",
            message="Check failed or partial inputs in Skadi. Only start a new action for separately confirmed files.",
        )
    else:
        result["status"] = "complete"
    if auth:
        # Let the shared server invalidate only the matching credential.
        auth.partial = result
        raise auth
    return result
