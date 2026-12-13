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
RETRY = "Inspect the audit and existing operations. Resume pending files with the same audit, ordered paths and key. Never restart a partial ZIP."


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
    row.update(operation_id=receipt["operation_id"], operation_status=status)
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

    rows = []
    stop = False
    auth = None
    for index, (raw, entry) in enumerate(zip(paths, entries)):
        row = {"index": index, "status": "pending"}
        rows.append(row)
        if "operation" in entry:
            row["operation_id"] = entry["operation"]
        if "duplicate_of" in entry:
            row.update(status="duplicate", duplicate_of=entry["duplicate_of"])
        elif "code" in entry:
            row.update(status="failed", code=entry["code"], message=entry["message"])
        elif not stop:
            try:
                path = selection(records, raw)
                row["name"] = path.name
                require(session.service.deadline - time.monotonic() > 3, "time_limit", TIME_LIMIT)
                current = session.current()
                require(current["client"] == grant["client"], "grant_changed", CONFLICT)
                receipt = transfer(
                    session.service, current, records, audit, path, entry, commit, entries
                )
                stop = classify(row, receipt, entry, commit)
            except Refused as error:
                row.update(code=error.code, message=error.message)
                stop = error.code not in LOCAL_ERRORS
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
            if "operation" in entry:
                row["operation_id"] = entry["operation"]

    totals = {
        status: sum(r["status"] == status for r in rows)
        for status in ("complete", "partial", "failed", "pending", "duplicate")
    }
    totals["inputs"] = len(rows)
    totals["captured"] = sum(bool(i["evidence_id"]) for r in rows for i in r.get("items", []))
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
