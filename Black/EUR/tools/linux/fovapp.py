#!/usr/bin/env python3
"""Tk dialog for the BLACK (Europe) 21:9 live-FOV tool.

The dialog is deliberately ephemeral (no autostart daemon). A local control
socket makes it single-instance: launching it again raises the open dialog
instead of opening a second one.

The public dialog is FOV-only: it detects the installed pnach, shows its
resolution/method, and edits only the live FOV and the pnach FOV. Changing the
resolution or method means replacing the pnach.

This file contains UI code only. It calls ``appcore`` for detection/apply and
never imports ``pine_client`` directly.

Python 3 standard library only (Tkinter ships with the standard library).
"""

from __future__ import annotations

import argparse
import json
import os
import queue
import socket
import sys
import threading

COMMON_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "common")
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

import appcore  # noqa: E402
import fovtool  # noqa: E402
import uilayout  # noqa: E402

try:
    import tkinter as tk
    from tkinter import font as tkfont
    from tkinter import messagebox, ttk

    TK_AVAILABLE = True
except Exception:  # pragma: no cover - depends on the host Tk install
    tk = None
    tkfont = None
    messagebox = None
    ttk = None
    TK_AVAILABLE = False


WINDOW_TITLE = "BLACK (Europe) \u2014 FOV"
DEFAULT_VFOV = 55.41
DRAIN_MS = 50
DEG = "\u00b0"
APPROX_TEXT = "\u2248"
MIDDOT = "\u00b7"

INSTALL_MISSING = (
    "Copy the matching pnach into PCSX2's patches folder, then reopen the tool."
)
INSTALL_NO_DIR = (
    "PCSX2's patches folder was not found. See README for its location."
)
INSTALL_FOREIGN = (
    "Replace it with the matching project pnach; nothing was changed."
)
INSTALL_NO_GROUP = (
    "Reinstall the matching pnach (it must contain an Ultrawide 21:9 group "
    "and gsaspectratio)."
)


# ---------------------------------------------------------------------------
# Single-instance control socket
# ---------------------------------------------------------------------------
def control_socket_path() -> str:
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return os.path.join(runtime, "black-fov.sock")
    return f"/tmp/black-fov.{os.getuid()}.sock"


def raise_existing(path: str) -> bool:
    """Send SHOW to an existing dialog; return True if it acknowledged."""
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(0.6)
    try:
        sock.connect(path)
        sock.sendall(b"SHOW\n")
        reply = sock.recv(16)
        return reply.strip().upper() == b"OK"
    except OSError:
        return False
    finally:
        try:
            sock.close()
        except OSError:
            pass
class ControlServer:
    """Minimal AF_UNIX SHOW server for the primary dialog."""

    def __init__(self, path: str, on_show):
        self.path = path
        self.on_show = on_show
        self.sock = None
        self.thread = None
        self.stop_event = threading.Event()

    def start(self):
        try:
            os.unlink(self.path)
        except FileNotFoundError:
            pass
        except OSError:
            pass
        self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.sock.bind(self.path)
        self.sock.listen(2)
        self.sock.settimeout(0.5)
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()
        return self

    def _serve(self):
        while not self.stop_event.is_set():
            try:
                conn, _addr = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(0.5)
                data = conn.recv(64)
                if b"SHOW" in data.upper():
                    self.on_show()
                    conn.sendall(b"OK\n")
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def stop(self):
        self.stop_event.set()
        if self.sock is not None:
            try:
                self.sock.close()
            except OSError:
                pass
            self.sock = None
        if self.thread is not None:
            self.thread.join(timeout=2.0)
            self.thread = None
        try:
            os.unlink(self.path)
        except OSError:
            pass


