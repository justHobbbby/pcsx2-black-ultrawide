#!/usr/bin/env python3
"""L06 tests: detect/apply orchestration, catalog and safety gates."""

from __future__ import annotations

import os
import shutil
import struct
import sys
import tempfile
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
COMMON_DIR = os.path.dirname(TESTS_DIR)
for path in (TESTS_DIR, COMMON_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

import appcore  # noqa: E402
import fake_pine_server  # noqa: E402
import fovtool  # noqa: E402
import gameprofile  # noqa: E402
import keeper  # noqa: E402
import pcsx2_locator  # noqa: E402

PROFILE = gameprofile.PROFILE
PLAYER = 0x00123400
CAM0 = PROFILE.camera_bases[0]
HIP = PLAYER + PROFILE.hip_off
ALT = PLAYER + PROFILE.alt_off
AIM = PLAYER + PROFILE.aim_off

TESTDATA = os.path.join(TESTS_DIR, "testdata")
GOLDEN_A = os.path.join(TESTDATA, "golden_A_3440x1440.pnach")


def poke32(server, address, value):
    offset = address & 0x1FFFFFFF
    server.mem[offset:offset + 4] = struct.pack("<I", value & 0xFFFFFFFF)


def poke8(server, address, value):
    offset = address & 0x1FFFFFFF
    server.mem[offset] = value & 0xFF


def poke_f32(server, address, value):
    poke32(server, address, struct.unpack("<I", struct.pack("<f", value))[0])


def seed(server, player=PLAYER, hip=70.0, aim=0, chain=True):
    poke32(server, PROFILE.player_global, player)
    poke8(server, player + PROFILE.aim_off, aim)
    poke_f32(server, player + PROFILE.hip_off, hip)
    poke_f32(server, player + PROFILE.alt_off, hip)
    if chain:
        poke32(server, CAM0 + PROFILE.owner_camera_offset, player + PROFILE.hip_off)
        poke32(server, player + PROFILE.hip_off + PROFILE.owner_backptr_offset, CAM0)
    bridge = fovtool.fov_bridge_words()
    poke32(server, fovtool.FOV_INIT_ADDR, bridge["lui_at"])
    poke32(server, fovtool.FOV_INIT_ADDR + 4, bridge["load_f0"])
    poke32(server, fovtool.FOV_ADS_ADDR, bridge["lui_at"])
    poke32(server, fovtool.FOV_ADS_ADDR + 4, bridge["load_f12"])


class AppcoreBase(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="appcore-")
        self.patches = os.path.join(self.tmpdir, "patches")
        os.makedirs(self.patches)
        self.server = None
        self.settings = pcsx2_locator.PineSettings(
            True, 28011, "/fake/PCSX2.ini", self.patches, "native"
        )
        self.processes = [
            pcsx2_locator.Pcsx2Process(1234, "pcsx2-qt", "/usr/bin/pcsx2-qt",
                                       "/run/user/1000", False)
        ]
        self._patches = [
            mock.patch.object(appcore, "_read_settings",
                              side_effect=lambda: self.settings),
            mock.patch.object(appcore, "_list_processes",
                              side_effect=lambda: self.processes),
            mock.patch.object(pcsx2_locator, "patches_candidates",
                              return_value=[self.patches]),
        ]
        for patcher in self._patches:
            patcher.start()

    def tearDown(self):
        if self.server is not None:
            self.server.stop()
            self.server = None
        for patcher in reversed(self._patches):
            patcher.stop()
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def start_server(self, **kwargs):
        args = dict(state=0)
        args.update(kwargs)
        self.server = fake_pine_server.FakePineServer(
            path=os.path.join(self.tmpdir, "pcsx2.sock"), **args
        ).start()
        seed(self.server)
        return self.server

    def config(self, **overrides):
        cfg = dict(
            patches_dir=self.patches,
            width=3440,
            height=1440,
            variant="A",
            live_enabled=True,
            write_alt=True,
            keepalive_hz=0,
            timeout_ms=1200,
            socket=(self.server.path if self.server is not None
                    else os.path.join(self.tmpdir, "absent.sock")),
        )
        cfg.update(overrides)
        return cfg

    def deployed(self):
        return os.path.join(self.patches, fovtool.PNACH_NAME)

    def deploy_golden(self, name="golden_A_3440x1440.pnach"):
        shutil.copy(os.path.join(TESTDATA, name), self.deployed())


class ApplyLiveTests(AppcoreBase):
    def test_apply_live(self):
        server = self.start_server()
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_LIVE")
        self.assertEqual(result.mode, "live+pnach")
        self.assertFalse(result.requires_restart)
        self.assertEqual(result.title, "Applied live and updated the patch file.")
        self.assertAlmostEqual(result.used_v, 59.8404, places=3)

        self.assertTrue(os.path.isfile(self.deployed()))
        fov = fovtool.read_pnach_fov(self.deployed())
        self.assertEqual(fov.pnach_word, 0x3C014296)

        addresses = {address for address, _data in server.writes}
        self.assertIn(fovtool.FOV_LITERAL_ADDR, addresses)
        self.assertIn(HIP, addresses)
        self.assertIn(ALT, addresses)
        bits = struct.unpack("<I", struct.pack("<f", 75.0))[0]
        self.assertEqual(server.mem[HIP:HIP + 4], struct.pack("<I", bits))

    def test_apply_live_paused(self):
        server = self.start_server(state=1)
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_LIVE_PAUSED")
        self.assertIn("paused", result.detail)
        self.assertTrue(server.writes)

    def test_apply_wrong_crc_no_writes(self):
        server = self.start_server(uuid="DEADBEEF")
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_PNACH_WRONG_GAME")
        self.assertEqual(server.writes, [])
        self.assertEqual(result.mode, "pnach-only")
        self.assertIn("DEADBEEF", result.detail)
        self.assertTrue(os.path.isfile(self.deployed()))

    def test_apply_aiming_skips_writes(self):
        self.start_server()
        seed(self.server, aim=1)
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_PNACH_AIMING")
        self.assertEqual(self.server.writes, [])
        self.assertTrue(os.path.isfile(self.deployed()))

    def test_apply_bad_pointer_skips_writes(self):
        self.start_server()
        seed(self.server, player=0, chain=False)
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_PNACH_BAD_POINTER")
        self.assertEqual(self.server.writes, [])

    def test_apply_partial_readback(self):
        server = self.start_server(ignore_writes=True)
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "PARTIAL_LIVE_FAILED")
        self.assertEqual(result.mode, "partial")
        self.assertTrue(result.requires_restart)
        self.assertTrue(server.writes)
        self.assertIn("read back", result.detail)
        self.assertTrue(os.path.isfile(self.deployed()))

    def test_apply_group_rename(self):
        self.start_server()
        self.deploy_golden("golden_A_3440x1440.pnach")
        result = appcore.apply(
            appcore.ApplyRequest(55.41, variant="community"), self.config()
        )
        self.assertEqual(result.code, "OK_LIVE")
        self.assertTrue(result.group_renamed)
        with open(self.deployed(), encoding="utf-8") as handle:
            self.assertIn("[21:9 community-style 3440x1440]", handle.read())


