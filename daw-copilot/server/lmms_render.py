"""Invoke the supported LMMS CLI on a freshly generated, local project."""

from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import wave
import xml.etree.ElementTree as ET
from array import array
from pathlib import Path
from tempfile import TemporaryDirectory

from lmms_project import DawError, LMMS_VERSION, _safe_entry

RATE = 44100
MIN_RMS = -50.0
RENDER_TIMEOUT = 120
VERSION_LINE = re.compile(r"^LMMS ([0-9][^\r\n ]*)\r?$", re.MULTILINE)


def _file_version(path):
    """Read the Win32 version resource, so a GUI-subsystem binary needs no console output."""
    if sys.platform != "win32":
        return None
    try:
        import ctypes
        from ctypes import wintypes

        api = ctypes.WinDLL("version")
        api.GetFileVersionInfoSizeW.argtypes = (wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD))
        api.GetFileVersionInfoSizeW.restype = wintypes.DWORD
        api.GetFileVersionInfoW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p)
        api.GetFileVersionInfoW.restype = wintypes.BOOL
        api.VerQueryValueW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT))
        api.VerQueryValueW.restype = wintypes.BOOL
        ignored = wintypes.DWORD()
        size = api.GetFileVersionInfoSizeW(str(path), ctypes.byref(ignored))
        if not size:
            return None
        buffer = ctypes.create_string_buffer(size)
        if not api.GetFileVersionInfoW(str(path), 0, size, buffer):
            return None
        pointer = ctypes.c_void_p()
        length = wintypes.UINT()
        if not api.VerQueryValueW(buffer, "\\", ctypes.byref(pointer), ctypes.byref(length)):
            return None
        if not pointer.value or length.value < ctypes.sizeof(wintypes.DWORD) * 4:
            return None
        numbers = ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD * 4)).contents
        if numbers[0] != 0xFEEF04BD:
            return None
        return f"{numbers[2] >> 16}.{numbers[2] & 0xFFFF}.{numbers[3] >> 16}.{numbers[3] & 0xFFFF}"
    except (AttributeError, OSError, ValueError):
        return None


def _trusted_exe(candidate):
    """Accept only an absolute path to an existing file literally named lmms.exe."""
    if candidate is None:
        return None
    try:
        if not candidate.is_absolute() or candidate.name.lower() != "lmms.exe" or not candidate.is_file():
            return None
        return candidate.resolve(strict=True)
    except OSError:
        return None


def _configured_exe(data_dir):
    """Read {"lmms": "<absolute path>"} from the plugin's own data directory."""
    if data_dir is None:
        return None
    try:
        raw = (Path(data_dir) / "config.json").read_bytes()
        if len(raw) > 4096:
            return None
        data = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, ValueError):
        return None
    value = data.get("lmms") if isinstance(data, dict) else None
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        path = Path(value.strip())
    except (OSError, ValueError):
        return None
    return path if path.is_absolute() else None


def locate_lmms(override: Path | None, data_dir=None):
    """Resolve lmms.exe: explicit flag, then env, plugin config, PATH, then standard install dirs."""
    if sys.platform != "win32":
        raise DawError("UNSUPPORTED_PLATFORM", "this prototype only enables LMMS rendering on Windows")
    if override is not None:
        exe = _trusted_exe(override)
        if exe is None:
            raise DawError("INVALID_CONFIGURATION", "--lmms must be the absolute path to a trusted lmms.exe")
        return exe
    candidates = []
    configured = os.environ.get("DAW_COPILOT_LMMS", "").strip()
    if configured:
        candidates.append(Path(configured))
    candidates.append(_configured_exe(data_dir))
    for folder in os.environ.get("PATH", "").split(os.pathsep):
        if folder:
            candidates.append(Path(folder) / "lmms.exe")
    for variable in ("ProgramW6432", "ProgramFiles", "ProgramFiles(x86)"):
        base = os.environ.get(variable)
        if base and Path(base).is_absolute():
            candidates.append(Path(base) / "LMMS" / "lmms.exe")
    local = os.environ.get("LOCALAPPDATA")
    if local and Path(local).is_absolute():
        candidates.append(Path(local) / "Programs" / "LMMS" / "lmms.exe")
    for candidate in candidates:
        exe = _trusted_exe(candidate)
        if exe is not None:
            return exe
    raise DawError("LMMS_NOT_FOUND", "install official LMMS 1.2.2, put lmms.exe on PATH, "
                   "or set {\"lmms\": \"<absolute path>\"} in the plugin data config.json")


def _spawn(command, *, timeout, cwd=None, env=None):
    try:
        return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            cwd=cwd, env=env, timeout=timeout, shell=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False)
    except subprocess.TimeoutExpired as exc:
        raise DawError("LMMS_TIMEOUT", f"LMMS did not finish within {timeout} seconds") from exc
    except OSError as exc:
        raise DawError("LMMS_START_FAILED", "the LMMS executable could not start") from exc


def _env(scratch=None):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("LMMS_", "QT_PLUGIN", "QT_QPA"))}
    if scratch is not None:
        env.update({"TEMP": str(scratch), "TMP": str(scratch), "TMPDIR": str(scratch)})
    return env


