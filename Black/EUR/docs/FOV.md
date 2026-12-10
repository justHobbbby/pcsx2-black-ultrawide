# FOV and widescreen constant derivation

This page is the technical reference for the 21:9 constants, the FOV knob, and the
pnach encoding. For install steps and the user-facing comparison protocol, see the
READMEs: [English](../README.md) · [中文](../README.zh-CN.md). For the live tool, see
[LIVE_FOV.md](LIVE_FOV.md); for the manual checks, see [TESTING.md](TESTING.md).

The single source of constants is [`tools/common/black_profile.json`](../tools/common/black_profile.json).
The golden files under `tools/common/tests/testdata/` and the shipped files under
`patches/` are the byte-level contract. The `comment=` lines in a pnach are for humans
and are **not** authoritative.

## 1. Game and patch identity

- Title: **BLACK** (Europe); serial **`SLES-53886`**; disc CRC **`ADDFF505`**.
- Deployed pnach filename: **`SLES-53886_ADDFF505.pnach`**.
- Base patch: PCSX2 official 16:9 widescreen patch (No.47; PAL port by Some Chump). Its widescreen
  lines are data writes; its 16:9 values are the `A=16/9` special case of the derivation
  below.

## 2. Aspect model

Let the display be `W × H`:

```
A = W / H
p = 3A / 4
k = (4/3) / A          # variant A, linear HUD shrink
k2 = 1 / sqrt(A)       # variant B, control
vcoef = p / a           # a is the aspect word written to camera +0x74
```

The official 16:9 patch uses:

```
A  = 16/9
p  = 4/3
a  = 16/9
k  = 3/4
```

The 16:9 values are reproduced bit-exactly by the same formulas:

```
A  = 16/9  -> 3FE38E39
p  = 3A/4  -> 3FAAAAAB
k  = (4/3)/A -> 3F400000
```

That round-trip is a required constants test, not a comment.

### Why `p = 3A/4` keeps the vertical FOV

The projection builder at `0x27B2F0` computes (from the disassembly in the feasibility
notes):

```
m48 = tan(f12 / 2) * p
m4c = m48 / a
```

- `f12` is the FOV base angle in degrees, stored at `player+0x700` / `player+0x750`.
- `m48` is the horizontal projection term; it grows with `p`.
- `m4c` is the vertical projection term.

At 4:3, `p=1`, `a=4/3`, so `m4c = tan(f12/2) * 3/4`.
At official 16:9, `p=4/3`, `a=16/9`, so `m4c = tan(f12/2) * (4/3)/(16/9) = tan(f12/2) * 3/4`.

For a general aspect `A`, choose `p = 3A/4` and keep `a = A`:

```
m4c = tan(f12/2) * (3A/4) / A = tan(f12/2) * 3/4
```

The vertical term is unchanged, while `m48 = tan(f12/2) * 3A/4` grows with `A`. That is
Hor+: the vertical FOV and vertical framing stay the same, and the horizontal view grows.

### HUD shrink

The HUD path multiplies a normalised X coordinate by a linear factor. At 16:9 that factor
is `3/4 = 0.75`, so the natural ultrawide extension is:

```
k = (4/3) / A
```

Variant B uses `1/sqrt(A)` as a control. It equals `0.75` at 16:9 too, but the HUD code
contains no square-root operation, so B is not the disassembly-favoured value. A is the
default; B is the comparison variant.

## 3. Constants table

The table lists the exact float32 words stored in the shipped files. pnach words are
bare uppercase hex, without `0x`.

| Resolution | `A=W/H` | `A` | `p=3A/4` | `k` (A) | `k2` (B) | Default H |
| --- | --- | --- | --- | --- | --- | --- |
| 2560×1080 | 2.370370 | `4017B426` | `3FE38E39` | `3F100000` | `3F2646E1` | ≈102.45° |
| 3440×1440 | 2.388889 | `4018E38E` | `3FE55555` | `3F0EE23C` | `3F25A192` | ≈102.88° |
| 3840×1600 | 2.400000 | `4019999A` | `3FE66666` | `3F0E38E4` | `3F253F4E` | ≈103.14° |
| 2520×1080 | 2.333333 | `40155555` | `3FE00000` | `3F124925` | `3F279762` | ≈101.57° |
| 1920×1080 (16:9 check) | 1.777778 | `3FE38E39` | `3FAAAAAB` | `3F400000` | `3F400000` | ≈86.07° |

`Default H` is the horizontal FOV at the default base 70.0 (vertical ≈55.4129°), computed
as `H = 2·atan(tan(V/2)·A)`. The 1920×1080 row is only a round-trip/unit test; no 16:9
file is shipped.

The same words at 3440×1440 appear in the pnach as:

```
patch=1,EE,204CAD54,word,4018E38E   // camera0 +0x74 aspect A
patch=1,EE,204CADF0,word,3FE55555   // camera1 +0x70 Hor+ factor p=3A/4
patch=1,EE,204CADF4,word,4018E38E   // camera1 +0x74 aspect A
patch=1,EE,204CAE94,word,4018E38E   // camera2 +0x74 aspect A
patch=1,EE,205BCB90,word,3F0EE23C   // HUD x shrink k=(4/3)/A
```

