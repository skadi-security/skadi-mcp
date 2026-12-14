#!/usr/bin/env python3
"""Build the Skadi marketplace for Codex and Claude Code."""

import argparse
import json
import shutil
from pathlib import Path
import sys

SOURCE = Path(__file__).resolve().parents[1] / "plugins" / "skadi"
sys.path.insert(0, str(SOURCE / "client"))
from transport import VERSION, origin  # noqa: E402

MARKETPLACE = "skadi-mcp"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New marketplace directory")
    parser.add_argument("--url", default="https://mcp.skadi.ai/mcp")
    args = parser.parse_args()
    try:
        origin(args.url)
    except ValueError:
        parser.error("--url must be a canonical HTTPS URL ending in /mcp")

    root: Path = args.destination
    root.mkdir(parents=True, exist_ok=False)
    plugin = root / "plugins" / "skadi"
    source = SOURCE
    for name in ("README.md", "docs/endpoint.md"):
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source.parents[1] / name, root / name)
    (plugin / "client").mkdir(parents=True)
    for name in ("main.py", "transport.py", "storage.py", "oauth.py", "evidence.py", "batch.py", "catalog.json"):
        shutil.copyfile(source / "client" / name, plugin / "client" / name)
    (plugin / "client/endpoint.txt").write_text(args.url + "\n", encoding="ascii")
    for name in ("SKILL.md", "references/starter-pack.md"):
        skill = Path("skills/skadi") / name
        (plugin / skill).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source / skill, plugin / skill)
    manifest = {
        "name": "skadi",
        "version": VERSION,
        "description": "Work in existing Skadi audits with evidence, AI Review, and CPA follow-ups.",
    }

    def write(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")

    write(
        plugin / ".codex-plugin" / "plugin.json",
        {
            **manifest,
            "skills": "./skills/",
            "mcpServers": "./codex.mcp.json",
        },
    )
    write(plugin / ".claude-plugin" / "plugin.json", {**manifest, "author": {"name": "Skadi"}})
    runtime = {"command": "/usr/bin/python3"}
    flags = ["-I", "-S", "-B"]
    write(
        plugin / "codex.mcp.json",
        {
            "mcpServers": {
                "skadi": {
                    **runtime,
                    "cwd": "./",
                    "args": [*flags, "client/main.py"],
                }
            }
        },
    )
    write(
        plugin / ".mcp.json",
        {
            "mcpServers": {
                "skadi": {
                    **runtime,
                    "args": [*flags, "${CLAUDE_PLUGIN_ROOT}/client/main.py"],
                }
            }
        },
    )
    write(
        root / ".agents" / "plugins" / "marketplace.json",
        {
            "name": MARKETPLACE,
            "plugins": [
                {
                    "name": "skadi",
                    "source": {"source": "local", "path": "./plugins/skadi"},
                    "policy": {"installation": "AVAILABLE", "authentication": "ON_USE"},
                    "category": "Productivity",
                }
            ],
        },
    )
    write(
        root / ".claude-plugin" / "marketplace.json",
        {
            "name": MARKETPLACE,
            "description": "Skadi for existing SOC 2 audits.",
            "owner": {"name": "Skadi"},
            "plugins": [{"name": "skadi", "source": "./plugins/skadi"}],
        },
    )


if __name__ == "__main__":
    main()
