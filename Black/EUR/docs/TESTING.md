# Manual test protocol — C0–C12

This is the in-game acceptance protocol for the BLACK (Europe) 21:9 + live FOV project.
Every checkpoint here is **manual and user-run**. This document does not record a pass,
and the project must not be described as passing these checks until the user fills in the
results. Automated checks cover constants, golden files, pnach editing, and the fake PINE
server; they cannot prove geometry, HUD placement, culling, or real live writes.

Related references: [FOV.md](FOV.md) for constants, [LIVE_FOV.md](LIVE_FOV.md) for PINE
and the pointer chain, and the [README](../README.md) for install and tool use.

## 1. Before you start

- Target PCSX2 2.8.x (record the exact version you actually test with), *BLACK* (Europe,
  `SLES-53886`, CRC `ADDFF505`).
- The correct pnach is deployed as `SLES-53886_ADDFF505.pnach`.
- Official `Widescreen 16:9` group is disabled; exactly one `Ultrawide 21:9 ...` group is
  enabled.
- **Graphics → Aspect Ratio** is `Auto 4:3/3:2`.
- `[60 FPS]`, `[Video Mode]`, and `[No Blur While Reload]` are off for C0–C10.
- For C6/C7/C12: PINE is enabled, slot 28011, and PCSX2 was **fully restarted** after
  enabling it. Close other PINE tools.
- For C8: use a **fresh boot**, not an old savestate.
- Have a scene with a round object and a rectangular doorway available for screenshots.
- Record the tool's **Details** text for every Apply.

Fill in a result column as you go; do not assume a checkpoint passed because the file
exists or because an automated test is green.

## 2. Automated checks (team-run)

Run these from the project root before the manual pass:

```sh
cd tools/common
python3 -m unittest discover -s tests -v
DISPLAY=:0 python3 -m unittest tests.test_tk_dialog_layout -v   # skips cleanly without a display
cd ../..
sha256sum -c tools/common/tests/testdata/SHA256SUMS
```

The suite includes `test_installed_patch`, `test_keeper`, `test_uilayout`,
`test_ui_surface`, and the withdrawn-window `test_tk_dialog_layout`. On Windows
PowerShell 5.1:

```powershell
powershell -ExecutionPolicy Bypass -File tools\windows\selftest.ps1
```

These checks prove the shared constants, golden-file parity, pnach editing, the
fake-server protocol, the installed-patch classifier, FOV-only byte preservation,
and static public/private
boundary rules. Windows UI changes are static-reviewed here and
must be user-run; the Tk test is Linux-only. They do **not** replace C0–C12.

## 3. Manual checkpoints

### P0 — Public dialog layout and FOV-only behaviour

Run the public dialog on Linux (`tools/fov-linux.sh`) and Windows (`tools\fov-win.bat`).
Windows UI changes are static-reviewed in CI and this checklist is user-run.

- [ ] The dialog has **no** resolution entry, method selector, rebuild checkbox, or patch
      options control. Only the vertical FOV is editable.
- [ ] With a valid A/B/community pnach installed, the dialog shows
      `Patch: WxH · method X` and **Apply** is enabled.
- [ ] With no pnach, a foreign pnach, or a project pnach missing its Ultrawide 21:9 group
      or `gsaspectratio`, the dialog shows the matching hint and **Apply** is disabled.
- [ ] At 1366×768, 1920×1080, and high-DPI scaling, the title/detail text and
      Apply/Cancel/OK buttons stay fully visible; the window stays on screen.
- [ ] **Details** expands, its long text scrolls, and collapsing it restores the smaller
      window.
### C0 — Pre-flight

**Do:** Deploy the default A file for your resolution. Disable the official
`Widescreen 16:9` group, enable exactly one ultrawide group, set GS aspect to
`Auto 4:3/3:2`, and leave the optional groups off. Boot the game and stand in a 3D area
with a HUD.

**Expected:** No black screen. 3D menus and gameplay render full width. The HUD is
visible. The patch list shows only one ultrawide group enabled.

