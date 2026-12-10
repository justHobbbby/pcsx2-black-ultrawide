#!/usr/bin/env python3
"""Locate PCSX2's PINE settings, patches folder, processes and socket.

Read-only. This module never writes ``PCSX2.ini`` or any PCSX2 file.

Socket-first rule (enforced by ``appcore``): a live listener wins even when the
INI still says ``EnablePINE=false``. ``locate`` records a note when it sees
that situation so diagnostics explain it.

Python 3 standard library only.
"""

from __future__ import annotations

import argparse
import configparser
import os
import sys
from dataclasses import dataclass, field
from typing import Optional

COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

import pine_client  # noqa: E402


def _is_windows() -> bool:
    return os.name == "nt"


def home() -> str:
    return os.path.expanduser("~")


# ---------------------------------------------------------------------------
# Dataclasses
# ---------------------------------------------------------------------------
@dataclass
class PineSettings:
    enabled: bool
    slot: int
    ini_path: Optional[str]
    patches_dir: Optional[str]
    source: str = "none"          # "flatpak" | "native" | "windows" | "none"

    @property
    def status(self) -> str:
        if not self.enabled:
            return "PINE disabled in PCSX2.ini"
        return f"PINE enabled, slot {self.slot}"


@dataclass
class Pcsx2Process:
    pid: int
    comm: str
    exe: str
    runtime_dir: str
    private_runtime: bool


@dataclass
class LocatorReport:
    platform: str
    settings: PineSettings
    processes: list[Pcsx2Process]
    patches_dir: Optional[str]
    deployed_pnach: Optional[str]
    socket_candidates: list[str]
    chosen_socket: Optional[str]
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Candidate paths
# ---------------------------------------------------------------------------
def ini_candidates() -> list[str]:
    h = home()
    if _is_windows():
        candidates: list[str] = []
        appdata = os.environ.get("APPDATA", "")
        userprofile = os.environ.get("USERPROFILE", h)
        if appdata:
            candidates.append(os.path.join(appdata, "PCSX2", "inis", "PCSX2.ini"))
        candidates.append(
            os.path.join(userprofile, "Documents", "PCSX2", "inis", "PCSX2.ini")
        )
        return candidates
    return [
        # Flatpak
        os.path.join(h, ".var", "app", "net.pcsx2.PCSX2", "config", "PCSX2",
                     "inis", "PCSX2.ini"),
        # Native Linux
        os.path.join(h, ".config", "PCSX2", "inis", "PCSX2.ini"),
        os.path.join(h, ".config", "PCSX2", "PCSX2.ini"),
        # macOS (harmless; live tool is Windows/Linux only)
        os.path.join(h, "Library", "Application Support", "PCSX2", "inis",
                     "PCSX2.ini"),
    ]


def patches_candidates(ini_path: Optional[str] = None) -> list[str]:
    h = home()
    candidates: list[str] = []
    if ini_path:
        candidates.append(os.path.join(os.path.dirname(ini_path), "patches"))
    if _is_windows():
        userprofile = os.environ.get("USERPROFILE", h)
        appdata = os.environ.get("APPDATA", "")
        candidates.append(os.path.join(userprofile, "Documents", "PCSX2", "patches"))
        if appdata:
            candidates.append(os.path.join(appdata, "PCSX2", "patches"))
    else:
        candidates.extend([
            os.path.join(h, ".var", "app", "net.pcsx2.PCSX2", "config", "PCSX2",
                         "patches"),
            os.path.join(h, ".config", "PCSX2", "patches"),
            os.path.join(h, "Documents", "PCSX2", "patches"),
            os.path.join(h, "Library", "Application Support", "PCSX2", "patches"),
        ])

    seen: set[str] = set()
    result: list[str] = []
    for path in candidates:
        key = os.path.normcase(os.path.abspath(path))
        if key not in seen:
            seen.add(key)
            result.append(path)
    return result


def _source_for(path: str) -> str:
    if ".var/app/net.pcsx2.PCSX2" in path.replace("\\", "/"):
        return "flatpak"
    if _is_windows():
        return "windows"
    return "native"


def _first_existing(candidates: list[str]) -> Optional[str]:
    for candidate in candidates:
        if os.path.isdir(candidate):
            return candidate
    return None


# ---------------------------------------------------------------------------
# INI reading (tolerant, never writes)
# ---------------------------------------------------------------------------
def read_pine_settings(ini_path: Optional[str] = None) -> PineSettings:
    """Read ``[EmuCore] EnablePINE`` / ``PINESlot`` from the first usable INI.

    Missing or malformed INI files are ignored; the fallback is disabled PINE
    on the default slot with source ``none``.
    """
    candidates = [ini_path] if ini_path is not None else ini_candidates()
    for path in candidates:
        if not path or not os.path.isfile(path):
            continue
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            parser.read(path, encoding="utf-8")
        except (configparser.Error, OSError, UnicodeDecodeError):
            continue
        if not parser.has_section("EmuCore"):
            continue
        enabled = False
        slot = pine_client.DEFAULT_SLOT
        if parser.has_option("EmuCore", "EnablePINE"):
            try:
                enabled = parser.getboolean("EmuCore", "EnablePINE")
            except ValueError:
                enabled = parser.get("EmuCore", "EnablePINE").strip().lower() in (
                    "1", "true", "yes", "on",
                )
        if parser.has_option("EmuCore", "PINESlot"):
            try:
                slot = parser.getint("EmuCore", "PINESlot")
            except ValueError:
                pass
        patches = _first_existing(patches_candidates(path))
        return PineSettings(enabled, slot, path, patches, _source_for(path))
    return PineSettings(False, pine_client.DEFAULT_SLOT, None, None, "none")