These are `patch=1` **data** lines. PCSX2 rewrites them as needed; the game also rewrites
the camera structures, so the patch re-asserts the values.

## 4. FOV semantics: base, vertical, horizontal

The float at `player+0x700` (hip) / `player+0x750` (alternate/ADS) is the **base angle in
degrees** read by the projection builder. It is a 4:3 horizontal FOV base, not the final
vertical FOV.

For variants A and B, `vcoef = 0.75`:

```
V = 2 * atan(0.75 * tan(base / 2))
base = 2 * atan((4/3) * tan(V / 2))
H = 2 * atan(tan(V / 2) * A)
```

At the default base `70.0`:

```
V = 55.4129° vertical
H ≈ 102.88° at 3440×1440
```

For the community fallback, the projection keeps the official 16:9 aspect words and uses
`p = 1.75`, so:

```
vcoef = 1.75 / (16/9) = 0.984375
V = 2 * atan(0.984375 * tan(base / 2))
```

At base `70.0` the community vertical FOV is ≈69.1544°, and the render horizontal FOV is
≈101.57° before the panel stretch. The image is then stretched from 16:9 to the panel;
objects look wider and the HUD is spread out. Community is a fallback, not the true-aspect
default.

### The shared-literal grid

The bridge keeps the original `lui`-compatible 1/256 grid by storing float32 bits with a
zero low half. This preserves the existing UI rounding and residual reporting while the
actual persisted value is now the shared literal:

```
bits      = float32_bits(base)
snapped   = (bits + 0x8000) & 0xFFFF0000
literal   = snapped
legacy    = 0x3C010000 | (snapped >> 16)
used_base = float32_from_bits(snapped)
used_V    = 2 * atan(0.75 * tan(used_base / 2))
```

The requested UI value and the used value can differ. The tool displays the used value
and the residual; it also writes the used value, not the requested one.

Reference grid for A/B:

| UI V | base | base bits | literal / legacy word | used V | H @3440×1440 |
| --- | --- | --- | --- | --- | --- |
| 50.0 | 63.7420 | `427EF7D7` | `427F0000 / 3C01427F` | 50.0068 | 96.18° |
| 55.41 (default) | 70.0000 | `428C0000` | `428C0000 / 3C01428C` | 55.4129 | 102.88° |
| 60.0 | 75.1782 | `42965B3A` | `42960000 / 3C014296` | 59.8404 | 107.94° |
| 65.0 | 80.6909 | `42A161C3` | `42A10000 / 3C0142A1` | 64.8247 | 113.21° |
| 70.0 | 86.0671 | `42AC2258` | `42AC0000 / 3C0142AC` | 69.9368 | 118.20° |

The UI default `55.41` is a convenience value: the exact base `70.0` gives
`V = 55.4129°`, while requesting `55.41` gives base `69.9967`; both snap to
`3C01428C`. The table uses the exact default base `70.0`.

## 5. Pnach encoding and persistence

### Two flag types, two purposes

- **Aspect/HUD data** uses `patch=1`. These lines set the widescreen flags and the
  projection/HUD constants. They are data words, not code.
- **FOV persistence** uses `patch=0` on a static code bridge plus one writable float.
  The bridge is installed once at boot; live changes update the float.

Never make a bridge line `patch=1`. It would overwrite the shared float at vsync and
restore the value from the file, causing the old/new FOV flicker.

### The two FOV addresses

The correct persistence addresses are:

```
0x0010FDFC    spawn/level init base
0x001580F0    ADS/zoom setter base
```

Both are `lui at,0x428C; mtc1` in the original ELF. The patch replaces those pairs with
a static bridge:

```
patch=0,EE,0010FDFC,word,3C010039   // lui at,0x0039
patch=0,EE,0010FE00,word,C4207008   // lwc1 f0,0x6F48(at)
patch=0,EE,001580F0,word,3C010039   // ADS: lui at,0x0039
patch=0,EE,001580F4,word,C42C7008   // ADS: lwc1 f12,0x6F48(at)
patch=0,EE,00397008,word,428C0000   // shared FOV base 70.0
```

The literal address is a four-byte linker-alignment gap at the end of `.text`. The live
tool writes this address plus the player FOV fields; level load, ADS and weapon changes
all re-read the same value.

### ADS bridge at `0x001580F0` / `0x001580F4`

The ELF words (file offset = vaddr − `0xFF000`, little-endian) are:

| Address | Word | Instruction |
| --- | --- | --- |
| `0x0010FDFC` | `3C01428C` | `lui at,0x428C` |
| `0x0010FE00` | `44810000` | `mtc1 at,f0` |
| `0x0010FE30` | `E6E00750` | `swc1 f0,0x750(s7)` |
| `0x0010FE40` | `E6E00700` | `swc1 f0,0x700(s7)` |
| `0x001580F0` | `3C01428C` | `lui at,0x428C` |
| `0x001580F4` | `44816000` | `mtc1 at,f12`; bridge replaces it with `lwc1` |
| `0x00158048` | `3C020041` | `lui v0,0x41` |

