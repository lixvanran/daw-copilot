import copy
import io
import json
import math
import os
import struct
import subprocess
import sys
import unittest
import wave
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

PLUGIN = Path(__file__).resolve().parents[1]
WORKSPACE = PLUGIN.parent
sys.path.insert(0, str(PLUGIN / "server"))
from bridge import Bridge, MAX_BYTES
from demo import arrangement
from lmms_project import (DawError, ProjectStore, inspect_mmp, make_mmp, normalize_session)
from lmms_render import RATE, _configured_exe, _trusted_exe, _wave_metrics, doctor, locate_lmms, render_wav


def sine(midi=69):
    return {"title": "单音参照", "bpm": 120, "bars": 1, "tracks": [
        {"name": "A4 & <测试>", "instrument": "sine", "notes": [
            {"tick": 0, "duration": 192, "midi": midi, "velocity": 110}
        ]}
    ]}


def write_pcm(path, seconds=1.0, amplitude=1200, hz=440):
    samples = [round(amplitude * math.sin(2 * math.pi * i * hz / RATE)) for i in range(round(seconds * RATE))]
    with wave.open(str(path), "wb") as out:
        out.setnchannels(2)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(b"".join(struct.pack("<hh", n, n) for n in samples))


class WorkspaceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(prefix="lmms-test-", dir=WORKSPACE)
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.store = ProjectStore(self.base / "编曲 输出")

    def expect(self, code, fn, *args, **kwargs):
        with self.assertRaises(DawError) as context:
            fn(*args, **kwargs)
        self.assertEqual(context.exception.code, code)


