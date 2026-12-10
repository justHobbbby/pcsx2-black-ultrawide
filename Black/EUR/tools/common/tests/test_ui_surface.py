#!/usr/bin/env python3
"""Static UI-surface guards for the public tree.

These are source/static checks, not runtime proof. Windows WinForms behaviour is
user-run; this test only verifies that the expected PowerShell constructs exist
and that rebuild controls are absent from the public UI.
"""

from __future__ import annotations

import unittest
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
JPN_ROOT = TESTS_DIR.parents[2]          # Black/JPN


def read(path):
    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        return handle.read()


class PublicSurfaceTests(unittest.TestCase):
    FORBIDDEN_TOKENS = (
        "RebuildBox",
        "rebuild_var",
        "rebuild_check",
        "ResolutionBox",
        "VariantBox",
        "OptionsToggle",
        "OptionsPanel",
        "Show patch options",
        "Patch options",
        "Update-BlackRebuildWarning",
        "resolution_var",
        "variant_var",
        "_parse_resolution",
        "_effective_variant",
        "_on_option_change",
        "options_frame",
        "options_button",
    )

    def setUp(self):
        self.fovapp = read(JPN_ROOT / "tools" / "linux" / "fovapp.py")
        self.fovwin = read(JPN_ROOT / "tools" / "windows" / "fov-win.ps1")
        self.common = read(JPN_ROOT / "tools" / "windows" / "common.ps1")

    def test_public_ui_has_no_rebuild_controls(self):
        for token in self.FORBIDDEN_TOKENS:
            self.assertNotIn(token, self.fovapp, token)
            self.assertNotIn(token, self.fovwin, token)

    def test_public_linux_ui_markers(self):
        for marker in ("inspect_installed_patch", "Patch:", "fov_only=True",
                       "_fit_window", "uilayout"):
            self.assertIn(marker, self.fovapp, marker)

    def test_public_windows_ui_markers(self):
        for marker in ("TableLayoutPanel", "Set-BlackFormSize", "PatchStatus",
                       "FovOnly", "Get-BlackInstalledPatch"):
            self.assertIn(marker, self.fovwin, marker)
        self.assertNotIn(
            "ClientSize = New-Object System.Drawing.Size(500, 380)",
            self.fovwin,
        )

    def test_windows_core_markers(self):
        for marker in ("HasAspect", "Get-BlackInstalledPatch", "FovOnly",
                       "ERR_NO_PATCH"):
            self.assertIn(marker, self.common, marker)

if __name__ == "__main__":
    unittest.main()
