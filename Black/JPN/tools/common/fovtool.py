#!/usr/bin/env python3
"""Generate and edit PCSX2 pnach files for BLACK (Japan).

This module owns the *math* (IEEE-754 float32, Hor+ aspect constants, the
``lui`` snap grid), pnach *generation* (byte-identical to the contract goldens),
authoritative pnach *reading*, and in-place atomic *editing* with foreign-file
safety.

The single source of game constants is ``black_profile.json`` beside this
module; the contract is locked and must not be rewritten by this code.

Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import configparser
import hashlib
import json
import math
import os
import re
import struct
import sys
from dataclasses import dataclass, field
from typing import Iterable, Optional

# ---------------------------------------------------------------------------
# Contract constants (ARCHITECTURE.md 3, 4; invariant 3)
# ---------------------------------------------------------------------------
SERIAL = "SLPM-66354"
CRC = "B3A9F9ED"
PNACH_NAME = f"{SERIAL}_{CRC}.pnach"
GAME_TITLE = "BLACK (Japan)"
# The project marker used for foreign-file safety: every shipped pnach has a
# ``gametitle=`` line containing this exact substring.
PROJECT_MARKER = f"{GAME_TITLE} {SERIAL} {CRC}"

FOV_INIT_ADDR = 0x0010FE2C
FOV_ADS_ADDR = 0x00158168
FOV_ADDRESSES = (FOV_INIT_ADDR, FOV_ADS_ADDR)
FOV_LITERAL_ADDR = 0x00397108
FOV_BRIDGE_ADDRESSES = (
    FOV_INIT_ADDR,
    FOV_INIT_ADDR + 4,
    FOV_ADS_ADDR,
    FOV_ADS_ADDR + 4,
)

PROFILE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                            "black_profile.json")
TOOLS_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Defaults mirrored from the profile; the profile is authoritative and loaded
# lazily so tests can point at a temporary copy if needed.
_FALLBACK_DEFAULT_BASE = 70.0
_FALLBACK_UI_MIN_V = 30.0
_FALLBACK_UI_MAX_V = 100.0
_FALLBACK_VALIDATION = (5.0, 170.0)

# lui at,0x428C -> 0x3C01428C == 70.0 deg. This is the original instruction
# word for both FOV sites.
DEFAULT_WORD = "3C01428C"

VARIANTS = ("A", "B", "community")

_PROFILE_CACHE: dict | None = None


# ---------------------------------------------------------------------------
# Errors
# ---------------------------------------------------------------------------
class PnachError(Exception):
    """Base class for pnach problems."""

    code = "ERR_PNACH"


class NoUltrawideGroup(PnachError):
    """The file is ours but has no active ultrawide group to edit."""

    code = "ERR_NO_GROUP"


class ForeignPnachError(PnachError):
    """The destination exists but is not one of this project's pnach files."""

    code = "ERR_FOREIGN_FILE"


class PnachVerifyError(PnachError):
    """The file was written but the read-back did not match."""

    code = "ERR_PNACH_VERIFY"


# ---------------------------------------------------------------------------
# Profile access
# ---------------------------------------------------------------------------
def load_profile(path: str | None = None) -> dict:
    """Load the locked JSON profile (read-only contract)."""
    with open(path or PROFILE_PATH, "r", encoding="ascii") as handle:
        return json.load(handle)


def profile() -> dict:
    global _PROFILE_CACHE
    if _PROFILE_CACHE is None:
        _PROFILE_CACHE = load_profile()
    return _PROFILE_CACHE


def default_base() -> float:
    return float(profile().get("fov", {}).get("default_base", _FALLBACK_DEFAULT_BASE))


def ui_limits() -> tuple[float, float]:
    fov = profile().get("fov", {})
    return (
        float(fov.get("ui_min_v", _FALLBACK_UI_MIN_V)),
        float(fov.get("ui_max_v", _FALLBACK_UI_MAX_V)),
    )


def validation_limits() -> tuple[float, float]:
    lo, hi = profile().get("validation", {}).get(
        "fov_degrees_range", list(_FALLBACK_VALIDATION)
    )
    return float(lo), float(hi)


# ---------------------------------------------------------------------------
# IEEE-754 float32 helpers
# ---------------------------------------------------------------------------
def f32(value: float) -> float:
    """Round a Python float to IEEE-754 single precision."""
    return struct.unpack("<f", struct.pack("<f", float(value)))[0]


def f32_bits(value: float) -> int:
    """Return the 32-bit little-endian integer representation of a float32."""
    return struct.unpack("<I", struct.pack("<f", f32(value)))[0]


def bits_to_f32(bits: int) -> float:
    """Interpret a 32-bit integer as an IEEE-754 float32."""
    return struct.unpack("<f", struct.pack("<I", bits & 0xFFFFFFFF))[0]


def snap_lui(value: float) -> tuple[int, int]:
    """Round a float32 so its low 16 mantissa bits are zero (lui-only word).

    Returns ``(snapped_bits, high16)`` using nearest rounding:
    ``(bits + 0x8000) & 0xFFFF0000``.
    """
    bits = (f32_bits(value) + 0x8000) & 0xFFFF0000
    return bits, bits >> 16


# ---------------------------------------------------------------------------
# Formatting helpers
# ---------------------------------------------------------------------------
def u32_hex(value: int) -> str:
    """Bare 8-digit uppercase hex (no ``0x``), as PCSX2 expects."""
    return f"{value & 0xFFFFFFFF:08X}"


def fmt_num(value: float) -> str:
    """Format a number without a needless trailing ``.0``."""
    rounded = round(float(value), 3)
    if abs(rounded - round(rounded)) < 1e-9:
        return str(int(round(rounded)))
    text = f"{rounded:.3f}".rstrip("0").rstrip(".")
    return text or "0"


