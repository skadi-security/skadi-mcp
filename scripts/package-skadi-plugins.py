#!/usr/bin/env python3
"""Build the Skadi marketplace for Codex and Claude Code."""

import argparse
import json
import shutil
from pathlib import Path
from urllib.parse import urlsplit

MARKETPLACE = "skadi-mcp"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="New marketplace directory")
    parser.add_argument("--url", default="https://mcp.skadi.ai/mcp")
    args = parser.parse_args()
    try:
        url = urlsplit(args.url)
        port = url.port
    except ValueError:
        parser.error("--url must be a canonical HTTPS URL ending in /mcp")
    if (
        url.scheme != "https" or not url.hostname or url.path != "/mcp"
        or url.username is not None or url.query or url.fragment
        or args.url != url.geturl() or port == 0
        or any(character.isspace() for character in args.url)
        or any(character in url.netloc for character in "%\\")
        or url.netloc.endswith(":")
    ):
        parser.error("--url must be a canonical HTTPS URL ending in /mcp")

    root: Path = args.destination
    root.mkdir(parents=True, exist_ok=False)
    plugin = root / "plugins" / "skadi"
    source = Path(__file__).resolve().parents[1] / "plugins" / "skadi"
    skill = Path("skills/skadi/SKILL.md")
    (plugin / skill).parent.mkdir(parents=True)
    shutil.copyfile(source / skill, plugin / skill)
    manifest = {
        "name": "skadi",
        "version": "0.1.0",
        "description": "Work in existing Skadi audits with evidence, AI Review, and CPA follow-ups.",
    }

    def write(path: Path, value: dict) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")

    write(plugin / ".codex-plugin" / "plugin.json", {
        **manifest,
        "skills": "./skills/",
        "mcpServers": "./.mcp.json",
    })
    write(plugin / ".claude-plugin" / "plugin.json", {**manifest, "author": {"name": "Skadi"}})
    write(plugin / ".mcp.json", {"mcpServers": {"skadi": {"type": "http", "url": args.url}}})
    write(root / ".agents" / "plugins" / "marketplace.json", {
        "name": MARKETPLACE,
        "plugins": [{
            "name": "skadi",
            "source": {"source": "local", "path": "./plugins/skadi"},
            "policy": {"installation": "AVAILABLE", "authentication": "ON_USE"},
            "category": "Productivity",
        }],
    })
    write(root / ".claude-plugin" / "marketplace.json", {
        "name": MARKETPLACE,
        "description": "Skadi for existing SOC 2 audits.",
        "owner": {"name": "Skadi"},
        "plugins": [{"name": "skadi", "source": "./plugins/skadi"}],
    })


if __name__ == "__main__":
    main()