class PnachOnlyTests(AppcoreBase):
    def test_pine_off(self):
        self.settings = pcsx2_locator.PineSettings(
            False, 28011, "/fake/PCSX2.ini", self.patches, "native"
        )
        self.processes = []
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_PNACH_PINE_OFF")
        self.assertEqual(result.title, "Updated the patch file only.")
        self.assertIn("Enable PINE", result.detail)
        self.assertTrue(os.path.isfile(self.deployed()))

    def test_not_listening(self):
        self.settings = pcsx2_locator.PineSettings(
            True, 28011, "/fake/PCSX2.ini", self.patches, "native"
        )
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_PNACH_NOT_LISTENING")
        self.assertTrue(os.path.isfile(self.deployed()))

    def test_no_pcsx2(self):
        self.settings = pcsx2_locator.PineSettings(
            False, 28011, None, self.patches, "none"
        )
        self.processes = []
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_PNACH_NO_PCSX2")
        self.assertIn("PCSX2 is not running", result.detail)

    def test_no_vm(self):
        server = self.start_server(state=2)
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_PNACH_NO_VM")
        self.assertEqual(server.writes, [])

    def test_live_disabled_by_config(self):
        self.start_server()
        cfg = self.config(live_enabled=False)
        result = appcore.apply(appcore.ApplyRequest(60.0), cfg)
        self.assertEqual(result.code, "OK_PNACH_UNKNOWN")
        self.assertIn("disabled", result.detail)

    def test_live_disabled_by_request(self):
        server = self.start_server()
        result = appcore.apply(
            appcore.ApplyRequest(60.0, allow_live=False), self.config()
        )
        self.assertEqual(result.code, "OK_PNACH_UNKNOWN")
        self.assertEqual(server.writes, [])


