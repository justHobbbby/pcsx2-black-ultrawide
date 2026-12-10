#!/usr/bin/env python3
"""Build the BLACK 1.0 per-game/resolution/OS release archives."""

from __future__ import annotations

import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"

VERSIONS = (
    {
        "code": "USA",
        "dir": "Black/USA",
        "name": "BLACK (USA)",
        "serial": "SLUS-21376",
        "crc": "5C891FF1",
    },
    {
        "code": "EUR",
        "dir": "Black/EUR",
        "name": "BLACK (Europe)",
        "serial": "SLES-53886",
        "crc": "ADDFF505",
    },
    {
        "code": "JPN",
        "dir": "Black/JPN",
        "name": "BLACK (Japan)",
        "serial": "SLPM-66354",
        "crc": "B3A9F9ED",
    },
)

RESOLUTIONS = ("2560x1080", "3440x1440", "3840x1600")

COMMON_PYTHON = (
    "appcore.py",
    "fovtool.py",
    "gameprofile.py",
    "keeper.py",
    "pcsx2_locator.py",
    "pine_client.py",
    "uilayout.py",
    "black_profile.json",
)


def package_readme(
    *,
    game: str,
    serial: str,
    crc: str,
    resolution: str,
    os_name: str,
) -> str:
    launcher = "FOV\\fov-win.bat" if os_name == "Windows" else "FOV/fov-linux.sh"
    linux_help = ""
    if os_name == "Linux":
        linux_help = """
Linux launcher:
  - File manager: allow executing FOV/fov-linux.sh as a program, then launch it.
  - Terminal: bash FOV/fov-linux.sh
"""
    return f"""BLACK Ultrawide + Live FOV 1.0

Game:       {game}
Serial:     {serial}
CRC:        {crc}
Resolution: {resolution}
Platform:   {os_name}

Install
-------
1. Copy pnach/{serial}_{crc}.pnach into PCSX2's patches folder.
   Keep the filename unchanged.
2. In PCSX2, set Graphics -> Aspect Ratio to "Auto 4:3/3:2".
3. Disable the official "Widescreen 16:9" patch group.
4. Enable exactly one "Ultrawide 21:9 {resolution}" patch group.
5. To use live FOV adjustment, enable PCSX2's advanced settings, then enable
   PINE under Settings -> Advanced and set PINE Slot to 28011.
6. Fully restart PCSX2 after enabling PINE.
7. Run: {launcher}
{linux_help}
If PCSX2 is already running when the pnach is installed, restart the game once.
"""


def add_file_to_zip(archive: zipfile.ZipFile, source: Path, target: str) -> None:
    archive.write(source, target)


def add_file_to_tar(archive: tarfile.TarFile, source: Path, target: str) -> None:
    info = archive.gettarinfo(str(source), arcname=target)
    if source.name == "fov-linux.sh":
        info.mode = 0o755
    with source.open("rb") as handle:
        archive.addfile(info, handle)


def build_windows(version: dict, resolution: str, archive_path: Path) -> None:
    base = ROOT / version["dir"]
    serial = version["serial"]
    crc = version["crc"]
    root_name = f"BLACK-{version['code']}-{resolution}-Windows"
    pnach = base / "patches" / f"21-9_{resolution}" / f"{serial}_{crc}.pnach"
    tools = base / "tools"

    files = {
        "pnach/" + pnach.name: pnach,
        "FOV/fov-win.bat": tools / "fov-win.bat",
        "FOV/config.ini": tools / "config.ini",
        "FOV/windows/fov-win.ps1": tools / "windows" / "fov-win.ps1",
        "FOV/windows/common.ps1": tools / "windows" / "common.ps1",
        "FOV/common/black_profile.json": tools / "common" / "black_profile.json",
        "LICENSE": base / "LICENSE",
    }
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        for target, source in files.items():
            add_file_to_zip(archive, source, f"{root_name}/{target}")
        archive.writestr(
            f"{root_name}/README.txt",
            package_readme(
                game=version["name"],
                serial=serial,
                crc=crc,
                resolution=resolution,
                os_name="Windows",
            ),
        )


def build_linux(version: dict, resolution: str, archive_path: Path) -> None:
    base = ROOT / version["dir"]
    serial = version["serial"]
    crc = version["crc"]
    root_name = f"BLACK-{version['code']}-{resolution}-Linux"
    pnach = base / "patches" / f"21-9_{resolution}" / f"{serial}_{crc}.pnach"
    tools = base / "tools"

    files = {
        "pnach/" + pnach.name: pnach,
        "FOV/fov-linux.sh": tools / "fov-linux.sh",
        "FOV/config.ini": tools / "config.ini",
        "FOV/linux/fovapp.py": tools / "linux" / "fovapp.py",
        "LICENSE": base / "LICENSE",
    }
    files.update(
        {
            f"FOV/common/{name}": tools / "common" / name
            for name in COMMON_PYTHON
        }
    )
    with tarfile.open(archive_path, "w:gz") as archive:
        for target, source in files.items():
            add_file_to_tar(archive, source, f"{root_name}/{target}")
        readme = package_readme(
            game=version["name"],
            serial=serial,
            crc=crc,
            resolution=resolution,
            os_name="Linux",
        ).encode("utf-8")
        info = tarfile.TarInfo(f"{root_name}/README.txt")
        info.size = len(readme)
        info.mode = 0o644
        import io

        archive.addfile(info, io.BytesIO(readme))


def main() -> int:
    DIST.mkdir(exist_ok=True)
    for old in DIST.glob("BLACK-*"):
        old.unlink()

    for version in VERSIONS:
        for resolution in RESOLUTIONS:
            windows = DIST / f"BLACK-{version['code']}-{resolution}-Windows.zip"
            linux = DIST / f"BLACK-{version['code']}-{resolution}-Linux.tar.gz"
            build_windows(version, resolution, windows)
            build_linux(version, resolution, linux)
            print(windows.name)
            print(linux.name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
