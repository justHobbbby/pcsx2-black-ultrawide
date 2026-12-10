English | [中文](README.zh-CN.md)

# BLACK — 21:9 Ultrawide + Live FOV (PCSX2)

21:9 true-aspect (Hor+) patch for *BLACK* (Europe), derived from the official PCSX2
16:9 widescreen patch (No.47; PAL port by Some Chump). The official patch supplies the widescreen
data words; this project adds the 21:9 projection constants, a FOV knob, and an optional
live FOV adjuster.

Game `SLES-53886` · CRC `ADDFF505` · patch file must be `SLES-53886_ADDFF505.pnach` ·
targets PCSX2 2.8.x (audited with 2.8.2); the runtime checkpoints in docs/TESTING.md
are user-run.

The pnach works on its own. The live adjuster needs PINE and is Linux/Windows only.

## Downloads

| Aspect | Resolution | File |
| --- | --- | --- |
| 21:9 (UWFHD) | 2560×1080 | [Download](patches/21-9_2560x1080/SLES-53886_ADDFF505.pnach) |
| 21:9 (UWQHD) | 3440×1440 (default) | [Download](patches/21-9_3440x1440/SLES-53886_ADDFF505.pnach) |
| 21:9 (UW4K) | 3840×1600 | [Download](patches/21-9_3840x1600/SLES-53886_ADDFF505.pnach) |
| 21:9 | 2520×1080 | [Download](patches/21-9_2520x1080/SLES-53886_ADDFF505.pnach) |

All four downloads use **variant A** (linear HUD shrink). Alternative methods are shipped
at 3440×1440 only:

- [Variant B](patches/alt/SLES-53886_ADDFF505_B.pnach) — `1/sqrt(A)` HUD shrink.
- [Community-style](patches/alt/SLES-53886_ADDFF505_COMMUNITY.pnach) — official 16:9
  projection with the community `1.75` FOV factor, stretched to the panel.

The `patches/alt/` filenames intentionally do **not** match the deployable name, so PCSX2
cannot load two files by accident. To use one, rename it to
`SLES-53886_ADDFF505.pnach` (replace the existing file) and restart the game. The FOV
dialog is FOV-only: it detects the installed pnach and changes only the FOV; changing the
resolution or method means replacing the pnach (or using the CLI). Only one ultrawide
group may be enabled at a time.

## Install

1. In PCSX2, set **Graphics → Aspect Ratio** to **Auto 4:3/3:2**. The pnach sets
   `gsaspectratio=W:H`; with `Auto 4:3/3:2`, PCSX2 uses the patch's target aspect.
