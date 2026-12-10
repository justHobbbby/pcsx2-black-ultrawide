#!/usr/bin/env python3
"""L03 tests: typed profile, CRC/serial matching, and the pure live plan."""

from __future__ import annotations

import os
import sys
import unittest

COMMON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

import fovtool  # noqa: E402
import gameprofile  # noqa: E402
from gameprofile import GameProfile, Resolution, normalize_mirror  # noqa: E402

PROFILE = GameProfile.from_profile()
PLAYER = 0x00123400
CAM0 = PROFILE.camera_bases[0]
HIP = PLAYER + PROFILE.hip_off
ALT = PLAYER + PROFILE.alt_off
AIM = PLAYER + PROFILE.aim_off
LITERAL = fovtool.FOV_LITERAL_ADDR


class FakeSession:
    def __init__(self, mem=None):
        self.mem = dict(mem or {})
        self.reads = []
        self.writes = []

    def read8(self, address):
        address = normalize_mirror(address)
        self.reads.append((address, 1))
        return self.mem.get(address, 0) & 0xFF

    def read32(self, address):
        address = normalize_mirror(address)
        self.reads.append((address, 4))
        return self.mem.get(address, 0) & 0xFFFFFFFF

    def write32(self, address, value):
        address = normalize_mirror(address)
        self.writes.append((address, value))
        self.mem[address] = value & 0xFFFFFFFF

    def write_many32(self, pairs):
        for address, value in pairs:
            self.write32(address, value)

    def read_many32(self, addresses):
        return [self.read32(address) for address in addresses]


def set_u32(mem, address, value):
    mem[normalize_mirror(address)] = value & 0xFFFFFFFF


def set_u8(mem, address, value):
    mem[normalize_mirror(address)] = value & 0xFF


def set_f32(mem, address, value):
    set_u32(mem, address, fovtool.f32_bits(value))


def base_mem(player=PLAYER, hip=70.0, aim=0):
    mem = {
        normalize_mirror(PROFILE.player_global): player & 0xFFFFFFFF,
    }
    set_u8(mem, player + PROFILE.aim_off, aim)
    set_f32(mem, player + PROFILE.hip_off, hip)
    set_f32(mem, player + PROFILE.alt_off, hip)
    return mem


def add_camera_chain(mem, cam=CAM0, owner=HIP, backptr=None,
                     owner_value=None, back_value=None):
    owner_value = owner if owner_value is None else owner_value
    set_u32(mem, cam + PROFILE.owner_camera_offset, owner_value)
    set_u32(mem, owner + PROFILE.owner_backptr_offset,
            cam if back_value is None else back_value)
    return mem


class MatchTests(unittest.TestCase):
    def test_matches_normalizes(self):
        self.assertTrue(PROFILE.matches("B3A9F9ED", "SLPM-66354"))
        self.assertTrue(PROFILE.matches("0xB3A9F9ED", "SLPM66354"))
        self.assertTrue(PROFILE.matches("b3a9f9ed", "slpm-66354"))
        self.assertTrue(PROFILE.matches(" b3a9 f9ed ", "SLPM 66354"))
        self.assertFalse(PROFILE.matches("DEADBEEF", "SLPM-66354"))
        self.assertFalse(PROFILE.matches("B3A9F9ED", "SLUS-00001"))

    def test_norm_helpers(self):
        self.assertEqual(gameprofile.norm_crc("0xB3A9F9ED"), "B3A9F9ED")
        self.assertEqual(gameprofile.norm_crc("b3a9f9ed"), "B3A9F9ED")
        self.assertEqual(gameprofile.norm_serial("SLPM-66354"), "SLPM66354")

    def test_resolution_from(self):
        self.assertEqual(PROFILE.resolution_from(3440, 1440), Resolution(3440, 1440))


