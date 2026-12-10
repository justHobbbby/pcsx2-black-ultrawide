#!/usr/bin/env python3
"""Pure geometry tests for the responsive window fit helper."""

from __future__ import annotations

import os
import sys
import unittest

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
COMMON_DIR = os.path.dirname(TESTS_DIR)
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

import uilayout  # noqa: E402


class FitWindowGeometryTests(unittest.TestCase):
    def test_large_request_is_not_capped_to_old_bounds(self):
        self.assertEqual(
            uilayout.fit_window_geometry(600, 400, 1920, 1080),
            (600, 400, (1920 - 600) // 2, (1080 - 400) // 2),
        )

    def test_oversized_request_clamps_to_screen_minus_margins(self):
        w, h, x, y = uilayout.fit_window_geometry(3000, 2000, 1920, 1080)
        self.assertEqual(w, 1920 - 2 * 32)
        self.assertEqual(h, 1080 - 2 * 80)
        self.assertEqual(x, 32)
        self.assertEqual(y, 80)

    def test_small_request_is_preserved(self):
        self.assertEqual(
            uilayout.fit_window_geometry(200, 150, 1920, 1080),
            (200, 150, (1920 - 200) // 2, (1080 - 150) // 2),
        )

    def test_centering_is_never_negative(self):
        for req_w, req_h in ((10, 10), (5000, 5000), (2000, 1000)):
            w, h, x, y = uilayout.fit_window_geometry(
                req_w, req_h, 1920, 1080
            )
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)

    def test_zero_and_negative_requests_return_at_least_one_pixel(self):
        for req_w, req_h in ((0, 0), (-10, -20)):
            w, h, x, y = uilayout.fit_window_geometry(
                req_w, req_h, 1920, 1080
            )
            self.assertGreaterEqual(w, 1)
            self.assertGreaterEqual(h, 1)
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)

    def test_tiny_screen_still_returns_positive_geometry(self):
        w, h, _x, _y = uilayout.fit_window_geometry(500, 500, 10, 10)
        self.assertEqual((w, h), (1, 1))


if __name__ == "__main__":
    unittest.main()