# ---------------------------------------------------------------------------
# Process discovery
# ---------------------------------------------------------------------------
def pcsx2_processes() -> list[Pcsx2Process]:
    if not sys.platform.startswith("linux"):
        return []
    result: list[Pcsx2Process] = []
    for pid in pine_client.pcsx2_pids():
        runtime = pine_client.runtime_dir_for_pid(pid)
        private = False
        try:
            host_stat = os.stat(runtime)
            sandbox_stat = os.stat(f"/proc/{pid}/root{runtime}")
            private = (host_stat.st_dev, host_stat.st_ino) != (
                sandbox_stat.st_dev, sandbox_stat.st_ino,
            )
        except OSError:
            pass
        result.append(
            Pcsx2Process(
                pid=pid,
                comm=pine_client._pid_comm(pid),
                exe=pine_client._pid_exe(pid),
                runtime_dir=runtime,
                private_runtime=private,
            )
        )
    return result


# ---------------------------------------------------------------------------
# Deployed pnach / full report
# ---------------------------------------------------------------------------
def find_deployed(patches_dir: Optional[str], serial: str, crc: str) -> Optional[str]:
    return pine_client.find_deployed_pnach(patches_dir or "", serial, crc)


def locate(
    serial: str,
    crc: str,
    *,
    ini_path: Optional[str] = None,
    patches_dir: Optional[str] = None,
    explicit_socket: Optional[str] = None,
) -> LocatorReport:
    settings = read_pine_settings(ini_path)
    processes = pcsx2_processes()

    patches = patches_dir
    if patches is None:
        patches = settings.patches_dir or _first_existing(patches_candidates(ini_path))

    deployed = find_deployed(patches, serial, crc)
    if deployed is None:
        for candidate in patches_candidates(ini_path):
            deployed = find_deployed(candidate, serial, crc)
            if deployed:
                if patches is None:
                    patches = candidate
                break

    sockets = pine_client.socket_candidates(settings.slot, explicit_socket)
    chosen = None
    for path in sockets:
        if pine_client._is_socket(path):
            chosen = path
            break

    notes: list[str] = []
    if settings.ini_path is None:
        notes.append("PCSX2.ini was not found; PINE state is unknown")
    if chosen and not settings.enabled:
        notes.append(
            "a PINE listener is present although the INI says EnablePINE=false "
            "(socket-first: the listener wins)"
        )
    if settings.enabled and not chosen:
        notes.append("PINE is enabled in the INI but no listener was found")
    if not processes and chosen:
        notes.append("no PCSX2 process was detected, but a PINE socket exists")
    if not patches:
        notes.append("no PCSX2 patches folder was found")
    if deployed is None:
        notes.append(f"{serial}_{crc}.pnach was not found in the patches folder")

    return LocatorReport(
        platform=sys.platform,
        settings=settings,
        processes=processes,
        patches_dir=patches,
        deployed_pnach=deployed,
        socket_candidates=sockets,
        chosen_socket=chosen,
        notes=notes,
    )


def diagnose(serial: str = "SLUS-21376", crc: str = "5C891FF1") -> int:
    report = locate(serial, crc)
    print(f"platform        : {report.platform}")
    print(f"ini             : {report.settings.ini_path or 'not found'}")
    print(f"PINE            : {report.settings.status}")
    print(f"PINE source     : {report.settings.source}")
    print(f"slot            : {report.settings.slot}")
    print(f"patches folder  : {report.patches_dir or 'not found'}")
    print(f"deployed pnach  : {report.deployed_pnach or 'not found'}")
    print(f"PCSX2 processes : {len(report.processes)}")
    for proc in report.processes:
        print(f"  pid {proc.pid}: comm={proc.comm!r} exe={proc.exe!r} "
              f"runtime={proc.runtime_dir!r} private={proc.private_runtime}")
    print("socket candidates:")
    for path in report.socket_candidates:
        print(f"  {'FOUND' if pine_client._is_socket(path) else '     '} {path}")
    print(f"selected socket : {report.chosen_socket or 'none'}")
    for note in report.notes:
        print(f"note            : {note}")
    return 0


def _main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Locate PCSX2 PINE/pnach paths")
    parser.add_argument("--diagnose", action="store_true")
    parser.add_argument("--serial", default="SLUS-21376")
    parser.add_argument("--crc", default="5C891FF1")
    parser.add_argument("--ini", default=None)
    parser.add_argument("--socket", default=None)
    args = parser.parse_args(argv)
    if args.ini or args.socket:
        report = locate(args.serial, args.crc, ini_path=args.ini,
                        explicit_socket=args.socket)
        print(report)
        return 0
    return diagnose(args.serial, args.crc)


if __name__ == "__main__":
    raise SystemExit(_main())