class NormalizeTests(unittest.TestCase):
    def test_mirror_normalization(self):
        for top in (0x0, 0x2, 0x8, 0xA):
            raw = (top << 28) | 0x00123400
            self.assertEqual(normalize_mirror(raw), 0x00123400)
        # ROM/hardware ranges are untouched.
        self.assertEqual(normalize_mirror(0x1FC00000), 0x1FC00000)
        self.assertEqual(normalize_mirror(0x70000000), 0x70000000)


class PlanTests(unittest.TestCase):
    def test_plan_camera(self):
        mem = base_mem()
        add_camera_chain(mem)
        plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
        self.assertEqual(plan.mode, "camera")
        self.assertEqual(plan.reason, "")
        self.assertEqual(plan.player_ptr, PLAYER)
        self.assertEqual(plan.fov_ptr, HIP)
        self.assertEqual(plan.camera_base, normalize_mirror(CAM0))
        snap = fovtool.snap_base(60.0, 0.75)
        self.assertEqual(plan.base_bits, snap.snapped_bits)
        addresses = {write.address for write in plan.writes}
        self.assertEqual(addresses, {LITERAL, HIP, ALT})
        for write in plan.writes:
            self.assertEqual(write.value, snap.snapped_bits)
        self.assertEqual(
            {read.address for read in plan.verify},
            {LITERAL, HIP, ALT},
        )

    def test_plan_camera_owner_is_alt(self):
        mem = base_mem()
        add_camera_chain(mem, owner=ALT)
        plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
        self.assertEqual(plan.mode, "camera")
        self.assertEqual(plan.fov_ptr, ALT)
        self.assertEqual({write.address for write in plan.writes}, {LITERAL, HIP, ALT})

    def test_plan_write_alt_false_dedupes(self):
        mem = base_mem()
        add_camera_chain(mem)
        plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A", write_alt=False)
        self.assertEqual([write.address for write in plan.writes], [LITERAL, HIP])

    def test_plan_aiming(self):
        mem = base_mem(aim=1)
        plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
        self.assertEqual(plan.mode, "skipped")
        self.assertEqual(plan.reason, "aiming")
        self.assertTrue(plan.aiming)
        self.assertEqual(plan.writes, ())
        self.assertEqual(plan.verify, ())

    def test_plan_wrong_owner_not_written(self):
        unknown_owner = 0x00150000
        mem = base_mem()
        add_camera_chain(mem, owner=unknown_owner)
        plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
        self.assertEqual(plan.mode, "player")
        self.assertEqual(plan.fov_ptr, unknown_owner)
        self.assertEqual({write.address for write in plan.writes}, {LITERAL, HIP, ALT})
        self.assertNotIn(unknown_owner, {write.address for write in plan.writes})

    def test_plan_bad_player(self):
        for value in (0x00000000, 0x000FFFFF, 0x02000000, 0xFFFFFFFF):
            with self.subTest(player=value):
                mem = base_mem(player=value)
                plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
                self.assertEqual(plan.mode, "skipped")
                self.assertEqual(plan.reason, "no_player")
                self.assertEqual(plan.writes, ())

    def test_plan_player_boundaries(self):
        for value, ok in ((0x00100000, True), (0x01FFFFFF, True),
                          (0x000FFFFF, False), (0x02000000, False)):
            with self.subTest(player=value):
                mem = base_mem(player=value)
                plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
                self.assertEqual(plan.mode != "skipped", ok)

    def test_plan_hip_range_boundaries(self):
        for hip, ok in ((5.0, True), (170.0, True),
                        (4.999, False), (170.001, False)):
            with self.subTest(hip=hip):
                mem = base_mem(hip=hip)
                plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
                if ok:
                    self.assertNotEqual(plan.reason, "bad_pointer")
                else:
                    self.assertEqual(plan.reason, "bad_pointer")
                    self.assertEqual(plan.writes, ())

    def test_plan_aim_byte_invalid(self):
        mem = base_mem(aim=7)
        plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
        self.assertEqual(plan.reason, "bad_pointer")
        self.assertEqual(plan.writes, ())

    def test_plan_invalid_camera_owner_range(self):
        mem = base_mem()
        # Owner out of pointer range must be ignored -> player fallback.
        set_u32(mem, CAM0 + PROFILE.owner_camera_offset, 0x03000000)
        plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
        self.assertEqual(plan.mode, "player")
        self.assertIsNone(plan.fov_ptr)
        self.assertEqual({write.address for write in plan.writes}, {LITERAL, HIP, ALT})

    def test_plan_mismatched_back_pointer(self):
        mem = base_mem()
        add_camera_chain(mem, back_value=PROFILE.camera_bases[1])
        plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
        self.assertEqual(plan.mode, "player")
        self.assertEqual({write.address for write in plan.writes}, {LITERAL, HIP, ALT})

    def test_read_live_fov(self):
        mem = base_mem(hip=70.0)
        live = PROFILE.read_live_fov(FakeSession(mem), "A")
        self.assertIsNotNone(live)
        self.assertAlmostEqual(live.base, 70.0, places=5)
        self.assertAlmostEqual(live.v, fovtool.vfov_from_base(70.0, 0.75), places=4)
        self.assertEqual(live.player_ptr, PLAYER)
        self.assertFalse(live.aiming)


