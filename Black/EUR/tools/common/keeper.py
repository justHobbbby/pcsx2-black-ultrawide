#!/usr/bin/env python3
"""Session-scoped FOV keeper for *BLACK* (Europe) live FOV.

The keeper is the phase-2 companion to ``appcore.apply``. It is **not** a
system service and is **not** persistent across PCSX2 runs:

* Apply raises it only after a successful live write (``OK_LIVE`` /
  ``OK_LIVE_PAUSED``).
* It holds the single PINE connection and re-asserts the snapped FOV base at
  ``keepalive_hz`` (20-30 Hz) to the validated ``player+0x700`` /
  ``player+0x750`` targets.
* Every tick re-checks PINE status, the normalised CRC/serial, the player
  pointer, the camera owner chain and the aiming byte, then skips writes while
  aiming or while the pointer chain is not ready.
* It exits when the **game** ends: PINE status 2 (shutdown / no VM) or the
  socket drops (PCSX2 exited). A level load keeps status 0/1, so the keeper
  survives it.

Persistence between sessions belongs to the pnach, never to this process.

Python 3.9+ standard library only.
"""

from __future__ import annotations

import argparse
import os
import signal
import subprocess
import sys
import time
from typing import Optional

COMMON_DIR = os.path.dirname(os.path.abspath(__file__))
if COMMON_DIR not in sys.path:
    sys.path.insert(0, COMMON_DIR)

import gameprofile  # noqa: E402
import pine_client  # noqa: E402

PROFILE = gameprofile.PROFILE

DEFAULT_HZ = 25
MIN_HZ = 20
MAX_HZ = 30
PID_FILENAME = "black-fov-keeper.pid"
LOG_FILENAME = "black-fov-keeper.log"

EXIT_GAME_ENDED = 0
EXIT_ERROR = 1
EXIT_WRONG_GAME = 2


# ---------------------------------------------------------------------------
# Runtime paths (pid file and log)
# ---------------------------------------------------------------------------
def _is_windows() -> bool:
    return os.name == "nt"


def runtime_dir() -> str:
    """Return a per-user, writable directory for the pid file and log."""
    if _is_windows():
        return os.environ.get("TEMP") or os.path.abspath(
            os.path.join(os.path.expanduser("~"), "AppData", "Local", "Temp")
        )
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    if runtime and os.path.isdir(runtime):
        return runtime
    return os.environ.get("TMPDIR") or "/tmp"


def pid_file_path() -> str:
    directory = runtime_dir()
    if _is_windows() or os.path.isdir(directory):
        return os.path.join(directory, PID_FILENAME)
    # Non-Windows fallback: keep the per-user file in /tmp.
    return f"/tmp/{PID_FILENAME}.{os.getuid()}"


def log_file_path() -> str:
    directory = runtime_dir()
    if os.path.isdir(directory):
        return os.path.join(directory, LOG_FILENAME)
    return f"/tmp/{LOG_FILENAME}.{os.getuid()}"


# ---------------------------------------------------------------------------
# Pid file management
# ---------------------------------------------------------------------------
def read_pid(path: Optional[str] = None) -> Optional[int]:
    path = path or pid_file_path()
    try:
        with open(path, "r", encoding="ascii") as handle:
            text = handle.read().strip()
        pid = int(text)
    except (OSError, ValueError):
        return None
    return pid if 0 < pid < 2**31 else None


def write_pid_file(path: Optional[str] = None, pid: Optional[int] = None) -> str:
    path = path or pid_file_path()
    pid = os.getpid() if pid is None else int(pid)
    directory = os.path.dirname(os.path.abspath(path))
    if directory:
        os.makedirs(directory, exist_ok=True)
    tmp = f"{path}.tmp.{os.getpid()}"
    with open(tmp, "w", encoding="ascii") as handle:
        handle.write(f"{pid}\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    return path


def remove_pid_file(path: Optional[str] = None) -> None:
    path = path or pid_file_path()
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError:
        pass


def _pid_is_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if _is_windows():
        try:
            import ctypes

            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            handle = ctypes.windll.kernel32.OpenProcess(  # type: ignore[attr-defined]
                PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid)
            )
            if handle:
                ctypes.windll.kernel32.CloseHandle(handle)  # type: ignore[attr-defined]
                return True
            return False
        except Exception:
            return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    # A reaped-but-not-yet-waited child is a zombie: ``kill(pid, 0)`` still
    # succeeds for it, but the keeper is already gone. Read /proc state when
    # available so the pid file is not left behind.
    try:
        with open(f"/proc/{pid}/stat", "r", encoding="ascii", errors="replace") as handle:
            stat_text = handle.read()
        close_paren = stat_text.rfind(")")
        state = stat_text[close_paren + 2:close_paren + 3] if close_paren >= 0 else ""
        if state == "Z":
            return False
    except OSError:
        pass
    return True