# ---------------------------------------------------------------------------
# Prefill
# ---------------------------------------------------------------------------
def initial_values(cfg: dict):
    """Return (width, height, variant, vertical_fov) preferring the pnach."""
    width = int(cfg.get("width", 3440))
    height = int(cfg.get("height", 1440))
    variant = cfg.get("variant", "A")
    value = None

    patches_dir = cfg.get("patches_dir") or appcore._first_patches_dir()
    deployed = fovtool.find_deployed(patches_dir)
    if deployed:
        aspect = fovtool.read_aspect(deployed)
        if aspect:
            width, height = aspect
        detected = fovtool.detect_variant(deployed)
        if detected in fovtool.VARIANTS:
            variant = detected
        pnach = fovtool.read_pnach_fov(deployed)
        if pnach is not None:
            vcoef = fovtool.vcoef_for(variant, width / height)
            value = fovtool.vfov_from_base(pnach.base, vcoef)
    if value is None:
        try:
            value = float(cfg.get("fov", DEFAULT_VFOV))
        except (TypeError, ValueError):
            value = DEFAULT_VFOV
    return width, height, variant, value


# ---------------------------------------------------------------------------
# GUI
# ---------------------------------------------------------------------------
def run_gui(cfg: dict, control: "ControlServer | None") -> int:
    if not TK_AVAILABLE:
        sys.stderr.write(
            "Error: Tkinter is not available.\n"
            "Install python3-tk (Fedora: sudo dnf install python3-tk) or use "
            "--diagnose/--apply.\n"
        )
        if control is not None:
            control.stop()
        return 1

    try:
        root = tk.Tk()
    except Exception as exc:  # typically no DISPLAY / no Wayland session
        sys.stderr.write(f"Error: cannot open a Tk window: {exc}\n")
        if control is not None:
            control.stop()
        return 1
    root.withdraw()
    dialog = FovDialog(root, cfg, control)
    try:
        root.mainloop()
    finally:
        if control is not None:
            control.stop()
    return 0


