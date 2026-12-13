"""Strict Session v1 contract and a small LMMS 1.2.2 project codec."""

from __future__ import annotations

import hashlib
import json
import re
import stat
import xml.etree.ElementTree as ET
from pathlib import Path

LMMS_VERSION = "1.2.2"
MMP_VERSION = "1.0"
PPQ = 48
BAR_TICKS = PPQ * 4
MAX_BARS = 16
MAX_BYTES = 1024 * 1024
MAX_TICK = BAR_TICKS * MAX_BARS
PRESETS = ("lead", "pad", "bass", "kick", "sine")
PROJECT_ID = re.compile(r"[a-z][a-z0-9-]{0,47}", re.ASCII)
DEVICE_NAMES = {"con", "prn", "aux", "nul", *(f"{p}{i}" for p in ("com", "lpt") for i in range(10))}
DOCTYPE = "<!DOCTYPE lmms-project>"


class DawError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def object_schema(properties, required=()):
    return {"type": "object", "properties": properties, "required": list(required), "additionalProperties": False}


def integer(minimum, maximum, description=""):
    return {"type": "integer", "minimum": minimum, "maximum": maximum, "description": description}


def array(items, maximum):
    return {"type": "array", "items": items, "minItems": 1, "maxItems": maximum}


LABEL = {"type": "string", "minLength": 1, "maxLength": 48}
ID_SCHEMA = {"type": "string", "pattern": r"^[a-z][a-z0-9-]{0,47}$", "description": "New lowercase ASCII project ID; never a filesystem path."}
NOTE_SCHEMA = object_schema({
    "tick": integer(0, MAX_TICK - 1, "Absolute tick from the start of the song; 48 ticks per quarter note."),
    "duration": integer(1, MAX_TICK, "Note length in ticks."),
    "midi": integer(12, 119, "Standard MIDI pitch; C4=60, A4=69."),
    "velocity": integer(1, 127, "Standard MIDI-style velocity."),
}, ("tick", "duration", "midi", "velocity"))
TRACK_SCHEMA = object_schema({
    "name": LABEL, "instrument": {"type": "string", "enum": list(PRESETS)},
    "volume": {**integer(1, 100, "LMMS track volume percentage."), "default": 30},
    "pan": {**integer(-100, 100, "Left to right; 0=center."), "default": 0},
    "notes": array(NOTE_SCHEMA, 512),
}, ("name", "instrument", "notes"))
SESSION_SCHEMA = object_schema({
    "title": LABEL, "bpm": integer(60, 200), "bars": integer(1, MAX_BARS, "4/4 measures."),
    "master_volume": {**integer(1, 100), "default": 65},
    "tracks": array(TRACK_SCHEMA, 8),
}, ("title", "bpm", "bars", "tracks"))


def _invalid(where, explanation):
    raise DawError("INVALID_ARGUMENT", f"{where}: {explanation}")


def validate(schema, value, where="input"):
    """Validate the closed subset used in MCP input schemas and materialize defaults."""
    kind = schema["type"]
    if kind == "object":
        if not isinstance(value, dict):
            _invalid(where, "expected an object")
        properties = schema["properties"]
        missing = set(schema["required"]) - value.keys()
        unknown = value.keys() - properties.keys()
        if missing:
            _invalid(where, f"missing field {sorted(missing)[0]}")
        if unknown:
            _invalid(where, "contains an unsupported field")
        return {
            key: validate(rule, value[key], f"{where}.{key}") if key in value else rule["default"]
            for key, rule in properties.items() if key in value or "default" in rule
        }
    if kind == "array":
        if not isinstance(value, list) or not schema["minItems"] <= len(value) <= schema["maxItems"]:
            _invalid(where, f"expected {schema['minItems']}–{schema['maxItems']} items")
        return [validate(schema["items"], item, f"{where}[{i}]") for i, item in enumerate(value)]
    if kind == "integer":
        if type(value) is not int or not schema["minimum"] <= value <= schema["maximum"]:
            _invalid(where, f"expected integer in {schema['minimum']}..{schema['maximum']}")
    elif kind == "string":
        if not isinstance(value, str) or not value.strip() or not value.isprintable():
            _invalid(where, "expected nonblank text without control characters")
        if not schema.get("minLength", 1) <= len(value) <= schema.get("maxLength", 48):
            _invalid(where, "text length is outside limits")
        if "enum" in schema and value not in schema["enum"]:
            _invalid(where, f"expected one of {', '.join(schema['enum'])}")
        if "pattern" in schema and not re.fullmatch(schema["pattern"], value, re.ASCII):
            _invalid(where, "expected a lowercase ASCII project ID, not a path")
    return value