def _pid_cmdline(pid: int) -> str:
    if _is_windows():
        return ""
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as handle:
            return handle.read().replace(b"\x00", b" ").decode("utf-8", "replace")
    except OSError:
        return ""


def _pid_is_keeper(pid: int) -> bool:
    """Avoid killing a reused PID that is no longer our keeper."""
    if _is_windows():
        return _pid_is_alive(pid)
    if not _pid_is_alive(pid):
        return False
    return "keeper.py" in _pid_cmdline(pid)


def keeper_running(path: Optional[str] = None) -> Optional[int]:
    """Return the live keeper pid, clearing a stale pid file on the way."""
    path = path or pid_file_path()
    pid = read_pid(path)
    if pid is None:
        return None
    if _pid_is_keeper(pid):
        return pid
    remove_pid_file(path)
    return None


def keeper_peek(path: Optional[str] = None) -> Optional[int]:
    """Read-only keeper check: no stale pid-file cleanup."""
    path = path or pid_file_path()
    pid = read_pid(path)
    if pid is not None and _pid_is_keeper(pid):
        return pid
    return None


# ---------------------------------------------------------------------------
# Lifecycle helpers (used by appcore)
# ---------------------------------------------------------------------------
def stop_keeper(timeout: float = 5.0, path: Optional[str] = None) -> bool:
    """Terminate a running keeper and wait for its pid file to disappear."""
    path = path or pid_file_path()
    pid = read_pid(path)
    if pid is None:
        return True

    def _reap(pid: int) -> None:
        if _is_windows():
            return
        try:
            os.waitpid(pid, os.WNOHANG)
        except (ChildProcessError, OSError):
            pass

    _reap(pid)
    if not _pid_is_keeper(pid):
        remove_pid_file(path)
        return True

    if _is_windows():
        try:
            subprocess.run(
                ["taskkill", "/PID", str(pid), "/T", "/F"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=max(2.0, timeout),
                check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    else:
        try:
            os.kill(pid, signal.SIGTERM)
        except OSError:
            pass

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        _reap(pid)
        if not _pid_is_alive(pid):
            remove_pid_file(path)
            return True
        if not os.path.exists(path):
            return True
        time.sleep(0.05)

    # Escalate only after the graceful window has elapsed.
    if not _is_windows() and _pid_is_alive(pid):
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass
        _reap(pid)
    remove_pid_file(path)
    return not _pid_is_alive(pid)


def spawn_keeper(
    *,
    base_bits: int,
    write_alt: bool = True,
    hz: int = DEFAULT_HZ,
    socket_path: Optional[str] = None,
    host: str = "127.0.0.1",
    port: Optional[int] = None,
    slot: int = pine_client.DEFAULT_SLOT,
    timeout: float = 1.2,
) -> subprocess.Popen:
    """Launch a detached keeper process and return the ``Popen`` handle."""
    if not (MIN_HZ <= int(hz) <= MAX_HZ):
        raise ValueError(f"keeper hz must be {MIN_HZ}..{MAX_HZ}")
    argv = [
        sys.executable,
        "-u",
        os.path.abspath(__file__),
        "--base-bits", f"0x{base_bits & 0xFFFFFFFF:08X}",
        "--write-alt", "1" if write_alt else "0",
        "--hz", str(int(hz)),
        "--timeout", f"{float(timeout):.3f}",
    ]
    if socket_path:
        argv += ["--socket", socket_path]
    elif port is not None:
        argv += ["--transport", "tcp", "--host", host, "--port", str(port)]
    else:
        argv += ["--slot", str(slot)]

    log_path = log_file_path()
    close_log = False
    try:
        log_handle = open(log_path, "a", encoding="utf-8", errors="replace")
        close_log = True
    except OSError:
        log_handle = subprocess.DEVNULL

    kwargs: dict = {
        "stdin": subprocess.DEVNULL,
        "stdout": log_handle,
        "stderr": log_handle,
        "close_fds": True,
    }
    if _is_windows():
        DETACHED_PROCESS = 0x00000008
        CREATE_NEW_PROCESS_GROUP = 0x00000200
        CREATE_NO_WINDOW = 0x08000000
        kwargs["creationflags"] = (
            DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        )
    else:
        kwargs["start_new_session"] = True

    try:
        return subprocess.Popen(argv, **kwargs)
    finally:
        if close_log:
            try:
                log_handle.close()
            except OSError:
                pass


def wait_for_pid_file(timeout: float = 3.0, path: Optional[str] = None) -> bool:
    """Wait for a freshly spawned keeper to record its pid."""
    path = path or pid_file_path()
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if keeper_running(path) is not None:
            return True
        time.sleep(0.05)
    return False


# ---------------------------------------------------------------------------
# Keeper main loop
# ---------------------------------------------------------------------------
def _log(message: str) -> None:
    try:
        text = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {message}\n"
        sys.stderr.write(text)
        sys.stderr.flush()
    except OSError:
        pass


def _is_socket_drop(exc: BaseException) -> bool:
    """Distinguish a lost PINE connection from a transient PINE hiccup."""
    if isinstance(exc, (BrokenPipeError, ConnectionResetError,
                        ConnectionAbortedError)):
        return True
    text = str(exc).lower()
    return any(marker in text for marker in ("closed", "broken pipe", "connection reset"))


def _clamp_hz(value: int) -> int:
    value = int(value)
    if value < MIN_HZ:
        return MIN_HZ
    if value > MAX_HZ:
        return MAX_HZ
    return value


def run_keeper(args: argparse.Namespace) -> int:
    path = pid_file_path()
    write_pid_file(path)

    stopping = False

    def _on_signal(_signum, _frame):
        nonlocal stopping
        stopping = True

    if not _is_windows():
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                signal.signal(sig, _on_signal)
            except (ValueError, OSError):
                pass

    hz = _clamp_hz(args.hz)
    interval = 1.0 / hz
    transport = args.transport
    client = pine_client.PineClient(
        path=args.socket,
        slot=args.slot,
        host=args.host,
        port=args.port,
        timeout=args.timeout,
        transport=transport,
    )

    try:
        client.connect()
    except pine_client.PineError as exc:
        _log(f"connect failed: {exc}")
        remove_pid_file(path)
        return EXIT_ERROR

    _log(
        f"started pid={os.getpid()} hz={hz} base_bits=0x{args.base_bits:08X} "
        f"write_alt={args.write_alt}"
    )

    try:
        while not stopping:
            tick_started = time.monotonic()
            exit_code = _tick(client, args.base_bits, args.write_alt)
            if exit_code is not None:
                remove_pid_file(path)
                return exit_code
            elapsed = time.monotonic() - tick_started
            remaining = interval - elapsed
            if remaining > 0:
                time.sleep(remaining)
    finally:
        try:
            client.close()
        except Exception:
            pass
        remove_pid_file(path)
        _log(f"stopped pid={os.getpid()}")

    return EXIT_GAME_ENDED


def _tick(client: pine_client.PineClient, base_bits: int, write_alt: bool):
    """One keeper pass. Returns an exit code when the session is over."""
    try:
        status = client.status()
    except (pine_client.PineError, OSError) as exc:
        return EXIT_GAME_ENDED if _is_socket_drop(exc) else None

    if status == 2:
        return EXIT_GAME_ENDED
    if status not in (0, 1):
        return None

    try:
        uuid = client.uuid()
        game_id = client.game_id()
    except (pine_client.PineError, OSError) as exc:
        return EXIT_GAME_ENDED if _is_socket_drop(exc) else None

    if not PROFILE.matches(uuid, game_id):
        _log(f"wrong game loaded (id={game_id!r} crc={uuid!r}); exiting")
        return EXIT_WRONG_GAME

    try:
        resolved = PROFILE.resolve_live_targets(client, write_alt=write_alt)
    except (pine_client.PineError, OSError) as exc:
        return EXIT_GAME_ENDED if _is_socket_drop(exc) else None

    if resolved.mode == "skipped":
        # Aiming, menu, cutscene or a transient bad pointer: try again next tick.
        return None
    if not resolved.targets:
        return None

    writes = [(address, base_bits) for address in resolved.targets]
    try:
        client.write_many32(writes)
    except (pine_client.PineError, OSError) as exc:
        return EXIT_GAME_ENDED if _is_socket_drop(exc) else None

    try:
        got = client.read_many32(resolved.targets)
        if any(value != base_bits for value in got):
            bad = ", ".join(
                f"0x{address:08X}=0x{value:08X}"
                for address, value in zip(resolved.targets, got)
                if value != base_bits
            )
            _log(f"read-back mismatch: {bad}")
    except (pine_client.PineError, OSError) as exc:
        if _is_socket_drop(exc):
            return EXIT_GAME_ENDED
        pass

    return None


def parse_args(argv=None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="BLACK (Europe) session-scoped live-FOV keeper"
    )
    parser.add_argument("--base-bits", required=True, type=lambda s: int(s, 0))
    parser.add_argument("--write-alt", type=lambda s: s not in ("0", "false", "no", "off"),
                        default=True)
    parser.add_argument("--hz", type=int, default=DEFAULT_HZ)
    parser.add_argument("--timeout", type=float, default=1.2)
    parser.add_argument("--socket", default=None)
    parser.add_argument("--slot", type=int, default=pine_client.DEFAULT_SLOT)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--transport", choices=("tcp", "unix"), default=None)
    return parser.parse_args(argv)


def main(argv=None) -> int:
    try:
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    return run_keeper(parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
