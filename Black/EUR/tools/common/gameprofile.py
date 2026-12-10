#!/usr/bin/env python3
"""Typed BLACK (Europe) game profile and the pure live-FOV planning function.

``plan_live_fov`` performs only reads. It validates the player/camera pointer
chain, honours the aiming flag, normalises EE RAM mirror bits, and returns a
``LivePlan`` describing the writes ``appcore`` should perform and the read-back
addresses it should verify.

Mirror rule (ARCHITECTURE.md 1.6, 7): the player pointer, the camera owner
pointer and the owner's ``+0x30`` back-pointer may be ``0x0``/``0x2``/``0x8``/
``0xA`` RAM mirrors. Normalise with ``addr & 0x0FFFFFFF`` *before* any range
check, equality comparison or PINE I/O.

Python 3 standard library only.
"""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass, field
from typing import Optional, Protocol, runtime_checkable

COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

import fovtool  # noqa: E402

# EE RAM mirrors we normalise. ROM/hardware addresses are left untouched.
_MIRROR_TOP_NIBBLES = (0x0, 0x2, 0x8, 0xA)


def normalize_mirror(address: int) -> int:
    """Map a ``0x0/0x2/0x8/0xA`` RAM mirror to the underlying 28-bit address."""
    address &= 0xFFFFFFFF
    if (address >> 28) in _MIRROR_TOP_NIBBLES:
        return address & 0x0FFFFFFF
    return address


# Alias used by documentation / tests.
normalize_pointer = normalize_mirror


def _hex(value) -> int:
    if isinstance(value, int):
        return value
    return int(str(value), 16)


# ---------------------------------------------------------------------------
# Normalisation helpers
# ---------------------------------------------------------------------------
def norm_crc(value: str) -> str:
    """Return a bare uppercase CRC: strip ``0x``/spaces, uppercase."""
    text = str(value or "").strip().replace(" ", "").replace("-", "")
    if text.lower().startswith("0x"):
        text = text[2:]
    return text.upper()


def norm_serial(value: str) -> str:
    """Return a compact uppercase serial: ``SLES-53886`` -> ``SLES53886``."""
    return str(value or "").strip().replace("-", "").replace(" ", "").upper()


# ---------------------------------------------------------------------------
# Data types
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Resolution:
    width: int
    height: int

    @property
    def aspect(self) -> float:
        return self.width / self.height


@dataclass(frozen=True)
class LiveWrite:
    address: int
    value: int
    label: str


@dataclass(frozen=True)
class LiveRead:
    address: int
    size: int
    label: str