# ---------------------------------------------------------------------------
# Aspect / FOV math
# ---------------------------------------------------------------------------
def vcoef_for(variant: str, aspect_used: float) -> float:
    """FOV coefficient: A/B use p/a = 0.75; community uses 1.75/(16/9)."""
    variant = _norm_variant(variant)
    if variant == "community":
        return 1.75 / (16.0 / 9.0)
    return 0.75


def base_from_vfov(v: float, vcoef: float) -> float:
    """Inverse of the Hor+ relation: f12 = 2*atan(tan(V/2)/vcoef)."""
    return math.degrees(
        2.0 * math.atan(math.tan(math.radians(float(v) / 2.0)) / float(vcoef))
    )


def vfov_from_base(base: float, vcoef: float) -> float:
    """V = 2*atan(vcoef*tan(f12/2))."""
    return math.degrees(
        2.0 * math.atan(float(vcoef) * math.tan(math.radians(float(base) / 2.0)))
    )


def hfov_from_vfov(v: float, aspect_used: float) -> float:
    """Horizontal FOV from vertical FOV and a display aspect (H = 2*atan(tan(V/2)*A))."""
    return math.degrees(
        2.0 * math.atan(math.tan(math.radians(float(v) / 2.0)) * float(aspect_used))
    )


@dataclass(frozen=True)
class SnapResult:
    requested_v: float
    base: float
    base_bits: int
    snapped_bits: int
    used_base: float
    used_v: float
    residual_v: float
    pnach_word: int
    lui_hi16: int


def snap_base(v: float, vcoef: float) -> SnapResult:
    """Snap a requested vertical FOV to the ``lui`` 1/256 grid."""
    requested_v = float(v)
    base = base_from_vfov(requested_v, vcoef)
    base_bits = f32_bits(base)
    snapped_bits, hi16 = snap_lui(base)
    used_base = bits_to_f32(snapped_bits)
    used_v = vfov_from_base(used_base, vcoef)
    return SnapResult(
        requested_v=requested_v,
        base=base,
        base_bits=base_bits,
        snapped_bits=snapped_bits,
        used_base=used_base,
        used_v=used_v,
        residual_v=used_v - requested_v,
        pnach_word=0x3C010000 | hi16,
        lui_hi16=hi16,
    )


def fov_bridge_words() -> dict[str, int]:
    """Return the static ``lui``/``lwc1`` bridge words.

    The original code materializes an FOV literal in ``$at`` with
    ``lui; mtc1``. The bridge keeps ``$at`` pointed at a writable EE-RAM float
    and loads it directly with ``lwc1``. The bridge is installed once by the
    pnach; live changes only update the literal, so game code never races an
    old immediate against a newly written player FOV.
    """
    hi = (FOV_LITERAL_ADDR >> 16) & 0xFFFF
    lo = FOV_LITERAL_ADDR & 0xFFFF
    at = 1
    return {
        "literal_addr": FOV_LITERAL_ADDR,
        "lui_at": 0x3C000000 | (at << 16) | hi,
        "load_f0": 0xC4000000 | (at << 21) | lo,
        "load_f12": 0xC4000000 | (at << 21) | (12 << 16) | lo,
    }


@dataclass(frozen=True)
class AspectConst:
    A: float
    a_hex: str
    p_hex: str
    k_hex: str
    vcoef: float
    aspect_used: float


def _norm_variant(variant: str) -> str:
    text = str(variant).strip()
    lowered = text.lower()
    if lowered == "a":
        return "A"
    if lowered == "b":
        return "B"
    if lowered in ("community", "c"):
        return "community"
    raise ValueError(f"unknown variant {variant!r} (expected A, B or community)")


def aspect_constants(width: int, height: int, variant: str) -> AspectConst:
    """Compute the pnach aspect words for a display resolution and variant.

    The pnach words are rounded from the *exact* double aspect ratio (not from
    the already-rounded float32 A); this is required to reproduce the golden
    bytes at 3840x1600.
    """
    if width <= 0 or height <= 0:
        raise ValueError("width and height must be positive")
    variant = _norm_variant(variant)

    if variant == "community":
        aspect_used = 16.0 / 9.0
        return AspectConst(
            A=f32(aspect_used),
            a_hex=u32_hex(f32_bits(aspect_used)),
            p_hex=u32_hex(f32_bits(1.75)),
            k_hex=u32_hex(f32_bits(0.75)),
            vcoef=vcoef_for("community", aspect_used),
            aspect_used=aspect_used,
        )

    aspect = float(width) / float(height)
    p = 0.75 * aspect
    if variant == "B":
        k = 1.0 / math.sqrt(aspect)
    else:
        k = (4.0 / 3.0) / aspect
    return AspectConst(
        A=f32(aspect),
        a_hex=u32_hex(f32_bits(aspect)),
        p_hex=u32_hex(f32_bits(p)),
        k_hex=u32_hex(f32_bits(k)),
        vcoef=vcoef_for(variant, aspect),
        aspect_used=aspect,
    )


def group_name(width: int, height: int, variant: str) -> str:
    variant = _norm_variant(variant)
    if variant == "community":
        return f"21:9 community-style {int(width)}x{int(height)}"
    return f"Ultrawide 21:9 {int(width)}x{int(height)}"


# ---------------------------------------------------------------------------
# Pnach generation
# ---------------------------------------------------------------------------
_HEADER_RE = re.compile(r"^\[(.+)\]\s*$")
_FOV_LITERAL_RE = re.compile(
    r"^patch=([0-2]),EE,(00397108),word,([0-9A-Fa-f]{8})(.*)$"
)
_FOV_BRIDGE_LINE_RE = re.compile(
    r"^patch=([0-2]),EE,(0010FE2C|0010FE30|00158168|0015816C),"
    r"word,([0-9A-Fa-f]{8})(.*)$"
)
_FOV_ANY_LINE_RE = re.compile(
    r"^patch=([0-2]),EE,"
    r"(00397108|0010FE2C|0010FE30|00158168|0015816C),"
    r"word,([0-9A-Fa-f]{8})(.*)$"
)
_ASPECT_RE = re.compile(r"^gsaspectratio=(\d+):(\d+)\s*$", re.MULTILINE)