class ProjectTests(WorkspaceTest):
    def test_demo_four_tracks_and_eight_bars(self):
        result = self.store.create("night-pulse", arrangement())
        summary = result["summary"]
        self.assertEqual((summary["bpm"], summary["bars"], summary["meter"], summary["track_count"]), (128, 8, [4, 4], 4))
        self.assertEqual([t["positive_notes"] for t in summary["tracks"]], [24, 32, 24, 33])
        self.assertEqual(self.store.inspect("night-pulse")["summary"], summary)
        self.assertEqual(self.store.verified_render_input("night-pulse")[1], Path(result["project_path"]).read_bytes())

    def test_rock_demo_keeps_a_quiet_verse(self):
        result = self.store.create("slow-burn", arrangement("rock"))
        summary = result["summary"]
        self.assertEqual((summary["bpm"], summary["bars"], summary["track_count"]), (96, 16, 4))
        self.assertEqual([t["positive_notes"] for t in summary["tracks"]], [48, 48, 48, 49])
        notes = arrangement("rock")["tracks"][3]["notes"]
        self.assertEqual(min(n["tick"] for n in notes), 4 * 192, "the lead must stay out of the first four bars")
        with self.assertRaises(ValueError):
            arrangement("polka")

    def test_native_mmp_values_and_escaping(self):
        xml = make_mmp(normalize_session(sine()))
        root = ET.fromstring(xml)
        self.assertEqual((root.get("version"), root.get("creatorversion")), ("1.0", "1.2.2"))
        self.assertEqual(root.find("head").get("bpm"), "120")
        track = root.find("song/trackcontainer/track")
        self.assertEqual(track.get("type"), "0")
        self.assertEqual(track.get("name"), "A4 & <测试>")
        self.assertEqual(track.find("instrumenttrack").get("basenote"), "57")
        self.assertEqual(track.find("pattern").get("type"), "1")
        self.assertEqual(track.find("pattern/note").get("key"), "57")
        self.assertEqual(track.find("pattern/note").get("len"), "192")
        self.assertEqual(ET.fromstring(make_mmp(normalize_session(sine(60)))).find(".//note").get("key"), "48")

    def test_invalid_sessions(self):
        for field, value in (("bpm", True), ("bpm", 50), ("bars", 17), ("bars", 2), ("title", "\x00")):
            with self.subTest(field=field, value=value):
                data = sine()
                data[field] = value
                self.expect("INVALID_ARGUMENT", normalize_session, data)
        for note_field, value in (("midi", 0), ("tick", 1), ("duration", 0), ("velocity", 128)):
            with self.subTest(note_field=note_field, value=value):
                data = sine()
                data["tracks"][0]["notes"][0][note_field] = value
                self.expect("INVALID_ARGUMENT", normalize_session, data)
        data = sine()
        data["tracks"][0]["notes"].append(dict(tick=12, duration=2, midi=69, velocity=70))
        self.expect("INVALID_ARGUMENT", normalize_session, data)
        data = sine()
        data["tracks"][0]["instrument"] = "vestige"
        self.expect("INVALID_ARGUMENT", normalize_session, data)
        data = sine()
        data["tracks"][0]["file"] = "asset.wav"
        self.expect("INVALID_ARGUMENT", normalize_session, data)

    def test_projection_is_stable_for_note_order(self):
        data = arrangement()
        reordered = copy.deepcopy(data)
        for track in reordered["tracks"]:
            track["notes"].reverse()
        self.assertEqual(make_mmp(normalize_session(data)), make_mmp(normalize_session(reordered)))

    def test_no_overwrite_or_non_project_paths(self):
        result = self.store.create("one", sine())
        f = Path(result["project_path"])
        initial = f.read_bytes()
        self.expect("PROJECT_EXISTS", self.store.create, "one", arrangement())
        self.assertEqual(initial, f.read_bytes())
        self.expect("PROJECT_NOT_FOUND", self.store.inspect, "absent")
        for project_id in ("../outside", "x/y", "x\\y", "c:drive", "aux", "com1", "x.mmp", "UPPER"):
            self.expect("INVALID_ARGUMENT", self.store.create, project_id, sine())

    @unittest.skipUnless(sys.platform == "win32", "Windows junction test")
    def test_reject_redirected_project_root(self):
        external = self.base / "outside-project-root"
        external.mkdir()
        redirected = self.base / "redirected-root"
        result = subprocess.run(["cmd.exe", "/d", "/c", "mklink", "/J", str(redirected), str(external)],
                                capture_output=True, check=False)
        if result.returncode != 0:
            self.skipTest("cannot create a test junction")
        self.expect("PATH_DENIED", ProjectStore(redirected).create, "one", sine())
        self.assertEqual(list(external.iterdir()), [])

    def test_reject_linked_project_file(self):
        result = self.store.create("one", sine())
        original = Path(result["project_path"])
        alias = self.base / "project-copy.mmp"
        try:
            os.link(original, alias)
        except OSError as exc:
            self.skipTest(f"hard links not available: {exc}")
        self.expect("PATH_DENIED", self.store.inspect, "one")

    def test_modified_project_never_reaches_the_external_process(self):
        result = self.store.create("one", sine())
        path = Path(result["project_path"])
        path.write_bytes(path.read_bytes().replace(b'bpm="120"', b'bpm="123"'))
        self.assertEqual(self.store.inspect("one")["summary"]["bpm"], 123)
        with patch("lmms_render.doctor") as probe:
            self.expect("PROJECT_CHANGED", render_wav, self.store, "one")
            probe.assert_not_called()

    def test_reject_unexpected_xml_format(self):
        input_data = make_mmp(normalize_session(sine()))
        self.expect("UNSUPPORTED_VERSION", inspect_mmp, input_data.replace(b'creatorversion="1.2.2"', b'creatorversion="1.3.0"'))
        self.expect("INVALID_PROJECT", inspect_mmp, input_data.replace(b'<!DOCTYPE lmms-project>', b'<!DOCTYPE lmms-project SYSTEM "local.dtd">'))
        self.expect("INVALID_PROJECT", inspect_mmp, b"?" * (MAX_BYTES + 1))


