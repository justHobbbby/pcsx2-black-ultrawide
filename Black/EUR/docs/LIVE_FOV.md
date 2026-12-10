# Live FOV — PINE, static bridge, and pointer chain

This page documents the live FOV path for *BLACK* (Europe, `SLES-53886`, CRC
`ADDFF505`). The pnach installs a static `lui/lwc1` bridge at boot. Each Apply computes
a new base, updates the shared bridge literal and the validated player FOV fields, and
saves the literal to the pnach. Runtime code never changes, so no instruction-cache
write and no polling keeper are required.

The live path is expected to work on Linux and Windows with PINE enabled. The camera
`+0x68` chain and the ADS setter base are static design facts, not runtime-proven facts;
[C6/C7/C12](TESTING.md) are the checks that validate them. This document does not claim
those checks have passed.

For the constants and pnach format, see [FOV.md](FOV.md).

## 1. PINE overview

PINE is PCSX2's local IPC for emulated EE memory. It is enabled per emulator session:

1. PCSX2 → **Settings → Advanced → Enable PINE**.
2. **PINE Slot** = **28011** (the default).
3. **Fully quit PCSX2 and start it again** (or load/change a game). A settings apply alone
   does not start the listener.

The tool reads the slot from `PCSX2.ini` when possible. If the slot is not 28011, the
Linux socket name gets a `.slot` suffix; Windows uses the slot as the TCP port.

### Transports

| Platform | Transport | Address |
| --- | --- | --- |
| Linux | AF_UNIX | `$XDG_RUNTIME_DIR/pcsx2.sock`; fallback `/tmp/pcsx2.sock`; non-default slot appends `.slot` |
| Linux Flatpak | AF_UNIX inside the sandbox | `/proc/<pid>/root/run/user/<uid>/pcsx2.sock`; fallback `/proc/<pid>/root/tmp/pcsx2.sock` |
| Windows | TCP loopback | `127.0.0.1:<slot>` (default `127.0.0.1:28011`) |

Flatpak hides the host runtime directory. The locator detects PCSX2 PIDs by `comm`/`exe`
(`pcsx2*`) and reaches the sandbox socket through `/proc/<pid>/root/...`. If that path is
blocked (`hidepid`, different UID, hardened kernel), the result is `PERMISSION`; use the
explicit `[live] socket` override in `tools/config.ini` or stay pnach-only.

The PINE server handles **one client at a time**. The tool connects, does its work, and
closes; it never holds an idle connection. Close other PINE tools while using the FOV
tool.

### Protocol and status

Requests are length-prefixed little-endian:

```
u32 LE length (including the 4-byte length)
   u8 op | u32 LE address | value...
```

Replies are `u32 LE length | u8 status | data`. One status byte is returned per packet.
A failed packet returns a short (5-byte) reply; commands earlier in the same packet may
already have executed. Packets are **not atomic**. On failure, read back the targets and
report exactly what landed; never retry writes blindly.

`Status` works without a VM. Reads/writes, `ID`, `UUID`, `Title`, and `GameVersion` need a
valid VM.

Status values used by the tool:

| Status | Meaning | Live path |
| --- | --- | --- |
| `0` | running | allowed after the CRC/serial gate |
| `1` | paused | allowed; the change is visible on resume |
| `2` | shutdown / no VM | pnach-only (`OK_PNACH_NO_VM`) |

## 2. Address normalization

PINE maps RAM mirrors. Normalize every pointer before a range check, an equality test, or
a read/write:

```
addr = addr & 0x0FFFFFFF      # for 0x0/0x2/0x8/0xA mirrors
```

Examples:

| Virtual/mirror value | Normalized |
| --- | --- |
| `0x0040F53C` | `0x0040F53C` |
| `0x2040F53C` | `0x0040F53C` |
| `0x8040F53C` | `0x0040F53C` |
| `0xA040F53C` | `0x0040F53C` |
| `0x204CAD54` | `0x004CAD54` |

The profile addresses are already canonical `0x0...` values. The rule applies to the
player global, the camera owner pointer, and the `owner+0x30` back-pointer. A
`0x2xxxxxxx` address is not mapped by PINE and will fail without normalization.

Always read back after a write and compare the full 32-bit word. The tool writes full
float words, so exact equality is expected; there is no rounding drift at the data
location.

## 3. Live FOV map

The player base angle is a float32 stored at two player offsets. The projection builder
reads the owner pointer chosen by the camera.