def normalize_session(data):
    session = validate(SESSION_SCHEMA, data, "session")
    final_tick = session["bars"] * BAR_TICKS
    last_note = 0
    seen_names = set()
    for i, track in enumerate(session["tracks"]):
        name = track["name"].strip().casefold()
        if name in seen_names:
            _invalid(f"session.tracks[{i}].name", "track names must be unique")
        seen_names.add(name)
        notes = track["notes"]
        notes.sort(key=lambda n: (n["tick"], -n["midi"]))
        pitch_ends = {}
        for n in notes:
            end = n["tick"] + n["duration"]
            if end > final_tick:
                _invalid(f"session.tracks[{i}].notes", "a note extends beyond the declared song length")
            if n["tick"] < pitch_ends.get(n["midi"], 0):
                _invalid(f"session.tracks[{i}].notes", "same-pitch notes must not overlap on a track")
            pitch_ends[n["midi"]] = end
            last_note = max(last_note, end)
    if last_note <= final_tick - BAR_TICKS:
        _invalid("session.bars", "at least one note must occupy the final bar")
    return session


def _attributes(**values):
    return {key: str(value) for key, value in values.items()}


def _instrument(parent, preset):
    if preset == "kick":
        plugin = ET.SubElement(parent, "instrument", name="kicker")
        ET.SubElement(plugin, "kicker", _attributes(version=1, startfreq=138, endfreq=43,
            decay=175, dist=0.8, distend=0.8, gain=0.95, env=0.24, noise=0, click=0.2,
            slope=0.09, startnote=0, endnote=0))
        return
    plugin = ET.SubElement(parent, "instrument", name="tripleoscillator")
    profile = {
        "lead": (1, 55, 0, 12, 12), "pad": (1, 36, 0, 16, 0),
        "bass": (0, 64, 1, 12, 0), "sine": (0, 50, 0, 0, 0),
    }[preset]
    wave, vol, harmonic_wave, harmonic_vol, harmonic_offset = profile
    osc = ET.SubElement(plugin, "tripleoscillator", _attributes(modalgo1=2, modalgo2=2, modalgo3=2))
    for i, (shape, level, coarse) in enumerate(((wave, vol, 0), (harmonic_wave, harmonic_vol, harmonic_offset), (0, 0, 0))):
        for key, value in (("wavetype", shape), ("vol", level), ("coarse", coarse), ("finel", 0), ("finer", 0), ("pan", 0)):
            osc.set(f"{key}{i}", str(value))