class SocketFirstTests(AppcoreBase):
    def test_detect_socket_first_beats_ini_false(self):
        self.start_server()
        self.settings = pcsx2_locator.PineSettings(
            False, 28011, "/fake/PCSX2.ini", self.patches, "native"
        )
        info = appcore.detect(self.config())
        self.assertEqual(info.pine_state, "RUNNING")
        self.assertTrue(info.live_capable)
        self.assertIn("socket-first", " ".join(info.notes))

    def test_apply_socket_first_beats_ini_false(self):
        server = self.start_server()
        self.settings = pcsx2_locator.PineSettings(
            False, 28011, "/fake/PCSX2.ini", self.patches, "native"
        )
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_LIVE")
        self.assertTrue(server.writes)


class SafetyTests(AppcoreBase):
    def test_bad_fov(self):
        server = self.start_server()
        result = appcore.apply(appcore.ApplyRequest(10.0), self.config())
        self.assertEqual(result.code, "ERR_BAD_FOV")
        self.assertIn("between", result.detail)
        self.assertEqual(server.writes, [])
        self.assertFalse(os.path.exists(self.deployed()))

    def test_foreign_file_refused(self):
        server = self.start_server()
        foreign = "gametitle=Some Other Game\n[Widescreen]\npatch=1,EE,00000000,word,00000000\n"
        with open(self.deployed(), "w", encoding="utf-8") as handle:
            handle.write(foreign)
        with open(self.deployed(), "rb") as handle:
            before = handle.read()
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "ERR_FOREIGN_FILE")
        self.assertEqual(server.writes, [])
        with open(self.deployed(), "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_rebuild_overwrites_foreign_with_backup(self):
        server = self.start_server()
        foreign = "gametitle=Some Other Game\n[Widescreen]\n"
        with open(self.deployed(), "w", encoding="utf-8") as handle:
            handle.write(foreign)
        result = appcore.apply(
            appcore.ApplyRequest(60.0, rebuild=True), self.config()
        )
        self.assertEqual(result.code, "OK_LIVE")
        self.assertTrue(server.writes)
        self.assertTrue(os.path.isfile(self.deployed() + ".bak"))
        with open(self.deployed(), encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn(fovtool.PROJECT_MARKER, text)
        self.assertIn("patch=0,EE,0010FD4C,word,3C010039", text)
        self.assertIn("patch=0,EE,00396F48,word,42960000", text)

    def test_project_file_without_group(self):
        server = self.start_server()
        text = (
            f"gametitle={fovtool.PROJECT_MARKER}\n"
            "[Something Else]\n"
            "patch=1,EE,00000000,word,00000001\n"
        )
        with open(self.deployed(), "w", encoding="utf-8") as handle:
            handle.write(text)
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "ERR_NO_GROUP")
        self.assertEqual(server.writes, [])

    def test_pnach_write_failure_no_memory_writes(self):
        server = self.start_server()
        os.chmod(self.patches, 0o500)
        try:
            result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        finally:
            os.chmod(self.patches, 0o700)
        self.assertEqual(result.code, "ERR_PNACH_WRITE")
        self.assertEqual(server.writes, [])

    def test_no_patches_dir(self):
        self.start_server()
        self.settings = pcsx2_locator.PineSettings(
            True, 28011, None, None, "none"
        )
        with mock.patch.object(appcore, "_first_patches_dir", return_value=None):
            result = appcore.apply(
                appcore.ApplyRequest(60.0), self.config(patches_dir=None)
            )
        self.assertEqual(result.code, "ERR_NO_PATCHES_DIR")

    def test_pnach_written_before_memory(self):
        # A live apply leaves the pnach word updated and a backup.
        server = self.start_server()
        self.deploy_golden()
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(result.code, "OK_LIVE")
        fov = fovtool.read_pnach_fov(self.deployed())
        self.assertEqual(fov.pnach_word, 0x3C014296)
        self.assertTrue(os.path.isfile(self.deployed() + ".bak"))
        self.assertTrue(server.writes)


class DetectTests(AppcoreBase):
    def test_detect_keeper_active(self):
        with mock.patch.object(keeper, "keeper_peek", return_value=4242):
            info = appcore.detect(self.config())
        self.assertEqual(info.pine_state, "KEEPER")
        self.assertTrue(info.live_capable)
        self.assertIn("keeper active", appcore.badge_text(info))

    def test_detect_pine_off(self):
        self.settings = pcsx2_locator.PineSettings(
            False, 28011, "/fake/PCSX2.ini", self.patches, "native"
        )
        self.processes = []
        info = appcore.detect(self.config())
        self.assertEqual(info.pine_state, "PINE_OFF")
        self.assertFalse(info.live_capable)

    def test_detect_not_listening(self):
        self.settings = pcsx2_locator.PineSettings(
            True, 28011, "/fake/PCSX2.ini", self.patches, "native"
        )
        info = appcore.detect(self.config())
        self.assertEqual(info.pine_state, "NOT_LISTENING")
        self.assertEqual(appcore.badge_text(info),
                         "Live: PINE enabled, not listening \u2014 restart PCSX2")

    def test_detect_no_pcsx2(self):
        self.settings = pcsx2_locator.PineSettings(
            False, 28011, None, self.patches, "none"
        )
        self.processes = []
        info = appcore.detect(self.config())
        self.assertEqual(info.pine_state, "NO_PCSX2")

    def test_detect_running_reads_live_base(self):
        self.start_server()
        self.deploy_golden()
        info = appcore.detect(self.config())
        self.assertEqual(info.pine_state, "RUNNING")
        self.assertAlmostEqual(info.live_base, 70.0, places=4)
        self.assertIsNotNone(info.live_v)
        self.assertFalse(info.aiming)
        self.assertIn("Live: ready", appcore.badge_text(info))

    def test_detect_wrong_game(self):
        self.start_server(uuid="DEADBEEF")
        info = appcore.detect(self.config())
        self.assertEqual(info.pine_state, "WRONG_GAME")
        self.assertEqual(info.crc, "DEADBEEF")
        self.assertIn("wrong game", appcore.badge_text(info))

    def test_detect_never_raises(self):
        info = appcore.detect(self.config())
        self.assertIn(info.pine_state,
                      ("NO_PCSX2", "PINE_OFF", "NOT_LISTENING", "PROTOCOL"))


class CatalogTests(AppcoreBase):
    def test_pine_off_detail_exact(self):
        self.settings = pcsx2_locator.PineSettings(
            False, 28011, "/fake/PCSX2.ini", self.patches, "native"
        )
        self.processes = []
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(
            result.detail,
            "PINE is disabled, so FOV cannot be changed while playing. Enable "
            "it in PCSX2: Settings \u2192 Advanced \u2192 Enable PINE, then fully "
            "restart PCSX2.",
        )

    def test_no_pcsx2_detail_exact(self):
        self.settings = pcsx2_locator.PineSettings(
            False, 28011, None, self.patches, "none"
        )
        self.processes = []
        result = appcore.apply(appcore.ApplyRequest(60.0), self.config())
        self.assertEqual(
            result.detail,
            "PCSX2 is not running. The FOV applies the next time the game starts.",
        )

    def test_bad_fov_detail_exact(self):
        self.start_server()
        result = appcore.apply(appcore.ApplyRequest(200.0), self.config())
        self.assertEqual(result.title, "Invalid FOV.")
        self.assertEqual(
            result.detail,
            "Enter a vertical FOV between 30 and 100 degrees.",
        )


class FovOnlyTests(AppcoreBase):
    """`fov_only=True` edits only FOV lines/comment; data words stay intact."""

    DATA_ADDRS = ("204CA554", "204CA5F0", "204CA5F4", "204CA694", "205BC390")

    def read_text(self):
        with open(self.deployed(), "r", encoding="utf-8-sig") as handle:
            return handle.read()

    def data_lines(self, text):
        return [
            line for line in text.splitlines()
            if any(addr in line for addr in self.DATA_ADDRS)
            and line.startswith("patch=")
        ]

    def group_header(self, text):
        for line in text.splitlines():
            stripped = line.strip()
            if stripped.startswith("[Ultrawide 21:9") or \
                    stripped.startswith("[21:9 community-style"):
                return stripped
        return None

    def fov_lines(self, text):
        return [
            line for line in text.splitlines()
            if (
                "0010FD4C" in line
                or "00158040" in line
                or f"{fovtool.FOV_LITERAL_ADDR:08X}" in line
            )
            and line.startswith("patch=")
        ]

    def vcomment(self, text):
        for line in text.splitlines():
            if line.startswith("comment=Vertical FOV"):
                return line
        return None

    def assert_fov_only_edit(self, golden, expected_variant):
        self.deploy_golden(golden)
        before = self.read_text()
        before_data = self.data_lines(before)
        before_header = self.group_header(before)
        before_fov = self.fov_lines(before)
        before_comment = self.vcomment(before)
        self.assertTrue(before_data)
        self.assertTrue(before_header)
        self.assertTrue(before_comment)

        result = appcore.apply(
            appcore.ApplyRequest(
                60.0,
                variant="community",
                resolution=(2560, 1080),
                rebuild=True,
                fov_only=True,
                allow_live=False,
            ),
            self.config(),
        )
        self.assertFalse(result.code.startswith("ERR_"), result.code)

        after = self.read_text()
        self.assertEqual(self.data_lines(after), before_data)
        self.assertEqual(self.group_header(after), before_header)
        self.assertNotEqual(self.fov_lines(after), before_fov)
        self.assertNotEqual(self.vcomment(after), before_comment)
        self.assertIsNotNone(self.vcomment(after))
        self.assertEqual(
            fovtool.detect_variant(after), expected_variant
        )

    def test_a_stays_a(self):
        self.assert_fov_only_edit("golden_A_3440x1440.pnach", "A")

    def test_community_stays_community(self):
        self.assert_fov_only_edit("golden_COMMUNITY_3440x1440.pnach", "community")

    def test_missing_returns_err_no_patch_without_creating(self):
        result = appcore.apply(
            appcore.ApplyRequest(60.0, fov_only=True, allow_live=False),
            self.config(),
        )
        self.assertEqual(result.code, "ERR_NO_PATCH")
        self.assertFalse(os.path.exists(self.deployed()))

    def test_foreign_returns_err_and_keeps_bytes(self):
        with open(self.deployed(), "w", encoding="utf-8") as handle:
            handle.write("gametitle=Some other game\n[Whatever]\n")
        before = self.read_text()
        result = appcore.apply(
            appcore.ApplyRequest(60.0, fov_only=True, allow_live=False),
            self.config(),
        )
        self.assertEqual(result.code, "ERR_FOREIGN_FILE")
        self.assertEqual(self.read_text(), before)

    def test_no_group_returns_err_and_keeps_bytes(self):
        self.deploy_golden("golden_A_3440x1440.pnach")
        before = self.read_text()
        before = before.replace("[Ultrawide 21:9 3440x1440]\n", "", 1)
        with open(self.deployed(), "w", encoding="utf-8") as handle:
            handle.write(before)
        result = appcore.apply(
            appcore.ApplyRequest(60.0, fov_only=True, allow_live=False),
            self.config(),
        )
        self.assertEqual(result.code, "ERR_NO_GROUP")
        self.assertEqual(self.read_text(), before)

    def test_default_request_is_not_fov_only(self):
        req = appcore.ApplyRequest(60.0)
        self.assertFalse(req.fov_only)


class KeeperTests(AppcoreBase):
    class _ApplyClient:
        """Fake PINE client for the apply/killer integration path."""

        path = "/tmp/pcsx2.sock"
        host = "127.0.0.1"
        port = None
        slot = 28011
        timeout = 1.2
        transport = "unix"

        def __init__(self, mem):
            self.mem = mem

        def read8(self, address):
            address = gameprofile.normalize_mirror(address) & 0xFFFFFFFF
            return self.mem.get(address, 0) & 0xFF

        def read32(self, address):
            address = gameprofile.normalize_mirror(address) & 0xFFFFFFFF
            return self.mem.get(address, 0) & 0xFFFFFFFF

        def write_many32(self, writes):
            for address, value in writes:
                address = gameprofile.normalize_mirror(address) & 0xFFFFFFFF
                self.mem[address] = value & 0xFFFFFFFF

        def read_many32(self, addresses):
            return [self.read32(address) for address in addresses]

        def with_deadline(self, _seconds):
            return self

        def close(self):
            pass

    def _seed_client_mem(self):
        mem = {}

        def set32(address, value):
            mem[gameprofile.normalize_mirror(address) & 0xFFFFFFFF] = value & 0xFFFFFFFF

        def set8(address, value):
            mem[gameprofile.normalize_mirror(address) & 0xFFFFFFFF] = value & 0xFF

        player = 0x00123400
        cam = PROFILE.camera_bases[0]
        set32(PROFILE.player_global, player)
        set8(player + PROFILE.aim_off, 0)
        set32(player + PROFILE.hip_off, fovtool.f32_bits(70.0))
        set32(player + PROFILE.alt_off, fovtool.f32_bits(70.0))
        set32(cam + PROFILE.owner_camera_offset, player + PROFILE.hip_off)
        set32(player + PROFILE.hip_off + PROFILE.owner_backptr_offset, cam)
        bridge = fovtool.fov_bridge_words()
        set32(fovtool.FOV_INIT_ADDR, bridge["lui_at"])
        set32(fovtool.FOV_INIT_ADDR + 4, bridge["load_f0"])
        set32(fovtool.FOV_ADS_ADDR, bridge["lui_at"])
        set32(fovtool.FOV_ADS_ADDR + 4, bridge["load_f12"])
        return mem

    def test_apply_live_integration_stops_then_spawns(self):
        client = self._ApplyClient(self._seed_client_mem())
        live_probe = appcore._LiveProbe(kind="live", client=client, status=0)
        with mock.patch.object(appcore, "_probe_live", return_value=live_probe), \
                mock.patch.object(appcore, "_keeper_stop", return_value=True) as stop, \
                mock.patch.object(appcore, "_keeper_wait", return_value=True), \
                mock.patch.object(appcore, "_keeper_spawn",
                                  return_value=mock.Mock(pid=7777)) as spawn:
            result = appcore.apply(
                appcore.ApplyRequest(60.0),
                self.config(keepalive_hz=25),
            )
        self.assertEqual(result.code, "OK_LIVE")
        stop.assert_called_once_with()
        spawn.assert_called_once()
        kwargs = spawn.call_args.kwargs
        self.assertEqual(kwargs["base_bits"], fovtool.snap_base(60.0, 0.75).snapped_bits)
        self.assertEqual(kwargs["hz"], 25)
        self.assertEqual(kwargs["socket_path"], "/tmp/pcsx2.sock")
        self.assertEqual(result.diagnostics["keeper"]["pid"], 7777)
        self.assertFalse(result.requires_restart)
        self.assertTrue(result.diagnostics["bridge_active"])
        self.assertEqual(
            client.read32(fovtool.FOV_LITERAL_ADDR),
            fovtool.snap_base(60.0, 0.75).snapped_bits,
        )

    def test_legacy_code_requires_one_restart_for_bridge(self):
        mem = self._seed_client_mem()
        mem[fovtool.FOV_INIT_ADDR] = 0x3C01428C
        client = self._ApplyClient(mem)
        live_probe = appcore._LiveProbe(kind="live", client=client, status=0)
        with mock.patch.object(appcore, "_probe_live", return_value=live_probe), \
                mock.patch.object(appcore, "_keeper_stop", return_value=True), \
                mock.patch.object(appcore, "_keeper_spawn") as spawn:
            result = appcore.apply(
                appcore.ApplyRequest(60.0),
                self.config(keepalive_hz=0),
            )
        self.assertEqual(result.code, "OK_LIVE")
        self.assertTrue(result.requires_restart)
        self.assertFalse(result.diagnostics["bridge_active"])
        spawn.assert_not_called()
        self.assertEqual(
            client.read32(fovtool.FOV_LITERAL_ADDR),
            fovtool.snap_base(60.0, 0.75).snapped_bits,
        )

    def test_apply_live_stops_then_spawns_keeper(self):
        self.start_server()
        with mock.patch.object(appcore, "_keeper_stop", return_value=True) as stop, \
                mock.patch.object(appcore, "_keeper_wait", return_value=True), \
                mock.patch.object(appcore, "_keeper_spawn",
                                  return_value=mock.Mock(pid=9999)) as spawn:
            result = appcore.apply(
                appcore.ApplyRequest(60.0),
                self.config(keepalive_hz=25),
            )
        self.assertEqual(result.code, "OK_LIVE")
        stop.assert_called_once_with()
        spawn.assert_called_once()
        kwargs = spawn.call_args.kwargs
        snap = fovtool.snap_base(60.0, 0.75)
        self.assertEqual(kwargs["base_bits"], snap.snapped_bits)
        self.assertEqual(kwargs["hz"], 25)
        self.assertTrue(kwargs["write_alt"])
        self.assertEqual(result.diagnostics["keeper"]["pid"], 9999)
        self.assertIn("session keeper", result.detail)

    def test_apply_pnach_only_stops_but_does_not_spawn(self):
        self.settings = pcsx2_locator.PineSettings(
            True, 28011, "/fake/PCSX2.ini", self.patches, "native"
        )
        with mock.patch.object(appcore, "_keeper_stop", return_value=True) as stop, \
                mock.patch.object(appcore, "_keeper_spawn") as spawn:
            result = appcore.apply(
                appcore.ApplyRequest(60.0),
                self.config(keepalive_hz=25),
            )
        self.assertEqual(result.code, "OK_PNACH_NOT_LISTENING")
        stop.assert_called_once_with()
        spawn.assert_not_called()

    def test_apply_live_disabled_never_touches_keeper(self):
        self.settings = pcsx2_locator.PineSettings(
            False, 28011, "/fake/PCSX2.ini", self.patches, "native"
        )
        self.processes = []
        with mock.patch.object(appcore, "_keeper_stop") as stop, \
                mock.patch.object(appcore, "_keeper_spawn") as spawn:
            result = appcore.apply(
                appcore.ApplyRequest(60.0),
                self.config(live_enabled=False, keepalive_hz=25),
            )
        self.assertEqual(result.code, "OK_PNACH_PINE_OFF")
        stop.assert_not_called()
        spawn.assert_not_called()

    def test_keeper_hz_normalisation(self):
        self.assertEqual(appcore._keeper_hz({"keepalive_hz": 0}), 0)
        self.assertEqual(appcore._keeper_hz({"keepalive_hz": 15}), keeper.MIN_HZ)
        self.assertEqual(appcore._keeper_hz({"keepalive_hz": 99}), keeper.MAX_HZ)
        self.assertEqual(appcore._keeper_hz({"keepalive_hz": 25}), 25)
        self.assertEqual(appcore._keeper_hz({}), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