def _default_vfov(vcoef: float) -> float:
    return vfov_from_base(default_base(), vcoef)


def _uw_header_comments(width: int, height: int, variant: str) -> list[str]:
    if variant == "community":
        return [
            "comment=21:9 community-style patch: 16:9 projection with a 1.75 "
            "FOV factor, stretched to the panel. Enable exactly ONE ultrawide "
            "group and disable the official \"Widescreen 16:9\" group. FOV "
            "uses a boot-installed live bridge; every bridge line is patch=0.",
            "comment=Constants: A=W/H=3FE38E39 (16:9 kept), p=3A/4=3FE00000 "
            "(1.75), k=3F400000 (0.75). The 16:9 image is stretched to the "
            "panel by gsaspectratio.",
        ]
    # A and B share the same global comment block; it always reports the
    # linear k=(4/3)/A value even for variant B (see the contract goldens).
    linear = aspect_constants(width, height, "A")
    return [
        "comment=21:9 true-aspect (Hor+) patch, derived from the official "
        "PCSX2 16:9 patch. Enable exactly ONE ultrawide group and disable the "
        "official \"Widescreen 16:9\" group. FOV uses a boot-installed live "
        "bridge; every bridge line is patch=0.",
        "comment=Constants: A=W/H={a}, p=3A/4={p}, k=(4/3)/A={k}. At 16:9 "
        "these reduce exactly to the official 3FE38E39 / 3FAAAAAB / 3F400000.".format(
            a=linear.a_hex,
            p=linear.p_hex,
            k=linear.k_hex,
        ),
    ]


def render_fov_bridge(used_base: float, literal_bits: int) -> list[str]:
    """Render the static code bridge plus its one shared live float."""
    bridge = fov_bridge_words()
    return [
        "// --- vertical FOV: static bridge + one live-loaded float ---",
        "// The original lui/mtc1 pairs now load a writable float from "
        f"0x{FOV_LITERAL_ADDR:08X}.",
        "// patch=0 installs the bridge once; the tool updates only the "
        "literal slot at runtime.",
        f"patch=0,EE,{FOV_INIT_ADDR:08X},word,{u32_hex(bridge['lui_at'])} "
        "// spawn/level init: lui at,literal-high",
        f"patch=0,EE,{FOV_INIT_ADDR + 4:08X},word,{u32_hex(bridge['load_f0'])} "
        "// spawn/level init: lwc1 f0,literal-low(at)",
        f"patch=0,EE,{FOV_ADS_ADDR:08X},word,{u32_hex(bridge['lui_at'])} "
        "// ADS/zoom setter: lui at,literal-high",
        f"patch=0,EE,{FOV_ADS_ADDR + 4:08X},word,{u32_hex(bridge['load_f12'])} "
        "// ADS/zoom setter: lwc1 f12,literal-low(at)",
        f"patch=0,EE,{FOV_LITERAL_ADDR:08X},word,{u32_hex(literal_bits)} "
        f"// shared live FOV base {used_base:.1f}  (tool edits only this)",
    ]


def render_uw_group(width: int, height: int, vfov: float | None, variant: str) -> list[str]:
    """Render the single ultrawide group as a list of lines (no trailing blank)."""
    variant = _norm_variant(variant)
    ac = aspect_constants(width, height, variant)
    requested = _default_vfov(ac.vcoef) if vfov is None else float(vfov)
    snap = snap_base(requested, ac.vcoef)
    used_v = snap.used_v
    used_base = snap.used_base
    horizontal = hfov_from_vfov(used_v, ac.aspect_used)
    fov_words = render_fov_bridge(used_base, snap.snapped_bits)

    if variant == "community":
        lines = [
            f"[{group_name(width, height, variant)}]",
            "author=community 16:9 + 1.75 method; JP translation and packaging "
            "by this project",
            "description=Enable EXACTLY ONE ultrawide group. Disable the "
            "official \"Widescreen 16:9\" group. Community-style fallback: keep "
            "the official 16:9 aspect words, set the 1.75 FOV factor, and "
            "stretch the output to the panel.",
            f"gsaspectratio={int(width)}:{int(height)}",
            "comment=Vertical FOV {v:.2f} (base {b:.1f}) ; horizontal ~{h:.2f} "
            "; A={a:.6f}".format(v=used_v, b=used_base, h=horizontal,
                                  a=ac.aspect_used),
            "// --- widescreen enable flags (data words, not code) ---",
            "patch=1,EE,203BF03C,word,00000001 // 0 -> 1 : global .data widescreen flag",
            "patch=1,EE,204BC950,word,00000001 // 0 -> 1 : secondary manager widescreen flag (heap)",
            "patch=1,EE,204BD98C,word,00000001 // 0 -> 1 : render/camera manager +0xC flag",
            "// --- projection / camera constants (data floats) ---",
            "patch=1,EE,204CAD54,word,3FE38E39 // camera0 +0x74 aspect 16:9 kept",
            "patch=1,EE,204CADF0,word,3FE00000 // camera1 +0x70 Hor+ factor 1.75       (16:9 was 3FAAAAAB)",
            "patch=1,EE,204CADF4,word,3FE38E39 // camera1 +0x74 aspect 16:9 kept",
            "patch=1,EE,204CAE94,word,3FE38E39 // camera2 +0x74 aspect 16:9 kept",
            "patch=1,EE,205BC390,word,3F400000 // HUD x shrink k=0.75 (16:9 kept)",
            *fov_words,
        ]
        return lines

    desc = "linear k" if variant == "A" else "1/sqrt(A)"
    lines = [
        f"[{group_name(width, height, variant)}]",
        "author=derived from the official PCSX2 16:9 patch (No.47 / Arapapa); "
        "21:9 derivation and FOV knob by this project",
        "description=Enable EXACTLY ONE ultrawide group. Disable the official "
        "\"Widescreen 16:9\" group. Leave the optional groups off until the "
        "aspect pass is clean. HUD shrink = {d} (variant {v}).".format(
            d=desc, v=variant),
        f"gsaspectratio={int(width)}:{int(height)}",
        "comment=Vertical FOV {v:.2f} (base {b:.1f}) ; horizontal ~{h:.2f} "
        "; A={a:.6f}".format(v=used_v, b=used_base, h=horizontal,
                              a=ac.aspect_used),
        "// --- widescreen enable flags (data words, not code) ---",
        "patch=1,EE,203BF03C,word,00000001 // 0 -> 1 : global .data widescreen flag",
        "patch=1,EE,204BC950,word,00000001 // 0 -> 1 : secondary manager widescreen flag (heap)",
        "patch=1,EE,204BD98C,word,00000001 // 0 -> 1 : render/camera manager +0xC flag",
        "// --- projection / camera constants (data floats) ---",
        "patch=1,EE,204CAD54,word,{a} // camera0 +0x74 aspect A            (16:9 was 3FE38E39)".format(
            a=ac.a_hex),
        "patch=1,EE,204CADF0,word,{p} // camera1 +0x70 Hor+ factor p=3A/4   (16:9 was 3FAAAAAB)".format(
            p=ac.p_hex),
        "patch=1,EE,204CADF4,word,{a} // camera1 +0x74 aspect A            (16:9 was 3FE38E39)".format(
            a=ac.a_hex),
        "patch=1,EE,204CAE94,word,{a} // camera2 +0x74 aspect A            (16:9 was 3FE38E39)".format(
            a=ac.a_hex),
        "patch=1,EE,205BC390,word,{k} // HUD x shrink k=(4/3)/A             (16:9 was 3F400000)".format(
            k=ac.k_hex),
        *fov_words,
    ]
    return lines


