# BLACK — Ultrawide + Live FOV for PCSX2

**Demo** — Click the image to watch the actual gameplay on YouTube.

[![Watch the BLACK ultrawide demo](https://img.youtube.com/vi/gcZ-_A39svE/maxresdefault.jpg)](https://www.youtube.com/watch?v=gcZ-_A39svE)

Ultrawide patches and a live FOV adjuster for *BLACK* on PCSX2 2.8.x.
Download the package matching your game version, resolution, and operating system.

| Game / Serial | CRC | Aspect / Resolution | OS | Download |
| --- | --- | --- | --- | --- |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 2560×1080 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-2560x1080-Windows.zip) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 2560×1080 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-2560x1080-Linux.tar.gz) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 3440×1440 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3440x1440-Windows.zip) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 3440×1440 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3440x1440-Linux.tar.gz) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 3840×1600 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3840x1600-Windows.zip) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 21:9 · 3840×1600 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3840x1600-Linux.tar.gz) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 2560×1080 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-2560x1080-Windows.zip) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 2560×1080 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-2560x1080-Linux.tar.gz) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 3440×1440 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-3440x1440-Windows.zip) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 3440×1440 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-3440x1440-Linux.tar.gz) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 3840×1600 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-3840x1600-Windows.zip) |
| BLACK (Europe) / SLES-53886 | ADDFF505 | 21:9 · 3840×1600 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-EUR-3840x1600-Linux.tar.gz) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 2560×1080 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-2560x1080-Windows.zip) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 2560×1080 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-2560x1080-Linux.tar.gz) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 3440×1440 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3440x1440-Windows.zip) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 3440×1440 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3440x1440-Linux.tar.gz) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 3840×1600 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3840x1600-Windows.zip) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 21:9 · 3840×1600 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3840x1600-Linux.tar.gz) |

All three resolutions are presented using the monitor industry’s standard **21:9**
marketing category.

## Install

1. Download the archive for your game, resolution, and OS, then extract it
   completely before doing anything else:

   - **Windows:** right-click the `.zip` and choose **Extract All** (on Windows 11 this
     sits under **Show more options**).
   - **Linux:** open the `.tar.gz` in your archive manager, or extract it from a
     terminal:

     ```bash
     tar xzf BLACK-<GAME>-<RESOLUTION>-Linux.tar.gz
     ```

   Everything you need comes out of that one extraction: the `pnach/` folder, the
   `FOV/` folder, and `README.txt`. Do not copy single files out of the archive
   preview window and do not launch anything from inside it — the FOV launcher loads
   files from folders that sit next to it.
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
6. Run the FOV adjuster from the extracted package's `FOV/` folder. Keep `FOV/`
   exactly as extracted — the launcher loads `FOV/common/` plus `FOV/linux/` or
   `FOV/windows/`, so moving the launcher out on its own breaks it.
   - **Windows:** double-click `FOV\fov-win.bat`. Nothing to install: it uses the
     PowerShell 5.1 and .NET Framework 4.x that ship with Windows.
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
   - **Linux requirement:** the adjuster is a Python 3 + Tkinter dialog. Check it with
     `python3 -c "import tkinter"`; if that prints an error, install the Tk binding
     first:

     | Distro | Command |
     | --- | --- |
     | Fedora | `sudo dnf install python3-tkinter` |
     | Debian / Ubuntu / Mint | `sudo apt install python3-tk` |
     | Arch / Manjaro | `sudo pacman -S tk` |

     If the dialog never appears, launch it once from a terminal
     (`bash ./fov-linux.sh`): a double-clicked launcher has no terminal, so a missing
     module, a missing display or a missing pnach looks like nothing happening at all,
     while the terminal prints the actual reason.

If PCSX2 and *BLACK* are already running when you install or replace the pnach, restart
the game once. Subsequent live FOV changes do not require a restart.

Game content and trademarks belong to their respective owners.
