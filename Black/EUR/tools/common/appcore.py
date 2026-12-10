#!/usr/bin/env python3
"""UI-free detect/apply orchestration for the BLACK (Europe) FOV tool.

Key guarantees:

* ``detect`` never writes and never raises for an unreachable PINE.
* ``apply`` writes and verifies the pnach **before** touching game memory.
* Live writes are gated by the normalised disc CRC **and** serial.
* A listening PINE socket wins over a stale ``EnablePINE=false`` INI
  (socket-first probing).
* A foreign pnach is never overwritten implicitly.
* One PINE client at a time; it is always closed.

Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import configparser
import os
import sys
from dataclasses import dataclass, field
from typing import Callable, Mapping, Optional

COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
TOOLS_DIR = os.path.dirname(COMMON_DIR)
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

import fovtool  # noqa: E402
import gameprofile  # noqa: E402
import keeper  # noqa: E402
import pcsx2_locator  # noqa: E402
import pine_client  # noqa: E402

DEG = "\u00b0"
APPROX = "\u2248"
MIDDOT = "\u00b7"

DEFAULT_CONFIG_PATH = os.path.join(TOOLS_DIR, "config.ini")

DEFAULT_CONFIG = {
    "width": 3440,
    "height": 1440,
    "fov": 55.41,
    "variant": "A",
    "patches_dir": None,
    "live_enabled": True,
    "write_alt": True,
    "socket": None,
    "timeout_ms": 1200,
    "keepalive_hz": 0,
    "config_path": None,
}

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------
def _as_bool(value, default=True) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    if text in ("1", "true", "yes", "on"):
        return True
    if text in ("0", "false", "no", "off"):
        return False
    return default


def _as_int(value, default):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _as_float(value, default):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return default


def _from_parser(parser: configparser.ConfigParser, path: Optional[str]) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    cfg["config_path"] = path
    if parser.has_section("settings"):
        cfg["width"] = _as_int(parser.get("settings", "width", fallback=cfg["width"]),
                               cfg["width"])
        cfg["height"] = _as_int(parser.get("settings", "height", fallback=cfg["height"]),
                                cfg["height"])
        cfg["fov"] = _as_float(parser.get("settings", "fov", fallback=cfg["fov"]),
                               cfg["fov"])
        variant = parser.get("settings", "variant", fallback=cfg["variant"]).strip()
        if variant in fovtool.VARIANTS:
            cfg["variant"] = variant
        patches = parser.get("settings", "patches_dir", fallback="").strip()
        cfg["patches_dir"] = os.path.expanduser(patches) if patches else None
    if parser.has_section("live"):
        cfg["live_enabled"] = _as_bool(
            parser.get("live", "enabled", fallback="true"), True
        )
        cfg["write_alt"] = _as_bool(
            parser.get("live", "write_alt_when_hip", fallback="true"), True
        )
        socket = parser.get("live", "socket", fallback="").strip()
        cfg["socket"] = os.path.expanduser(socket) if socket else None
        cfg["timeout_ms"] = _as_int(
            parser.get("live", "timeout_ms", fallback="1200"), 1200
        )
        cfg["keepalive_hz"] = _as_int(
            parser.get("live", "keepalive_hz", fallback="0"), 0
        )
    return cfg


def load_config_file(path: Optional[str] = None) -> dict:
    parser = configparser.ConfigParser(inline_comment_prefixes=(";", "#"))
    if path is None:
        path = DEFAULT_CONFIG_PATH
        if not os.path.isfile(path):
            return dict(DEFAULT_CONFIG)
    try:
        parser.read(path, encoding="utf-8")
    except (configparser.Error, OSError):
        return dict(DEFAULT_CONFIG)
    return _from_parser(parser, path)


def resolve_config(config=None) -> dict:
    if config is None:
        return load_config_file()
    if isinstance(config, str):
        return load_config_file(config)
    if isinstance(config, configparser.ConfigParser):
        return _from_parser(config, None)
    if isinstance(config, Mapping):
        cfg = dict(DEFAULT_CONFIG)
        for key, value in config.items():
            if key == "write_alt_when_hip":
                key = "write_alt"
            cfg[key] = value
        # Normalise types.
        cfg["width"] = _as_int(cfg["width"], DEFAULT_CONFIG["width"])
        cfg["height"] = _as_int(cfg["height"], DEFAULT_CONFIG["height"])
        cfg["fov"] = _as_float(cfg["fov"], DEFAULT_CONFIG["fov"])
        cfg["live_enabled"] = _as_bool(cfg["live_enabled"], True)
        cfg["write_alt"] = _as_bool(cfg["write_alt"], True)
        cfg["timeout_ms"] = _as_int(cfg["timeout_ms"], 1200)
        cfg["keepalive_hz"] = _as_int(cfg.get("keepalive_hz", 0), 0)
        if cfg.get("patches_dir"):
            cfg["patches_dir"] = os.path.expanduser(str(cfg["patches_dir"]))
        if cfg.get("socket"):
            cfg["socket"] = os.path.expanduser(str(cfg["socket"]))
        return cfg
    raise TypeError(f"unsupported config type {type(config)!r}")


# ---------------------------------------------------------------------------
# Test seams
# ---------------------------------------------------------------------------
def _read_settings():
    return pcsx2_locator.read_pine_settings()


def _list_processes():
    return pcsx2_locator.pcsx2_processes()


def _socket_candidates(slot: int, explicit: Optional[str] = None):
    return pine_client.socket_candidates(slot, explicit)


def _first_patches_dir() -> Optional[str]:
    for candidate in pcsx2_locator.patches_candidates():
        if os.path.isdir(candidate):
            return candidate
    return None


def _is_windows() -> bool:
    return os.name == "nt"


def default_session_factory(socket_path=None, host="127.0.0.1", port=None,
                            timeout=1.2):
    transport = "tcp" if port is not None else None
    return pine_client.PineClient(
        path=socket_path, host=host, port=port, timeout=timeout,
        transport=transport,
    )


def _make_client(factory, kwargs: dict, timeout: float):
    return factory(
        socket_path=kwargs.get("socket_path"),
        host=kwargs.get("host", "127.0.0.1"),
        port=kwargs.get("port"),
        timeout=timeout,
    )


def _keeper_hz(cfg: dict) -> int:
    """Normalise the phase-2 keepalive rate. 0 means no keeper."""
    value = _as_int(cfg.get("keepalive_hz", 0), 0)
    if value <= 0:
        return 0
    if value < keeper.MIN_HZ:
        return keeper.MIN_HZ
    if value > keeper.MAX_HZ:
        return keeper.MAX_HZ
    return value


def _keeper_stop() -> bool:
    return keeper.stop_keeper()


def _keeper_spawn(**kwargs):
    return keeper.spawn_keeper(**kwargs)


def _keeper_wait(timeout: float = 2.0) -> bool:
    return keeper.wait_for_pid_file(timeout=timeout)


# ---------------------------------------------------------------------------
# Dataclasses (ARCHITECTURE.md 5.5)
# ---------------------------------------------------------------------------
@dataclass
class DetectInfo:
    platform: str
    pine_state: str
    pine_detail: str
    status: Optional[int]
    game_id: Optional[str]
    crc: Optional[str]
    title: Optional[str]
    live_base: Optional[float]
    live_v: Optional[float]
    aiming: Optional[bool]
    patches_dir: Optional[str]
    deployed_pnach: Optional[str]
    deployed_variant: Optional[str]
    deployed_width: Optional[int]
    deployed_height: Optional[int]
    live_capable: bool
    notes: list[str] = field(default_factory=list)


@dataclass
class ApplyRequest:
    vfov: float
    variant: str = "A"
    resolution: Optional[tuple[int, int]] = None
    rebuild: bool = False
    allow_live: bool = True
    fov_only: bool = False


@dataclass
class ApplyResult:
    code: str
    mode: str
    title: str
    detail: str
    requires_restart: bool = False
    group_renamed: bool = False
    pnach_path: Optional[str] = None
    used_v: Optional[float] = None
    used_base: Optional[float] = None
    live_writes: list[tuple[int, int, int]] = field(default_factory=list)
    diagnostics: dict = field(default_factory=dict)


@dataclass
class InstalledPatch:
    status: str                    # ok | missing | foreign | no_group
    path: Optional[str] = None
    patches_dir: Optional[str] = None
    width: Optional[int] = None
    height: Optional[int] = None
    variant: Optional[str] = None
    group: Optional[str] = None
    detail: str = ""


# ---------------------------------------------------------------------------
# Detection
# ---------------------------------------------------------------------------
def _candidate_kwargs(cfg: dict, settings) -> list[dict]:
    if cfg.get("socket"):
        return [{"socket_path": cfg["socket"]}]
    if _is_windows():
        return [{"host": "127.0.0.1", "port": settings.slot}]
    return [{"socket_path": path}
            for path in _socket_candidates(settings.slot)]


def _no_listener_state(settings, processes) -> str:
    # A live listener is handled before this function is called (socket-first).
    if processes:
        if settings.ini_path and not settings.enabled:
            return "PINE_OFF"
        if settings.enabled:
            return "NOT_LISTENING"
        return "PINE_OFF"
    # No process detected.
    if settings.ini_path and not settings.enabled:
        return "PINE_OFF"
    if settings.ini_path and settings.enabled:
        return "NO_PCSX2"
    return "NO_PCSX2"


_STATE_DETAIL = {
    "NO_PCSX2": "PCSX2 is not running.",
    "PINE_OFF": "PINE is disabled in PCSX2.ini.",
    "NOT_LISTENING": "PINE is enabled in the config but is not listening.",
    "SHUTDOWN": "PCSX2 is running but no game is loaded.",
    "PROTOCOL": "PINE did not answer correctly.",
    "PERMISSION": "The PCSX2 sandbox socket is not reachable.",
    "MULTI": "Multiple PCSX2 PINE sockets answered.",
}


def detect(config=None) -> DetectInfo:
    """Read-only detection. Never raises for an unreachable PINE."""
    cfg = resolve_config(config)
    settings = _read_settings()
    processes = _list_processes()

    patches_dir = cfg.get("patches_dir") or settings.patches_dir or _first_patches_dir()
    deployed = fovtool.find_deployed(patches_dir)
    deployed_variant = None
    deployed_width = None
    deployed_height = None
    if deployed:
        deployed_variant = fovtool.detect_variant(deployed)
        aspect = fovtool.read_aspect(deployed)
        if aspect:
            deployed_width, deployed_height = aspect

    notes: list[str] = []

    # A running keeper holds the single PINE connection, so probing would just
    # time out. Recognise it read-only (a keeper only exists while the correct
    # game is live) instead of reporting "PINE not answering".
    keeper_pid = keeper.keeper_peek()
    if keeper_pid is not None:
        return DetectInfo(
            platform=sys.platform,
            pine_state="KEEPER",
            pine_detail=f"Session keeper pid {keeper_pid} is holding the live FOV.",
            status=None,
            game_id=None,
            crc=None,
            title=None,
            live_base=None,
            live_v=None,
            aiming=None,
            patches_dir=patches_dir,
            deployed_pnach=deployed,
            deployed_variant=deployed_variant,
            deployed_width=deployed_width,
            deployed_height=deployed_height,
            live_capable=True,
            notes=["a session keeper is active; Apply will hand off to a new keeper"],
        )

    probes = []          # (kwargs, status, probe)
    errors = []          # (kwargs, error text)
    timeout = max(0.2, cfg.get("timeout_ms", 1200) / 1000.0)

    for kwargs in _candidate_kwargs(cfg, settings):
        client = _make_client(default_session_factory, kwargs, timeout)
        try:
            client.connect()
            status = client.status()
            probe = None
            if status in (0, 1):
                probe = client.probe()
            probes.append((kwargs, status, probe))
        except pine_client.PineError as exc:
            errors.append((kwargs, str(exc)))
        except OSError as exc:
            errors.append((kwargs, str(exc)))
        finally:
            client.close()

    matched = [
        item for item in probes
        if item[2] is not None and gameprofile.PROFILE.matches(item[2].uuid, item[2].game_id)
    ]
    chosen = matched[0] if matched else None
    if chosen is None:
        alive = [item for item in probes if item[2] is not None]
        if alive:
            chosen = alive[0]
        elif any(item[1] == 2 for item in probes):
            chosen = next(item for item in probes if item[1] == 2)

    pine_state = "NO_PCSX2"
    pine_detail = _STATE_DETAIL["NO_PCSX2"]
    status = None
    game_id = None
    crc = None
    title = None
    live_base = None
    live_v = None
    aiming = None
    live_capable = False

    if chosen is not None:
        kwargs, status, probe = chosen
        if probe is not None:
            game_id = probe.game_id
            crc = probe.uuid
            title = probe.title
            if matched:
                pine_state = "RUNNING" if status == 0 else "PAUSED"
                live_capable = True
                # Read the live base over a fresh, short-lived connection.
                client = _make_client(default_session_factory, kwargs, timeout)
                try:
                    client.connect()
                    variant = deployed_variant if deployed_variant in fovtool.VARIANTS else cfg["variant"]
                    if deployed_width and deployed_height:
                        aspect = deployed_width / deployed_height
                    else:
                        aspect = cfg["width"] / cfg["height"]
                    live = gameprofile.PROFILE.read_live_fov(client, variant, aspect=aspect)
                    if live is not None:
                        live_base = live.base
                        live_v = live.v
                        aiming = live.aiming
                    else:
                        # PINE works; the player/camera pointer just is not
                        # ready yet (menu/cutscene/loading).
                        pine_detail = "The player/camera pointer is not ready."
                except pine_client.PineError as exc:
                    pine_state = "PROTOCOL"
                    pine_detail = f"PINE error: {exc}"
                    live_capable = False
                finally:
                    client.close()
                if pine_state in ("RUNNING", "PAUSED"):
                    if aiming:
                        pine_detail = "Aiming: live apply is paused."
                    elif live_base is not None:
                        pine_detail = (
                            f"Live base {live_base:.1f} ({live_v:.2f}{DEG})."
                        )
                    elif pine_state in ("RUNNING", "PAUSED"):
                        pine_detail = "The player/camera pointer is not ready."
            else:
                pine_state = "WRONG_GAME"
                pine_detail = (
                    f"Running game: {game_id} / CRC {crc}. "
                    "Expected BLACK (Europe) SLES-53886 / ADDFF505."
                )
                live_capable = False
        elif status == 2:
            pine_state = "SHUTDOWN"
            pine_detail = _STATE_DETAIL["SHUTDOWN"]
            live_capable = False
    else:
        if errors and not probes:
            text = " ".join(error for _kw, error in errors)
            if "Permission" in text or "EACCES" in text:
                pine_state = "PERMISSION"
                pine_detail = _STATE_DETAIL["PERMISSION"]
            elif errors and all("timed out" in text.lower() for _kw, text in errors):
                pine_state = "PROTOCOL"
                pine_detail = _STATE_DETAIL["PROTOCOL"]
            else:
                pine_state = _no_listener_state(settings, processes)
                pine_detail = _STATE_DETAIL.get(pine_state, text)
        else:
            pine_state = _no_listener_state(settings, processes)
            pine_detail = _STATE_DETAIL.get(pine_state, "")

    if len(matched) > 1:
        notes.append("more than one matching PINE socket answered; used the first")
    elif matched and len(probes) > 1:
        notes.append("multiple PINE sockets answered; used the matching one")

    if settings.ini_path is None:
        notes.append("PCSX2.ini not found; PINE state is a best guess")
    if chosen is not None and settings.ini_path and not settings.enabled:
        notes.append("socket-first: a listening PINE socket overrides EnablePINE=false")

    return DetectInfo(
        platform=sys.platform,
        pine_state=pine_state,
        pine_detail=pine_detail,
        status=status,
        game_id=game_id,
        crc=crc,
        title=title,
        live_base=live_base,
        live_v=live_v,
        aiming=aiming,
        patches_dir=patches_dir,
        deployed_pnach=deployed,
        deployed_variant=deployed_variant,
        deployed_width=deployed_width,
        deployed_height=deployed_height,
        live_capable=live_capable,
        notes=notes,
    )


def inspect_installed_patch(config=None) -> InstalledPatch:
    """Classify the pnach currently installed in PCSX2's patches folder.

    Read-only: reads the fixed-name pnach (if any) and returns a status. It
    never writes, creates, renames, or backs up files, and never contacts PINE.
    """
    cfg = resolve_config(config)
    patches_dir = cfg.get("patches_dir")
    if not patches_dir:
        settings = _read_settings()
        patches_dir = settings.patches_dir or _first_patches_dir()
    if not patches_dir:
        return InstalledPatch(status="missing", patches_dir=None,
                              detail="PCSX2's patches folder was not found.")

    path = os.path.join(patches_dir, fovtool.PNACH_NAME)
    if not os.path.isfile(path):
        return InstalledPatch(status="missing", patches_dir=patches_dir,
                              detail="No installed BLACK (Europe) patch was found.")

    try:
        with open(path, "rb") as handle:
            text = handle.read().decode("utf-8-sig", "replace")
    except OSError as exc:
        return InstalledPatch(status="no_group", path=path,
                              patches_dir=patches_dir,
                              detail=f"Could not read {path}: {exc}")

    if fovtool.PROJECT_MARKER not in text:
        return InstalledPatch(status="foreign", path=path,
                              patches_dir=patches_dir,
                              detail=f"{path} is not a BLACK (Europe) project patch.")

    fov = fovtool.read_pnach_fov(path)
    if fov is None:
        return InstalledPatch(status="no_group", path=path,
                              patches_dir=patches_dir,
                              detail=f"{path} has no readable FOV lines.")

    group = fov.group
    known_group = bool(
        group
        and (group.startswith("Ultrawide 21:9")
             or group.startswith("21:9 community-style"))
    )
    positive_size = bool(fov.width and fov.height
                         and fov.width > 0 and fov.height > 0)
    if not (known_group and positive_size and fov.variant in fovtool.VARIANTS):
        return InstalledPatch(
            status="no_group", path=path, patches_dir=patches_dir,
            width=fov.width, height=fov.height, variant=fov.variant,
            group=group,
            detail=(f"{path} has no recognised Ultrawide 21:9 group, "
                    "gsaspectratio, or variant."),
        )

    return InstalledPatch(
        status="ok",
        path=path,
        patches_dir=patches_dir,
        width=fov.width,
        height=fov.height,
        variant=fov.variant,
        group=group,
        detail=f"Patch: {fov.width}x{fov.height} \u00b7 method {fov.variant}",
    )


def badge_text(info: DetectInfo) -> str:
    state = info.pine_state
    if state in ("RUNNING", "PAUSED"):
        if info.aiming:
            return "Live: aiming \u2014 live apply paused"
        if info.live_base is not None:
            suffix = ""
            if state == "PAUSED":
                suffix = " (paused)"
            return (
                f"Live: ready \u2014 BLACK EUR \u00b7 base {info.live_base:.1f} "
                f"({info.live_v:.2f}{DEG}){suffix}"
            )
        return "Live: pointer not ready \u2014 start gameplay"
    return {
        "NO_PCSX2": "Live: PCSX2 not running \u2014 patch-only mode",
        "PINE_OFF": "Live: PINE is off \u2014 patch-only mode (enable + restart)",
        "NOT_LISTENING": "Live: PINE enabled, not listening \u2014 restart PCSX2",
        "SHUTDOWN": "Live: no game loaded \u2014 patch-only mode",
        "KEEPER": "Live: keeper active \u2014 FOV held",
        "WRONG_GAME": (
            f"Live: wrong game ({info.game_id or '?'} / {info.crc or '?'}) "
            "\u2014 patch-only mode"
        ),
        "PERMISSION": "Live: cannot reach the PCSX2 sandbox \u2014 patch-only mode",
        "PROTOCOL": "Live: PINE error \u2014 patch-only mode",
        "MULTI": "Live: multiple PCSX2 instances \u2014 patch-only mode",
    }.get(state, "Live: unknown \u2014 patch-only mode")


# ---------------------------------------------------------------------------
# Result helpers
# ---------------------------------------------------------------------------
def _pnach_only_code(state: str) -> str:
    return {
        "NO_PCSX2": "OK_PNACH_NO_PCSX2",
        "PINE_OFF": "OK_PNACH_PINE_OFF",
        "NOT_LISTENING": "OK_PNACH_NOT_LISTENING",
        "SHUTDOWN": "OK_PNACH_NO_VM",
        "WRONG_GAME": "OK_PNACH_WRONG_GAME",
        "PERMISSION": "OK_PNACH_UNKNOWN",
        "PROTOCOL": "OK_PNACH_UNKNOWN",
        "MULTI": "OK_PNACH_UNKNOWN",
    }.get(state, "OK_PNACH_UNKNOWN")


def _err_bad_fov(lo: float, hi: float) -> ApplyResult:
    return ApplyResult(
        code="ERR_BAD_FOV",
        mode="error",
        title="Invalid FOV.",
        detail=(
            f"Enter a vertical FOV between {fovtool.fmt_num(lo)} and "
            f"{fovtool.fmt_num(hi)} degrees."
        ),
    )


def _err_no_patches() -> ApplyResult:
    return ApplyResult(
        code="ERR_NO_PATCHES_DIR",
        mode="error",
        title="Nothing was changed.",
        detail="PCSX2's patches folder was not found. Set patches_dir in tools/config.ini.",
    )


def _err_no_patch(path: Optional[str] = None) -> ApplyResult:
    return ApplyResult(
        code="ERR_NO_PATCH",
        mode="error",
        title="Nothing was changed.",
        detail=(
            "No installed BLACK (Europe) patch was found. Copy the matching "
            "pnach into PCSX2's patches folder, then reopen the tool."
        ),
        pnach_path=path,
    )


def _err_foreign(path: str) -> ApplyResult:
    return ApplyResult(
        code="ERR_FOREIGN_FILE",
        mode="error",
        title="Nothing was changed.",
        detail=(
            f"{path} exists but is not one of our patches. Back it up or "
            "rename it, then use \"Rebuild patch\"."
        ),
        pnach_path=path,
    )


def _err_no_group(path: str) -> ApplyResult:
    return ApplyResult(
        code="ERR_NO_GROUP",
        mode="error",
        title="Nothing was changed.",
        detail=(
            f"{path} has no \"Ultrawide 21:9\" group to update. Use "
            "\"Rebuild patch\" to create one (a backup will be made)."
        ),
        pnach_path=path,
    )


def _err_pnach_write(path: str, reason: str) -> ApplyResult:
    return ApplyResult(
        code="ERR_PNACH_WRITE",
        mode="error",
        title="Nothing was changed.",
        detail=f"Could not write {path}: {reason}",
        pnach_path=path,
    )


def _err_pnach_verify(path: str, backup: Optional[str]) -> ApplyResult:
    return ApplyResult(
        code="ERR_PNACH_VERIFY",
        mode="error",
        title="The patch file was written but failed verification.",
        detail=(
            f"A backup is at {backup or '(none)'}. Rebuild the patch from the tool."
        ),
        pnach_path=path,
    )


def _err_timeout(seconds: float, state: str) -> ApplyResult:
    return ApplyResult(
        code="ERR_TIMEOUT",
        mode="error",
        title="The emulator did not answer in time.",
        detail=(
            f"PINE did not respond within {seconds:.1f}s. The patch file was "
            f"{state}. Close other PINE tools and retry."
        ),
    )


def _ok_live(path: str, used_v: float, used_base: float, hfov: float,
             paused: bool) -> ApplyResult:
    detail = (
        f"FOV {used_v:.2f}{DEG} vertical (base {used_base:.2f}{DEG}) "
        f"{MIDDOT} horizontal {APPROX} {hfov:.2f}{DEG} "
        f"{MIDDOT} pnach: {path} "
        "The same FOV is saved for the next boot."
    )
    if paused:
        detail += " PCSX2 is paused; the change is visible when you resume."
    return ApplyResult(
        code="OK_LIVE_PAUSED" if paused else "OK_LIVE",
        mode="live+pnach",
        title="Applied live and updated the patch file.",
        detail=detail,
        requires_restart=False,
        pnach_path=path,
        used_v=used_v,
        used_base=used_base,
    )


def _ok_pnach_only(code: str, path: Optional[str], used_v: Optional[float],
                   used_base: Optional[float], hfov: Optional[float],
                   info: Optional[DetectInfo] = None,
                   pine_detail_override: Optional[str] = None,
                   group_renamed: bool = False) -> ApplyResult:
    if code == "OK_PNACH_NO_PCSX2":
        title = "Updated the patch file only."
        detail = "PCSX2 is not running. The FOV applies the next time the game starts."
    elif code == "OK_PNACH_PINE_OFF":
        title = "Updated the patch file only."
        detail = (
            "PINE is disabled, so FOV cannot be changed while playing. Enable "
            "it in PCSX2: Settings \u2192 Advanced \u2192 Enable PINE, then fully "
            "restart PCSX2."
        )
    elif code == "OK_PNACH_NOT_LISTENING":
        title = "Updated the patch file only."
        detail = (
            "PINE is enabled in the config but is not listening. PCSX2 must be "
            "fully restarted (or the game reloaded) after enabling it."
        )
    elif code == "OK_PNACH_NO_VM":
        title = "Updated the patch file only."
        detail = "PCSX2 is running but no game is loaded."
    elif code == "OK_PNACH_WRONG_GAME":
        title = "Updated the patch file. No game memory was touched."
        game_id = info.game_id if info else "?"
        crc = info.crc if info else "?"
        detail = (
            f"Running game: {game_id} / CRC {crc}. "
            "Expected BLACK (Europe) SLES-53886 / ADDFF505."
        )
    elif code == "OK_PNACH_AIMING":
        title = "Patch file updated. Live FOV was skipped while aiming."
        detail = (
            "The game owns the zoom while you aim down sights. Release ADS and "
            "press Apply again for a live change."
        )
    elif code == "OK_PNACH_BAD_POINTER":
        title = "Patch file updated. Live FOV was skipped."
        detail = (
            "The player/camera pointer is not ready (menu, cutscene, or still "
            "loading). Try again in gameplay."
        )
    else:
        title = "Patch file updated. Live apply was unavailable."
        if pine_detail_override:
            detail = pine_detail_override
        elif info is not None:
            detail = info.pine_detail
        else:
            detail = ""
    return ApplyResult(
        code=code,
        mode="pnach-only",
        title=title,
        detail=detail,
        requires_restart=True,
        group_renamed=group_renamed,
        pnach_path=path,
        used_v=used_v,
        used_base=used_base,
    )


def _partial(path: str, addr: int, wrote: int, got: Optional[int],
             used_v: float, used_base: float,
             live_writes: list[tuple[int, int, int]]) -> ApplyResult:
    got_text = f"0x{got:08X}" if got is not None else "nothing"
    return ApplyResult(
        code="PARTIAL_LIVE_FAILED",
        mode="partial",
        title="Patch file updated, but the live write could not be verified.",
        detail=(
            f"Address 0x{addr:08X}: wrote 0x{wrote:08X}, read back {got_text}. "
            "The new FOV applies after a game restart."
        ),
        requires_restart=True,
        pnach_path=path,
        used_v=used_v,
        used_base=used_base,
        live_writes=live_writes,
    )


# ---------------------------------------------------------------------------
# Live probing
# ---------------------------------------------------------------------------
@dataclass
class _LiveProbe:
    kind: str                       # live | wrong_game | no_vm | none | error
    client: object = None
    status: Optional[int] = None
    probe: object = None
    detail: str = ""
    timeout: bool = False


def _probe_live(cfg: dict, settings, session_factory) -> _LiveProbe:
    timeout = max(0.2, cfg.get("timeout_ms", 1200) / 1000.0)
    wrong = None
    no_vm = None
    last_error = ""
    timed_out = False
    protocol_error = False

    for kwargs in _candidate_kwargs(cfg, settings):
        client = _make_client(session_factory, kwargs, timeout)
        try:
            client.connect()
            status = client.status()
            if status in (0, 1):
                probe = client.probe()
                if gameprofile.PROFILE.matches(probe.uuid, probe.game_id):
                    return _LiveProbe(
                        kind="live", client=client, status=status, probe=probe,
                    )
                if wrong is None:
                    wrong = (status, probe)
                client.close()
            elif status == 2:
                if no_vm is None:
                    no_vm = status
                client.close()
            else:
                client.close()
        except pine_client.PineTimeout as exc:
            timed_out = True
            protocol_error = True
            last_error = str(exc)
            client.close()
        except pine_client.PineNotConnected as exc:
            # "Not listening" is classified from the INI/process state below.
            last_error = str(exc)
            client.close()
        except pine_client.PineError as exc:
            protocol_error = True
            last_error = str(exc)
            client.close()
        except OSError as exc:
            last_error = str(exc)
            client.close()

    if wrong is not None:
        status, probe = wrong
        return _LiveProbe(kind="wrong_game", status=status, probe=probe)
    if no_vm is not None:
        return _LiveProbe(kind="no_vm", status=no_vm)
    if protocol_error and last_error:
        return _LiveProbe(kind="error", detail=last_error, timeout=timed_out)
    return _LiveProbe(kind="none")


# ---------------------------------------------------------------------------
# Apply
# ---------------------------------------------------------------------------
def apply(req: ApplyRequest, config=None, session_factory=None) -> ApplyResult:
    """Write and verify the pnach, then (optionally) apply the live FOV."""
    cfg = resolve_config(config)
    factory = session_factory or default_session_factory
    settings = _read_settings()
    processes = _list_processes()

    # 1. Resolve the patches directory.
    fov_only = bool(req.fov_only)
    if fov_only:
        installed = inspect_installed_patch(cfg)
        if installed.status == "missing":
            return _err_no_patch(installed.path)
        if installed.status == "foreign":
            return _err_foreign(installed.path or "")
        if installed.status == "no_group":
            return _err_no_group(installed.path or "")
        patches_dir = installed.patches_dir
        deployed = installed.path
        width, height = installed.width, installed.height
        variant = installed.variant
        exists = True
        old_text = ""
        old_aspect = (width, height)
    else:
        patches_dir = cfg.get("patches_dir") or settings.patches_dir or _first_patches_dir()
        if not patches_dir:
            return _err_no_patches()
        if not os.path.isdir(patches_dir):
            try:
                os.makedirs(patches_dir, exist_ok=True)
            except OSError:
                return _err_no_patches()

        deployed = os.path.join(patches_dir, fovtool.PNACH_NAME)
        exists = os.path.isfile(deployed)

        # 2. Read the deployed file for resolution/variant.
        old_text = ""
        if exists:
            try:
                with open(deployed, "rb") as handle:
                    old_text = handle.read().decode("utf-8-sig", "replace")
            except OSError as exc:
                return _err_pnach_write(deployed, str(exc))
        old_aspect = fovtool.read_aspect(deployed) if exists else None

        if req.resolution is not None:
            width, height = req.resolution
        elif old_aspect is not None:
            width, height = old_aspect
        else:
            width, height = cfg["width"], cfg["height"]

        variant = req.variant if req.variant in fovtool.VARIANTS else cfg["variant"]
        if variant not in fovtool.VARIANTS:
            variant = "A"

    # 3. Validate FOV (UI range; the hard validation range is wider).
    try:
        vfov = float(req.vfov)
    except (TypeError, ValueError):
        lo, hi = fovtool.ui_limits()
        return _err_bad_fov(lo, hi)
    ui_lo, ui_hi = fovtool.ui_limits()
    hard_lo, hard_hi = fovtool.validation_limits()
    if not (hard_lo <= vfov <= hard_hi) or not (ui_lo <= vfov <= ui_hi):
        return _err_bad_fov(ui_lo, ui_hi)

    try:
        ac = fovtool.aspect_constants(width, height, variant)
    except (TypeError, ValueError):
        ui_lo, ui_hi = fovtool.ui_limits()
        return _err_bad_fov(ui_lo, ui_hi)
    snap = fovtool.snap_base(vfov, ac.vcoef)
    hfov = fovtool.hfov_from_vfov(snap.used_v, ac.aspect_used)

    # Foreign-file safety for the implicit (non-rebuild) path.
    if (not fov_only and exists and not req.rebuild and old_text
            and fovtool.PROJECT_MARKER not in old_text):
        return _err_foreign(deployed)

    # 4/5. Write the pnach atomically and verify it before touching memory.
    backup: Optional[str] = None
    group_renamed = False
    try:
        if fov_only:
            # In-place edit only: keep the installed group/resolution/variant
            # and data words; rewrite the two FOV lines and the FOV comment.
            result = fovtool.write_pnach_fov(deployed, vfov, variant=None)
            backup = result.backup
            group_renamed = False
        elif req.rebuild or not exists:
            text, _info = fovtool.generate_pnach(width, height, vfov, variant)
            old_group = None
            if old_text:
                for line in old_text.splitlines():
                    stripped = line.strip()
                    if stripped.startswith("[") and stripped.endswith("]"):
                        name = stripped[1:-1]
                        if name.startswith("Ultrawide 21:9") or \
                                name.startswith("21:9 community-style"):
                            old_group = name
                            break
            new_group = fovtool.group_name(width, height, variant)
            group_renamed = old_group is not None and old_group != new_group
            backup = fovtool.write_pnach_atomic(deployed, text, make_backup=True) or None
        else:
            result = fovtool.write_pnach_fov(deployed, vfov, variant=variant)
            backup = result.backup
            group_renamed = any("group_renamed" in warning
                                for warning in result.warnings)

        readback = fovtool.read_pnach_fov(deployed)
        if readback is None or readback.pnach_word != snap.pnach_word:
            return _err_pnach_verify(deployed, backup)
    except fovtool.ForeignPnachError:
        return _err_foreign(deployed)
    except fovtool.NoUltrawideGroup:
        return _err_no_group(deployed)
    except fovtool.PnachVerifyError:
        return _err_pnach_verify(deployed, backup)
    except (fovtool.PnachError, OSError) as exc:
        return _err_pnach_write(deployed, str(exc))

    common = dict(path=deployed, used_v=snap.used_v, used_base=snap.used_base,
                  hfov=hfov, group_renamed=group_renamed)

    # 6. Live is optional / may be disabled.
    if not req.allow_live or not cfg.get("live_enabled", True):
        info = detect(cfg)
        if info.pine_state in ("RUNNING", "PAUSED"):
            result = _ok_pnach_only(
                "OK_PNACH_UNKNOWN", info=info, pine_detail_override="Live FOV is disabled.",
                **common,
            )
        else:
            result = _ok_pnach_only(
                _pnach_only_code(info.pine_state), info=info, **common
            )
        result.diagnostics = {"detect": info.__dict__, "backup": backup}
        return result

    # 6b. Live apply owns the single PINE client. If an earlier keeper is still
    # holding it, terminate that keeper and wait for it to close PINE and remove
    # its pid file before we probe. The live-vs-pnach decision stays a fresh
    # probe at Apply time. Stop it even when the keeper is now disabled so a
    # keeper left by an older config cannot keep rewriting an obsolete FOV.
    keepalive_hz = _keeper_hz(cfg)
    _keeper_stop()

    # 7. Probe PINE.
    probe = _probe_live(cfg, settings, factory)
    if probe.kind == "none":
        state = _no_listener_state(settings, processes)
        info = DetectInfo(
            platform=sys.platform, pine_state=state,
            pine_detail=_STATE_DETAIL.get(state, ""), status=None,
            game_id=None, crc=None, title=None, live_base=None, live_v=None,
            aiming=None, patches_dir=patches_dir, deployed_pnach=deployed,
            deployed_variant=variant, deployed_width=width,
            deployed_height=height, live_capable=False,
        )
        result = _ok_pnach_only(_pnach_only_code(state), info=info, **common)
        result.diagnostics = {"detect": info.__dict__, "backup": backup}
        return result
    if probe.kind == "wrong_game":
        info = DetectInfo(
            platform=sys.platform, pine_state="WRONG_GAME", pine_detail="",
            status=probe.status, game_id=probe.probe.game_id,
            crc=probe.probe.uuid, title=probe.probe.title, live_base=None,
            live_v=None, aiming=None, patches_dir=patches_dir,
            deployed_pnach=deployed, deployed_variant=variant,
            deployed_width=width, deployed_height=height, live_capable=False,
        )
        result = _ok_pnach_only("OK_PNACH_WRONG_GAME", info=info, **common)
        result.diagnostics = {"detect": info.__dict__, "backup": backup}
        return result
    if probe.kind == "no_vm":
        info = DetectInfo(
            platform=sys.platform, pine_state="SHUTDOWN", pine_detail="",
            status=2, game_id=None, crc=None, title=None, live_base=None,
            live_v=None, aiming=None, patches_dir=patches_dir,
            deployed_pnach=deployed, deployed_variant=variant,
            deployed_width=width, deployed_height=height, live_capable=False,
        )
        result = _ok_pnach_only("OK_PNACH_NO_VM", info=info, **common)
        result.diagnostics = {"detect": info.__dict__, "backup": backup}
        return result
    if probe.kind == "error":
        if probe.timeout:
            return _err_timeout(cfg.get("timeout_ms", 1200) / 1000.0, "updated")
        info = DetectInfo(
            platform=sys.platform, pine_state="PROTOCOL", pine_detail=probe.detail,
            status=None, game_id=None, crc=None, title=None, live_base=None,
            live_v=None, aiming=None, patches_dir=patches_dir,
            deployed_pnach=deployed, deployed_variant=variant,
            deployed_width=width, deployed_height=height, live_capable=False,
        )
        result = _ok_pnach_only("OK_PNACH_UNKNOWN", info=info, **common)
        result.diagnostics = {"detect": info.__dict__, "backup": backup}
        return result

    # 8. Live path.
    client = probe.client
    timeout = max(0.2, cfg.get("timeout_ms", 1200) / 1000.0)
    try:
        client.with_deadline(timeout)
        try:
            plan = gameprofile.PROFILE.plan_live_fov(
                client, vfov, variant, write_alt=cfg.get("write_alt", True)
            )
        except pine_client.PineTimeout:
            return _err_timeout(timeout, "updated")
        except pine_client.PineError as exc:
            info = DetectInfo(
                platform=sys.platform, pine_state="PROTOCOL",
                pine_detail=f"PINE error while reading pointers: {exc}",
                status=probe.status, game_id=probe.probe.game_id,
                crc=probe.probe.uuid, title=probe.probe.title,
                live_base=None, live_v=None, aiming=None,
                patches_dir=patches_dir, deployed_pnach=deployed,
                deployed_variant=variant, deployed_width=width,
                deployed_height=height, live_capable=False,
            )
            result = _ok_pnach_only("OK_PNACH_UNKNOWN", info=info, **common)
            result.diagnostics = {"detect": info.__dict__, "backup": backup}
            return result
        if plan.mode == "skipped":
            if plan.reason == "aiming":
                code = "OK_PNACH_AIMING"
            elif plan.reason in ("no_player", "bad_pointer"):
                code = "OK_PNACH_BAD_POINTER"
            else:
                code = "OK_PNACH_UNKNOWN"
            result = _ok_pnach_only(code, path=deployed, used_v=snap.used_v,
                                    used_base=snap.used_base, hfov=hfov,
                                    group_renamed=group_renamed)
            result.diagnostics = {"plan": plan.__dict__, "backup": backup}
            return result

        bridge = fovtool.fov_bridge_words()
        bridge_code = (
            (fovtool.FOV_INIT_ADDR, bridge["lui_at"]),
            (fovtool.FOV_INIT_ADDR + 4, bridge["load_f0"]),
            (fovtool.FOV_ADS_ADDR, bridge["lui_at"]),
            (fovtool.FOV_ADS_ADDR + 4, bridge["load_f12"]),
        )
        bridge_active = False
        try:
            got_code = client.read_many32([address for address, _word in bridge_code])
            bridge_active = all(
                got == expected for got, (_address, expected) in zip(got_code, bridge_code)
            )
        except pine_client.PineError:
            pass

        live_writes: list[tuple[int, int, int]] = []
        try:
            client.write_many32([(w.address, w.value) for w in plan.writes])
        except pine_client.PineTimeout:
            return _err_timeout(timeout, "updated")
        except pine_client.PineError:
            # Best effort: read what actually landed below.
            pass

        try:
            got = client.read_many32([read.address for read in plan.verify])
        except pine_client.PineTimeout:
            return _err_timeout(timeout, "updated")
        except pine_client.PineError:
            # The write packet may have executed but cannot be verified.
            write = plan.writes[0]
            result = _partial(deployed, write.address, write.value, None,
                              snap.used_v, snap.used_base, live_writes)
            result.group_renamed = group_renamed
            result.diagnostics = {"plan": plan.__dict__, "backup": backup}
            return result

        for write, value in zip(plan.writes, got):
            live_writes.append((write.address, write.value, value))

        mismatch = next(
            ((write, value) for write, value in zip(plan.writes, got)
             if value != write.value),
            None,
        )
        if mismatch is not None:
            write, value = mismatch
            result = _partial(deployed, write.address, write.value, value,
                              snap.used_v, snap.used_base, live_writes)
            result.group_renamed = group_renamed
            result.diagnostics = {"plan": plan.__dict__, "backup": backup}
            return result

        result = _ok_live(deployed, snap.used_v, snap.used_base, hfov,
                          paused=(probe.status == 1))
        result.group_renamed = group_renamed
        result.live_writes = live_writes
        if not bridge_active:
            result.requires_restart = True
            result.detail += (
                " Restart the game once to activate the zero-flicker live FOV "
                "bridge; the patch file is already migrated."
            )
        keeper_pid = None
        keeper_error = None
        if keepalive_hz:
            try:
                proc = _keeper_spawn(
                    base_bits=snap.snapped_bits,
                    write_alt=bool(cfg.get("write_alt", True)),
                    hz=keepalive_hz,
                    socket_path=client.path,
                    host=client.host,
                    port=client.port,
                    slot=client.slot,
                    timeout=max(0.2, client.timeout),
                )
                if _keeper_wait():
                    keeper_pid = proc.pid
                else:
                    keeper_error = "the keeper did not record its pid in time"
            except Exception as exc:  # pragma: no cover - host-specific
                keeper_error = str(exc)
        if keeper_pid is not None:
            result.detail += (
                f" A session keeper (pid {keeper_pid}) now re-asserts the FOV "
                "until the game ends."
            )
        result.diagnostics = {
            "plan": plan.__dict__,
            "backup": backup,
            "keeper": {
                "pid": keeper_pid,
                "hz": keepalive_hz,
                "error": keeper_error,
            },
            "bridge_active": bridge_active,
        }
        return result
    finally:
        client.close()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _print_fov(cfg: dict) -> int:
    settings = _read_settings()
    patches_dir = cfg.get("patches_dir") or settings.patches_dir or _first_patches_dir()
    deployed = fovtool.find_deployed(patches_dir)
    if not deployed:
        sys.stderr.write("error: no deployed pnach found\n")
        return 1
    fov = fovtool.read_pnach_fov(deployed)
    if fov is None:
        sys.stderr.write("error: deployed pnach has no FOV lines\n")
        return 1
    variant = fov.variant if fov.variant in fovtool.VARIANTS else "A"
    aspect = (fov.width / fov.height) if fov.width and fov.height else (16 / 9)
    vcoef = fovtool.vcoef_for(variant, aspect)
    used_v = fovtool.vfov_from_base(fov.base, vcoef)
    print(f"Path       : {deployed}")
    print(f"Variant    : {fov.variant}")
    print(f"Base       : {fovtool.fmt_num(fov.base)}")
    print(f"Used V     : {used_v:.2f} deg")
    print(f"Horizontal : {fovtool.hfov_from_vfov(used_v, aspect):.2f} deg")
    return 0


def _print_detect(info: DetectInfo) -> None:
    print(f"platform        : {info.platform}")
    print(f"pine state      : {info.pine_state}")
    print(f"pine detail     : {info.pine_detail}")
    print(f"badge           : {badge_text(info)}")
    print(f"status          : {info.status}")
    print(f"game id         : {info.game_id}")
    print(f"crc             : {info.crc}")
    print(f"title           : {info.title}")
    print(f"live base       : {info.live_base}")
    print(f"live V          : {info.live_v}")
    print(f"aiming          : {info.aiming}")
    print(f"patches dir     : {info.patches_dir}")
    print(f"deployed pnach  : {info.deployed_pnach}")
    print(f"deployed variant: {info.deployed_variant}")
    print(f"deployed res    : {info.deployed_width}x{info.deployed_height}")
    print(f"live capable    : {info.live_capable}")
    for note in info.notes:
        print(f"note            : {note}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="BLACK (Europe) live FOV - detect/apply engine"
    )
    parser.add_argument("--diagnose", action="store_true")
    parser.add_argument("--apply", nargs="?", const=True, default=None,
                        metavar="V")
    parser.add_argument("--print-fov", action="store_true")
    parser.add_argument("--no-live", action="store_true")
    parser.add_argument("--config", default=None)
    args = parser.parse_args(argv)

    cfg = resolve_config(args.config)
    if args.no_live:
        cfg["live_enabled"] = False

    if args.diagnose:
        info = detect(cfg)
        _print_detect(info)
        return 0

    if args.print_fov:
        return _print_fov(cfg)

    if args.apply is not None:
        vfov = cfg["fov"] if args.apply is True else args.apply
        req = ApplyRequest(
            vfov=float(vfov),
            variant=cfg["variant"],
            allow_live=bool(cfg.get("live_enabled", True)),
        )
        result = apply(req, cfg)
        print(f"{result.code}: {result.title}")
        print(result.detail)
        if result.pnach_path:
            print(f"pnach: {result.pnach_path}")
        if result.used_v is not None:
            print(f"used V: {result.used_v:.2f} deg (base {result.used_base:.2f})")
        return 0 if not result.code.startswith("ERR_") else 1

    parser.print_help()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
