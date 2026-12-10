#!/usr/bin/env python3
"""L02 tests: in-place pnach editing, idempotency and foreign-file safety."""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

COMMON_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

import fovtool  # noqa: E402

TESTDATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "testdata")
GOLDEN_A = os.path.join(TESTDATA, "golden_A_3440x1440.pnach")


def sha(path: str) -> str:
    with open(path, "rb") as handle:
        return hashlib.sha256(handle.read()).hexdigest()


class EditTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="pnach-edit-")
        self.path = os.path.join(self.tmpdir, "SLPM-66354_B3A9F9ED.pnach")
        shutil.copy(GOLDEN_A, self.path)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def _text(self):
        with open(self.path, "r", encoding="utf-8") as handle:
            return handle.read()

    def _write_text(self, text: str, newline="\n"):
        with open(self.path, "w", encoding="utf-8", newline=newline) as handle:
            handle.write(text)

    def _fov_lines(self, text=None):
        text = self._text() if text is None else text
        return [line for line in text.splitlines() if line.startswith("patch=0,EE,")
                or line.startswith("patch=1,EE,0010FE2C")
                or line.startswith("patch=1,EE,00158168")]

    def test_idempotent(self):
        first = fovtool.write_pnach_fov(self.path, 60.0)
        self.assertTrue(first.changed)
        first_hash = sha(self.path)
        self.assertIsNotNone(first.backup)

        second = fovtool.write_pnach_fov(self.path, 60.0)
        self.assertFalse(second.changed)
        self.assertIsNone(second.backup)
        self.assertEqual(sha(self.path), first_hash)

    def test_backup_only_on_change(self):
        with open(GOLDEN_A, "rb") as handle:
            original = handle.read()
        fovtool.write_pnach_fov(self.path, 60.0)
        self.assertTrue(os.path.isfile(self.path + ".bak"))
        with open(self.path + ".bak", "rb") as handle:
            self.assertEqual(handle.read(), original)

        # Editing the already-edited file again changes nothing and must not
        # replace the backup with the new content.
        fovtool.write_pnach_fov(self.path, 60.0)
        with open(self.path + ".bak", "rb") as handle:
            self.assertEqual(handle.read(), original)

    def test_preserve_custom_group_and_normalize_crlf(self):
        text = self._text() + "\n[Custom Group]\npatch=1,EE,00400000,word,00000001\n"
        text = text.replace("\n", "\r\n")
        self._write_text(text, newline="")
        with open(self.path, "rb") as handle:
            self.assertIn(b"\r\n", handle.read())

        result = fovtool.write_pnach_fov(self.path, 60.0)
        self.assertTrue(result.changed)
        out = self._text()
        self.assertNotIn("\r", out)
        self.assertIn("[Custom Group]", out)
        self.assertIn("patch=1,EE,00400000,word,00000001", out)

    def test_insert_missing_fov_lines(self):
        lines = [line for line in self._text().splitlines()
                 if not line.startswith("patch=0,EE,")]
        self._write_text("\n".join(lines) + "\n")

        result = fovtool.write_pnach_fov(self.path, 60.0)
        self.assertTrue(result.changed)
        text = self._text()
        self.assertIn("patch=0,EE,0010FE2C,word,3C010039", text)
        self.assertIn("patch=0,EE,0010FE30,word,C4207108", text)
        self.assertIn("patch=0,EE,00397108,word,42960000", text)
        # Inserted inside the ultrawide group, before the optional groups.
        self.assertLess(text.index("patch=0,EE,0010FE2C"), text.index("[60 FPS]"))
        self.assertLess(text.index("patch=0,EE,00158168"), text.index("[60 FPS]"))

    def test_patch1_fov_is_converted_with_warning(self):
        text = self._text().replace(
            "patch=0,EE,0010FE2C,word,3C010039",
            "patch=1,EE,0010FE2C,word,3C010039",
        )
        self._write_text(text)
        result = fovtool.write_pnach_fov(self.path, 60.0)
        self.assertTrue(any("patch=1/2" in warning for warning in result.warnings))
        out = self._text()
        self.assertIn("patch=0,EE,0010FE2C,word,3C010039", out)
        self.assertIn("patch=0,EE,00397108,word,42960000", out)
        self.assertNotIn("patch=1,EE,0010FE2C", out)

    def test_verify_failure_raises(self):
        real_write = fovtool.write_pnach_atomic

        def corrupting_write(path, text, **kwargs):
            result = real_write(path, text, **kwargs)
            with open(path, "r", encoding="utf-8") as handle:
                data = handle.read()
            data = data.replace("42960000", "428C0000")
            with open(path, "w", encoding="utf-8", newline="\n") as handle:
                handle.write(data)
            return result

        with mock.patch.object(fovtool, "write_pnach_atomic", corrupting_write):
            with self.assertRaises(fovtool.PnachVerifyError):
                fovtool.write_pnach_fov(self.path, 60.0)

    def test_foreign_file_refused(self):
        foreign = "gametitle=Some Other Game\n[Widescreen]\npatch=1,EE,00000000,word,00000000\n"
        self._write_text(foreign)
        before = sha(self.path)
        with self.assertRaises(fovtool.ForeignPnachError):
            fovtool.write_pnach_fov(self.path, 60.0)
        self.assertEqual(sha(self.path), before)

    def test_missing_group_raises(self):
        text = self._text().replace("[Ultrawide 21:9 3440x1440]", "[Something Else]")
        self._write_text(text)
        with self.assertRaises(fovtool.NoUltrawideGroup):
            fovtool.write_pnach_fov(self.path, 60.0)

    def test_variant_b_keeps_group_name(self):
        result = fovtool.write_pnach_fov(self.path, 55.41293, variant="B")
        self.assertFalse(any("group_renamed" in w for w in result.warnings))
        text = self._text()
        self.assertIn("[Ultrawide 21:9 3440x1440]", text)
        self.assertIn("patch=1,EE,205BC390,word,3F25A192", text)

    def test_variant_community_renames_group(self):
        result = fovtool.write_pnach_fov(self.path, 55.41293, variant="community")
        self.assertTrue(any("group_renamed" in w for w in result.warnings))
        text = self._text()
        self.assertIn("[21:9 community-style 3440x1440]", text)
        self.assertIn("patch=1,EE,205BC390,word,3F400000", text)
        self.assertIn("patch=1,EE,204CAD54,word,3FE38E39", text)

    def test_bom_and_crlf_normalized(self):
        with open(self.path, "rb") as handle:
            raw = handle.read()
        with open(self.path, "wb") as handle:
            handle.write(b"\xef\xbb\xbf" + raw.replace(b"\n", b"\r\n"))
        fovtool.write_pnach_fov(self.path, 60.0)
        with open(self.path, "rb") as handle:
            out = handle.read()
        self.assertFalse(out.startswith(b"\xef\xbb\xbf"))
        self.assertNotIn(b"\r", out)

    def test_temp_files_cleaned_up(self):
        fovtool.write_pnach_fov(self.path, 60.0)
        leftovers = [name for name in os.listdir(self.tmpdir) if ".tmp." in name]
        self.assertEqual(leftovers, [])

    def test_update_human_comment(self):
        fovtool.write_pnach_fov(self.path, 60.0)
        text = self._text()
        self.assertIn("comment=Vertical FOV 59.84 (base 75.0)", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
