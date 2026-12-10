#!/usr/bin/env python3
"""L01 tests: fovtool math, generation and authoritative reading."""

from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest

COMMON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

import fovtool  # noqa: E402

TESTDATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata")


# (width, height, a, p, k1, k2) - ARCHITECTURE.md 1.3
CONSTANT_ROWS = [
    (1920, 1080, "3FE38E39", "3FAAAAAB", "3F400000", "3F400000"),
    (2560, 1080, "4017B426", "3FE38E39", "3F100000", "3F2646E1"),
    (3440, 1440, "4018E38E", "3FE55555", "3F0EE23C", "3F25A192"),
    (3840, 1600, "4019999A", "3FE66666", "3F0E38E4", "3F253F4E"),
    (2520, 1080, "40155555", "3FE00000", "3F124925", "3F279762"),
]

GOLDENS = [
    ("golden_A_3440x1440.pnach", 3440, 1440, "A"),
    ("golden_B_3440x1440.pnach", 3440, 1440, "B"),
    ("golden_COMMUNITY_3440x1440.pnach", 3440, 1440, "community"),
    ("golden_A_2560x1080.pnach", 2560, 1080, "A"),
    ("golden_A_3840x1600.pnach", 3840, 1600, "A"),
    ("golden_A_2520x1080.pnach", 2520, 1080, "A"),
]


class FloatHelperTests(unittest.TestCase):
    def test_f32_roundtrip(self):
        for value in (0.0, 1.0, 70.0, 55.4129, -3.5, 1e-6):
            bits = fovtool.f32_bits(value)
            self.assertEqual(fovtool.f32_bits(fovtool.bits_to_f32(bits)), bits)

    def test_u32_hex(self):
        self.assertEqual(fovtool.u32_hex(0x3C01428C), "3C01428C")
        self.assertEqual(fovtool.u32_hex(0xABCDEF), "00ABCDEF")

    def test_snap_lui_nearest(self):
        bits, hi = fovtool.snap_lui(70.0)
        self.assertEqual(bits, 0x428C0000)
        self.assertEqual(hi, 0x428C)
        # Rounding, not truncation: 0x428BFF00 rounds up.
        bits, _ = fovtool.snap_lui(fovtool.bits_to_f32(0x428BFF00))
        self.assertEqual(bits, 0x428C0000)


class ConstantTests(unittest.TestCase):
    def test_constants_table(self):
        for width, height, a, p, k1, k2 in CONSTANT_ROWS:
            with self.subTest(res=f"{width}x{height}"):
                va = fovtool.aspect_constants(width, height, "A")
                vb = fovtool.aspect_constants(width, height, "B")
                self.assertEqual(va.a_hex, a)
                self.assertEqual(va.p_hex, p)
                self.assertEqual(va.k_hex, k1)
                self.assertEqual(vb.k_hex, k2)
                self.assertEqual(vb.a_hex, a)
                self.assertEqual(vb.p_hex, p)

    def test_16_9_roundtrip(self):
        va = fovtool.aspect_constants(1920, 1080, "A")
        vb = fovtool.aspect_constants(1920, 1080, "B")
        self.assertEqual(
            (va.a_hex, va.p_hex, va.k_hex),
            ("3FE38E39", "3FAAAAAB", "3F400000"),
        )
        self.assertEqual(
            (vb.a_hex, vb.p_hex, vb.k_hex),
            ("3FE38E39", "3FAAAAAB", "3F400000"),
        )

    def test_vcoef(self):
        self.assertAlmostEqual(fovtool.vcoef_for("A", 2.0), 0.75)
        self.assertAlmostEqual(fovtool.vcoef_for("B", 2.0), 0.75)
        self.assertAlmostEqual(fovtool.vcoef_for("community", 2.0), 0.984375)


