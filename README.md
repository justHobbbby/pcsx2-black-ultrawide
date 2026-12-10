# BLACK — Ultrawide + Live FOV for PCSX2

Ultrawide patches and a live FOV adjuster for *BLACK* on PCSX2 2.8.x.
Download the package matching your game version, resolution, and operating system.

| Game / Serial | CRC | Aspect / Resolution | OS | Download |
| --- | --- | --- | --- | --- |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 64:27 · 2560×1080 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-2560x1080-Windows.zip) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 64:27 · 2560×1080 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-2560x1080-Linux.tar.gz) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 43:18 · 3440×1440 (Default) | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3440x1440-Windows.zip) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 43:18 · 3440×1440 (Default) | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3440x1440-Linux.tar.gz) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 24:10 · 3840×1600 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3840x1600-Windows.zip) |
| BLACK (Japan) / SLPM-66354 | B3A9F9ED | 24:10 · 3840×1600 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-JPN-3840x1600-Linux.tar.gz) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 64:27 · 2560×1080 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-2560x1080-Windows.zip) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 64:27 · 2560×1080 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-2560x1080-Linux.tar.gz) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 43:18 · 3440×1440 (Default) | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3440x1440-Windows.zip) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 43:18 · 3440×1440 (Default) | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3440x1440-Linux.tar.gz) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 24:10 · 3840×1600 | Windows | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3840x1600-Windows.zip) |
| BLACK (USA) / SLUS-21376 | 5C891FF1 | 24:10 · 3840×1600 | Linux | [Download](https://github.com/justHobbbby/pcsx2-black-ultrawide/releases/latest/download/BLACK-USA-3840x1600-Linux.tar.gz) |

The aspect values are the exact image ratios. PCSX2 and monitor vendors often market
these collectively as “21:9”.

## Install

1. Download and extract the package for your game, resolution, and OS.
2. Copy the pnach from `pnach/` into PCSX2's `patches` folder. Keep its exact filename:

   | Game | Pnach filename |
   | --- | --- |
   | Japan | `SLPM-66354_B3A9F9ED.pnach` |
   | USA | `SLUS-21376_5C891FF1.pnach` |

   Common locations:

   - Linux Flatpak: `~/.var/app/net.pcsx2.PCSX2/config/PCSX2/patches/`
   - Linux: `~/.config/PCSX2/patches/`
   - Windows: `Documents\PCSX2\patches\`

3. In PCSX2, open **Settings → Graphics** and set **Aspect Ratio** to
   **Auto 4:3/3:2**.
4. In the game's patch list, disable the official **Widescreen 16:9** group, then enable
   exactly one **Ultrawide** group matching your resolution.
5. To adjust FOV, run the tool in the package's `FOV/` folder. Live adjustment requires
   PINE and is available on Linux and Windows.

If PCSX2 and *BLACK* are already running when you install or replace the pnach, restart
the game once. Subsequent live FOV changes do not require a restart.

## Details

- [BLACK Japan](Black/JPN/README.md) · [中文](Black/JPN/README.zh-CN.md)
- [BLACK USA](Black/USA/README.md) · [中文](Black/USA/README.zh-CN.md)

Game content and trademarks belong to their respective owners.