def make_mmp(session):
    """Encode a normalized Session; MMP pitch uses C0=0, not MIDI C-1=0."""
    root = ET.Element("lmms-project", version=MMP_VERSION, type="song", creator="LMMS", creatorversion=LMMS_VERSION)
    ET.SubElement(root, "head", _attributes(bpm=session["bpm"], timesig_numerator=4,
        timesig_denominator=4, mastervol=session["master_volume"], masterpitch=0))
    song = ET.SubElement(root, "song")
    container = ET.SubElement(song, "trackcontainer", type="song")
    for track in session["tracks"]:
        entry = ET.SubElement(container, "track", type="0", name=track["name"], muted="0", solo="0")
        settings = ET.SubElement(entry, "instrumenttrack", _attributes(vol=track["volume"], pan=track["pan"], basenote=57))
        _instrument(settings, track["instrument"])
        pattern = ET.SubElement(entry, "pattern", _attributes(type=1, name=track["name"], pos=0, muted=0, steps=16))
        for note in track["notes"]:
            volume = max(1, (note["velocity"] * 100 + 63) // 127)
            ET.SubElement(pattern, "note", _attributes(key=note["midi"] - 12,
                pos=note["tick"], len=note["duration"], vol=volume, pan=0))
    ET.indent(root, space="  ")
    header = f'<?xml version="1.0" encoding="UTF-8"?>\n{DOCTYPE}\n'.encode("utf-8")
    return header + ET.tostring(root, encoding="utf-8") + b"\n"


def _number(element, key, default=None):
    if element is None:
        return default
    child = element.find(key)
    raw = child.get("value") if child is not None else element.get(key)
    try:
        return int(raw) if raw is not None else default
    except ValueError:
        return default


def inspect_mmp(raw):
    """Read a non-executing, bounded summary; never dereference assets or plugins."""
    if len(raw) > MAX_BYTES:
        raise DawError("INVALID_PROJECT", "MMP exceeds the prototype size limit")
    try:
        text = raw.decode("utf-8-sig")
        declarations = re.findall(r"<!DOCTYPE[^>]*>", text, re.IGNORECASE)
        if (declarations and declarations != [DOCTYPE]) or "<!ENTITY" in text.upper():
            raise DawError("INVALID_PROJECT", "only LMMS's plain doctype is supported; no XML entities")
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError) as exc:
        raise DawError("INVALID_PROJECT", "not a valid UTF-8 LMMS project") from exc
    if (root.tag, root.get("type")) != ("lmms-project", "song"):
        raise DawError("INVALID_PROJECT", "expected an uncompressed .mmp song")
    if root.get("version") != MMP_VERSION or root.get("creatorversion") != LMMS_VERSION:
        raise DawError("UNSUPPORTED_VERSION", "only LMMS 1.2.2 projects with file format 1.0 are supported")
    head = root.find("head")
    container = root.find("song/trackcontainer")
    if head is None or container is None:
        raise DawError("INVALID_PROJECT", "the LMMS head or song track container is missing")
    meter = [_number(head, "timesig_numerator", 4), _number(head, "timesig_denominator", 4)]
    tracks, last = [], 0
    for track in container.findall("track"):
        instrument = track.find("instrumenttrack/instrument")
        patterns = track.findall("pattern")
        count = 0
        for pattern in patterns:
            notes = pattern.findall("note")
            count += sum(_number(n, "len", 0) > 0 for n in notes)
            end = max((_number(n, "pos", 0) + _number(n, "len", 0) for n in notes if _number(n, "len", 0) > 0), default=0)
            span = max(BAR_TICKS, ((end + BAR_TICKS - 1) // BAR_TICKS) * BAR_TICKS)
            last = max(last, _number(pattern, "pos", 0) + span)
        tracks.append({
            "name": track.get("name", "")[:48], "type": _number(track, "type"),
            "instrument": instrument.get("name", "")[:48] if instrument is not None else None,
            "patterns": len(patterns), "positive_notes": count,
        })
    supported = meter == [4, 4] and all(t["type"] == 0 for t in tracks)
    return {"lmms_version": LMMS_VERSION, "format_version": MMP_VERSION, "bpm": _number(head, "bpm"),
            "meter": meter, "bars": (last + BAR_TICKS - 1) // BAR_TICKS if supported else None,
            "track_count": len(tracks), "tracks": tracks}


def _safe_entry(path, directory=False):
    """Reject redirected entries inside the configured project root, including Windows junctions."""
    try:
        info = path.lstat()
    except FileNotFoundError as exc:
        raise DawError("PROJECT_NOT_FOUND", "the requested project or its saved data is missing") from exc
    if getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT or stat.S_ISLNK(info.st_mode):
        raise DawError("PATH_DENIED", "linked or redirected paths are not supported")
    valid = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    if not valid:
        raise DawError("PATH_DENIED", "expected an ordinary project directory or file")
    return info


def _read(path):
    if _safe_entry(path).st_size > MAX_BYTES:
        raise DawError("INVALID_PROJECT", "saved data exceeds the prototype size limit")
    with path.open("rb") as handle:
        raw = handle.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise DawError("INVALID_PROJECT", "saved data exceeds the prototype size limit")
    return raw


class ProjectStore:
    def __init__(self, root: Path):
        if not root.is_absolute() or "${" in str(root):
            raise DawError("INVALID_CONFIGURATION", "the host must provide an absolute project root")
        self.root = root.parent.resolve() / root.name

    def _check_root(self):
        # The configured parent is resolved once (e.g., a redirected AppData).
        # The project's own root and all entries inside it must not be redirected.
        _safe_entry(self.root, directory=True)

    def directory(self, project_id):
        if not isinstance(project_id, str) or not PROJECT_ID.fullmatch(project_id) or project_id in DEVICE_NAMES:
            _invalid("project_id", "use a nonreserved lowercase ASCII ID, not a path")
        return self.root / project_id

    def create(self, project_id, data):
        directory = self.directory(project_id)
        session = normalize_session(data)
        mmp = make_mmp(session)
        summary = inspect_mmp(mmp)
        self.root.mkdir(parents=True, exist_ok=True)
        self._check_root()
        try:
            directory.mkdir()
        except FileExistsError as exc:
            raise DawError("PROJECT_EXISTS", "this ID is already in use; choose a new one") from exc
        session_path, project_path = directory / "session.json", directory / f"{project_id}.mmp"
        payload = {"schema_version": 1, "session": session, "mmp_sha256": hashlib.sha256(mmp).hexdigest()}
        with session_path.open("xb") as handle:
            handle.write((json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))
        with project_path.open("xb") as handle:
            handle.write(mmp)
        return {"project_id": project_id, "project_path": str(project_path), "session_path": str(session_path),
                "title": session["title"], "summary": summary}

    def _project_paths(self, project_id):
        directory = self.directory(project_id)
        self._check_root()
        _safe_entry(directory, directory=True)
        return directory, directory / f"{project_id}.mmp"

    def inspect(self, project_id):
        _, path = self._project_paths(project_id)
        return {"project_id": project_id, "project_path": str(path), "summary": inspect_mmp(_read(path))}

    def verified_render_input(self, project_id):
        directory, path = self._project_paths(project_id)
        mmp = _read(path)
        try:
            payload = json.loads(_read(directory / "session.json").decode("utf-8"))
            if not isinstance(payload, dict) or payload.get("schema_version") != 1:
                raise ValueError("unknown session schema")
            session = normalize_session(payload.get("session"))
        except (UnicodeError, ValueError, RecursionError, DawError) as exc:
            raise DawError("INVALID_PROJECT", "the saved Session v1 cannot be read") from exc
        rendered = make_mmp(session)
        digest = hashlib.sha256(mmp).hexdigest()
        if payload.get("mmp_sha256") != digest or mmp != rendered:
            raise DawError("PROJECT_CHANGED", "render only unchanged generated projects; export edited projects in LMMS")
        # Invoke LMMS on these regenerated bytes, not on user-modifiable input.
        return directory, rendered, session
