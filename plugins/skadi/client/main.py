"""Line-oriented MCP stdio server, launched with isolated Python (-I -S -B)."""

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.append(str(HERE))

from evidence import upload  # noqa: E402
from oauth import Connection  # noqa: E402
from storage import locked  # noqa: E402
from transport import Refused, Service, require  # noqa: E402

REMOTE = json.loads((HERE / "catalog.json").read_text(encoding="utf-8"))
NAMES = {tool["name"]: set(tool["inputSchema"]["properties"]) for tool in REMOTE}
PROTOCOLS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")


def local(name, description, properties=None, required=()):
    return {
        "name": name,
        "description": description,
        "inputSchema": {
            "type": "object",
            "properties": properties or {},
            "required": list(required),
            "additionalProperties": False,
        },
        "annotations": {"readOnlyHint": False, "destructiveHint": True, "openWorldHint": True},
    }


TOOLS = REMOTE + [
    local(
        "skadi_connect",
        "Start Skadi browser sign-in on this Mac. The user chooses audits and permissions and reviews the policy.",
    ),
    local(
        "skadi_disconnect",
        "Sign out of Skadi for both local harnesses and revoke access. Only on user request.",
    ),
    local(
        "upload_local_evidence",
        "Upload one expressly selected file from the private Skadi Evidence directory on this Mac. Pass its path only. Keep the same arguments for a retry.",
        {
            "engagement_id": {
                "type": "string",
                "minLength": 1,
                "maxLength": 128,
                "pattern": "^[A-Za-z0-9_.:@ -]+$",
            },
            "file_path": {"type": "string", "minLength": 1, "maxLength": 4096},
            "idempotency_key": {
                "type": "string",
                "minLength": 8,
                "maxLength": 128,
                "pattern": "^[A-Za-z0-9_.:-]+$",
            },
        },
        ("engagement_id", "file_path"),
    ),
]


def result(value):
    return {
        "content": [{"type": "text", "text": json.dumps(value)}],
        "structuredContent": value,
        "isError": "error" in value,
    }


class Server:
    def __init__(self):
        self.connection = None

    def call(self, name, args):
        require(
            sys.platform == "darwin",
            "unsupported",
            "Use macOS with Keychain and Apple Command Line Tools.",
        )
        require(
            isinstance(args, dict)
            and (
                (name in NAMES and args.keys() <= NAMES[name])
                or name == "upload_local_evidence"
                or (name in ("skadi_connect", "skadi_disconnect") and not args)
            ),
            "invalid_input",
            "Check the tool name and arguments.",
        )
        with locked() as records:
            if self.connection is None:
                resource = (HERE / "endpoint.txt").read_text(encoding="ascii").rstrip("\n")
                self.connection = Connection(Service(resource))
            session = self.connection
            if name == "skadi_disconnect":
                return result(session.disconnect())
            try:
                if name == "skadi_connect":
                    return result(session.connect())
                grant = session.current()
                if name == "upload_local_evidence":
                    return result(upload(session.service, grant, records, args))
                return session.service.call(grant["access"], name, args)
            except Refused as error:
                if error.code in ("authentication_required", "policy_acceptance_required"):
                    item = session.store.get()
                    if item and "access" in item and session.bound == item["client"]:
                        session.store.set(None)
                        # Invalidation is local. Never let a subsequent call
                        # adopt another harness's replacement registration.
                        raise Refused(
                            error.code,
                            "Local credentials cleared. Verify disconnection in Skadi Connected apps. "
                            "Call skadi_connect to review access and policy again.",
                        ) from None
                raise

    def handle(self, request):
        method = request.get("method")
        params = request.get("params", {})
        reply = {"jsonrpc": "2.0", "id": request["id"]}
        if method == "initialize":
            version = params.get("protocolVersion")
            reply["result"] = {
                "protocolVersion": version if version in PROTOCOLS else PROTOCOLS[0],
                "serverInfo": {"name": "skadi", "version": "0.2.1"},
                "capabilities": {"tools": {}},
                "instructions": "Use skadi_connect for browser authorization. Verify the selected audit before writes. Browser approval is required for map confirmation and CPA handover.",
            }
        elif method == "ping":
            reply["result"] = {}
        elif method == "tools/list":
            reply["result"] = {"tools": TOOLS}
        elif method == "tools/call":
            try:
                reply["result"] = self.call(params.get("name"), params.get("arguments", {}))
            except Refused as error:
                reply["result"] = result({"error": {"code": error.code, "message": error.message}})
            except Exception:
                reply["result"] = result(
                    {
                        "error": {
                            "code": "request_failed",
                            "message": "Check Skadi and the existing operation before retrying.",
                        }
                    }
                )
        else:
            reply["error"] = {"code": -32601, "message": "Method not found"}
        return reply


def main():
    server = Server()
    stream = sys.stdin.buffer
    while True:
        line = stream.readline(131072)
        if not line:
            return
        try:
            if not line.endswith(b"\n"):
                while line and not line.endswith(b"\n"):
                    line = stream.readline(131072)
                raise ValueError
            request = json.loads(line)
            if (
                not isinstance(request, dict)
                or request.get("jsonrpc") != "2.0"
                or not isinstance(request.get("method"), str)
                or not isinstance(request.get("params", {}), dict)
            ):
                raise ValueError
            if "id" not in request:
                continue
            if type(request["id"]) not in (str, int):
                raise ValueError
            reply = server.handle(request)
            encoded = json.dumps(reply, allow_nan=False)
        except Exception:
            encoded = '{"jsonrpc":"2.0","id":null,"error":{"code":-32600,"message":"Invalid request"}}'
        print(encoded, flush=True)


if __name__ == "__main__":
    main()