| Item | Address / offset | Notes |
| --- | --- | --- |
| Player global | `0x0040F53C` | Written once at `0x1022D8`; read the pointer, then normalize. |
| Hip base | `player+0x700` | Normal steady-state FOV base, in degrees. |
| Alternate base | `player+0x750` | Used by the getter when the aiming byte is non-zero. |
| Aiming byte | `player+0x7E1` | `0` = hip, `1` = aiming; other values mean a bad pointer. |
| Shared FOV literal | `0x00397008` | Read by both bridged code sites; the live tool updates it first. |
| Camera base 0 | `0x004CACE0` | Has `+0x68` FOV owner pointer. |
| Camera base 1 | `0x004CAD80` | Has `+0x68` FOV owner pointer. |
| Camera base 2 | `0x004CAE20` | Has `+0x68` FOV owner pointer. |
| FOV owner pointer | `read32(camera+0x68)` | Usually `player+0x700`; may be another owner in menus/cutscenes. |
| Owner back-pointer | `read32(owner+0x30)` | Must equal the camera base (normalized) for the chain to be accepted. |

Reference owner slots from the profile (the `+0x68` fields in the camera structures):

```
0x004CAD48 / 0x004CADE8 / 0x004CAE88
```

The chain is:

```
camera base  ->  +0x68  ->  owner  ->  +0x30  ->  back to camera base
```

Accept a camera only when the owner is in the pointer range, the back-pointer equals the
camera base after normalization, and re-reading `camera+0x68` still returns the same
owner. Prefer the first accepted camera.

FOV writes are event/latch-driven, not per-frame. Spawn/level init and the weapon/zoom
setter (`0x110478`) now load the same shared literal. Level load, spawn and ADS therefore
cannot restore a different immediate while the tool updates the player fields.

## 4. Apply algorithm

Inputs: UI vertical FOV `V`, and the resolution/variant detected from the installed pnach
(used for `vcoef`). The planning function is read-only; `appcore` executes the writes it
returns.

1. **Snap.** `snap = snap_base(V, vcoef)`; `bits = snap.snapped_bits`. The requested value
   and the used value may differ; use the snapped bits everywhere.
2. **PINE gate**, in this order. Any failure stops before a write:
   - PINE reachable;
   - `Status ∈ {0, 1}`;
   - normalized UUID equals `ADDFF505`;
   - normalized ID equals `SLES53886`.
3. **Player.** `player = read32(0x0040F53C)`, then normalize. It must be in
   `[0x00100000, 0x02000000)`. Otherwise `skipped("no_player")`.
4. **Aim.** `aim = read8(player+0x7E1)`. It must be `0` or `1`; anything else is
   `skipped("bad_pointer")`. If `aim == 1`, return `skipped("aiming")` with zero writes.
5. **Hip sanity.** `hip = read32(player+0x700)` interpreted as float32. It must be in
   `[5.0, 170.0]`; otherwise `skipped("bad_pointer")`.
6. **Camera chain.** For each camera base:
   ```
   p = read32(camera + 0x68)
   p = p & 0x0FFFFFFF
   accept if p is in range
          and read32(p + 0x30) == camera     (normalized)
          and read32(camera + 0x68) == p     (normalized)
   ```
   Keep the first accepted camera and owner.
7. **Targets.**
   - Always add the normalized shared FOV literal (`0x00397008`).
   - If the accepted owner is normalized `player+0x700` or `player+0x750`, set
     `mode="camera"` and include that owner.
   - Otherwise set `mode="player"` and **never write the unknown owner**.
   - Always add normalized `player+0x700`.
   - Add `player+0x750` when `write_alt_when_hip=true` (default) and not aiming.
   - Deduplicate the target list.
8. **Write and verify.** Write all targets with the snapped bits in one packet, then read
   all targets in one packet. Require exact equality.
9. **Report.** Return `used_base`, `used_V`, residual, horizontal FOV, mode, and the
   addresses. A read-back mismatch is `PARTIAL_LIVE_FAILED`, not a silent success.

The mode matters: `camera` means the live write followed the exact pointer the projection
reads; `player` means the camera owner was not the player (menu/cutscene/unknown), so the
tool wrote only the safe player offsets.

## 5. ADS, level load, and other resets