`0x001580F4` is not a `lui`. Never write the FOV `lui` immediate there; the ADS base
immediate is at **`0x001580F0`**. The static bridge deliberately writes one `lwc1` over
the `mtc1` so `f12` comes from the shared float.

### Why the bridge covers both sites

The game writes the FOV base at spawn/level init (`0x10FD4C`) and through the weapon/zoom
setter (`0x110478`, gated by latch `0x1664`). Both sites now load the same literal. The
live tool writes that literal and the player data locations (`+0x700`/`+0x750`) in one
Apply, so the game has only one current FOV value.

### Savestates

Savestates contain the old instruction word. Loading an old savestate can revert the
pnach FOV; use a fresh boot when checking persistence. This is not a pnach failure.

## 6. Variants: A, B, community

Variant A and B share one group name so switching A↔B preserves the PCSX2 per-game
selection. Only the HUD word and the `description=` differ.

| Variant | Group header | `204CAD54` | `204CADF0` | `204CADF4` | `204CAE94` | `205BCB90` |
| --- | --- | --- | --- | --- | --- | --- |
| A (default) | `[Ultrawide 21:9 3440x1440]` | `4018E38E` | `3FE55555` | `4018E38E` | `4018E38E` | `3F0EE23C` |
| B | same name | `4018E38E` | `3FE55555` | `4018E38E` | `4018E38E` | `3F25A192` |
| community | `[21:9 community-style 3440x1440]` | `3FE38E39` | `3FE00000` | `3FE38E39` | `3FE38E39` | `3F400000` |

- **A** is the true-aspect default with the linear HUD shrink `k=(4/3)/A`.
- **B** is the same projection with `k2=1/sqrt(A)`. It is wider HUD, not a different
  camera.
- **Community** keeps the official 16:9 aspect words (`3FE38E39`), sets the community
  `1.75` FOV factor (`3FE00000`), keeps the 16:9 HUD shrink (`3F400000`), and relies on
  `gsaspectratio` to stretch the output to the panel.

The community `1.75` is `3A/4` for `A=7/3` (21:9), not for `3440/1440 = 2.3889`. It is a
tuned community approximation, not an exact 3440×1440 derivation. Use it only if A/B
expose culling, pop-in, or HUD problems that you cannot accept.

`gsaspectratio=W:H` in each group tells PCSX2 the target aspect. In PCSX2, keep
**Graphics → Aspect Ratio** on **Auto 4:3/3:2** so the patch value is used.

## 7. Editing by hand or with the tool

### Tool

The public dialog is FOV-only. It detects the installed pnach and shows its
resolution/method (`Patch: WxH · method X`); if no project patch is installed, or the
file is foreign/incomplete, it shows a short hint and disables **Apply**. Applying edits
the deployed pnach in place, preserves unknown lines/groups, makes a `.bak` backup,
replaces the file atomically, and reads it back. It keeps the static bridge words and
updates only the shared FOV literal plus the human FOV comment: resolution, method, group
header, and projection/HUD data words stay as they are. To change the resolution or
method, replace the pnach with the matching file (or use the CLI rebuild). Prefer the
tool over hand editing:

- Linux: `tools/fov-linux.sh`; Windows: `tools/fov-win.bat`.
- CLI: `tools/advanced/apply.sh` / `tools/advanced/apply.bat` (pnach only);
  `tools/advanced/apply-live.sh` / `tools/advanced/apply-live.bat` (pnach + live).

### By hand

To set a vertical FOV `V`:

1. Compute `base = 2·atan((4/3)·tan(V/2))`.
2. Convert `base` to float32, then snap the high 16 bits:
   `snapped = (bits + 0x8000) & 0xFFFF0000`.
3. Write `snapped` as the shared `patch=0` literal at `0x00397008`.
4. Leave the four bridge instruction words unchanged and leave every bridge flag at `0`.

Example for `V=60.0`:

```
base      = 75.1782
base bits = 42965B3A
snapped   = 42960000   (75.0)
literal   = 42960000
```

The literal line becomes `patch=0,EE,00397008,word,42960000`. The default base `70.0`
is `428C0000`.

Do not write a `lui` FOV immediate at `0x001580F4`; that instruction must remain the
bridge's `lwc1`. Do not change any bridge line to `patch=1`.

### Reading the value

The tool reads the float at `0x00397008`. Legacy files without that literal are still
read from the two `lui` words and migrated on Apply. The tool never parses the
`comment=Vertical FOV ...` text. A hand-edited comment can be stale; trust the literal.

## 8. Optional groups and 60 FPS

The shipped pnach files also contain Gabominated's optional groups:

- `[60 FPS]` — native 60 FPS; may need EE overclock (~180%).
- `[Video Mode]` — always show the standard 480p video selector.
- `[No Blur While Reload]` — removes the reload blur.

These are independent of the 21:9/FOV work. Leave them off for the first aspect pass, then
test 60 FPS separately. A speed/physics/audio-pitch change is a reason to disable it, not
to change the FOV constants.
