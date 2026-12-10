#!/usr/bin/env python3
"""L07 tests: session-scoped FOV keeper lifecycle and per-tick safety gates."""

from __future__ import annotations

import os
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
COMMON_DIR = os.path.dirname(TESTS_DIR)
for path in (TESTS_DIR, COMMON_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

import fovtool  # noqa: E402
import gameprofile  # noqa: E402
import keeper  # noqa: E402

PROFILE = gameprofile.PROFILE
PLAYER = 0x00123400
CAM0 = PROFILE.camera_bases[0]
HIP = PLAYER + PROFILE.hip_off
ALT = PLAYER + PROFILE.alt_off
AIM = PLAYER + PROFILE.aim_off


def _set_u32(mem, address, value):
    address = gameprofile.normalize_mirror(address) & 0xFFFFFFFF
    mem[address] = value & 0xFFFFFFFF


def _set_u8(mem, address, value):
    address = gameprofile.normalize_mirror(address) & 0xFFFFFFFF
    mem[address] = value & 0xFF


def _set_f32(mem, address, value):
    _set_u32(mem, address, fovtool.f32_bits(value))


def _seed(mem, aim=0, player=PLAYER, hip=70.0):
    _set_u32(mem, PROFILE.player_global, player)
    _set_u8(mem, player + PROFILE.aim_off, aim)
    _set_f32(mem, player + PROFILE.hip_off, hip)
    _set_f32(mem, player + PROFILE.alt_off, hip)
    _set_u32(mem, CAM0 + PROFILE.owner_camera_offset, player + PROFILE.hip_off)
    _set_u32(mem, player + PROFILE.hip_off + PROFILE.owner_backptr_offset, CAM0)


class FakeKeeperClient:
    """Minimal PINE surface used by ``keeper._tick``."""

    def __init__(self, mem, status=0, uuid="ADDFF505", game_id="SLES-53886"):
        self.mem = mem
        self.status_value = status
        self.uuid_value = uuid
        self.game_id_value = game_id
        self.writes = []

    def status(self):
        return self.status_value

    def uuid(self):
        return self.uuid_value

    def game_id(self):
        return self.game_id_value

    def read8(self, address):
        address = gameprofile.normalize_mirror(address) & 0xFFFFFFFF
        return self.mem.get(address, 0) & 0xFF

    def read32(self, address):
        address = gameprofile.normalize_mirror(address) & 0xFFFFFFFF
        return self.mem.get(address, 0) & 0xFFFFFFFF

    def write_many32(self, writes):
        for address, value in writes:
            self.writes.append((address, value))
            _set_u32(self.mem, address, value)

    def read_many32(self, addresses):
        return [self.read32(address) for address in addresses]


class PidFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="keeper-pid-")
        self.path = os.path.join(self.tmp, "keeper.pid")

    def tearDown(self):
        import shutil

        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_write_read_remove(self):
        keeper.write_pid_file(self.path, 1234)
        self.assertEqual(keeper.read_pid(self.path), 1234)
        keeper.remove_pid_file(self.path)
        self.assertIsNone(keeper.read_pid(self.path))

    def test_keeper_running_clears_stale_file(self):
        keeper.write_pid_file(self.path, 999999999)
        self.assertIsNone(keeper.keeper_running(self.path))
        self.assertFalse(os.path.exists(self.path))

    def test_clamp_hz(self):
        self.assertEqual(keeper._clamp_hz(1), keeper.MIN_HZ)
        self.assertEqual(keeper._clamp_hz(20), 20)
        self.assertEqual(keeper._clamp_hz(25), 25)
        self.assertEqual(keeper._clamp_hz(99), keeper.MAX_HZ)


class StopKeeperTests(unittest.TestCase):
    def test_stop_keeper_terminates_process(self):
        code = (
            "import time\n"
            "# keeper.py marker so the pid-file guard recognises this child\n"
            "time.sleep(60)\n"
        )
        proc = subprocess.Popen(
            [sys.executable, "-c", code],
        )
        tmp = tempfile.mkdtemp(prefix="keeper-stop-")
        path = os.path.join(tmp, "keeper.pid")
        keeper.write_pid_file(path, proc.pid)
        try:
            self.assertTrue(keeper.stop_keeper(timeout=5.0, path=path))
            self.assertIsNone(keeper.keeper_running(path))
            self.assertIsNotNone(proc.poll())  # SIGTERM terminated the child
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.wait()


class SpawnKeeperTests(unittest.TestCase):
    def test_spawn_passes_connection_and_value(self):
        with mock.patch.object(subprocess, "Popen") as popen:
            keeper.spawn_keeper(
                base_bits=0x42960000,
                write_alt=False,
                hz=22,
                socket_path="/tmp/pcsx2.sock",
                timeout=0.8,
            )
        argv = popen.call_args[0][0]
        joined = " ".join(argv)
        self.assertIn("--base-bits", argv)
        self.assertIn("0x42960000", argv)
        self.assertIn("--write-alt", argv)
        self.assertIn("--hz", argv)
        self.assertIn("22", argv)
        self.assertIn("--socket", argv)
        self.assertIn("/tmp/pcsx2.sock", argv)
        kwargs = popen.call_args[1]
        self.assertIs(kwargs["stdin"], subprocess.DEVNULL)

    def test_spawn_rejects_out_of_range_hz(self):
        with self.assertRaises(ValueError):
            keeper.spawn_keeper(base_bits=0x42960000, hz=10)


class TickTests(unittest.TestCase):
    def test_tick_writes_and_verifies(self):
        mem = {}
        _seed(mem)
        bits = fovtool.f32_bits(75.0)
        client = FakeKeeperClient(mem)
        self.assertIsNone(keeper._tick(client, bits, True))
        self.assertEqual(
            {address for address, _value in client.writes},
            {
                gameprofile.normalize_mirror(fovtool.FOV_LITERAL_ADDR),
                gameprofile.normalize_mirror(HIP),
                gameprofile.normalize_mirror(ALT),
            },
        )
        self.assertEqual(
            struct.pack("<I", mem[gameprofile.normalize_mirror(HIP)]),
            struct.pack("<I", bits),
        )

    def test_tick_skips_while_aiming(self):
        mem = {}
        _seed(mem, aim=1)
        client = FakeKeeperClient(mem)
        self.assertIsNone(keeper._tick(client, fovtool.f32_bits(75.0), True))
        self.assertEqual(client.writes, [])

    def test_tick_exits_when_game_ends(self):
        mem = {}
        _seed(mem)
        client = FakeKeeperClient(mem, status=2)
        self.assertEqual(keeper._tick(client, 0x42960000, True), keeper.EXIT_GAME_ENDED)

    def test_tick_exits_on_wrong_game(self):
        mem = {}
        _seed(mem)
        client = FakeKeeperClient(mem, uuid="DEADBEEF", game_id="SLES-00001")
        self.assertEqual(keeper._tick(client, 0x42960000, True), keeper.EXIT_WRONG_GAME)
        self.assertEqual(client.writes, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