| Event | Phase-1 behaviour |
| --- | --- |
| Level load / spawn | Boot init loads the shared literal, so the applied FOV remains. |
| ADS / zoom | Live apply is skipped while aiming. After release, the ADS setter loads the shared literal. |
| Weapon switch | May call the setter and restore the boot base. Re-Apply. |
| Menus / cutscene | The player pointer may be invalid; the result is pnach-only (`OK_PNACH_BAD_POINTER`) with no writes. |
| Pause | Writes are allowed; the change is visible when the game resumes. |
| Savestate load | RAM is replaced by the state; the pnach base may appear to revert. Reboot for a clean check. |
| Another game | The CRC/serial gate blocks all live access. |

### Aiming policy

- `aim == 1` means the game owns the zoom. The tool does not fight it: it updates the
  pnach and returns `OK_PNACH_AIMING`.
- Release ADS and press Apply again for a live hip-FOV change.
- The same Apply updates the shared literal, so the ADS setter reads the new base.

### Why the static bridge removes flicker

The game previously materialized different FOV constants from code immediates while the
tool wrote player floats. A keeper at 25 Hz could produce blocks of old and new values.
The bridge is code-static and installed once with `patch=0`; live writes target RAM only.
The code page is never modified while the game runs.

## 6. Troubleshooting

Run the diagnostic first:

```sh
tools/fov-linux.sh --diagnose
```

```powershell
powershell -ExecutionPolicy Bypass -File tools\windows\fov-win.ps1 -Diagnose
```

| Symptom / result | Likely cause | What to do |
| --- | --- | --- |
| `Live: PINE is off` · `OK_PNACH_PINE_OFF` | PINE disabled in PCSX2 | Settings → Advanced → Enable PINE, slot 28011, then fully restart PCSX2. |
| `Live: PINE enabled, not listening` · `OK_PNACH_NOT_LISTENING` | INI says on, but the listener did not start | Fully restart PCSX2 or reload the game. A settings apply alone is not enough. |
| `Live: PCSX2 not running` · `OK_PNACH_NO_PCSX2` | No process / TCP refused | Start PCSX2 and the game. |
| `Live: no game loaded` · `OK_PNACH_NO_VM` | Status 2 | Start *BLACK*. |
| `Live: wrong game (...)` · `OK_PNACH_WRONG_GAME` | CRC or serial mismatch | This is the safety gate. No memory was written. Switch to *BLACK*. |
| `PERMISSION` | Flatpak `/proc/<pid>/root` is blocked | Use the explicit `[live] socket` override, check permissions/`hidepid`, or use pnach-only. |
| `ERR_TIMEOUT` | Another PINE client, hung server, or slow VM | Close other PINE tools, raise `[live] timeout_ms`, retry once. Do not blind-retry writes. |
| `OK_PNACH_BAD_POINTER` | Menu, cutscene, loading, or invalid player pointer | Enter gameplay and Apply again. |
| `OK_PNACH_AIMING` | Aiming down sights | Release ADS and Apply again. |
| `PARTIAL_LIVE_FAILED` | A write landed but the read-back did not match | The pnach is correct. Restart the game. Report the address and values from Details. |
| Two PCSX2 instances / non-default slot | Ambiguous socket or port | The tool iterates candidates and matches CRC; if needed set `[live] socket` or the slot in the INI. |
| Dialog is behind a fullscreen game (C11) | GNOME Wayland fullscreen layer | Use Alt-Tab or Super; phase-1 limitation. |
| FOV returns after a level load/spawn | Legacy patch or bridge not active | Fresh-boot the updated patch; check the bridge and literal. |
| FOV reverts after loading a savestate | The state carries the old instruction word | Use a fresh boot for persistence checks. |

The **Details** pane is the source of truth for a live attempt: it shows the mode, player
pointer, camera base, aiming state, writes with read-backs, pnach hashes, and backup path.
If the badge and Apply disagree, Apply wins because it re-probes.

## 7. Security

> PINE is an unauthenticated local debugging port. While it is enabled, any program
> running as your user can read/write emulated RAM and request save states. Enable it only
> while using the FOV tool, and turn it off afterwards.

The Windows transport binds only loopback (`127.0.0.1`). The Linux transport uses a
per-user AF_UNIX socket. The tool does not add authentication or a network listener; it
cannot make PINE safe for untrusted local software. The single-client rule also means
another PINE tool can block the FOV tool while it holds the connection.

## 8. Legacy keeper

`tools/common/keeper.py` remains only as a compatibility fallback for older patches or
manual experiments. Its default is now disabled (`keepalive_hz = 0`). Do not enable a
periodic keeper with the static bridge: it adds PINE traffic without improving the
result.

Other boundaries are unchanged: XDG shortcuts, evdev/keyd input, and the macOS live
dialog are not part of the current implementation.