# Optional groups are identical across variants (ARCHITECTURE.md 4.2).
_OPTIONAL_GROUPS = [
    [
        "[60 FPS]",
        "author=Gabominated",
        "description=Optional, leave off for the first pass. Native 60 FPS; "
        "may need EE overclock (~180%). Test separately.",
        "patch=1,EE,001C5C38,word,24040001 //24040002",
        "patch=1,EE,001251B4,word,24040001 //24040002",
        "patch=1,EE,00102648,word,2404003C //2404001E",
        "patch=1,EE,001251A0,word,2410003C //2410001E",
    ],
    [
        "[Video Mode]",
        "author=Gabominated",
        "description=Optional. Always show the standard 480p video selector.",
        "patch=1,EE,003BE924,word,00000001",
    ],
    [
        "[No Blur While Reload]",
        "author=Gabominated",
        "description=Optional. Remove the reload blur.",
        "patch=1,EE,005721D4,word,00000000",
    ],
]


def render_optional_groups() -> list[str]:
    lines: list[str] = []
    for index, group in enumerate(_OPTIONAL_GROUPS):
        if index:
            lines.append("")
        lines.extend(group)
    return lines


def generate_pnach(
    width: int,
    height: int,
    vfov: float | None = None,
    variant: str = "A",
    *,
    title: str | None = None,
    include_optional: bool = True,
) -> tuple[str, dict]:
    """Generate a complete pnach text and derived info.

    The output is byte-identical to the contract goldens for the shipped
    resolution/variant combinations.
    """
    variant = _norm_variant(variant)
    width = int(width)
    height = int(height)
    ac = aspect_constants(width, height, variant)
    requested = _default_vfov(ac.vcoef) if vfov is None else float(vfov)
    snap = snap_base(requested, ac.vcoef)

    gametitle = "gametitle={title} {s} {c} {w}x{h}".format(
        title=title if title is not None else GAME_TITLE,
        s=SERIAL, c=CRC, w=width, h=height,
    )
    lines = [gametitle]
    lines.extend(_uw_header_comments(width, height, variant))
    lines.append("")
    lines.extend(render_uw_group(width, height, vfov, variant))
    if include_optional:
        lines.append("")
        lines.extend(render_optional_groups())
    text = "\n".join(lines) + "\n"

    info = {
        "width": width,
        "height": height,
        "variant": variant,
        "group": group_name(width, height, variant),
        "requested_v": requested,
        "used_v": snap.used_v,
        "used_base": snap.used_base,
        "residual_v": snap.residual_v,
        "hfov": hfov_from_vfov(snap.used_v, ac.aspect_used),
        "aspect_used": ac.aspect_used,
        "base_bits": snap.base_bits,
        "snapped_bits": snap.snapped_bits,
        "fov_word": snap.pnach_word,
        "fov_literal_word": snap.snapped_bits,
        "fov_literal_addr": FOV_LITERAL_ADDR,
        "a_hex": ac.a_hex,
        "p_hex": ac.p_hex,
        "k_hex": ac.k_hex,
        "path": None,
    }
    return text, info


# ---------------------------------------------------------------------------
# Pnach reading
# ---------------------------------------------------------------------------
@dataclass
class PnachFov:
    path: Optional[str]
    base: float
    base_bits: int
    pnach_word: int
    addresses: list[int]
    variant: str
    width: int
    height: int
    group: Optional[str]
    warnings: list[str] = field(default_factory=list)


def _read_text_file(path: str) -> str:
    with open(path, "rb") as handle:
        raw = handle.read()
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PnachError(f"cannot decode {path} as UTF-8: {exc}") from exc