**If it fails:** Check the pnach filename, CRC/serial, group selection (official group
off), and GS aspect. Do not continue until the image is stable.

**Record:** resolution, GS renderer/internal resolution, group name, and a screenshot.

### C1 — Geometry (A)

**Do:** Look at a round object and a rectangular doorway. Compare the vertical framing
with the 16:9 reference; pan horizontally.

**Expected:** Circles are circular. Vertical framing is unchanged. The horizontal view
is wider (Hor+). The HUD may sit toward the centre.

**Decision:** If the image looks stretched rather than widened, the official 16:9 group
may still be enabled, or GS aspect may not be `Auto 4:3/3:2`. Fix and repeat C1.

**Record:** "geometry OK / stretched", with a screenshot.

### C2 — HUD (A vs B)

**Do:** Capture the same scene with variant A. Replace the installed pnach with
`patches/alt/SLES-53886_ADDFF505_B.pnach` renamed to `SLES-53886_ADDFF505.pnach` and
restart the game, then capture the same scene with B.

**Expected:** A puts the HUD toward the central area with nothing clipped. B uses a wider
HUD shrink (`1/sqrt(A)`), so the HUD sits farther out.

**Decision:** If A feels too narrow, use B. If B is too wide or clips, keep A. If neither
is acceptable, try the community fallback (C3). Record the chosen variant; A/B share a
group name, so the per-game selection should survive the switch.

**Record:** capture A, capture B, chosen variant, and why.

### C3 — Community fallback

**Do:** Replace the installed pnach with
`patches/alt/SLES-53886_ADDFF505_COMMUNITY.pnach` renamed to the deployable name, enable
it, disable A, and restart the game.

**Expected:** The game renders 16:9 and stretches to the panel. Objects may look wider;
the HUD is spread out. This is not true-aspect.

**Decision:** Use it only if A/B expose culling, pop-in, or an unacceptable HUD. If it is
also unacceptable, record the problem and do not ship a "fixed" claim.

**Record:** screenshot and a one-line geometry/HUD note.

### C4 — Edges and culling

**Do:** Pan slowly along a long sightline, preferably outdoors, and watch the edges of the
frame.

**Expected:** True-aspect may reveal pop-in, hard fog lines, or map borders that the 16:9
camera hid. Record what you see; this is a known trade-off.

**Decision:** If the problem appears only in A/B, keep the community fallback. If it also
appears in community, record it as a limitation; do not hide it.

**Record:** scene, variant, and whether the artifact is A/B-only or also community.

### C5 — Cutscenes and video

**Do:** Trigger an in-engine cutscene and a prerendered video.

**Expected:** In-engine cutscenes use the widened camera. Prerendered `VIDEOS/*.M2V`
footage may pillarbox or stretch; that is expected and not a 21:9 patch bug.

**Record:** one line for in-engine and one for prerendered video.

### C6 — PINE live (key gate)

**Do:**

1. Enable PINE, fully restart PCSX2, start *BLACK*, and open the tool.
2. Confirm the badge says `Live: ready — BLACK JP`.
3. Set vertical FOV to `60.0` and press **Apply**.
4. Open **Details**.

**Expected:**

- Result title: `Applied live and updated the patch file.`
- Details shows a live write to the camera/player FOV pointer with
  `0x42960000` (75.0), e.g. `fov_ptr ← 0x42960000` and
  `player+0x700 ← 0x42960000`.
- Read-back equals the written value.
- The image visibly widens to `V≈59.84°` (horizontal ≈107.9° at 3440×1440).
- Reopening the tool reads the live base as 75.0.

**If the badge says PINE off / not listening:** fix PINE and fully restart before judging
the live path. If the result is `PARTIAL_LIVE_FAILED`, record the address and values.

**Record:** Details text, screenshot/clip before and after, and the observed live base.

### C7 — ADS and level-load persistence

**Do:**

- Aim down sights. While aiming, press **Apply**.
- Release ADS and note the hip FOV.
- Restart the level, die, or respawn. Note the FOV.
- Change weapons and reload. Note any reset.