def doctor(override=None, data_dir=None):
    try:
        exe = locate_lmms(override, data_dir)
        process = _spawn([str(exe), "--version"], timeout=8, cwd=exe.parent, env=_env())
        if process.returncode != 0:
            raise DawError("LMMS_START_FAILED", f"LMMS version check exited with code {process.returncode}")
        reported = VERSION_LINE.search(process.stdout.decode("utf-8", errors="replace"))
        version = reported[1] if reported else None
        if version is None:
            resource = _file_version(exe)
            if resource:
                version = ".".join(resource.split(".")[:3])
        if version is None:
            raise DawError("LMMS_START_FAILED", "LMMS started but reported no readable version")
        if version.split(".")[:3] != LMMS_VERSION.split("."):
            return {"render_ready": False, "code": "UNSUPPORTED_VERSION", "detected_version": version,
                    "required_version": LMMS_VERSION, "message": "exactly LMMS 1.2.2 is supported for this prototype"}
        return {"render_ready": True, "executable": str(exe), "version": LMMS_VERSION}
    except DawError as exc:
        return {"render_ready": False, "code": exc.code, "required_version": LMMS_VERSION, "message": str(exc)}


def _wave_metrics(path, expected_seconds):
    try:
        _safe_entry(path)
        with wave.open(str(path), "rb") as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate(), audio.getcomptype()) != (2, 2, RATE, "NONE"):
                raise DawError("INVALID_WAV", "expected stereo 16-bit PCM at 44.1 kHz")
            frames = audio.getnframes()
            seconds = frames / RATE
            if frames <= 0 or abs(seconds - expected_seconds) > 0.20:
                raise DawError("WRONG_DURATION", f"expected {expected_seconds:.2f}s (including LMMS's tail bar), got {seconds:.2f}s")
            peak, energy, samples = 0, 0, 0
            for first_frame in range(0, frames, 8192):
                size = min(8192, frames - first_frame)
                data = audio.readframes(size)
                if len(data) != size * 4:
                    raise DawError("INVALID_WAV", "the WAV is truncated")
                values = array("h", data)
                if sys.byteorder != "little":
                    values.byteswap()
                peak = max(peak, max(abs(min(values)), max(values)))
                energy += sum(value * value for value in values)
                samples += len(values)
    except (OSError, wave.Error, EOFError) as exc:
        raise DawError("INVALID_WAV", "LMMS did not write a readable PCM WAV") from exc
    rms = 10 * math.log10(energy / (samples * 32768**2)) if energy else None
    if rms is None or rms < MIN_RMS:
        raise DawError("RENDER_SILENT", "the rendered mix is silent or below -50 dBFS RMS")
    if peak >= 32767:
        raise DawError("RENDER_CLIPPED", "the rendered mix reached a full-scale sample; reduce gain in a new revision")
    return {"seconds": round(seconds, 3), "expected_seconds": round(expected_seconds, 3),
            "sample_rate": RATE, "channels": 2, "pcm_bits": 16,
            "rms_dbfs": round(rms, 2), "sample_peak_dbfs": round(20 * math.log10(peak / 32768), 2)}


def _config(scratch):
    config_dir = scratch / "lmms-data"
    config_dir.mkdir()
    paths = {"workingdir": config_dir.as_posix() + "/"}
    for attr, name in (("vstdir", "vst"), ("gigdir", "gig"), ("sf2dir", "sf2"), ("laddir", "ladspa"), ("stkdir", "stk")):
        directory = config_dir / name
        directory.mkdir()
        paths[attr] = directory.as_posix() + "/"
    root = ET.Element("lmms", version=LMMS_VERSION)
    ET.SubElement(root, "paths", paths)
    path = scratch / "lmmsrc.xml"
    ET.ElementTree(root).write(path, encoding="utf-8", xml_declaration=True)
    return path


def render_wav(store, project_id, override=None):
    directory, mmp, session = store.verified_render_input(project_id)
    target = directory / f"{project_id}.wav"
    if os.path.lexists(target):
        raise DawError("OUTPUT_EXISTS", "this WAV already exists; create a new project ID for another revision")
    info = doctor(override, store.root.parent)
    if not info["render_ready"]:
        raise DawError(info["code"], info["message"])
    exe = Path(info["executable"])
    with TemporaryDirectory(prefix=".render-", dir=directory) as scratch_name:
        scratch = Path(scratch_name)
        config = _config(scratch)
        source, wav = scratch / "song.mmp", scratch / "mix.wav"
        source.write_bytes(mmp)
        # ASCII filenames relative to the isolated working directory keep Windows argv portable.
        result = _spawn([str(exe), "-c", config.name, "render", source.name, "-o", wav.name,
            "-f", "wav", "-s", str(RATE), "-x", "1"], timeout=RENDER_TIMEOUT, cwd=scratch, env=_env(scratch))
        if result.returncode != 0 or not wav.is_file():
            raise DawError("RENDER_FAILED", f"LMMS did not export a WAV (exit code {result.returncode})")
        metrics = _wave_metrics(wav, 240 * (session["bars"] + 1) / session["bpm"])
        try:
            if sys.platform == "win32":
                # On Windows rename fails when the destination already exists.
                wav.rename(target)
            else:
                os.link(wav, target)
        except FileExistsError as exc:
            raise DawError("OUTPUT_EXISTS", "refusing to overwrite an existing WAV") from exc
        except OSError as exc:
            raise DawError("FILE_ERROR", "validated WAV could not be published") from exc
    return {"project_id": project_id, "wav_path": str(target), "renderer": f"LMMS {LMMS_VERSION}", **metrics}
