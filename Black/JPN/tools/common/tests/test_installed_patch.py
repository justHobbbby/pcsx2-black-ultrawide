#!/usr/bin/env python3
"""Read-only installed-patch classifier tests (statuses + no writes)."""

from __future__ import annotations

import hashlib
import os
import shutil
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
import fovtool  # noqa: E402
import pcsx2_locator  # noqa: E402

TESTDATA = os.path.join(TESTS_DIR, "testdata")


def _hash_tree(root):
    hashes = {}
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in filenames:
            path = os.path.join(dirpath, name)
            with open(path, "rb") as handle:
                hashes[os.path.relpath(path, root)] = hashlib.sha256(
                    handle.read()
                ).hexdigest()
    return hashes


class InstalledPatchTests(unittest.TestCase):
    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="installed-patch-")
        self.patches = os.path.join(self.tmpdir, "patches")
        os.makedirs(self.patches)
        self.deployed = os.path.join(self.patches, fovtool.PNACH_NAME)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)

    def config(self, patches_dir=None):
        return {
            "patches_dir": self.patches if patches_dir is None else patches_dir,
            "width": 3440,
            "height": 1440,
            "variant": "A",
        }

    def deploy(self, golden):
        shutil.copy(os.path.join(TESTDATA, golden), self.deployed)

    def inspect(self, **kwargs):
        before = _hash_tree(self.tmpdir)
        before_listing = sorted(os.listdir(self.patches))
        info = appcore.inspect_installed_patch(self.config(**kwargs))
        self.assertEqual(before, _hash_tree(self.tmpdir))
        self.assertEqual(before_listing, sorted(os.listdir(self.patches)))
        return info

    def test_variant_a_ok(self):
        self.deploy("golden_A_3440x1440.pnach")
        info = self.inspect()
        self.assertEqual(info.status, "ok")
        self.assertEqual((info.width, info.height), (3440, 1440))
        self.assertEqual(info.variant, "A")
        self.assertEqual(info.path, self.deployed)
        self.assertTrue(info.group.startswith("Ultrawide 21:9"))

    def test_variant_b_ok(self):
        self.deploy("golden_B_3440x1440.pnach")
        info = self.inspect()
        self.assertEqual(info.status, "ok")
        self.assertEqual(info.variant, "B")
        self.assertEqual((info.width, info.height), (3440, 1440))

    def test_community_ok(self):
        self.deploy("golden_COMMUNITY_3440x1440.pnach")
        info = self.inspect()
        self.assertEqual(info.status, "ok")
        self.assertEqual(info.variant, "community")
        self.assertTrue(info.group.startswith("21:9 community-style"))

    def test_foreign(self):
        with open(self.deployed, "w", encoding="utf-8") as handle:
            handle.write("gametitle=Some other game\n[Whatever]\n")
        info = self.inspect()
        self.assertEqual(info.status, "foreign")
        self.assertEqual(info.path, self.deployed)

    def test_project_file_without_group(self):
        self.deploy("golden_A_3440x1440.pnach")
        with open(self.deployed, "r", encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace("[Ultrawide 21:9 3440x1440]\n", "", 1)
        with open(self.deployed, "w", encoding="utf-8") as handle:
            handle.write(text)
        info = self.inspect()
        self.assertEqual(info.status, "no_group")

    def test_project_file_without_aspect(self):
        self.deploy("golden_A_3440x1440.pnach")
        with open(self.deployed, "r", encoding="utf-8") as handle:
            text = handle.read()
        text = text.replace("gsaspectratio=3440:1440\n", "", 1)
        with open(self.deployed, "w", encoding="utf-8") as handle:
            handle.write(text)
        info = self.inspect()
        self.assertEqual(info.status, "no_group")

    def test_missing_file(self):
        info = self.inspect()
        self.assertEqual(info.status, "missing")
        self.assertEqual(info.patches_dir, self.patches)

    def test_missing_patches_dir(self):
        settings = pcsx2_locator.PineSettings(
            False, 28011, None, None, "none"
        )
        with mock.patch.object(appcore, "_read_settings", return_value=settings), \
                mock.patch.object(appcore, "_first_patches_dir", return_value=None):
            info = appcore.inspect_installed_patch({"patches_dir": None})
        self.assertEqual(info.status, "missing")
        self.assertIsNone(info.patches_dir)


if __name__ == "__main__":
    unittest.main()
