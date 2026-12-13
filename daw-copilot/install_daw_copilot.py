#!/usr/bin/env python3
"""Stage a versioned daw-copilot copy and register it with WorkBuddy's bundled script."""

from __future__ import annotations

import argparse
import json
import os
import re
import stat
import subprocess
import sys
from pathlib import Path

MARKETPLACE = "workbuddy-plugins-local"
PACKAGE = "daw-copilot"
MANIFEST = ".codebuddy-plugin/plugin.json"
FILES = (MANIFEST, "mcp.json", "README.md", "install_daw_copilot.py", "ai.workbuddy/assets/icon.svg",
    "skills/arrange/SKILL.md", "skills/arrange/references/arrangement-cookbook.md",
    "server/bridge.py", "server/demo.py", "server/lmms_project.py", "server/lmms_render.py", "tests/test_lmms.py")
VERSION = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[a-zA-Z0-9]+(?:[.-][a-zA-Z0-9]+)*)?")


def config_root():
    configured = os.environ.get("WORKBUDDY_CONFIG_DIR", "").strip()
    return Path(configured) if configured else Path.home() / ".workbuddy"


def linked(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config-root", type=Path, default=config_root(), help="Absolute WorkBuddy config root; use a workspace path for a dry installation.")
    parser.add_argument("--tools-dir", type=Path, help="Trusted WorkBuddy plugin-creator scripts directory with the bundled validation and registration scripts.")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="Show the plan only (default).")
    mode.add_argument("--apply", action="store_true", help="Write a new versioned copy, then register it.")
    args = parser.parse_args(argv)

    try:
        source = Path(__file__).resolve().parent
        payload = {name: (source / name).read_bytes() for name in FILES}
        meta = json.loads(payload[MANIFEST].decode("utf-8"))
        version = meta.get("version")
        if meta.get("name") != PACKAGE or not isinstance(version, str) or not VERSION.fullmatch(version):
            raise ValueError("invalid package name or version")
        if not args.config_root.is_absolute():
            raise ValueError("--config-root must be an absolute path")
        root = args.config_root
        marketplace = root / "plugins" / "marketplaces" / MARKETPLACE
        versions = marketplace / "daw-copilot-releases"
        revision = versions / version
        target = revision / PACKAGE
        registry_dir = marketplace / ".codebuddy-plugin"
        registry = registry_dir / "marketplace.json"
        print(f"Package: {PACKAGE} {version}\nNew copy: {target}\nMarketplace manifest: {registry}", flush=True)
        if not args.apply:
            print("Preview only; no files changed. --apply requires a trusted --tools-dir.")
            return 0
        if not args.tools_dir or not args.tools_dir.is_absolute():
            raise ValueError("--apply requires the absolute path to WorkBuddy's bundled scripts directory")
        tools = args.tools_dir.resolve(strict=True)
        validator, register = (tools / name for name in ("validate_plugin.py", "register_plugin.py"))
        if not validator.is_file() or not register.is_file():
            raise ValueError("the WorkBuddy validation and registration scripts are missing")
        for entry in (root, root / "plugins", marketplace.parent, marketplace, versions, revision, target, registry_dir, registry):
            if linked(entry):
                raise ValueError(f"refusing redirected path: {entry}")
        if registry.is_file():
            current = json.loads(registry.read_text(encoding="utf-8"))
            if not isinstance(current, dict) or not isinstance(current.get("plugins"), list):
                raise ValueError("refusing to modify an invalid marketplace manifest")
        if target.exists():
            # Permit an exact re-run (e.g., if the client had the manifest locked). Never replace a different copy.
            if not target.is_dir() or any(linked(target / name) or (target / name).resolve(strict=True) != target.resolve() / name or
                    (target / name).read_bytes() != data for name, data in payload.items()):
                raise ValueError("this version already exists with different files; refusing to overwrite")
        else:
            subprocess.run([sys.executable, "-B", str(validator), str(source)], check=True)
            target.mkdir(parents=True)
            for name, data in payload.items():
                dest = target / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with dest.open("xb") as stream:
                    stream.write(data)
        subprocess.run([sys.executable, "-B", str(register), str(target), "--marketplace-dir", str(marketplace)], check=True)
        print("Registered in the local marketplace. Previous copies were left intact; enable the connector in WorkBuddy.")
        return 0
    except (OSError, ValueError, KeyError, AttributeError, subprocess.CalledProcessError) as exc:
        print(f"Registration stopped: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