**Expected:**

- Aiming keeps the game's zoom; Apply while aiming reports
  `Patch file updated. Live FOV was skipped while aiming.` and writes no memory.
- After releasing ADS, the hip FOV returns to the applied base, or to the boot base —
  both must now be the same shared literal.
- After a level load/spawn, weapon change, or reload, the FOV must not alternate between
  old and new values. It should remain at the applied base.

**Decision:** If it resets or flickers, first confirm the game was booted after the bridge
was installed. Record the four bridge code words and the shared literal; do not re-enable
the polling keeper.

**Record:** aiming result, post-ADS result, level-load result, weapon-switch result.

### C8 — Boot persistence

**Do:** Quit the game, relaunch with the tool's rewritten pnach in place, and load from a
**fresh boot** (not an old savestate).

**Expected:** The game boots at `V≈59.84` (the base written in C6), because the tool
rewrote the pnach.

**If it fails:** Check the static bridge at `0x0010FDFC`/`0x0010FE00`,
`0x001580F0`/`0x001580F4`, and the shared literal at `0x00397008`. Use a fresh boot;
savestates may carry an older bridge or literal.

**Record:** base/V at boot, fresh boot vs savestate, and the pnach word if checked.

### C9 — Out-of-game Apply

**Do:** Close PCSX2. Apply vertical FOV `65`. Start the game.

**Expected:** Result `Updated the patch file only.` (`OK_PNACH_NO_PCSX2`). The game starts
with the new FOV after boot.

**Record:** result text and the boot FOV.

### C10 — Wrong-game safety

**Do:** Start any other PS2 game, open the tool, and press **Apply**.

**Expected:** Result `Updated the patch file. No game memory was touched.`
(`OK_PNACH_WRONG_GAME`). No memory writes occur. Re-check that the other game is
unaffected.

**Decision:** Any write to another game is a **stop-ship** failure. Record the other
game's ID/CRC and the Details text.

**Record:** other game's ID/CRC, result text, and "no writes observed".

### C11 — 60 FPS (optional, independent)

**Do:** Only after C1–C4 are clean, enable `[60 FPS]` and set EE overclock to ~180% if
needed. Check speed, physics, audio pitch, and animation.

**Expected:** A correct 60 FPS patch keeps game speed and audio pitch normal. If the game
runs fast or the audio rises in pitch, disable the 60 FPS group.

**Decision:** 60 FPS is independent of the 21:9/FOV work. Do not change FOV constants to
compensate for a 60 FPS problem; disable 60 FPS and record it.

**Record:** 60 FPS on/off, EE overclock, speed/physics/audio observations.

### C12 — ADS setter address validation (blocking)

**Do:** After C8 with `V=60` (base 75.0), aim down sights and observe the ADS base/FOV.

**Expected:** The ADS base scales from ~75, not from 70. The ADS bridge at
`0x001580F0`/`0x001580F4` loads the shared literal.

**Decision:** If ADS still uses 70, verify the bridge is active and the literal is
`42960000`. Do not write a `lui` immediate at `0x001580F4`; that instruction must remain
the bridge's `lwc1`.

**Record:** ADS base/FOV before and after C8, and pass/fail.

## 4. Decision matrix

