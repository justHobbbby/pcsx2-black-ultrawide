# BLACK — Ultrawide + Live FOV for PCSX2

Ultrawide patches and a live FOV adjuster for *BLACK* on PCSX2 2.8.x.
Download the package matching your game version, resolution, and operating system.

| Game / Serial | CRC | Aspect / Resolution | OS | Download |
| --- | --- | --- | --- | --- |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 2560×1080 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-2560x1080-Windows.zip) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 2560×1080 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-2560x1080-Linux.tar.gz) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 3440×1440 (Default) | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3440x1440-Windows.zip) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 3440×1440 (Default) | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3440x1440-Linux.tar.gz) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 3840×1600 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3840x1600-Windows.zip) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 3840×1600 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3840x1600-Linux.tar.gz) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 2560×1080 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-2560x1080-Windows.zip) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 2560×1080 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-2560x1080-Linux.tar.gz) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 3440×1440 (Default) | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3440x1440-Windows.zip) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 3440×1440 (Default) | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3440x1440-Linux.tar.gz) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 3840×1600 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3840x1600-Windows.zip) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 3840×1600 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3840x1600-Linux.tar.gz) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 2560×1080 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-2560x1080-Windows.zip) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 2560×1080 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-2560x1080-Linux.tar.gz) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 3440×1440 (Default) | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-3440x1440-Windows.zip) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 3440×1440 (Default) | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-3440x1440-Linux.tar.gz) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 3840×1600 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-3840x1600-Windows.zip) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 3840×1600 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-3840x1600-Linux.tar.gz) |

All three resolutions are presented using the monitor industry’s standard **21:9**
marketing category.

## Install

1. Download and extract the package for your game, resolution, and OS.
2. Copy the pnach from `pnach/` into PCSX2's `patches` folder. Keep its exact filename:

   | Game | Pnach filename |
   | --- | --- |
   | Japan | `SLPM-66354_B3A9F9ED.pnach` |
   | USA | `SLUS-21376_5C891FF1.pnach` |
   | Europe | `SLES-53886_ADDFF505.pnach` |

   Common locations:

   - Linux Flatpak: `~/.var/app/net.pcsx2.PCSX2/config/PCSX2/patches/`
   - Linux: `~/.config/PCSX2/patches/`
   - Windows: `Documents\PCSX2\patches\`

3. In PCSX2, open **Settings → Graphics** and set **Aspect Ratio** to
   **Auto 4:3/3:2**.
4. In the game's patch list, disable the official **Widescreen 16:9** group, then enable
   exactly one **Ultrawide** group matching your resolution.
5. To use the live FOV adjuster, enable PINE in PCSX2:
   - PCSX2 hides advanced options by default. First enable **Show Advanced Settings**
     (the exact menu name varies slightly between PCSX2 versions).
   - Open **Settings → Advanced**, enable **PINE**, and set **PINE Slot** to `28011`.
   - Fully quit and restart PCSX2 after enabling PINE. Applying the setting alone does
     not start the PINE listener.
6. Run the FOV adjuster from the package's `FOV/` folder:
   - **Windows:** double-click `FOV\fov-win.bat`.
   - **Linux, file manager:** make `FOV/fov-linux.sh` executable with
     **Properties → Permissions → Allow executing file as program** (some file managers
     call this **Run as a Program**), then double-click it.
   - **Linux, terminal:** run it without changing permissions:

     ```bash
     cd /path/to/FOV
     bash ./fov-linux.sh
     ```

     Alternatively, run `chmod +x fov-linux.sh` once and then launch it with
     `./fov-linux.sh`.

If PCSX2 and *BLACK* are already running when you install or replace the pnach, restart
the game once. Subsequent live FOV changes do not require a restart.

## Details

- [BLACK Japan](Black/JPN/README.md) · [中文](Black/JPN/README.zh-CN.md)
- [BLACK USA](Black/USA/README.md) · [中文](Black/USA/README.zh-CN.md)
- [BLACK Europe](Black/EUR/README.md) · [中文](Black/EUR/README.zh-CN.md)

Game content and trademarks belong to their respective owners.