@dataclass(frozen=True)
class LiveTargets:
    """Validated write targets, shared by one-shot Apply and the keeper.

    ``mode="skipped"`` means no write should happen this pass. The keeper
    re-resolves every tick so a transient menu/loading/aiming state simply
    yields an empty target list rather than ending the process.
    """
    mode: str                     # "camera" | "player" | "skipped"
    reason: str                   # "" | "aiming" | "no_player" | "bad_pointer"
    player_ptr: Optional[int]
    fov_ptr: Optional[int]
    camera_base: Optional[int]
    current_base: Optional[float]
    aiming: bool
    targets: tuple[int, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass
class LivePlan:
    mode: str                     # "camera" | "player" | "skipped"
    reason: str                   # "" | "aiming" | "no_player" | "bad_pointer" | "no_vm"
    player_ptr: Optional[int]
    fov_ptr: Optional[int]
    camera_base: Optional[int]
    current_base: Optional[float]
    aiming: bool
    base_bits: int
    used_base: float
    used_v: float
    writes: tuple[LiveWrite, ...] = ()
    verify: tuple[LiveRead, ...] = ()
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class LiveFov:
    base: float
    v: float
    base_bits: int
    player_ptr: int
    aiming: bool


@runtime_checkable
class LiveSession(Protocol):
    def read8(self, address: int) -> int: ...
    def read32(self, address: int) -> int: ...
    def write32(self, address: int, value: int) -> None: ...


# ---------------------------------------------------------------------------
# Profile
# ---------------------------------------------------------------------------
@dataclass
class GameProfile:
    serial: str
    crc: str
    pnach_name: str
    fov_init_addr: int
    fov_ads_addr: int
    fov_literal_addr: int
    camera_bases: tuple[int, ...]
    fov_ptr_slots: tuple[int, ...]
    player_global: int
    hip_off: int
    alt_off: int
    aim_off: int
    default_base: float
    owner_camera_offset: int = 0x68
    owner_backptr_offset: int = 0x30
    pointer_range: tuple[int, int] = (0x00100000, 0x02000000)
    fov_range: tuple[float, float] = (5.0, 170.0)
    resolutions: tuple[Resolution, ...] = ()

    # -- constructors ---------------------------------------------------
    @classmethod
    def from_profile(cls, data: Optional[dict] = None) -> "GameProfile":
        data = fovtool.profile() if data is None else data
        fov = data["fov"]
        camera = data["camera"]
        player = data["player"]
        validation = data.get("validation", {})
        pointer = validation.get("pointer_range", ["0x00100000", "0x02000000"])
        fov_range = validation.get("fov_degrees_range", [5.0, 170.0])
        resolutions = tuple(
            Resolution(int(row["w"]), int(row["h"]))
            for row in data.get("resolutions", [])
        )
        return cls(
            serial=str(data["serial"]),
            crc=str(data["crc"]),
            pnach_name=str(data["pnach_name"]),
            fov_init_addr=_hex(fov["init_addr"]),
            fov_ads_addr=_hex(fov["ads_addr"]),
            fov_literal_addr=_hex(fov.get("literal_addr", "0x00397008")),
            camera_bases=tuple(_hex(value) for value in camera["bases"]),
            fov_ptr_slots=tuple(_hex(value) for value in camera.get("fov_ptr_slots", [])),
            player_global=_hex(player["global"]),
            hip_off=_hex(player["hip_offset"]),
            alt_off=_hex(player["alt_offset"]),
            aim_off=_hex(player["aim_offset"]),
            default_base=float(fov["default_base"]),
            owner_camera_offset=_hex(camera.get("owner_camera_offset", "0x68")),
            owner_backptr_offset=_hex(camera.get("owner_backptr_offset", "0x30")),
            pointer_range=(_hex(pointer[0]), _hex(pointer[1])),
            fov_range=(float(fov_range[0]), float(fov_range[1])),
            resolutions=resolutions,
        )

    # -- helpers --------------------------------------------------------
    def filename(self) -> str:
        return self.pnach_name

    def matches(self, disc_uuid: str, game_id: str) -> bool:
        return (
            norm_crc(disc_uuid) == norm_crc(self.crc)
            and norm_serial(game_id) == norm_serial(self.serial)
        )

    def resolution_from(self, width: int, height: int) -> Resolution:
        return Resolution(int(width), int(height))

    def _default_variant(self, variant: str | None) -> str:
        if variant and variant in fovtool.VARIANTS:
            return variant
        return "A"

    # -- live read (status / prefill) ----------------------------------
    def read_live_fov(
        self,
        session: LiveSession,
        variant: str = "A",
        *,
        aspect: float = 16.0 / 9.0,
    ) -> Optional[LiveFov]:
        player_raw = session.read32(self.player_global) & 0xFFFFFFFF
        player = normalize_mirror(player_raw)
        if not (self.pointer_range[0] <= player < self.pointer_range[1]):
            return None
        aim = session.read8(player + self.aim_off) & 0xFF
        if aim not in (0, 1):
            return None
        hip_bits = session.read32(player + self.hip_off) & 0xFFFFFFFF
        hip = fovtool.bits_to_f32(hip_bits)
        if not (self.fov_range[0] <= hip <= self.fov_range[1]):
            return None
        vcoef = fovtool.vcoef_for(self._default_variant(variant), aspect)
        return LiveFov(
            base=hip,
            v=fovtool.vfov_from_base(hip, vcoef),
            base_bits=hip_bits,
            player_ptr=player,
            aiming=(aim == 1),
        )

    # -- pure planning --------------------------------------------------
    def resolve_live_targets(
        self,
        session: LiveSession,
        *,
        write_alt: bool = True,
    ) -> LiveTargets:
        """Validate the live chain and return the deduplicated write targets.

        This is the keeper's per-tick safety gate: PINE status and the CRC/serial
        check are performed by the caller, while this method re-checks the player
        pointer, the aiming byte, the hip sanity range and the camera owner chain.
        """
        lo, hi = self.pointer_range
        flo, fhi = self.fov_range

        def skipped(reason: str, notes=(), player=None, aiming=False,
                    current_base=None) -> LiveTargets:
            return LiveTargets(
                mode="skipped",
                reason=reason,
                player_ptr=player,
                fov_ptr=None,
                camera_base=None,
                current_base=current_base,
                aiming=aiming,
                targets=(),
                notes=tuple(notes),
            )

        # 1. player global -> pointer (normalise before the range check).
        player_raw = session.read32(self.player_global) & 0xFFFFFFFF
        player = normalize_mirror(player_raw)
        if not (lo <= player < hi):
            return skipped(
                "no_player",
                [f"player pointer 0x{player_raw:08X} out of range"],
            )

        # 2. aiming byte: 0/1; 1 means the game owns the zoom.
        aim = session.read8(player + self.aim_off) & 0xFF
        if aim not in (0, 1):
            return skipped(
                "bad_pointer",
                ["aiming byte is not 0/1"],
                player=player,
            )
        if aim == 1:
            return skipped(
                "aiming",
                ["aiming: live FOV is skipped"],
                player=player,
                aiming=True,
            )

        # 3. hip base sanity check.
        hip_bits = session.read32(player + self.hip_off) & 0xFFFFFFFF
        hip = fovtool.bits_to_f32(hip_bits)
        if not (flo <= hip <= fhi):
            return skipped(
                "bad_pointer",
                [f"player+0x{self.hip_off:X} base {hip:.3f} outside {flo}..{fhi}"],
                player=player,
            )

        # 4. camera owner chain, all comparisons on normalised values.
        fov_ptr = None
        camera_base = None
        for cam in self.camera_bases:
            cam_n = normalize_mirror(cam)
            owner_raw = session.read32(cam_n + self.owner_camera_offset) & 0xFFFFFFFF
            owner = normalize_mirror(owner_raw)
            if not (lo <= owner < hi):
                continue
            back_raw = session.read32(owner + self.owner_backptr_offset) & 0xFFFFFFFF
            back = normalize_mirror(back_raw)
            owner2_raw = session.read32(cam_n + self.owner_camera_offset) & 0xFFFFFFFF
            owner2 = normalize_mirror(owner2_raw)
            if back == cam_n and owner2 == owner:
                fov_ptr = owner
                camera_base = cam_n
                break

        hip_addr = normalize_mirror(player + self.hip_off)
        alt_addr = normalize_mirror(player + self.alt_off)
        literal_addr = normalize_mirror(self.fov_literal_addr)

        # 5. Build targets. Never write an unknown camera owner.
        targets: list[int] = []
        targets.append(literal_addr)
        mode = "player"
        if fov_ptr is not None and fov_ptr in (hip_addr, alt_addr):
            mode = "camera"
            targets.append(fov_ptr)
        targets.append(hip_addr)
        if write_alt and not aim:
            targets.append(alt_addr)

        seen: set[int] = set()
        unique_targets: list[int] = []
        for address in targets:
            if address not in seen:
                seen.add(address)
                unique_targets.append(address)

        notes: list[str] = []
        if fov_ptr is not None and mode == "player":
            notes.append(
                "camera owner 0x%08X is not the player hip/alt base; "
                "writing the player offsets only" % fov_ptr
            )

        return LiveTargets(
            mode=mode,
            reason="",
            player_ptr=player,
            fov_ptr=fov_ptr,
            camera_base=camera_base,
            current_base=hip,
            aiming=False,
            targets=tuple(unique_targets),
            notes=tuple(notes),
        )

    def plan_live_fov(
        self,
        session: LiveSession,
        vfov: float,
        variant: str = "A",
        *,
        write_alt: bool = True,
    ) -> LivePlan:
        variant = self._default_variant(variant)
        vcoef = fovtool.vcoef_for(variant, 16.0 / 9.0)
        snap = fovtool.snap_base(float(vfov), vcoef)
        bits = snap.snapped_bits
        base_bits = bits
        used_base = snap.used_base
        used_v = snap.used_v

        def skipped(reason: str, notes=(), player=None, aiming=False,
                    current_base=None, fov_ptr=None, camera_base=None) -> LivePlan:
            return LivePlan(
                mode="skipped",
                reason=reason,
                player_ptr=player,
                fov_ptr=fov_ptr,
                camera_base=camera_base,
                current_base=current_base,
                aiming=aiming,
                base_bits=bits,
                used_base=used_base,
                used_v=used_v,
                writes=(),
                verify=(),
                notes=tuple(notes),
            )

        resolved = self.resolve_live_targets(session, write_alt=write_alt)
        if resolved.mode == "skipped":
            return skipped(
                resolved.reason,
                resolved.notes,
                player=resolved.player_ptr,
                aiming=resolved.aiming,
                current_base=resolved.current_base,
            )

        player = resolved.player_ptr
        assert player is not None
        hip_addr = normalize_mirror(player + self.hip_off)
        alt_addr = normalize_mirror(player + self.alt_off)

        def label(address: int) -> str:
            if address == normalize_mirror(self.fov_literal_addr):
                return "fov live literal"
            if address == hip_addr:
                return "player+0x%X" % self.hip_off
            if address == alt_addr:
                return "player+0x%X" % self.alt_off
            return "fov 0x%08X" % address

        writes = tuple(
            LiveWrite(address=address, value=bits, label=label(address))
            for address in resolved.targets
        )
        verify = tuple(
            LiveRead(address=address, size=4, label=label(address))
            for address in resolved.targets
        )

        return LivePlan(
            mode=resolved.mode,
            reason="",
            player_ptr=resolved.player_ptr,
            fov_ptr=resolved.fov_ptr,
            camera_base=resolved.camera_base,
            current_base=resolved.current_base,
            aiming=False,
            base_bits=base_bits,
            used_base=used_base,
            used_v=used_v,
            writes=writes,
            verify=verify,
            notes=resolved.notes,
        )


def default_profile() -> GameProfile:
    return GameProfile.from_profile()


# ``PROFILE`` is convenient for callers that just want the canonical constants.
PROFILE = default_profile()


if __name__ == "__main__":
    import json

    print(json.dumps({
        "serial": PROFILE.serial,
        "crc": PROFILE.crc,
        "pnach": PROFILE.pnach_name,
        "camera_bases": ["0x%08X" % value for value in PROFILE.camera_bases],
        "player_global": "0x%08X" % PROFILE.player_global,
    }, indent=2))