| Observation | Decision | Next step |
| --- | --- | --- |
| C1 image is stretched, not widened | Install/config problem | Disable the official 16:9 group; set GS aspect to `Auto 4:3/3:2`; repeat C1. |
| A HUD too narrow | Try B | Replace the pnach with the alt B file, restart, repeat C2. |
| B HUD too wide or clipped | Keep A | Stay on A; record B's failure. |
| Neither A nor B HUD is acceptable | Try community | Replace the pnach with the community file, restart, evaluate C3/C4. |
| Culling/pop-in only in A/B | Use community fallback | Keep community if its geometry is acceptable; record the trade-off. |
| Culling/pop-in also in community | Limitation | Record scene/variant; do not claim a fix. |
| C6 badge not `Live: ready` | No live path | Fix PINE/restart; if still unavailable, C6 is not passed. |
| C6 `PARTIAL_LIVE_FAILED` | Live write not verified | The pnach is correct; restart the game; report the address/values. |
| C7 FOV resets/flickers on spawn/level load | Bridge not active or stale state | Fresh-boot the updated patch; inspect all five bridge lines. |
| C8 FOV does not persist | Pnach or savestate problem | Check the literal and bridge words; use a fresh boot. |
| C10 any write to another game | **Stop-ship** | Stop; report the game ID/CRC and Details text. |
| Dialog opens behind the game | Phase-1 Wayland limitation | Use Alt-Tab/Super; record it; do not call it a failure of the live path. |
| C11 game speeds up or audio pitch rises | 60 FPS mismatch | Disable `[60 FPS]`; do not alter the 21:9/FOV constants. |
| C12 ADS still uses 70 | **Blocking** | Stop; do not ship the ADS line; report. |

## 5. Phase-1 ship gate

The phase-1 gate is:

| Gate | Checkpoint | Requirement | User result |
| --- | --- | --- | --- |
| 1 | C1 | True-aspect geometry: circles round, vertical framing unchanged, wider horizontal view. | |
| 2 | C2 | A/B HUD decision recorded; chosen variant is acceptable. | |
| 3 | C6 | Live Apply reaches `OK_LIVE`, writes/read-backs match, image widens. | |
| 4 | C8 | Fresh boot shows the rewritten FOV. | |
| 5 | C10 | Wrong game produces no memory writes. | |
| 6 | C12 | ADS base scales from the new base; ADS address confirmed. | |

C12 is blocking. Do not ship while it is unconfirmed. C0 is a prerequisite; C3/C4/C5/C7/
C9/C11 are recorded but are not additional ship gates. The user signs off after filling
the table.

## 6. What to report back

For each checkpoint, report:

- Resolution (e.g. 3440×1440), PCSX2 version, OS/session (X11/Wayland/Windows).
- GS renderer and internal resolution.
- 60 FPS on/off and EE overclock percentage.
- Variant (A/B/community), deployed pnach filename, and group name.
- PINE on/off, slot, and whether PCSX2 was fully restarted.
- Screenshot or short clip with a round object and the HUD.
- One line each for geometry, HUD, edges/culling, cutscenes, and 60 FPS.
- The tool's **Details** text for every Apply, including any `PARTIAL_LIVE_FAILED`
  address/value.
- Whether C8 used a fresh boot or a savestate.
- Dialog raise behavior (front / Alt-Tab / failed).
- C12 ADS result.

Report template:

```text
Game: BLACK (Europe) SLES-53886 / ADDFF505
PCSX2: 2.8.x
OS / session: ...
Resolution: ...
GS renderer / internal res: ...
Variant: A / B / community
pnach: SLES-53886_ADDFF505.pnach
60 FPS: off / on (EE overclock: ...)
PINE: off / on (slot 28011, full restart: yes/no)

C0: ...
C1: ...
C2: ...
C3: ...
C4: ...
C5: ...
C6: ...
C7: ...
C8: ...
C9: ...
C10: ...
C11: ...
C12: ...

Attachments: screenshot/clip paths
Details text: ...
```

## 7. Known limitations to record, not hide

- Savestates can carry an older bridge/literal; use a fresh boot for C8.
- Level load/spawn/ADS now load the same shared literal; any flicker means the bridge is
  not active in the current boot.
- ADS uses the shared literal, so a live hip change carries into zoom after release.
- GNOME Wayland may keep the dialog behind a fullscreen game; Alt-Tab is the phase-1
  workaround.
- PINE serves one client at a time.
- The community fallback is a 16:9 stretch, not true-aspect.
- 60 FPS is optional and independent; it may need EE overclock.
- The camera `+0x68` chain is validated by C6, not by the static document.
- No macOS live tool; pnach files only.

Again: these checkpoints are user-run. This document is a protocol and a reporting
template, not evidence that any checkpoint has passed.