class SnapTests(unittest.TestCase):
    def test_static_bridge_words(self):
        bridge = fovtool.fov_bridge_words()
        self.assertEqual(fovtool.u32_hex(bridge["lui_at"]), "3C010039")
        self.assertEqual(fovtool.u32_hex(bridge["load_f0"]), "C4207008")
        self.assertEqual(fovtool.u32_hex(bridge["load_f12"]), "C42C7008")

    def test_grid(self):
        # (UI V, pnach word, approx used V)
        rows = [
            (50.0, "3C01427F", 50.0068),
            (55.412930, "3C01428C", 55.4129),
            (60.0, "3C014296", 59.8404),
            (65.0, "3C0142A1", 64.8247),
            (70.0, "3C0142AC", 69.9368),
        ]
        for requested, word, used in rows:
            with self.subTest(v=requested):
                snap = fovtool.snap_base(requested, 0.75)
                self.assertEqual(fovtool.u32_hex(snap.pnach_word), word)
                self.assertAlmostEqual(snap.used_v, used, places=3)

    def test_default_base_snaps_to_original_word(self):
        for variant in ("A", "B", "community"):
            vcoef = fovtool.vcoef_for(variant, 2.0)
            default_v = fovtool.vfov_from_base(70.0, vcoef)
            snap = fovtool.snap_base(default_v, vcoef)
            self.assertEqual(fovtool.u32_hex(snap.pnach_word),
                             fovtool.DEFAULT_WORD)
            self.assertAlmostEqual(snap.used_base, 70.0, places=6)

    def test_ui_default_55_41_snaps_to_original(self):
        snap = fovtool.snap_base(55.41, 0.75)
        self.assertEqual(fovtool.u32_hex(snap.pnach_word), "3C01428C")

    def test_residual_is_used_minus_requested(self):
        snap = fovtool.snap_base(60.0, 0.75)
        self.assertAlmostEqual(snap.residual_v, snap.used_v - 60.0)


class GenerationTests(unittest.TestCase):
    def test_generate_golden_byte_identical(self):
        for name, width, height, variant in GOLDENS:
            with self.subTest(golden=name):
                text, info = fovtool.generate_pnach(width, height, None, variant)
                with open(os.path.join(TESTDATA, name), "rb") as handle:
                    expected = handle.read()
                self.assertEqual(text.encode("utf-8"), expected)
                self.assertEqual(info["variant"], variant)

    def test_default_fov_word_is_original(self):
        for name, width, height, variant in GOLDENS:
            with self.subTest(golden=name):
                text, _info = fovtool.generate_pnach(width, height, None, variant)
                bridge = fovtool.fov_bridge_words()
                self.assertIn(
                    f"patch=0,EE,{fovtool.FOV_LITERAL_ADDR:08X},word,428C0000",
                    text,
                )
                self.assertIn(
                    f"patch=0,EE,{fovtool.FOV_INIT_ADDR:08X},"
                    f"word,{fovtool.u32_hex(bridge['lui_at'])}",
                    text,
                )

    def test_no_patch1_fov_lines(self):
        text, _ = fovtool.generate_pnach(3440, 1440, 60.0, "A")
        self.assertNotIn("patch=1,EE,0010FDFC", text)
        self.assertNotIn("patch=1,EE,001580F0", text)
        self.assertNotIn("patch=2,EE,0010FDFC", text)

    def test_group_name(self):
        self.assertEqual(fovtool.group_name(3440, 1440, "A"),
                         "Ultrawide 21:9 3440x1440")
        self.assertEqual(fovtool.group_name(3440, 1440, "B"),
                         "Ultrawide 21:9 3440x1440")
        self.assertEqual(fovtool.group_name(3440, 1440, "community"),
                         "21:9 community-style 3440x1440")

    def test_include_optional_false(self):
        text, _ = fovtool.generate_pnach(3440, 1440, None, "A",
                                         include_optional=False)
        self.assertNotIn("[60 FPS]", text)
        self.assertNotIn("[Video Mode]", text)


class ReadTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="fovtool-read-")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _write(self, text, name="SLES-53886_ADDFF505.pnach"):
        path = os.path.join(self.tmpdir, name)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return path

    def test_read_golden(self):
        path = os.path.join(TESTDATA, "golden_A_3440x1440.pnach")
        fov = fovtool.read_pnach_fov(path)
        self.assertIsNotNone(fov)
        self.assertEqual(fov.pnach_word, 0x3C01428C)
        self.assertAlmostEqual(fov.base, 70.0, places=5)
        self.assertEqual((fov.width, fov.height), (3440, 1440))
        self.assertEqual(fov.variant, "A")
        self.assertEqual(fov.group, "Ultrawide 21:9 3440x1440")
        self.assertEqual(fov.base_bits, 0x428C0000)

    def test_read_detects_b(self):
        path = os.path.join(TESTDATA, "golden_B_3440x1440.pnach")
        self.assertEqual(fovtool.read_pnach_fov(path).variant, "B")

    def test_read_detects_community(self):
        path = os.path.join(TESTDATA, "golden_COMMUNITY_3440x1440.pnach")
        fov = fovtool.read_pnach_fov(path)
        self.assertEqual(fov.variant, "community")
        self.assertAlmostEqual(fov.base, 70.0, places=5)

    def test_read_is_authoritative_not_comment(self):
        text = (
            "gametitle=BLACK (Europe) SLES-53886 ADDFF505 3440x1440\n"
            "gsaspectratio=3440:1440\n"
            "[Ultrawide 21:9 3440x1440]\n"
            "comment=Vertical FOV 99.99 (base 99.0) ; horizontal ~1 ; A=1\n"
            "patch=0,EE,0010FDFC,word,3C01428C\n"
            "patch=0,EE,001580F0,word,3C01428C\n"
        )
        fov = fovtool.read_pnach_fov(self._write(text))
        self.assertAlmostEqual(fov.base, 70.0, places=5)

    def test_read_prefers_init_over_ads(self):
        text = (
            "gametitle=BLACK (Europe) SLES-53886 ADDFF505 3440x1440\n"
            "gsaspectratio=3440:1440\n"
            "[Ultrawide 21:9 3440x1440]\n"
            "patch=0,EE,0010FDFC,word,3C014296\n"
            "patch=0,EE,001580F0,word,3C01428C\n"
        )
        fov = fovtool.read_pnach_fov(self._write(text))
        self.assertEqual(fov.pnach_word, 0x3C014296)
        self.assertTrue(fov.warnings)

    def test_read_missing_or_no_fov(self):
        self.assertIsNone(fovtool.read_pnach_fov(os.path.join(self.tmpdir, "nope")))
        path = self._write("gametitle=BLACK (Europe) SLES-53886 ADDFF505\n")
        self.assertIsNone(fovtool.read_pnach_fov(path))

    def test_read_aspect_and_find_deployed(self):
        self.assertEqual(
            fovtool.read_aspect(os.path.join(TESTDATA, "golden_A_3440x1440.pnach")),
            (3440, 1440),
        )
        path = self._write("x\n")
        self.assertEqual(fovtool.find_deployed(self.tmpdir), path)
        self.assertIsNone(fovtool.find_deployed(os.path.join(self.tmpdir, "nope")))

    def test_detect_variant_from_text_and_path(self):
        with open(os.path.join(TESTDATA, "golden_A_3440x1440.pnach")) as handle:
            a = handle.read()
        with open(os.path.join(TESTDATA, "golden_B_3440x1440.pnach")) as handle:
            b = handle.read()
        with open(os.path.join(TESTDATA, "golden_COMMUNITY_3440x1440.pnach")) as handle:
            c = handle.read()
        self.assertEqual(fovtool.detect_variant(a), "A")
        self.assertEqual(fovtool.detect_variant(b), "B")
        self.assertEqual(fovtool.detect_variant(c), "community")
        self.assertEqual(fovtool.detect_variant("nothing here"), "unknown")


class CliTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="fovtool-cli-")

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def test_cli_generates_golden(self):
        out = os.path.join(self.tmpdir, "out.pnach")
        rc = fovtool.main([
            "--width", "3440", "--height", "1440", "--variant", "A",
            "--out", out,
        ])
        self.assertEqual(rc, 0)
        with open(out, "rb") as handle:
            got = handle.read()
        with open(os.path.join(TESTDATA, "golden_A_3440x1440.pnach"), "rb") as handle:
            self.assertEqual(got, handle.read())

    def test_cli_print_fov(self):
        out = os.path.join(self.tmpdir, "out.pnach")
        self.assertEqual(fovtool.main([
            "--width", "3440", "--height", "1440", "--fov", "60",
            "--out", out,
        ]), 0)
        self.assertEqual(fovtool.main(["--print-fov", "--out", out]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
