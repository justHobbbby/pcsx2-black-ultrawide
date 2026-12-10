# Credits

- **PCSX2** — PlayStation 2 emulator: <https://pcsx2.net/>
- **PCSX2 `pcsx2_patches`** — the official patch repository:
  <https://github.com/PCSX2/pcsx2_patches>
- **No.47 / Arapapa** — the official PCSX2 16:9 widescreen patch for
  *BLACK* (Japan, `SLPM-66354`). Its widescreen enable flags, camera aspect words,
  HUD shrink word, and patch addresses are the base for this project.
- **Gabominated** — the optional `[60 FPS]`, `[Video Mode]`, and
  `[No Blur While Reload]` groups included in the pnach files.
- **asaega / P8M3** — the community 21:9 method for the US release
  (`SLUS-21376`): keep the official 16:9 projection, set the `1.75` FOV factor, and
  stretch the output to the panel. The JP community fallback in this project is the
  translated equivalent.

## Changes in this project

- Generalised the official 16:9 projection to true-aspect 21:9:
  `A=W/H`, `p=3A/4`, `k=(4/3)/A`, with the official 16:9 values as the exact
  `A=16/9` special case.
- Added the four shipped A-resolution files and the B / community alternatives.
- Added a vertical-FOV knob at the two original `lui` sites
  (`0x0010FE2C`, `0x00158168`) with `patch=0` persistence and `lui` rounding.
- Replaced live constant races with a boot-installed `lui/lwc1` bridge that loads one
  shared writable FOV literal; pnach migration is automatic and polling is off by default.
- Added the live FOV tool: PINE transport, pointer validation, one-shot data writes,
  pnach editing, the Linux Tk dialog, and the Windows WinForms dialog.
- Added `docs/FOV.md`, `docs/LIVE_FOV.md`, and `docs/TESTING.md`.

The patch addresses and original widescreen logic belong to the PCSX2 community.
The 21:9 derivation, live FOV implementation, and documentation are this project's
work. All trademarks and game content belong to their respective owners.

The pnach constants are derived from the PCSX2 community `pcsx2_patches` project
(which has no explicit license); they are provided for interoperability only. The
original code and documentation in this repository are released under the MIT license.
