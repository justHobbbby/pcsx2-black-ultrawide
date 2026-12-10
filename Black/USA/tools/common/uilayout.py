#!/usr/bin/env python3
"""Pure, Tk-free window fit/clamp geometry.

Keeps a content-sized dialog on screen without the old arbitrary 390..460 /
230 clamps. No Tk import: usable in headless tests.
"""

from __future__ import annotations


def fit_window_geometry(req_w, req_h, screen_w, screen_h,
                        margin_x: int = 32, margin_y: int = 80):
    """Return ``(w, h, x, y)`` for a requested content size.

    Margins are per side. The result never exceeds the screen minus margins
    and is centered with non-negative coordinates.
    """
    max_w = max(1, int(screen_w) - 2 * int(margin_x))
    max_h = max(1, int(screen_h) - 2 * int(margin_y))
    w = max(1, min(int(req_w), max_w))
    h = max(1, min(int(req_h), max_h))
    x = max(0, (int(screen_w) - w) // 2)
    y = max(0, (int(screen_h) - h) // 2)
    return w, h, x, y