def _find_aspect(text: str) -> tuple[int, int] | None:
    match = _ASPECT_RE.search(text)
    if not match:
        return None
    return int(match.group(1)), int(match.group(2))


def _find_active_group(text: str) -> str | None:
    for line in text.splitlines():
        match = _HEADER_RE.match(line.strip())
        if not match:
            continue
        name = match.group(1)
        if name.startswith("Ultrawide 21:9") or name.startswith("21:9 community-style"):
            return name
    return None


def _hud_word(text: str) -> int | None:
    match = re.search(r"^patch=1,EE,205BC390,word,([0-9A-Fa-f]{8})", text, re.MULTILINE)
    return int(match.group(1), 16) if match else None


def detect_variant(pnach) -> str:
    """Return ``A``/``B``/``community``/``unknown`` for text, a path, or PnachFov."""
    if isinstance(pnach, PnachFov):
        text = getattr(pnach, "_text", None)
        if text is None and pnach.path and os.path.isfile(pnach.path):
            text = _read_text_file(pnach.path)
        variant = pnach.variant
        if variant in VARIANTS:
            return variant
    else:
        text = _coerce_text(pnach)
    if text is None:
        return "unknown"

    group = _find_active_group(text)
    if group and group.startswith("21:9 community-style"):
        return "community"
    aspect = _find_aspect(text)
    hud = _hud_word(text)
    if aspect and hud is not None:
        k1 = int(aspect_constants(aspect[0], aspect[1], "A").k_hex, 16)
        k2 = int(aspect_constants(aspect[0], aspect[1], "B").k_hex, 16)
        if hud == k2 and hud != k1:
            return "B"
        if hud == k1:
            return "A"
    if group and group.startswith("Ultrawide 21:9"):
        return "A"
    return "unknown"


def _coerce_text(source) -> str | None:
    if source is None:
        return None
    if isinstance(source, bytes):
        return source.decode("utf-8-sig", "replace")
    text = str(source)
    if "\n" in text or "\r" in text or "patch=" in text or "gametitle=" in text:
        return text
    if os.path.isfile(text):
        return _read_text_file(text)
    return text


def read_pnach_fov(path: str) -> PnachFov | None:
    """Read the authoritative FOV value from a pnach.

    New patches store the float in the shared live literal. Legacy patches
    encode only the high 16 bits in the two ``lui`` instructions; those remain
    readable for migration. The human ``comment=Vertical FOV`` line is never
    authoritative.
    """
    if not path or not os.path.isfile(path):
        return None
    text = _read_text_file(path)
    warnings: list[str] = []

    bridge_words: dict[int, int] = {}
    literal_words: dict[int, int] = {}
    for line in text.splitlines():
        match = _FOV_BRIDGE_LINE_RE.match(line)
        if match:
            bridge_words[int(match.group(2), 16)] = int(match.group(3), 16)
            continue
        match = _FOV_LITERAL_RE.match(line)
        if match:
            literal_words[int(match.group(2), 16)] = int(match.group(3), 16)

    if not bridge_words and not literal_words:
        return None

    bridge = fov_bridge_words()
    literal_word = literal_words.get(FOV_LITERAL_ADDR)
    if literal_word is not None:
        base_bits = literal_word
        expected_code = {
            FOV_INIT_ADDR: bridge["lui_at"],
            FOV_INIT_ADDR + 4: bridge["load_f0"],
            FOV_ADS_ADDR: bridge["lui_at"],
            FOV_ADS_ADDR + 4: bridge["load_f12"],
        }
        missing = [addr for addr in expected_code if bridge_words.get(addr) != expected_code[addr]]
        if missing:
            warnings.append(
                "live FOV bridge is incomplete or stale at "
                + ", ".join(f"0x{addr:08X}" for addr in missing)
                + "; restart with the updated patch"
            )
    else:
        chosen = None
        if FOV_INIT_ADDR in bridge_words:
            chosen = FOV_INIT_ADDR
        elif FOV_ADS_ADDR in bridge_words:
            chosen = FOV_ADS_ADDR
        if chosen is None:
            return None
        if FOV_INIT_ADDR in bridge_words and FOV_ADS_ADDR in bridge_words:
            if bridge_words[FOV_INIT_ADDR] != bridge_words[FOV_ADS_ADDR]:
                warnings.append(
                    "the two legacy FOV lines disagree; using 0x0010FE2C "
                    "as authoritative"
                )
        # Legacy lui at,0xHHHH -> float bits 0xHHHH0000.
        base_bits = (bridge_words[chosen] & 0xFFFF) << 16
        warnings.append("legacy immediate FOV patch; apply once to install the live bridge")

    pnach_word = 0x3C010000 | (base_bits >> 16)
    base = bits_to_f32(base_bits)
    aspect = _find_aspect(text)
    width, height = aspect if aspect else (0, 0)
    group = _find_active_group(text)

    result = PnachFov(
        path=path,
        base=base,
        base_bits=base_bits,
        pnach_word=pnach_word,
        addresses=list(literal_words.keys()) + list(bridge_words.keys()),
        variant=detect_variant(text),
        width=width,
        height=height,
        group=group,
        warnings=warnings,
    )
    # Keep the parsed text for detect_variant(PnachFov) without re-reading.
    setattr(result, "_text", text)
    return result


def read_aspect(path: str) -> tuple[int, int] | None:
    if not path or not os.path.isfile(path):
        return None
    try:
        return _find_aspect(_read_text_file(path))
    except (OSError, PnachError):
        return None


def find_deployed(patches_dir: str | None) -> str | None:
    """Return ``<patches_dir>/SLPM-66354_B3A9F9ED.pnach`` if present."""
    if not patches_dir:
        return None
    path = os.path.join(patches_dir, PNACH_NAME)
    return path if os.path.isfile(path) else None


