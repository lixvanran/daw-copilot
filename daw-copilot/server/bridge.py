"""Local WorkBuddy MCP entry point and developer CLI for the LMMS adapter."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

# The manifest uses Python's isolated mode; load only sibling, bundled modules.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from demo import arrangement
from lmms_project import (DawError, ID_SCHEMA, LMMS_VERSION, MAX_BARS, MAX_BYTES,
    PPQ, PRESETS, ProjectStore, SESSION_SCHEMA, object_schema, validate)
from lmms_render import doctor, render_wav

VERSION = "1.0.0-beta.4"
PROTOCOL_VERSIONS = ("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")

EMPTY = object_schema({})
ID_ARGS = object_schema({"project_id": ID_SCHEMA}, ("project_id",))
CREATE_ARGS = object_schema({"project_id": ID_SCHEMA, "session": SESSION_SCHEMA}, ("project_id", "session"))


def tool(name, description, schema, *, read_only):
    return {"name": name, "description": description, "inputSchema": schema,
            "annotations": {"readOnlyHint": read_only, "destructiveHint": False, "openWorldHint": False}}


TOOLS = (
    tool("lmms_capabilities", "Check supported LMMS operations and Session v1 limits.", EMPTY, read_only=True),
    tool("lmms_doctor", "Check the local Windows installation for LMMS 1.2.2; does not install or render.", EMPTY, read_only=True),
    tool("lmms_create_project", "Create a new editable LMMS project from a Session v1. Never replaces an existing project.", CREATE_ARGS, read_only=False),
    tool("lmms_inspect_project", "Read a saved project summary by ID. Does not query running LMMS or open linked assets.", ID_ARGS, read_only=True),
    tool("lmms_render_wav", "Render an unchanged generated project to a new stereo WAV using local LMMS 1.2.2. Never overwrites.", ID_ARGS, read_only=False),
)
TOOL_BY_NAME = {item["name"]: item for item in TOOLS}


def capabilities():
    return {"session_schema": 1, "lmms_version": LMMS_VERSION, "meter": [4, 4], "ppq": PPQ,
            "max_bars": MAX_BARS, "presets": list(PRESETS), "create": True, "saved_file_summary": True,
            "wav_render": "requires LMMS 1.2.2 on Windows; use lmms_doctor to check", "edit_existing": False,
            "live_session_or_transport": False, "third_party_plugins": False, "transcription_and_gp": False}


def _failure(exc):
    return {"code": exc.code, "message": str(exc)}


def _mcp_content(payload, error=False):
    # TextContent works with older clients and preserves Unicode in saved track names.
    return {"isError": error, "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}]}


def _rpc_error(request_id, code, message):
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


def _rpc_result(request_id, result):
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


class Bridge:
    def __init__(self, store, override=None):
        self.store = store
        self.override = override
        self.protocol_version = None
        self.initialized = False

    def _call(self, name, args):
        checked = validate(TOOL_BY_NAME[name]["inputSchema"], args, "arguments")
        match name:
            case "lmms_capabilities":
                return capabilities()
            case "lmms_doctor":
                return doctor(self.override, self.store.root.parent)
            case "lmms_create_project":
                return self.store.create(checked["project_id"], checked["session"])
            case "lmms_inspect_project":
                return self.store.inspect(checked["project_id"])
            case "lmms_render_wav":
                return render_wav(self.store, checked["project_id"], self.override)
        raise AssertionError("unregistered tool")

    def dispatch(self, message):
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _rpc_error(None, -32600, "Invalid JSON-RPC request")
        if "method" not in message:
            # A response to a server-initiated request. This server never sends one.
            return None if ("result" in message or "error" in message) else _rpc_error(None, -32600, "Invalid JSON-RPC request")
        method = message["method"]
        if not isinstance(method, str):
            return _rpc_error(None, -32600, "Invalid JSON-RPC request")
        if "id" not in message:
            if method == "notifications/initialized" and self.protocol_version:
                self.initialized = True
            return None
        request_id = message["id"]
        if type(request_id) not in (str, int):
            return _rpc_error(None, -32600, "Invalid request ID")
        params = message.get("params", {})
        if not isinstance(params, dict):
            return _rpc_error(request_id, -32602, "Params must be an object")
        if method == "ping":
            return _rpc_result(request_id, {})
        if method == "initialize":
            requested = params.get("protocolVersion")
            if not isinstance(requested, str) or not isinstance(params.get("capabilities"), dict) or not isinstance(params.get("clientInfo"), dict):
                return _rpc_error(request_id, -32602, "Expected protocolVersion, capabilities and clientInfo")
            if self.protocol_version is not None:
                return _rpc_error(request_id, -32600, "Connection already initialized")
            self.protocol_version = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            return _rpc_result(request_id, {"protocolVersion": self.protocol_version, "capabilities": {"tools": {}},
                "serverInfo": {"name": "daw-copilot", "version": VERSION}})
        if not self.initialized:
            return _rpc_error(request_id, -32002, "Initialize the connection first")
        if method == "tools/list":
            return _rpc_result(request_id, {"tools": list(TOOLS)})
        if method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or name not in TOOL_BY_NAME:
                return _rpc_error(request_id, -32602, "Unknown tool")
            try:
                arguments = params.get("arguments")
                result = _mcp_content(self._call(name, {} if arguments is None else arguments))
            except DawError as exc:
                result = _mcp_content(_failure(exc), error=True)
            except OSError:
                result = _mcp_content({"code": "FILE_ERROR", "message": "a local file operation failed; check the project directory or choose a new ID"}, error=True)
            return _rpc_result(request_id, result)
        return _rpc_error(request_id, -32601, "Method not found")

    def serve(self, source, output):
        while True:
            line = source.readline(MAX_BYTES + 1)
            if not line:
                return
            if len(line) > MAX_BYTES:
                while line and not line.endswith(b"\n"):
                    line = source.readline(MAX_BYTES + 1)
                response = _rpc_error(None, -32700, "MCP line exceeds the prototype size limit")
            else:
                try:
                    message = json.loads(line.decode("utf-8"), parse_constant=_reject_constant)
                except (UnicodeError, ValueError, RecursionError):
                    response = _rpc_error(None, -32700, "Invalid UTF-8 JSON")
                else:
                    response = self.dispatch(message)
            if response is not None:
                output.write(json.dumps(response, ensure_ascii=True, separators=(",", ":")).encode("utf-8") + b"\n")
                output.flush()


def _reject_constant(value):
    raise ValueError(f"Invalid JSON constant: {value}")


def _local_json(path):
    try:
        with path.open("rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("file too large")
        return json.loads(raw.decode("utf-8-sig"), parse_constant=_reject_constant)
    except (OSError, UnicodeError, ValueError, RecursionError) as exc:
        raise DawError("INVALID_ARGUMENT", "cannot read the UTF-8 Session JSON file") from exc


def _print(payload):
    sys.stdout.buffer.write((json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Absolute workspace/project-data output directory")
    parser.add_argument("--lmms", type=Path, help="Optional absolute trusted lmms.exe path; set locally, never through MCP")
    cli = parser.add_subparsers(dest="action", required=True)
    cli.add_parser("serve")
    cli.add_parser("doctor")
    for op in ("demo", "create", "inspect", "render"):
        action = cli.add_parser(op)
        action.add_argument("project_id")
        if op == "demo":
            action.add_argument("--style", choices=("pulse", "rock"), default="pulse")
        if op == "create":
            action.add_argument("session", type=Path, help="UTF-8 JSON with the Session v1 object")
    args = parser.parse_args(argv)
    try:
        store = ProjectStore(args.root)
        if args.action == "serve":
            Bridge(store, args.lmms).serve(sys.stdin.buffer, sys.stdout.buffer)
            return 0
        if args.action == "doctor":
            result = doctor(args.lmms, store.root.parent)
            _print(result)
            return 0 if result["render_ready"] else 1
        if args.action == "demo":
            result = store.create(args.project_id, arrangement(args.style))
        elif args.action == "create":
            result = store.create(args.project_id, _local_json(args.session))
        elif args.action == "inspect":
            result = store.inspect(args.project_id)
        else:
            result = render_wav(store, args.project_id, args.lmms)
        _print(result)
        return 0
    except DawError as exc:
        if args.action == "serve":
            sys.stderr.buffer.write((json.dumps(_failure(exc), ensure_ascii=False) + "\n").encode("utf-8"))
        else:
            _print({"error": _failure(exc)})
        return 1
    except OSError:
        message = {"error": {"code": "FILE_ERROR", "message": "a local file operation failed"}}
        if args.action == "serve":
            sys.stderr.buffer.write((json.dumps(message) + "\n").encode("utf-8"))
        else:
            _print(message)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
