#!/usr/bin/env python3
"""Withdrawn-window Tk layout smoke test (skips cleanly without a display)."""

from __future__ import annotations

import os
import re
import sys
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
COMMON_DIR = os.path.dirname(TESTS_DIR)
LINUX_DIR = os.path.join(os.path.dirname(COMMON_DIR), "linux")
for path in (COMMON_DIR, LINUX_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

import appcore  # noqa: E402
import fovapp  # noqa: E402

GEOMETRY_RE = re.compile(r"^(\d+)x(\d+)\+(-?\d+)\+(-?\d+)$")


def _parse_geometry(dialog):
    match = GEOMETRY_RE.match(dialog.geometry())
    if not match:
        raise AssertionError(f"unexpected geometry {dialog.geometry()!r}")
    return tuple(int(value) for value in match.groups())


class TkDialogLayoutTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not fovapp.TK_AVAILABLE:
            raise unittest.SkipTest("Tkinter is not available")
        try:
            root = fovapp.tk.Tk()
        except Exception as exc:  # no display / no Wayland session
            raise unittest.SkipTest(f"Tk cannot start: {exc}")
        root.withdraw()
        cls.root = root

    @classmethod
    def tearDownClass(cls):
        try:
            cls.root.destroy()
        except Exception:
            pass

    def setUp(self):
        cfg = {
            "patches_dir": "/tmp/black-fov-does-not-exist",
            "width": 3440,
            "height": 1440,
            "variant": "A",
            "fov": 55.41,
            "live_enabled": False,
        }
        with mock.patch.object(fovapp.FovDialog, "_start_detector",
                               lambda self: None), \
                mock.patch.object(fovapp.FovDialog, "_start_control_listener",
                                  lambda self: None):
            self.dialog = fovapp.FovDialog(self.root, cfg, None)
        self.dialog.update_idletasks()

    def tearDown(self):
        try:
            self.dialog.destroy()
        except Exception:
            pass

    def test_long_result_and_details_grow_and_scroll(self):
        dialog = self.dialog
        baseline_w = dialog.winfo_reqwidth()
        baseline_h = dialog.winfo_reqheight()
        self.assertGreater(baseline_w, 0)
        self.assertGreater(baseline_h, 0)

        # Form buttons are managed before the result.
        self.assertTrue(dialog.apply_button.winfo_manager())
        self.assertTrue(dialog.cancel_button.winfo_manager())

        result = appcore.ApplyResult(
            code="OK_LIVE",
            mode="live+pnach",
            title="Applied live and updated the patch file.",
            detail="FOV 59.84 vertical " + ("word " * 120),
            diagnostics={"payload": "x" * 4000},
        )
        dialog._show_result(result)
        dialog.update_idletasks()

        self.assertGreaterEqual(dialog.winfo_reqwidth(), baseline_w)
        self.assertGreater(dialog.winfo_reqheight(), baseline_h)
        self.assertGreater(dialog.overlay_title.winfo_reqwidth(), 0)
        self.assertGreater(dialog.overlay_detail.winfo_reqheight(), 0)

        self.assertTrue(dialog.ok_button.winfo_manager())
        self.assertTrue(dialog.details_button.winfo_manager())
        self.assertFalse(dialog.apply_button.winfo_ismapped())

        before_details_h = dialog.winfo_reqheight()
        dialog._toggle_details()
        dialog.update_idletasks()
        self.assertGreater(dialog.winfo_reqheight(), before_details_h)
        self.assertTrue(dialog.details_frame.winfo_manager())
        self.assertTrue(dialog.details_text.winfo_manager())
        self.assertTrue(dialog.details_scroll.winfo_manager())
        self.assertEqual(dialog.details_text.cget("state"), "disabled")

        # Fit to content below the screen cap.
        dialog._fit_window()
        dialog.update_idletasks()
        req_w = dialog.winfo_reqwidth()
        req_h = dialog.winfo_reqheight()
        w, h, x, y = _parse_geometry(dialog)
        screen_w = dialog.winfo_screenwidth()
        screen_h = dialog.winfo_screenheight()
        self.assertLessEqual(w, screen_w)
        self.assertLessEqual(h, screen_h)
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)
        self.assertEqual(w, req_w)
        self.assertEqual(h, req_h)

        # Force an oversized request and confirm the fit still clamps.
        dialog.details_text.configure(height=200)
        dialog.update_idletasks()
        dialog._fit_window()
        dialog.update_idletasks()
        w, h, x, y = _parse_geometry(dialog)
        self.assertLessEqual(w, screen_w)
        self.assertLessEqual(h, screen_h)
        self.assertGreaterEqual(x, 0)
        self.assertGreaterEqual(y, 0)

        # Returning to the form restores the form buttons.
        dialog._show_form()
        dialog.update_idletasks()
        self.assertTrue(dialog.apply_button.winfo_manager())
        self.assertTrue(dialog.cancel_button.winfo_manager())
        self.assertFalse(dialog.overlay.winfo_ismapped())


if __name__ == "__main__":
    unittest.main()