2. Copy the pnach for your resolution into PCSX2's `patches` folder and keep the exact
   filename `SLES-53886_ADDFF505.pnach`.

   **Tip:** In PCSX2, open **Tools → Open Data Directory**; the `patches` folder is
   inside it.

   - Flatpak: `~/.var/app/net.pcsx2.PCSX2/config/PCSX2/patches/`
   - Linux: `~/.config/PCSX2/patches/`
   - Windows: `Documents\PCSX2\patches\`
3. In the per-game patch list:
   - **Disable** the official `Widescreen 16:9` group.
   - **Enable exactly one** `Ultrawide 21:9 <resolution>` group.
   - Leave `[60 FPS]`, `[Video Mode]`, and `[No Blur While Reload]` off for the first pass.

> The official `Widescreen 16:9` group is auto-enabled by the global "Enable Widescreen
> Patches" setting and writes the same addresses. Unchecking it in the per-game list is
> enough to suppress it. Enabling both the official group and an ultrawide group gives
> conflicting aspect/HUD words.

If you replace the pnach or change the group name (resolution or community variant),
PCSX2 may lose the per-game selection; re-enable the group after the change.

## Live FOV

The live adjuster changes the running game's FOV base and writes the same value into the
pnach for the next boot. Runtime changes are **data writes only**: the pnach installs a
static bridge once at boot, and the game later loads the shared FOV literal. Without PINE,
the tool still edits the pnach: restart the game to apply the new FOV.

The dialog is FOV-only. It reads the installed pnach and shows
`Patch: 3440x1440 · method A` (or the detected resolution/method). If no project pnach is
installed, or the file is foreign/incomplete, it shows a short hint and disables **Apply**;
install or replace `SLES-53886_ADDFF505.pnach` and reopen the tool. The dialog never changes
the resolution, method, or rebuilds the pnach.

### Enable PINE

1. PCSX2 → **Settings → Advanced → Enable PINE**; set **PINE Slot** to **28011**.
2. **Fully quit PCSX2 and start it again** (or load/change a game). Applying settings
   alone does not start the PINE listener.
3. Start *BLACK* and open the FOV tool.

> **Security:** PINE is an unauthenticated local debugging port. While it is enabled,
> any program running as your user can read/write emulated RAM and request save states.
> Enable it only while using the FOV tool, and turn it off afterwards.

### Launching the tool

Start it manually with `tools/fov-linux.sh` (Linux) or `tools/fov-win.bat`
(Windows). There is no global hotkey and no system service: the dialog stays
open only while you use it.

- If *BLACK* is loaded in PCSX2 and PINE is on, **Apply** writes live to the
  game and saves the same value to the pnach. The updated patch installs a
  static `lui/lwc1` bridge at boot; the game loads one shared FOV float instead
  of materializing an old `lui` immediate. Live Apply updates that float and the
  player FOV fields together, so gameplay cannot alternate between old and new
  values. No polling keeper is needed.
- Otherwise **Apply** edits the pnach only, and the new FOV takes effect on the
  next boot.

Launching the tool again while it is already open raises the existing window.

On GNOME Wayland the dialog can open behind a fullscreen game (phase-1
limitation). Use **Alt-Tab** or **Super** to bring it forward. Windows normally
raises the dialog in front; exclusive-fullscreen games may still minimize.

### One Apply

**Apply** probes PINE again and chooses the mode:

| Situation | What Apply does |
| --- | --- |
| PINE connected to *BLACK*, game running/paused, CRC/serial match, not aiming | **Live + patch file.** Writes the new base to the running game and saves the same FOV to the pnach. Title: `Applied live and updated the patch file.` |
| PCSX2 closed | **Patch file only.** `Updated the patch file only.` The FOV applies on the next boot. |
| PINE disabled | **Patch file only.** `Updated the patch file only.` Enable PINE and fully restart PCSX2. |
| PINE enabled but not listening | **Patch file only.** `Updated the patch file only.` Fully restart PCSX2 or reload the game. |
| No game loaded | **Patch file only.** `Updated the patch file only.` Start *BLACK*. |
| Another game / CRC or serial mismatch | **Patch file only.** `Updated the patch file. No game memory was touched.` |
| Aiming down sights | **Patch file only.** `Patch file updated. Live FOV was skipped while aiming.` Release ADS and Apply again. |
| Player/camera pointer not ready (menu, cutscene, loading) | **Patch file only.** `Patch file updated. Live FOV was skipped.` Try again in gameplay. |
| Live write read-back mismatch | **Patch file updated, but the live write could not be verified.** The pnach is correct; restart the game. |

The result always names the mode that ran. The live badge is only a hint; Apply re-probes.

## A / B / community: what to compare

The projection is true-aspect and Hor+ in A and B: vertical FOV and vertical framing stay
the same, horizontal view grows. They differ only in the HUD shrink word.

| Variant | HUD shrink | Group name | Use |
| --- | --- | --- | --- |
| **A** (default) | `k=(4/3)/A` (linear) | `Ultrawide 21:9 WxH` | Default. HUD toward the central area. |
| **B** | `k2=1/sqrt(A)` | same as A | HUD is wider than A. Use if A feels too narrow. |
| **Community** | `k=0.75` (16:9 kept) | `21:9 community-style WxH` | Fallback: 16:9 render stretched to the panel. HUD spread out. |

Manual protocol:

1. Capture the same scene with **A** (a round object plus a doorway works well).
2. Replace the installed pnach with **B** (`patches/alt/SLES-53886_ADDFF505_B.pnach`
   renamed to `SLES-53886_ADDFF505.pnach`, or use the CLI) and restart the game. Capture
   the same scene.
3. Compare HUD placement/clipping, roundness of objects, vertical framing, and edge
   culling. If A is too narrow, try B; if B is too wide or clipped, keep A.
4. If A/B expose culling, pop-in, or an unacceptable HUD, try the community fallback.
   It is not true-aspect: objects may look wider and the HUD is spread out.

The full manual protocol is in [docs/TESTING.md](docs/TESTING.md).

## Caveats

- **Savestates carry the old FOV instruction.** Loading an old savestate can revert the
  pnach FOV. Use a fresh boot when checking FOV persistence.
- **Use a fresh boot after updating from an older patch.** The zero-flicker bridge is
  installed by `patch=0` at boot. The tool migrates the file automatically and asks for
  one restart if the running game still has the legacy immediates.
- **Level load, spawn, ADS, and weapon changes use the same live literal.** They no
  longer restore a different boot-time FOV or fight a periodic keeper.
- **60 FPS is optional and independent** of the 21:9/FOV work. It may need EE overclock
  (~180%). Test it separately; disable it if speed, physics, or audio pitch changes.
- **True-aspect can expose culling or pop-in** that the 16:9 camera hid. Use the community
  fallback if that is unacceptable.
- **One PINE client at a time.** Close other PINE tools while the FOV tool is connected.
- **No macOS live tool.** The pnach files are platform-independent; the live adjuster is
  Linux/Windows only.
- **Runtime checks are manual.** This README describes expected behavior; it does not
  claim that C0–C12 have passed. The user runs those checks.

## Tools and docs

- Linux dialog: `tools/fov-linux.sh` (Python 3 + Tkinter; FOV-only, detects the installed pnach).
- Windows dialog: `tools/fov-win.bat` (built-in PowerShell 5.1; nothing to install; FOV-only).
- CLI: `tools/advanced/apply.sh` / `tools/advanced/apply.bat` (pnach only);
  `tools/advanced/apply-live.sh` / `tools/advanced/apply-live.bat` (pnach + live).
- User settings: `tools/config.ini`.
- Derivation and constants: [docs/FOV.md](docs/FOV.md).
- PINE, pointer chain, and live algorithm: [docs/LIVE_FOV.md](docs/LIVE_FOV.md).
- Manual test protocol C0–C12: [docs/TESTING.md](docs/TESTING.md).
- Credits: [CREDITS.md](CREDITS.md) · License: [LICENSE](LICENSE).