class FovDialog(tk.Toplevel if TK_AVAILABLE else object):  # type: ignore[misc]
    def __init__(self, master, cfg, control):
        super().__init__(master)
        self.master_ref = master
        self.cfg = cfg
        self.control = control
        self.events = queue.Queue()
        self.state_name = "PROBING"
        self.applying = False
        self.deployed_path = None
        self._details_visible = False
        self._details_text = ""

        width, height, variant, initial = initial_values(cfg)
        self.original_width = width
        self.original_height = height
        self.original_variant = variant

        self.patch = appcore.inspect_installed_patch(cfg)
        self.patch_status = self.patch.status

        self.title(WINDOW_TITLE)
        self.resizable(False, False)
        self.protocol("WM_DELETE_WINDOW", self.cancel)

        self.fov_var = tk.StringVar(value=f"{initial:.2f}")
        self.horizontal_var = tk.StringVar(value="")
        self.base_var = tk.StringVar(value="base \u2014")
        self.snapshot_var = tk.StringVar(value="")
        self.badge_var = tk.StringVar(value="Checking PCSX2\u2026")
        self.patch_line_var = tk.StringVar(value="")
        self.patch_hint_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="")
        self.fov_var.trace_add("write", self._on_fov_change)

        self._build_widgets()
        self._build_overlay()
        self._refresh_patch(self.patch)
        self._start_detector()
        self._start_control_listener()
        self.bind("<Return>", self._on_return)
        self.bind("<Escape>", self._on_escape)

        self._fit_window()
        self._raise_window()
        self.after(DRAIN_MS, self._drain)

    # -- widgets --------------------------------------------------------
    def _build_widgets(self):
        self.content = ttk.Frame(self, padding=14)
        self.content.grid(row=0, column=0, sticky="nsew")
        self.rowconfigure(0, weight=1)
        self.columnconfigure(0, weight=1)
        self.content.columnconfigure(0, weight=1)
        self.content.rowconfigure(0, weight=1)

        self.stack = ttk.Frame(self.content)
        self.stack.grid(row=0, column=0, sticky="nsew")
        self.stack.columnconfigure(0, weight=1)
        self.stack.rowconfigure(0, weight=1)

        self.form = ttk.Frame(self.stack)
        self.form.grid(row=0, column=0, sticky="nsew")
        self.form.columnconfigure(0, weight=1)
        self.form.rowconfigure(8, weight=1)

        ttk.Label(self.form, text="Vertical FOV (degrees):").grid(
            row=0, column=0, sticky="w"
        )
        self.entry = ttk.Entry(self.form, textvariable=self.fov_var, width=16)
        self.entry.grid(row=1, column=0, sticky="we", pady=(4, 6))

        ttk.Label(self.form, textvariable=self.horizontal_var).grid(
            row=2, column=0, sticky="w"
        )
        ttk.Label(self.form, textvariable=self.base_var).grid(
            row=3, column=0, sticky="w"
        )
        ttk.Label(self.form, textvariable=self.snapshot_var).grid(
            row=4, column=0, sticky="w"
        )

        self.badge = ttk.Label(self.form, textvariable=self.badge_var)
        self.badge.grid(row=5, column=0, sticky="w", pady=(6, 4))

        self.patch_line = ttk.Label(self.form, textvariable=self.patch_line_var)
        self.patch_line.grid(row=6, column=0, sticky="w")
        self.patch_hint = ttk.Label(
            self.form, textvariable=self.patch_hint_var, wraplength=460,
            foreground="#a33",
        )
        self.patch_hint.grid(row=7, column=0, sticky="w", pady=(2, 0))

        self.spacer = ttk.Frame(self.form, height=8)
        self.spacer.grid(row=8, column=0, sticky="nsew", pady=(0, 4))

        self.buttons = ttk.Frame(self.form)
        self.buttons.grid(row=9, column=0, sticky="we", pady=(8, 0))
        self.apply_button = ttk.Button(
            self.buttons, text="Apply", command=self.apply, default="active"
        )
        self.apply_button.pack(side="right")
        self.cancel_button = ttk.Button(
            self.buttons, text="Cancel", command=self.cancel
        )
        self.cancel_button.pack(side="right", padx=(0, 6))

    def _build_overlay(self):
        self.overlay = ttk.Frame(self.stack)
        self.overlay.grid(row=0, column=0, sticky="nsew")
        self.overlay.grid_remove()

        self.overlay_title = ttk.Label(
            self.overlay, text="", anchor="center", justify="center",
            wraplength=460,
        )
        self.overlay_detail = ttk.Label(
            self.overlay, text="", anchor="center", justify="center",
            wraplength=460,
        )
        self.overlay_status = ttk.Label(
            self.overlay, textvariable=self.status_var, anchor="center",
            justify="center",
        )

        self.details_frame = ttk.Frame(self.overlay)
        self.details_frame.columnconfigure(0, weight=1)
        self.details_frame.rowconfigure(0, weight=1)
        self.details_text = tk.Text(
            self.details_frame, height=10, width=52, wrap="word",
            state="disabled",
        )
        self.details_scroll = ttk.Scrollbar(
            self.details_frame, orient="vertical",
            command=self.details_text.yview,
        )
        self.details_text.configure(yscrollcommand=self.details_scroll.set)
        self.details_text.grid(row=0, column=0, sticky="nsew")
        self.details_scroll.grid(row=0, column=1, sticky="ns")

        self.details_button = ttk.Button(
            self.overlay, text="Details \u25b8", command=self._toggle_details
        )
        self.ok_button = ttk.Button(
            self.overlay, text="OK", command=self._close
        )

        # Bottom controls are packed first so they are allocated before the
        # expandable Details area when the window height is capped.
        self.ok_button.pack(side="bottom", pady=(10, 0))
        self.details_button.pack(side="bottom", pady=(8, 0))
        self.overlay_title.pack(side="top")
        self.overlay_detail.pack(side="top", pady=(6, 0))
        self.overlay_status.pack(side="top", pady=(6, 0))

        self.ok_button.pack_forget()
        self.details_button.pack_forget()

    # -- patch state ----------------------------------------------------
    @staticmethod
    def _patch_texts(info):
        if info.status == "ok":
            return (
                f"Patch: {info.width}x{info.height} {MIDDOT} method {info.variant}",
                "",
            )
        if info.status == "foreign":
            return "Patch: not a BLACK (Europe) patch", INSTALL_FOREIGN
        if info.status == "no_group":
            return "Patch: patch is incomplete", INSTALL_NO_GROUP
        if info.patches_dir is None:
            return "Patch: not installed", INSTALL_NO_DIR
        return "Patch: not installed", INSTALL_MISSING

    def _install_code(self):
        if self.patch.status == "foreign":
            return "ERR_FOREIGN_FILE"
        if self.patch.status == "no_group":
            return "ERR_NO_GROUP"
        if self.patch.patches_dir is None:
            return "ERR_NO_PATCHES_DIR"
        return "ERR_NO_PATCH"

    def _refresh_patch(self, info=None):
        self.patch = info if info is not None else appcore.inspect_installed_patch(self.cfg)
        self.patch_status = self.patch.status
        line, hint = self._patch_texts(self.patch)
        self.patch_line_var.set(line)
        self.patch_hint_var.set(hint)
        self._on_fov_change()

    # -- state helpers --------------------------------------------------
    def _raise_window(self):
        try:
            self.attributes("-topmost", True)
            self.lift()
            self.focus_force()
            self.entry.focus_set()
            self.entry.select_range(0, "end")
        except Exception:
            pass

    def _fit_window(self):
        self.update_idletasks()
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        w, h, x, y = uilayout.fit_window_geometry(
            self.winfo_reqwidth(), self.winfo_reqheight(), screen_w, screen_h
        )
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _center(self):
        self._fit_window()

    def _toggle_details(self):
        if self._details_visible:
            self.details_frame.pack_forget()
            self.details_button.configure(text="Details \u25b8")
        else:
            self.details_text.configure(state="normal")
            self.details_text.delete("1.0", "end")
            self.details_text.insert("1.0", self._details_text)
            self.details_text.configure(state="disabled")
            self.details_frame.pack(
                side="bottom", fill="both", expand=True, pady=(6, 0),
                before=self.details_button,
            )
            self.details_button.configure(text="Details \u25be")
        self._details_visible = not self._details_visible
        self._fit_window()

    def _on_fov_change(self, *_args):
        try:
            value = float(self.fov_var.get().strip())
        except ValueError:
            self.horizontal_var.set(f"Horizontal {APPROX_TEXT} \u2014{DEG} (invalid)")
            self.snapshot_var.set("")
            self._set_apply_enabled(False)
            return
        lo, hi = fovtool.ui_limits()
        if not (lo <= value <= hi):
            self.horizontal_var.set(
                f"Horizontal {APPROX_TEXT} \u2014{DEG} (enter {fovtool.fmt_num(lo)}"
                f"\u2013{fovtool.fmt_num(hi)})"
            )
            self.snapshot_var.set("")
            self._set_apply_enabled(False)
            return

        if self.patch_status == "ok":
            width = self.patch.width
            height = self.patch.height
            variant = self.patch.variant
        else:
            width = self.original_width
            height = self.original_height
            variant = self.original_variant
        aspect = width / height
        ac = fovtool.aspect_constants(width, height, variant)
        snap = fovtool.snap_base(value, ac.vcoef)
        horizontal = fovtool.hfov_from_vfov(snap.used_v, ac.aspect_used)
        self.horizontal_var.set(f"Horizontal {APPROX_TEXT} {horizontal:.2f}{DEG}")
        self.base_var.set(f"Internal base {snap.used_base:.2f}{DEG}")
        self.snapshot_var.set(
            f"Snapped V {snap.used_v:.2f}{DEG} \u00b7 live float "
            f"{fovtool.u32_hex(snap.snapped_bits)}"
        )
        enabled = (
            self.patch_status == "ok"
            and self.state_name != "APPLYING"
            and not self.applying
        )
        self._set_apply_enabled(enabled)

    def _set_apply_enabled(self, enabled: bool):
        try:
            self.apply_button.configure(state="normal" if enabled else "disabled")
        except Exception:
            pass

    # -- background work ------------------------------------------------
    def _start_control_listener(self):
        if self.control is not None:
            self.control.on_show = lambda: self.events.put(("show", None))

    def _start_detector(self):
        self.state_name = "PROBING"
        cfg = dict(self.cfg)
        self.after(1500, self._detect_budget_expired)

        def worker():
            try:
                info = appcore.detect(cfg)
                self.events.put(("detect", info))
            except Exception as exc:  # pragma: no cover - defensive
                self.events.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def _detect_budget_expired(self):
        # The detector runs in a thread; show a provisional badge after the
        # 1.5 s budget so the dialog is never stuck on "Checking PCSX2...".
        if self.state_name == "PROBING":
            self.state_name = "READY"
            self.badge_var.set("Live: PINE not answering \u2014 patch-only mode")
            self._on_fov_change()

    def _on_return(self, _event=None):
        if self.state_name in ("DONE", "ERROR"):
            self._close()
        elif not self.applying:
            self.apply()

    def _on_escape(self, _event=None):
        if self.state_name in ("DONE", "ERROR"):
            self._close()
        elif not self.applying:
            self.cancel()

    def _drain(self):
        try:
            while True:
                kind, payload = self.events.get_nowait()
                if kind == "detect":
                    self._handle_detect(payload)
                elif kind == "apply":
                    self._handle_apply(payload)
                elif kind == "show":
                    self._handle_show()
                elif kind == "error":
                    self._handle_error(payload)
        except queue.Empty:
            pass
        self.after(DRAIN_MS, self._drain)

    def _handle_detect(self, info):
        self.state_name = "READY"
        self.badge_var.set(appcore.badge_text(info))
        if info.live_base is not None:
            self.base_var.set(f"Live base {info.live_base:.2f}{DEG}")
            self.deployed_path = info.deployed_pnach
            # If there is no pnach FOV, prefer the live base for prefill.
            if info.deployed_pnach is None and info.live_v is not None:
                self.fov_var.set(f"{info.live_v:.2f}")
        if info.patches_dir:
            self.deployed_path = info.deployed_pnach
        self._refresh_patch()
        self._fit_window()

    def _handle_show(self):
        try:
            self.deiconify()
            self.lift()
            self.focus_force()
        except Exception:
            pass

    def _handle_error(self, message):
        self.applying = False
        self.state_name = "READY"
        self._show_form()
        if messagebox is not None:
            messagebox.showerror("BLACK FOV", message, parent=self)

    def _handle_apply(self, result):
        self.applying = False
        self.state_name = "DONE" if not result.code.startswith("ERR_") else "ERROR"
        self._show_result(result)

    # -- view state -----------------------------------------------------
    def _show_form(self):
        self.form.grid()
        self.overlay.grid_remove()
        self.details_frame.pack_forget()
        self.ok_button.pack_forget()
        self.details_button.pack_forget()
        self._details_visible = False
        self.cancel_button.configure(state="normal")
        self._on_fov_change()
        self._fit_window()

    def _show_busy(self, message="Applying\u2026"):
        self.form.grid_remove()
        self.overlay.grid()
        self.overlay_title.configure(text=message)
        self.overlay_detail.configure(text="")
        self.overlay_status.configure(text="")
        self.details_frame.pack_forget()
        self.details_button.pack_forget()
        self.ok_button.pack_forget()
        self._details_visible = False
        self.overlay.lift()
        self._fit_window()

    def _show_result(self, result):
        self.form.grid_remove()
        self.cancel_button.configure(state="normal")
        title = result.title
        detail = result.detail
        if result.code == "ERR_NO_PATCH":
            detail = INSTALL_MISSING
        elif result.code == "ERR_NO_PATCHES_DIR":
            detail = INSTALL_NO_DIR
        elif result.code == "ERR_FOREIGN_FILE":
            detail = INSTALL_FOREIGN
        elif result.code == "ERR_NO_GROUP":
            detail = INSTALL_NO_GROUP
        if result.group_renamed:
            detail += (
                "\nRestart the game; re-enable the new group in the patch list."
            )
        self.overlay_title.configure(text=title)
        self.overlay_detail.configure(text=detail)
        self.overlay_status.configure(text="")
        self._details_text = json.dumps(result.diagnostics, indent=2, default=str)
        self._details_visible = False
        self.details_frame.pack_forget()
        self.details_button.configure(text="Details \u25b8")
        self.ok_button.pack_forget()
        self.details_button.pack_forget()
        self.ok_button.pack(side="bottom", pady=(10, 0))
        self.details_button.pack(side="bottom", pady=(8, 0))
        self.overlay.grid()
        self.overlay.lift()
        self._fit_window()
        try:
            self.ok_button.focus_set()
        except Exception:
            pass

    # -- actions --------------------------------------------------------
    def apply(self):
        if self.applying:
            return
        try:
            value = float(self.fov_var.get().strip())
        except ValueError:
            if messagebox is not None:
                messagebox.showerror("Invalid FOV", "Enter a number.", parent=self)
            return
        lo, hi = fovtool.ui_limits()
        if not (lo <= value <= hi):
            if messagebox is not None:
                messagebox.showerror(
                    "Invalid FOV",
                    f"Enter a vertical FOV between {fovtool.fmt_num(lo)} and "
                    f"{fovtool.fmt_num(hi)} degrees.",
                    parent=self,
                )
            return

        self._refresh_patch()
        if self.patch_status != "ok":
            self.state_name = "ERROR"
            self._show_result(appcore.ApplyResult(
                code=self._install_code(),
                mode="error",
                title="Nothing was changed.",
                detail="",
            ))
            return

        req = appcore.ApplyRequest(
            vfov=value,
            variant=self.patch.variant,
            resolution=None,
            rebuild=False,
            allow_live=bool(self.cfg.get("live_enabled", True)),
            fov_only=True,
        )
        self.applying = True
        self.state_name = "APPLYING"
        self._set_apply_enabled(False)
        self.cancel_button.configure(state="disabled")
        self._show_busy("Applying\u2026")
        cfg = dict(self.cfg)

        def worker():
            try:
                result = appcore.apply(req, cfg)
                self.events.put(("apply", result))
            except Exception as exc:  # pragma: no cover - defensive
                self.events.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def cancel(self):
        if self.applying:
            return
        self._close()

    def _close(self):
        try:
            if self.control is not None:
                self.control.stop()
        finally:
            try:
                self.destroy()
            except Exception:
                pass
            try:
                self.master_ref.destroy()
            except Exception:
                pass


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BLACK (Europe) 21:9 + live FOV dialog"
    )
    parser.add_argument("--diagnose", action="store_true",
                        help="print PCSX2/PINE diagnostics and exit")
    parser.add_argument("--apply", nargs="?", const=True, default=None,
                        metavar="V", help="apply a vertical FOV and exit")
    parser.add_argument("--print-status", action="store_true",
                        help="print the live status badge and exit")
    parser.add_argument("--no-live", action="store_true",
                        help="force pnach-only mode")
    parser.add_argument("--config", default=None, help="path to config.ini")
    return parser.parse_args(argv)


def main(argv=None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    args = parse_args(argv)
    cfg = appcore.resolve_config(args.config)
    if args.no_live:
        cfg["live_enabled"] = False

    if args.diagnose:
        info = appcore.detect(cfg)
        appcore._print_detect(info)
        return 0

    if args.print_status:
        info = appcore.detect(cfg)
        print(f"state      : {info.pine_state}")
        print(f"badge      : {appcore.badge_text(info)}")
        print(f"details    : {info.pine_detail}")
        print(f"patches dir: {info.patches_dir}")
        print(f"deployed   : {info.deployed_pnach}")
        return 0

    if args.apply is not None:
        value = cfg["fov"] if args.apply is True else args.apply
        req = appcore.ApplyRequest(
            vfov=float(value),
            variant=cfg["variant"],
            allow_live=bool(cfg.get("live_enabled", True)),
        )
        result = appcore.apply(req, cfg)
        print(f"{result.code}: {result.title}")
        print(result.detail)
        return 0 if not result.code.startswith("ERR_") else 1

    path = control_socket_path()
    if raise_existing(path):
        return 0

    control = ControlServer(path, lambda: None).start()
    return run_gui(cfg, control)


if __name__ == "__main__":
    raise SystemExit(main())
