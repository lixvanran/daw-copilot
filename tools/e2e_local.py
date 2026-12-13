#!/usr/bin/env python3
"""End-to-end check: drive the installed daw-bridge connector with a real LMMS binary.

Runs the same sequence the WorkBuddy client would: initialize, list tools, check the
environment, create a project from a Session v1 file, read it back, then render a WAV.
Nothing outside --root is written; the connector itself is taken from the local
marketplace unless --package is given.

    python tools/e2e_local.py --root outputs/LMMS_M0 \
        --session outputs/LMMS_M0/lo-fi-draft.session.json \
        --lmms work/runtime/lmms122/lmms.exe --project-id lo-fi-draft
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import wave
from pathlib import Path

PROTOCOL = "2025-06-18"


def installed_package() -> Path:
    config = os.environ.get("WORKBUDDY_CONFIG_DIR", "").strip()
    home = Path(config) if config else Path.home() / ".workbuddy"
    market = home / "plugins" / "marketplaces" / "workbuddy-plugins-local"
    manifest = market / ".codebuddy-plugin" / "marketplace.json"
    if not manifest.is_file():
        raise SystemExit(f"no local marketplace at {market}; install the plugin first")
    plugins = json.loads(manifest.read_text(encoding="utf-8")).get("plugins", [])
    match = [p for p in plugins if isinstance(p, dict) and p.get("name") == "daw-copilot"]
    if not match:
        raise SystemExit("daw-copilot is not registered in the local marketplace")
    package = market / match[0]["source"]
    if not (package / "server" / "bridge.py").is_file():
        raise SystemExit(f"registered copy is missing files: {package}")
    return package


def call(index, name, arguments=None):
    params = {"name": name}
    if arguments is not None:
        params["arguments"] = arguments
    return {"jsonrpc": "2.0", "id": index, "method": "tools/call", "params": params}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, required=True, help="Project output directory; overrides the manifest's ${PLUGIN_DATA} root.")
    parser.add_argument("--session", type=Path, required=True, help="Session v1 JSON to create.")
    parser.add_argument("--lmms", type=Path, required=True, help="Trusted lmms.exe path.")
    parser.add_argument("--project-id", default="e2e-check")
    parser.add_argument("--package", type=Path, help="Override the installed package directory.")
    parser.add_argument("--data", type=Path, help="Value for remaining ${PLUGIN_DATA} placeholders (defaults to <root>/.e2e-data).")
    args = parser.parse_args(argv)

    root, session_path = args.root.resolve(), args.session.resolve()
    package = (args.package or installed_package()).resolve()
    data = (args.data or root / ".e2e-data").resolve()
    session = json.loads(session_path.read_text(encoding="utf-8"))
    launch = json.loads((package / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]["daw-bridge"]
    command = [sys.executable]
    command += [a.replace("${PLUGIN_ROOT}", str(package)).replace("${PLUGIN_DATA}", str(data)) for a in launch["args"]]
    # The manifest roots projects under ${PLUGIN_DATA}; honour --root instead so
    # artifacts land where the caller asked and the check stays self-contained.
    if "--root" in command:
        command[command.index("--root") + 1] = str(root)

    messages = [
        {"jsonrpc": "2.0", "id": 1, "method": "initialize",
         "params": {"protocolVersion": PROTOCOL, "capabilities": {}, "clientInfo": {"name": "e2e", "version": "1"}}},
        {"jsonrpc": "2.0", "method": "notifications/initialized"},
        {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        call(3, "lmms_capabilities"),
        call(4, "lmms_doctor"),
        call(5, "lmms_create_project", {"project_id": args.project_id, "session": session}),
        call(6, "lmms_inspect_project", {"project_id": args.project_id}),
        call(7, "lmms_render_wav", {"project_id": args.project_id}),
    ]
    # --lmms goes before the subcommand; the manifest already ends with "serve".
    command = command[:-1] + ["--lmms", str(args.lmms.resolve()), command[-1]]
    process = subprocess.run(command, input=("\n".join(json.dumps(m, ensure_ascii=False) for m in messages) + "\n").encode("utf-8"),
                             capture_output=True, timeout=600, check=False)
    if process.returncode != 0:
        print(process.stderr.decode("utf-8", "replace"), file=sys.stderr)
        return 1

    replies = {m["id"]: m for m in map(json.loads, process.stdout.splitlines()) if "id" in m}
    failures = []
    for number in (5, 6, 7):
        if replies[number].get("result", {}).get("isError"):
            failures.append(json.loads(replies[number]["result"]["content"][0]["text"]))
    if failures:
        print("connector error:", failures[0], file=sys.stderr)
        return 1

    tools = replies[2]["result"]["tools"]
    doctor = json.loads(replies[4]["result"]["content"][0]["text"])
    created = json.loads(replies[5]["result"]["content"][0]["text"])
    summary = json.loads(replies[6]["result"]["content"][0]["text"])["summary"]
    mix = json.loads(replies[7]["result"]["content"][0]["text"])
    with wave.open(mix["wav_path"], "rb") as audio:
        fmt = (audio.getnchannels(), audio.getsampwidth() * 8, audio.getframerate(), audio.getnframes())

    print(f"connector   : {package}")
    print(f"server      : {replies[1]['result']['serverInfo']['name']} {replies[1]['result']['serverInfo']['version']}, {len(tools)} tools")
    print(f"lmms        : {doctor['version']} ready={doctor['render_ready']}")
    print(f"project     : {created['title']} | {summary['bpm']} BPM | {summary['bars']} bars | {summary['track_count']} tracks")
    print(f"notes/track : {[t['positive_notes'] for t in summary['tracks']]}")
    print(f"render      : {mix['seconds']}s (expected {mix['expected_seconds']}s) | {mix['rms_dbfs']} dBFS RMS | peak {mix['sample_peak_dbfs']} dBFS")
    print(f"wav         : {fmt[0]}ch {fmt[1]}bit {fmt[2]}Hz {fmt[3]} frames -> {mix['wav_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