# ---------------------------------------------------------------------------
# In-place editing
# ---------------------------------------------------------------------------
@dataclass
class WriteResult:
    path: str
    changed: bool
    backup: Optional[str]
    warnings: list[str]
    sha256_before: str
    sha256_after: str
    used_v: float
    used_base: float


_DATA_WORD_ADDRS = (0x204CAD54, 0x204CADF0, 0x204CADF4, 0x204CAE94, 0x205BC390)
_DATA_LINE_RE = re.compile(
    r"^(patch=[0-2],EE,(204CAD54|204CADF0|204CADF4|204CAE94|205BC390),word,)"
    r"([0-9A-Fa-f]{8})(.*)$"
)


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _atomic_write(path: str, data: bytes) -> None:
    directory = os.path.dirname(os.path.abspath(path)) or "."
    base = os.path.basename(path)
    tmp = os.path.join(directory, f".{base}.tmp.{os.getpid()}")
    try:
        with open(tmp, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
        try:
            dir_fd = os.open(directory, os.O_RDONLY)
            try:
                os.fsync(dir_fd)
            finally:
                os.close(dir_fd)
        except OSError:
            pass
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_pnach_atomic(path: str, text: str, *, make_backup: bool = True) -> str:
    """Atomically write ``text`` to ``path``.

    Backs the previous non-empty file up to ``<path>.bak`` when it differs.
    Returns the backup path (or ``""`` when no backup was made).
    """
    if not text.endswith("\n"):
        text += "\n"
    new = text.encode("utf-8")

    old = b""
    if os.path.exists(path):
        with open(path, "rb") as handle:
            old = handle.read()

    if old == new:
        return ""

    backup_path = ""
    if make_backup and old:
        backup_path = path + ".bak"
        _atomic_write(backup_path, old)

    _atomic_write(path, new)
    return backup_path


def _capture_foreign_headers(text: str, active: str) -> list[str]:
    headers: list[str] = []
    for line in text.splitlines():
        match = _HEADER_RE.match(line.strip())
        if not match:
            continue
        name = match.group(1)
        if name == active:
            continue
        headers.append(line.strip())
    return headers


def _group_bounds(lines: list[str]) -> tuple[int, int] | None:
    start = None
    for index, line in enumerate(lines):
        match = _HEADER_RE.match(line.strip())
        if not match:
            continue
        name = match.group(1)
        if name.startswith("Ultrawide 21:9") or name.startswith("21:9 community-style"):
            start = index
            break
    if start is None:
        return None
    end = len(lines)
    for index in range(start + 1, len(lines)):
        if _HEADER_RE.match(lines[index].strip()):
            end = index
            break
    return start, end


def _replace_fov_bridge(
    lines: list[str],
    literal_bits: int,
    used_base: float,
    warnings: list[str],
) -> None:
    """Replace legacy immediates with the canonical static live bridge."""
    bounds = _group_bounds(lines)
    assert bounds is not None
    start, end = bounds

    legacy_comment_prefixes = (
        "// --- vertical FOV base (code immediates",
        "// lui at,0x428C == 70.0 deg.",
        "// re-applied every vsync and would overwrite",
    )
    bridge_prefixes = (
        "// --- vertical FOV: static bridge",
        "// The original lui/mtc1 pairs now load",
        "// patch=0 installs the bridge once",
    )
    remove_indices: list[int] = []
    first = None
    for index, line in enumerate(lines):
        match = _FOV_ANY_LINE_RE.match(line)
        managed_comment = (
            line.startswith(legacy_comment_prefixes)
            or line.startswith(bridge_prefixes)
        )
        if match:
            flag = match.group(1)
            if flag != "0":
                warnings.append(
                    "converted a patch=1/2 FOV line to patch=0 "
                    "(the bridge must be installed once, not every frame)"
                )
            remove_indices.append(index)
            first = index if first is None else min(first, index)
        elif managed_comment and start < index < end:
            remove_indices.append(index)
            first = index if first is None else min(first, index)

    block = render_fov_bridge(used_base, literal_bits)
    if remove_indices:
        insert_at = first if first is not None else remove_indices[0]
        for index in reversed(remove_indices):
            del lines[index]
        lines[insert_at:insert_at] = block
        return

    # No managed FOV lines remain: put the block after the last existing patch
    # in the ultrawide group, or immediately after the group header.
    insert_at = start
    for index in range(start + 1, end):
        if lines[index].startswith("patch="):
            insert_at = index
    lines[insert_at + 1:insert_at + 1] = block


def write_pnach_fov(
    path: str,
    vfov: float,
    *,
    variant: str | None = None,
    make_backup: bool = True,
) -> WriteResult:
    """Edit the FOV lines of an existing project pnach in place.

    Preserves unknown groups/lines, forces the two FOV lines to ``patch=0``,
    updates the human FOV comment, optionally rewrites the variant's data words
    and group name, writes atomically and verifies the result.
    """
    if not os.path.isfile(path):
        raise FileNotFoundError(path)

    with open(path, "rb") as handle:
        old_raw = handle.read()
    if old_raw:
        decoded_probe = old_raw.decode("utf-8-sig", "replace")
        if PROJECT_MARKER not in decoded_probe:
            raise ForeignPnachError(
                f"{path} exists but is not a BLACK (Japan) project patch"
            )

    try:
        text = old_raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise PnachError(f"cannot decode {path} as UTF-8: {exc}") from exc
    text = text.replace("\r\n", "\n").replace("\r", "\n")

    lines = text.splitlines()
    warnings: list[str] = []

    bounds = _group_bounds(lines)
    if bounds is None:
        raise NoUltrawideGroup(
            f"{path} has no 'Ultrawide 21:9' group to update"
        )
    start, end = bounds
    active = _HEADER_RE.match(lines[start].strip()).group(1)
    foreign_headers = _capture_foreign_headers(text, active)

    aspect = _find_aspect(text)
    if aspect is None:
        warnings.append("no gsaspectratio found; assuming 3440x1440")
        aspect = (3440, 1440)
    width, height = aspect

    old_variant = detect_variant(text)
    target_variant = _norm_variant(variant) if variant is not None else (
        old_variant if old_variant in VARIANTS else "A"
    )
    ac = aspect_constants(width, height, target_variant)
    snap = snap_base(float(vfov), ac.vcoef)
    used_v = snap.used_v
    used_base = snap.used_base
    horizontal = hfov_from_vfov(used_v, ac.aspect_used)

    # 1/2. Install the canonical static bridge and update its one live float.
    # Legacy immediate patches are migrated here; the new behavior becomes
    # active on the next game boot.
    _replace_fov_bridge(lines, snap.snapped_bits, used_base, warnings)

    # 3. Update the human Vertical FOV comment in the active group.
    bounds = _group_bounds(lines)
    assert bounds is not None
    start, end = bounds
    vcomment = (
        "comment=Vertical FOV {v:.2f} (base {b:.1f}) ; horizontal ~{h:.2f} "
        "; A={a:.6f}".format(v=used_v, b=used_base, h=horizontal, a=ac.aspect_used)
    )
    comment_index = None
    for index in range(start + 1, end):
        if lines[index].startswith("comment=") and "Vertical FOV" in lines[index]:
            comment_index = index
            break
    if comment_index is not None:
        lines[comment_index] = vcomment
    else:
        anchor = start
        for index in range(start + 1, end):
            stripped = lines[index]
            if stripped.startswith("description=") or stripped.startswith("gsaspectratio="):
                anchor = index
        lines.insert(anchor + 1, vcomment)

    # 4. Rewrite the variant's data words and the group header when requested.
    renamed = False
    if variant is not None:
        bounds = _group_bounds(lines)
        assert bounds is not None
        start, end = bounds
        new_name = group_name(width, height, target_variant)
        old_name = _HEADER_RE.match(lines[start].strip()).group(1)
        if old_name != new_name:
            lines[start] = f"[{new_name}]"
            renamed = True
            warnings.append(
                f"group_renamed: renamed '{old_name}' to '{new_name}'; "
                "re-select the group in PCSX2"
            )
        word_map = {
            0x204CAD54: ac.a_hex,
            0x204CADF0: ac.p_hex,
            0x204CADF4: ac.a_hex,
            0x204CAE94: ac.a_hex,
            0x205BC390: ac.k_hex,
        }
        for index in range(start, len(lines)):
            match = _DATA_LINE_RE.match(lines[index])
            if not match:
                continue
            prefix, addr_text, _old, rest = match.groups()
            addr = int(addr_text, 16)
            if addr in word_map:
                lines[index] = f"{prefix}{word_map[addr]}{rest}"

    new_text = "\n".join(lines) + "\n"
    new_bytes = new_text.encode("utf-8")
    sha_before = _sha256_bytes(old_raw)

    if new_bytes == old_raw:
        return WriteResult(
            path=path,
            changed=False,
            backup=None,
            warnings=warnings,
            sha256_before=sha_before,
            sha256_after=sha_before,
            used_v=used_v,
            used_base=used_base,
        )

    backup = write_pnach_atomic(path, new_text, make_backup=make_backup)
    sha_after = _sha256_bytes(new_bytes)

    # 5. Read back and verify.
    verify_text = _read_text_file(path)
    verify_literals: dict[int, int] = {}
    verify_bridge: dict[int, int] = {}
    for line in verify_text.splitlines():
        match = _FOV_LITERAL_RE.match(line)
        if match:
            verify_literals[int(match.group(2), 16)] = int(match.group(3), 16)
            continue
        match = _FOV_BRIDGE_LINE_RE.match(line)
        if match:
            verify_bridge[int(match.group(2), 16)] = int(match.group(3), 16)

    if verify_literals.get(FOV_LITERAL_ADDR) != snap.snapped_bits:
        got = verify_literals.get(FOV_LITERAL_ADDR)
        raise PnachVerifyError(
            f"FOV literal read-back mismatch at 0x{FOV_LITERAL_ADDR:08X}: "
            f"expected 0x{snap.snapped_bits:08X}, got "
            f"{('0x%08X' % got) if got is not None else 'missing'}"
        )
    bridge = fov_bridge_words()
    expected_bridge = {
        FOV_INIT_ADDR: bridge["lui_at"],
        FOV_INIT_ADDR + 4: bridge["load_f0"],
        FOV_ADS_ADDR: bridge["lui_at"],
        FOV_ADS_ADDR + 4: bridge["load_f12"],
    }
    for addr, expected_word in expected_bridge.items():
        if verify_bridge.get(addr) != expected_word:
            raise PnachVerifyError(
                f"FOV read-back mismatch at 0x{addr:08X}: expected "
                f"0x{expected_word:08X}, got "
                f"{('0x%08X' % verify_bridge[addr]) if addr in verify_bridge else 'missing'}"
            )

    if variant is not None:
        verify_data: dict[int, int] = {}
        for line in verify_text.splitlines():
            match = re.match(
                r"^patch=[0-2],EE,(204CAD54|204CADF0|204CADF4|204CAE94|205BC390),"
                r"word,([0-9A-Fa-f]{8})",
                line,
            )
            if match:
                verify_data[int(match.group(1), 16)] = int(match.group(2), 16)
        expected_data = {
            0x204CAD54: int(ac.a_hex, 16),
            0x204CADF0: int(ac.p_hex, 16),
            0x204CADF4: int(ac.a_hex, 16),
            0x204CAE94: int(ac.a_hex, 16),
            0x205BC390: int(ac.k_hex, 16),
        }
        for addr in _DATA_WORD_ADDRS:
            got = verify_data.get(addr)
            if got != expected_data[addr]:
                raise PnachVerifyError(
                    f"data word read-back mismatch at 0x{addr:08X}: expected "
                    f"0x{expected_data[addr]:08X}, got "
                    f"{('0x%08X' % got) if got is not None else 'missing'}"
                )

    for header in foreign_headers:
        if header not in verify_text.splitlines():
            raise PnachVerifyError(
                f"optional/unknown group {header!r} was not preserved"
            )

    return WriteResult(
        path=path,
        changed=True,
        backup=backup or None,
        warnings=warnings,
        sha256_before=sha_before,
        sha256_after=sha_after,
        used_v=used_v,
        used_base=used_base,
    )


# ---------------------------------------------------------------------------
# Configuration helpers (shared by the CLI)
# ---------------------------------------------------------------------------
def load_ini(path: str) -> configparser.ConfigParser:
    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    parser.read(path, encoding="utf-8")
    return parser


def _config_value(cfg, section: str, key: str) -> str | None:
    if cfg is None or not cfg.has_section(section) or not cfg.has_option(section, key):
        return None
    value = cfg.get(section, key).strip()
    return value or None


def resolve_patches_dir(cfg, explicit: str | None = None) -> str | None:
    if explicit:
        return os.path.expanduser(explicit)
    value = _config_value(cfg, "settings", "patches_dir")
    if value:
        return os.path.expanduser(value)
    try:
        import pcsx2_locator  # local import: avoid a hard dependency

        for candidate in pcsx2_locator.patches_candidates():
            if os.path.isdir(candidate):
                return candidate
    except Exception:
        pass
    return None


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Generate/edit a BLACK (Japan) 21:9 + FOV pnach."
    )
    parser.add_argument("--width", type=int)
    parser.add_argument("--height", type=int)
    parser.add_argument("--fov", type=float)
    parser.add_argument("--variant", choices=VARIANTS, default=None)
    parser.add_argument("--out", default=None)
    parser.add_argument("--patches-dir", default=None)
    parser.add_argument("--config", default=None, help="INI with a [settings] section")
    parser.add_argument("--title", default=None)
    parser.add_argument("--print-fov", action="store_true")
    return parser.parse_args(argv)