class MirrorTests(unittest.TestCase):
    """Each 0x0/0x2/0x8/0xA mirror must yield the same normalized plan."""

    MIRRORS = (0x0, 0x2, 0x8, 0xA)

    def _assert_same_plan(self, plan):
        self.assertEqual(plan.mode, "camera")
        self.assertEqual(plan.player_ptr, PLAYER)
        self.assertEqual(plan.fov_ptr, HIP)
        self.assertEqual({write.address for write in plan.writes}, {LITERAL, HIP, ALT})

    def test_player_pointer_mirrors(self):
        for top in self.MIRRORS:
            with self.subTest(top=hex(top)):
                mem = base_mem()
                set_u32(mem, PROFILE.player_global, (top << 28) | PLAYER)
                add_camera_chain(mem)
                plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
                self._assert_same_plan(plan)

    def test_camera_owner_mirrors(self):
        for top in self.MIRRORS:
            with self.subTest(top=hex(top)):
                mem = base_mem()
                add_camera_chain(
                    mem,
                    owner_value=(top << 28) | HIP,
                    back_value=CAM0,
                )
                plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
                self._assert_same_plan(plan)

    def test_back_pointer_mirrors(self):
        for top in self.MIRRORS:
            with self.subTest(top=hex(top)):
                mem = base_mem()
                add_camera_chain(
                    mem,
                    owner_value=HIP,
                    back_value=(top << 28) | CAM0,
                )
                plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
                self._assert_same_plan(plan)

    def test_all_pointers_mirrored_together(self):
        for top in self.MIRRORS:
            with self.subTest(top=hex(top)):
                mem = base_mem()
                set_u32(mem, PROFILE.player_global, (top << 28) | PLAYER)
                add_camera_chain(mem, owner_value=(top << 28) | HIP,
                                 back_value=(top << 28) | CAM0)
                plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
                self._assert_same_plan(plan)
                self.assertEqual(plan.camera_base, normalize_mirror(CAM0))

    def test_mismatched_mirrored_back_pointer_falls_back(self):
        mem = base_mem()
        add_camera_chain(
            mem,
            owner_value=0x80123400,
            back_value=0xA0000000 | PROFILE.camera_bases[1],
        )
        plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "A")
        self.assertEqual(plan.mode, "player")
        self.assertEqual({write.address for write in plan.writes}, {LITERAL, HIP, ALT})


class VariantBitsTests(unittest.TestCase):
    def test_community_bits(self):
        mem = base_mem()
        add_camera_chain(mem)
        plan = PROFILE.plan_live_fov(FakeSession(mem), 60.0, "community")
        snap = fovtool.snap_base(60.0, fovtool.vcoef_for("community", 16 / 9))
        for write in plan.writes:
            self.assertEqual(write.value, snap.snapped_bits)


if __name__ == "__main__":
    unittest.main(verbosity=2)