class RenderTests(WorkspaceTest):
    def test_wav_metrics(self):
        wav = self.base / "probe.wav"
        write_pcm(wav)
        metrics = _wave_metrics(wav, 1)
        self.assertEqual((metrics["seconds"], metrics["channels"], metrics["pcm_bits"], metrics["sample_rate"]), (1, 2, 16, RATE))
        self.assertAlmostEqual(metrics["rms_dbfs"], -31.74, places=1)
        self.assertLess(metrics["sample_peak_dbfs"], 0)
        self.expect("WRONG_DURATION", _wave_metrics, wav, 2)
        write_pcm(wav, amplitude=0)
        self.expect("RENDER_SILENT", _wave_metrics, wav, 1)
        write_pcm(wav, amplitude=32767)
        self.expect("RENDER_CLIPPED", _wave_metrics, wav, 1)

    def test_version_must_match(self):
        with patch("lmms_render.locate_lmms", return_value=self.base / "lmms.exe"), patch("lmms_render._spawn", return_value=subprocess.CompletedProcess([], 0, b"LMMS 1.3.0\n", b"")):
            self.assertEqual(doctor()["code"], "UNSUPPORTED_VERSION")
        with patch("lmms_render.locate_lmms", side_effect=DawError("LMMS_NOT_FOUND", "not installed")):
            self.assertFalse(doctor()["render_ready"])

    def test_plugin_config_is_read_defensively(self):
        data = self.base / "data"
        data.mkdir()
        self.assertIsNone(_configured_exe(data))
        self.assertIsNone(_configured_exe(None))
        config = data / "config.json"
        config.write_text(json.dumps({"lmms": "C:/Program Files/LMMS/lmms.exe"}), encoding="utf-8")
        self.assertEqual(str(_configured_exe(data)), "C:\\Program Files\\LMMS\\lmms.exe")
        for payload in ('{"lmms": "relative/lmms.exe"}', '{"lmms": 5}', '[]', 'not json', '{"lmms": "' + "x" * 5000 + '"}', '{"lmms": ""}'):
            with self.subTest(payload=payload[:20]):
                config.write_text(payload, encoding="utf-8")
                self.assertIsNone(_configured_exe(data))

    def test_trusted_exe_rejects_anything_but_lmms_exe(self):
        self.assertIsNone(_trusted_exe(None))
        self.assertIsNone(_trusted_exe(Path("lmms.exe")))
        other = self.base / "other.exe"
        other.write_bytes(b"MZ")
        self.assertIsNone(_trusted_exe(other))
        real = self.base / "lmms.exe"
        real.write_bytes(b"MZ")
        self.assertEqual(_trusted_exe(real), real.resolve())

    @unittest.skipUnless(sys.platform == "win32", "Windows path resolution")
    def test_locate_prefers_plugin_config_over_standard_dirs(self):
        home = self.base / "lmms-home"
        home.mkdir()
        exe = home / "lmms.exe"
        exe.write_bytes(b"MZ")
        data = self.base / "data"
        data.mkdir()
        (data / "config.json").write_text(json.dumps({"lmms": str(exe)}), encoding="utf-8")
        blank = {"PATH": "", "ProgramW6432": "", "ProgramFiles": "", "ProgramFiles(x86)": "", "LOCALAPPDATA": ""}
        with patch.dict(os.environ, blank):
            os.environ.pop("DAW_COPILOT_LMMS", None)
            self.assertEqual(locate_lmms(None, data), exe.resolve())
            (data / "config.json").write_text(json.dumps({"lmms": "lmms.exe"}), encoding="utf-8")
            self.expect("LMMS_NOT_FOUND", locate_lmms, None, data)

    def test_lmms_command_and_publish_with_stub(self):
        self.store.create("one", sine())
        def fake_lmms(args, *, cwd, timeout, env):
            self.assertEqual(args[1:3], ["-c", "lmmsrc.xml"])
            config_path = cwd / args[2]
            self.assertTrue(config_path.is_file())
            self.assertIn(str(cwd).replace("\\", "/"), config_path.read_text(encoding="utf-8"))
            self.assertEqual(env["TEMP"], str(cwd))
            source = cwd / args[args.index("render") + 1]
            self.assertEqual(ET.parse(source).find(".//note").get("key"), "57")
            write_pcm(cwd / args[args.index("-o") + 1], seconds=4)
            return subprocess.CompletedProcess(args, 0, b"", b"")
        with patch("lmms_render.doctor", return_value={"render_ready": True, "executable": str(self.base / "lmms.exe")}), patch("lmms_render._spawn", side_effect=fake_lmms) as mocked:
            result = render_wav(self.store, "one")
            self.assertEqual(result["seconds"], 4)
            wav = Path(result["wav_path"])
            payload = wav.read_bytes()
            self.expect("OUTPUT_EXISTS", render_wav, self.store, "one")
            self.assertEqual(wav.read_bytes(), payload)
            self.assertEqual(mocked.call_count, 1)
            self.assertFalse(list(wav.parent.glob(".render-*")))

    @unittest.skipUnless(os.environ.get("DAW_REAL_LMMS"), "set DAW_REAL_LMMS to test the actual LMMS binary")
    def test_real_lmms_demo_and_a4_pitch(self):
        override = Path(os.environ["DAW_REAL_LMMS"])
        info = doctor(override)
        self.assertTrue(info["render_ready"], info)
        result = self.store.create("night-pulse", arrangement())
        self.assertEqual(result["summary"]["track_count"], 4)
        mix = render_wav(self.store, "night-pulse", override)
        self.assertAlmostEqual(mix["seconds"], 16.875, delta=0.20)
        self.store.create("slow-burn", arrangement("rock"))
        second_mix = render_wav(self.store, "slow-burn", override)
        self.assertAlmostEqual(second_mix["seconds"], 42.50, delta=0.20)
        self.store.create("pitch-probe", sine())
        w = render_wav(self.store, "pitch-probe", override)
        with wave.open(w["wav_path"], "rb") as wav:
            wav.setpos(RATE // 4)
            frames = wav.readframes(RATE)
        left = [sample[0] for sample in struct.iter_unpack("<hh", frames)]
        rate = sum(a <= 0 < b for a, b in zip(left, left[1:]))
        self.assertAlmostEqual(rate, 440, delta=2)
        self.assertEqual((w["sample_rate"], w["pcm_bits"], w["channels"]), (44100, 16, 2))
        print(json.dumps({"night_pulse": mix, "slow_burn": second_mix, "a4_hz": rate,
                          "executable_version": info["version"]}, ensure_ascii=True))


class ConnectorTests(WorkspaceTest):
    @staticmethod
    def req(n, method, **params):
        return {"jsonrpc": "2.0", "id": n, "method": method, "params": params}

    def test_real_process_initialize_list_create_and_read(self):
        messages = [self.req(1, "initialize", protocolVersion="2025-06-18", capabilities={}, clientInfo={"name":"test", "version":"1"}),
            {"jsonrpc":"2.0", "method":"notifications/initialized"}, self.req(2, "tools/list"),
            self.req(3, "tools/call", name="lmms_create_project", arguments={"project_id":"one", "session":sine()}),
            self.req(4, "tools/call", name="lmms_inspect_project", arguments={"project_id":"one"}),
            self.req(5, "tools/call", name="lmms_create_project", arguments={"project_id":"one", "session":sine()}),
            self.req(6, "tools/call", name="lmms_render_wav", arguments={"project_id":"one", "executable":"another.exe"}),
            self.req(7, "tools/call", name="lmms_capabilities", arguments=[]),
            self.req(8, "tools/call", name="lmms_capabilities", arguments=None),
        ]
        launch = json.loads((PLUGIN / "mcp.json").read_text(encoding="utf-8"))["mcpServers"]["daw-bridge"]
        args = [item.replace("${PLUGIN_ROOT}", str(PLUGIN)).replace("${PLUGIN_DATA}", str(self.base)) for item in launch["args"]]
        stream = "\n".join(json.dumps(message, ensure_ascii=False) for message in messages) + "\n"
        output = subprocess.run([sys.executable, *args], input=stream.encode("utf-8"), cwd=self.base, capture_output=True, timeout=10, check=True)
        self.assertFalse(output.stderr)
        response = {value["id"]: value for value in map(json.loads, output.stdout.splitlines())}
        self.assertEqual(set(response), {1, 2, 3, 4, 5, 6, 7, 8})
        self.assertEqual(json.loads(response[7]["result"]["content"][0]["text"])["code"], "INVALID_ARGUMENT")
        self.assertFalse(response[8]["result"]["isError"])
        self.assertEqual(response[1]["result"]["protocolVersion"], "2025-06-18")
        self.assertEqual(len(response[2]["result"]["tools"]), 5)
        for number in (3, 4):
            self.assertFalse(response[number]["result"]["isError"])
            summary = json.loads(response[number]["result"]["content"][0]["text"])["summary"]
            self.assertEqual(summary["tracks"][0]["name"], "A4 & <测试>")
            self.assertEqual((summary["bars"], summary["bpm"]), (1, 120))
        self.assertEqual(json.loads(response[5]["result"]["content"][0]["text"])["code"], "PROJECT_EXISTS")
        self.assertEqual(json.loads(response[6]["result"]["content"][0]["text"])["code"], "INVALID_ARGUMENT")
        self.assertTrue((self.base / "projects" / "one" / "one.mmp").is_file())

    def test_malformed_frames_and_version_negotiation(self):
        bridge = Bridge(self.store)
        response = bridge.dispatch(self.req(1, "tools/list"))
        self.assertEqual(response["error"]["code"], -32002)
        source = io.BytesIO(b"?\n" + (b"a" * (MAX_BYTES + 1)) + b"\n" + json.dumps(self.req(2, "ping")).encode() + b"\n")
        dest = io.BytesIO()
        bridge.serve(source, dest)
        raw = list(map(json.loads, dest.getvalue().splitlines()))
        self.assertEqual([item["error"]["code"] for item in raw[:2]], [-32700, -32700])
        self.assertEqual(raw[2]["result"], {})
        response = bridge.dispatch(self.req(3, "initialize", protocolVersion="unsupported", capabilities={}, clientInfo={}))
        self.assertEqual(response["result"]["protocolVersion"], "2026-07-28")
        self.assertIsNone(bridge.dispatch({"jsonrpc": "2.0", "id": 9, "result": {}}))
        self.assertIsNone(bridge.dispatch({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {}}))


if __name__ == "__main__":
    unittest.main()