def _print_fov_from(path: str) -> int:
    fov = read_pnach_fov(path)
    if fov is None:
        sys.stderr.write(f"error: no FOV lines found in {path}\n")
        return 1
    variant = fov.variant if fov.variant in VARIANTS else "A"
    aspect = (fov.width / fov.height) if fov.width and fov.height else (16.0 / 9.0)
    vcoef = vcoef_for(variant, aspect)
    used_v = vfov_from_base(fov.base, vcoef)
    horizontal = hfov_from_vfov(used_v, aspect)
    print(f"Path       : {os.path.abspath(path)}")
    print(f"Variant    : {fov.variant}")
    print(f"Base       : {fmt_num(fov.base)}")
    print(f"Used V     : {used_v:.2f} deg")
    print(f"Horizontal : {horizontal:.2f} deg")
    return 0


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    args = parse_args(argv)
    cfg = load_ini(args.config) if args.config else None

    if args.print_fov:
        source = args.out
        if source is None:
            patches_dir = resolve_patches_dir(cfg, args.patches_dir)
            source = find_deployed(patches_dir) if patches_dir else None
        if not source or not os.path.isfile(source):
            sys.stderr.write("error: no deployed pnach to read\n")
            return 1
        return _print_fov_from(source)

    def pick(cli_value, section, key, default=None):
        if cli_value is not None:
            return cli_value
        value = _config_value(cfg, section, key)
        if value is None:
            return default
        return value

    raw_width = pick(args.width, "settings", "width")
    raw_height = pick(args.height, "settings", "height")
    raw_variant = pick(args.variant, "settings", "variant", "A")
    raw_fov = pick(args.fov, "settings", "fov")

    if raw_width is None or raw_height is None:
        sys.stderr.write("error: --width and --height are required (or use --config)\n")
        return 2

    try:
        width = int(str(raw_width).strip())
        height = int(str(raw_height).strip())
        variant = _norm_variant(raw_variant)
    except ValueError as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2

    vfov = None
    if raw_fov is not None:
        try:
            vfov = float(str(raw_fov).strip())
        except ValueError:
            sys.stderr.write(f"error: --fov must be a number (got {raw_fov!r})\n")
            return 2

    text, info = generate_pnach(
        width, height, vfov, variant, title=args.title, include_optional=True
    )

    patches_dir = resolve_patches_dir(cfg, args.patches_dir)
    if args.out is not None and os.path.dirname(args.out):
        dest = args.out
    elif patches_dir:
        dest = os.path.join(patches_dir, PNACH_NAME)
    elif args.out is not None:
        dest = args.out
    else:
        # Stable default regardless of the caller's working directory.
        dest = os.path.join(TOOLS_DIR, PNACH_NAME)

    dest_dir = os.path.dirname(os.path.abspath(dest))
    if dest_dir:
        os.makedirs(dest_dir, exist_ok=True)
    write_pnach_atomic(dest, text, make_backup=True)

    print(f"Resolution : {width}x{height} (aspect {info['aspect_used']:.6f})")
    print(f"Variant    : {variant}")
    print(f"Requested V: {info['requested_v']:.2f} deg")
    print(f"Used V     : {info['used_v']:.2f} deg (lui-snapped)")
    print(f"Base       : {info['used_base']:.3f} deg")
    print(f"Horizontal : {info['hfov']:.2f} deg")
    print(f"FOV word   : {u32_hex(info['fov_word'])}")
    print(f"Live float : {u32_hex(info['fov_literal_word'])} "
          f"@ 0x{info['fov_literal_addr']:08X}")
    print(f"Wrote      : {os.path.abspath(dest)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
