#!/usr/bin/env python3
"""Minimal, dependency-free PINE client for PCSX2 (BLACK project).

Vendored and adapted from the verified feasibility prototype
``pine-feasibility/pine_client.py``. Verified against PCSX2 master
``pcsx2/PINE.cpp`` (2026-12) and the reference client.

Transport
---------
* Linux  : AF_UNIX SOCK_STREAM (native ``$XDG_RUNTIME_DIR/pcsx2.sock`` and
           Flatpak-private ``/proc/<pid>/root/...`` paths).
* Windows: TCP ``127.0.0.1:<slot>``.

Framing
-------
Request : uint32 LE total_length (includes 4-byte header) + payload.
Payload : one or more commands ``u8 opcode | u32 LE addr | value...``.
Reply   : uint32 LE total_length + ``u8 status`` + data.
A failed packet returns only the 5-byte fail reply (0xFF); earlier commands in
the same packet may already have executed, so multi-command packets are *not*
atomic.

Addresses
---------
PINE only direct-maps EE RAM. Normalise the ``0x0/0x2/0x8/0xA`` mirrors with
``address & 0x0FFFFFFF`` (see :func:`normalize_address`). Always read back.

Python 3.9+ standard library only.
"""

from __future__ import annotations

import argparse
import os
import socket
import stat
import struct
import sys
import time
from dataclasses import dataclass
from typing import Callable, Iterable, Optional, Sequence

# ---------------------------------------------------------------------------
# Constants (pcsx2/PINE.cpp)
# ---------------------------------------------------------------------------
DEFAULT_SLOT = 28011
PINE_EMULATOR_NAME = "pcsx2"
PINE_SOCKET_NAME = PINE_EMULATOR_NAME + ".sock"

MAX_IPC_SIZE = 650_000
MAX_REPLY_SIZE = 450_000

OP_READ8 = 0x00
OP_READ16 = 0x01
OP_READ32 = 0x02
OP_READ64 = 0x03
OP_WRITE8 = 0x04
OP_WRITE16 = 0x05
OP_WRITE32 = 0x06
OP_WRITE64 = 0x07
OP_VERSION = 0x08
OP_SAVESTATE = 0x09
OP_LOADSTATE = 0x0A
OP_TITLE = 0x0B
OP_ID = 0x0C
OP_UUID = 0x0D
OP_GAMEVERSION = 0x0E
OP_STATUS = 0x0F

READ_OPS = {OP_READ8: 1, OP_READ16: 2, OP_READ32: 4, OP_READ64: 8}
WRITE_OPS = {OP_WRITE8: 1, OP_WRITE16: 2, OP_WRITE32: 4, OP_WRITE64: 8}

STATUS_NAMES = {0: "running", 1: "paused", 2: "shutdown"}

EE_RAM_MIRROR_LIMIT = 0x0800_0000


class PineError(RuntimeError):
    """Base class for all PINE failures."""


class PineNotConnected(PineError):
    """No PINE socket / TCP listener could be found."""


class PineProtocolError(PineError):
    """Malformed or truncated reply, or connection closed mid-packet."""


class PineCommandError(PineError):
    """The emulator returned status 0xFF for the packet."""


class PineTimeout(PineError):
    """The overall operation budget expired."""


# ---------------------------------------------------------------------------
# Deadline
# ---------------------------------------------------------------------------
class Deadline:
    """A monotonic overall operation budget."""

    def __init__(self, seconds: float) -> None:
        self.seconds = float(seconds)
        self.expires = time.monotonic() + self.seconds

    def remaining(self) -> float:
        return self.expires - time.monotonic()

    def expired(self) -> bool:
        return self.remaining() <= 0.0

    def check(self, what: str = "PINE operation") -> float:
        remaining = self.remaining()
        if remaining <= 0.0:
            raise PineTimeout(
                f"{what} did not complete within {self.seconds:.2f}s"
            )
        return remaining


# ---------------------------------------------------------------------------
# Address normalisation
# ---------------------------------------------------------------------------
def normalize_address(address: int) -> int:
    """Map an EE virtual address to the 28-bit RAM address PINE can access."""
    address &= 0xFFFF_FFFF
    if (address & 0xE000_0000) in (0x0000_0000, 0x2000_0000, 0x8000_0000, 0xA000_0000):
        low = address & 0x1FFF_FFFF
        if low < EE_RAM_MIRROR_LIMIT:
            return low
    return address


# ---------------------------------------------------------------------------
# /proc discovery (Linux Flatpak / native)
# ---------------------------------------------------------------------------
def _read_text(path: str) -> str:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as handle:
            return handle.read()
    except OSError:
        return ""


def _read_bytes(path: str) -> bytes:
    try:
        with open(path, "rb") as handle:
            return handle.read()
    except OSError:
        return b""


def _iter_pids():
    try:
        entries = os.listdir("/proc")
    except OSError:
        return
    for entry in entries:
        if entry.isdigit():
            yield int(entry)


def _pid_comm(pid: int) -> str:
    return _read_text(f"/proc/{pid}/comm").strip()


def _pid_cmdline(pid: int) -> str:
    raw = _read_bytes(f"/proc/{pid}/cmdline")
    return raw.replace(b"\x00", b" ").decode("utf-8", "replace").strip()


def _pid_exe(pid: int) -> str:
    try:
        return os.readlink(f"/proc/{pid}/exe")
    except OSError:
        return ""


def is_pcsx2_pid(pid: int) -> bool:
    """True for the real pcsx2-qt process, not bwrap or this tool."""
    comm = _pid_comm(pid).lower()
    exe = os.path.basename(_pid_exe(pid)).lower()
    return comm.startswith("pcsx2") or exe.startswith("pcsx2")


def pcsx2_pids() -> list[int]:
    if not sys.platform.startswith("linux"):
        return []
    return [pid for pid in _iter_pids() if is_pcsx2_pid(pid)]


def runtime_dir_for_pid(pid: int) -> str:
    """XDG_RUNTIME_DIR as seen by the emulator (Flatpak sandbox env)."""
    raw = _read_bytes(f"/proc/{pid}/environ")
    for item in raw.split(b"\x00"):
        if item.startswith(b"XDG_RUNTIME_DIR="):
            return item.split(b"=", 1)[1].decode("utf-8", "replace")
    return os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"


def socket_basename(slot: int) -> str:
    return PINE_SOCKET_NAME if slot == DEFAULT_SLOT else f"{PINE_SOCKET_NAME}.{slot}"


def _add_unique(items: list[str], seen: set[str], value: str) -> None:
    if value and value not in seen:
        seen.add(value)
        items.append(value)


def _is_windows() -> bool:
    return os.name == "nt"


def socket_candidates(slot: int = DEFAULT_SLOT, explicit: Optional[str] = None) -> list[str]:
    """Return likely PINE AF_UNIX socket paths ([] on Windows, which uses TCP).

    An explicit override is tried first. Flatpak gives each app a private
    tmpfs, so the host reaches the socket via ``/proc/<pid>/root/...``.
    """
    if _is_windows():
        return []
    base = socket_basename(slot)
    candidates: list[str] = []
    seen: set[str] = set()

    _add_unique(candidates, seen, explicit or "")
    _add_unique(candidates, seen, os.environ.get("PCSX2_PINE_SOCKET", ""))
    _add_unique(candidates, seen, os.environ.get("PINE_PINE_SOCKET", ""))

    host_runtime = os.environ.get("XDG_RUNTIME_DIR")
    if host_runtime:
        _add_unique(candidates, seen, os.path.join(host_runtime, base))
    _add_unique(candidates, seen, os.path.join("/tmp", base))

    for pid in pcsx2_pids():
        runtime = runtime_dir_for_pid(pid)
        _add_unique(candidates, seen, f"/proc/{pid}/root{runtime}/{base}")
        _add_unique(candidates, seen, f"/proc/{pid}/root/tmp/{base}")

    return candidates


def _is_socket(path: str) -> bool:
    try:
        return stat.S_ISSOCK(os.stat(path).st_mode)
    except OSError:
        return False


def find_pine_socket(slot: int = DEFAULT_SLOT, explicit: Optional[str] = None) -> Optional[str]:
    for path in socket_candidates(slot, explicit):
        if _is_socket(path):
            return path
    return None


def find_deployed_pnach(patches_dir: str, serial: str = "SLUS-21376",
                        crc: str = "5C891FF1") -> Optional[str]:
    """Return the deployable pnach path if it exists.

    PCSX2 only loads ``<serial>_<crc>.pnach``; this differs from the older
    prototype helper that used ``<crc>.pnach``.
    """
    if not patches_dir:
        return None
    path = os.path.join(patches_dir, f"{serial}_{crc}.pnach")
    return path if os.path.isfile(path) else None


# ---------------------------------------------------------------------------
# Reply parsers
# ---------------------------------------------------------------------------
Parser = Callable[[bytes, int], tuple[object, int]]


def _need(data: bytes, offset: int, size: int) -> None:
    if offset + size > len(data):
        raise PineProtocolError(
            f"reply too short: need {size} bytes at offset {offset}, "
            f"have {len(data) - offset}"
        )


def parse_u32(data: bytes, offset: int) -> tuple[int, int]:
    _need(data, offset, 4)
    return struct.unpack_from("<I", data, offset)[0], offset + 4


def parse_bytes(size: int) -> Parser:
    def parser(data: bytes, offset: int) -> tuple[bytes, int]:
        _need(data, offset, size)
        return data[offset:offset + size], offset + size

    return parser


def parse_cstring(data: bytes, offset: int) -> tuple[str, int]:
    """PINE strings are u32 length (including NUL) + bytes."""
    size, offset = parse_u32(data, offset)
    _need(data, offset, size)
    raw = data[offset:offset + size]
    return raw.split(b"\x00", 1)[0].decode("utf-8", "replace"), offset + size


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
@dataclass
class ProbeResult:
    status: int
    version: str
    title: str
    game_id: str
    uuid: str
    game_version: str

    @property
    def status_name(self) -> str:
        return STATUS_NAMES.get(self.status, f"unknown({self.status})")

    @property
    def game_running(self) -> bool:
        return self.status in (0, 1)


class PineClient:
    """One PINE connection. Use as a context manager."""

    def __init__(
        self,
        path: Optional[str] = None,
        *,
        slot: int = DEFAULT_SLOT,
        host: str = "127.0.0.1",
        port: Optional[int] = None,
        timeout: float = 1.0,
        transport: Optional[str] = None,
    ) -> None:
        self.path = path
        self.slot = slot
        self.host = host
        self.port = port if port is not None else slot
        self.timeout = timeout
        if transport is None:
            transport = "tcp" if _is_windows() else "unix"
        if transport not in ("tcp", "unix"):
            raise ValueError("transport must be 'tcp' or 'unix'")
        self.transport = transport
        self.sock: Optional[socket.socket] = None
        self._deadline: Optional[Deadline] = None

    # -- connection -----------------------------------------------------
    def connect(self) -> "PineClient":
        if self.transport == "tcp":
            try:
                self.sock = socket.create_connection(
                    (self.host, self.port), timeout=self.timeout
                )
            except OSError as exc:
                raise PineNotConnected(
                    f"cannot connect to PINE TCP {self.host}:{self.port}: {exc}"
                ) from exc
            self.sock.settimeout(self.timeout)
            return self

        path = self.path or find_pine_socket(self.slot)
        if not path:
            raise PineNotConnected(self._not_connected_message())
        sock = None
        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(self.timeout)
            sock.connect(path)
        except OSError as exc:
            if sock is not None:
                try:
                    sock.close()
                except Exception:
                    pass
            raise PineNotConnected(
                f"cannot connect to PINE socket {path}: {exc}"
            ) from exc
        self.path = path
        self.sock = sock
        return self

    def _not_connected_message(self) -> str:
        candidates = socket_candidates(self.slot)
        lines = [
            "PINE is not listening (no PCSX2 socket found).",
            "PINE is disabled by default and is initialized at PCSX2 startup",
            "(and on game load/change), not by a plain settings apply.",
        ]
        if candidates:
            lines.append("Tried:")
            lines.extend(f"  {item}" for item in candidates)
        else:
            lines.append("No PCSX2 process was found and no native socket exists.")
        lines.append("Enable [EmuCore] EnablePINE=true and restart PCSX2.")
        return "\n".join(lines)

    def close(self) -> None:
        if self.sock is not None:
            try:
                self.sock.close()
            finally:
                self.sock = None

    def __enter__(self) -> "PineClient":
        return self.connect()

    def __exit__(self, *_exc) -> None:
        self.close()

    # -- deadlines ------------------------------------------------------
    def with_deadline(self, seconds: float) -> "PineClient":
        """Set (or replace) the overall operation budget."""
        self._deadline = Deadline(seconds)
        return self

    def _apply_deadline(self) -> None:
        if self._deadline is None:
            return
        remaining = self._deadline.check("PINE operation")
        if self.sock is not None:
            self.sock.settimeout(max(0.001, min(self.timeout, remaining)))

    # -- framing --------------------------------------------------------
    def _recv_exact(self, size: int) -> bytes:
        assert self.sock is not None
        chunks = bytearray()
        while len(chunks) < size:
            if self._deadline is not None:
                self._apply_deadline()
            try:
                chunk = self.sock.recv(size - len(chunks))
            except socket.timeout as exc:
                if self._deadline is not None and self._deadline.expired():
                    raise PineTimeout(
                        f"timed out waiting for PINE reply "
                        f"({self._deadline.seconds:.2f}s)"
                    ) from exc
                raise PineProtocolError("timed out waiting for PINE reply") from exc
            if not chunk:
                raise PineProtocolError("PINE connection closed mid-reply")
            chunks += chunk
        return bytes(chunks)

    def _recv_reply(self) -> bytes:
        header = self._recv_exact(4)
        length = struct.unpack_from("<I", header, 0)[0]
        if length < 5 or length > MAX_REPLY_SIZE:
            raise PineProtocolError(f"invalid PINE reply length {length}")
        body = self._recv_exact(length - 4)
        status = body[0]
        if status != 0x00:
            raise PineCommandError(f"PINE command failed (status 0x{status:02X})")
        return body[1:]

    def request(self, payload: bytes, parsers: Sequence[Parser]) -> list[object]:
        """Send one packet and parse the concatenated reply data."""
        if not payload:
            raise ValueError("empty PINE payload")
        packet_length = 4 + len(payload)
        if packet_length > MAX_IPC_SIZE:
            raise ValueError(f"PINE request too large ({packet_length} bytes)")
        assert self.sock is not None
        self._apply_deadline()
        self.sock.sendall(struct.pack("<I", packet_length) + payload)
        data = self._recv_reply()
        results: list[object] = []
        offset = 0
        for parser in parsers:
            value, offset = parser(data, offset)
            results.append(value)
        if offset != len(data):
            raise PineProtocolError(f"unparsed reply data: {len(data) - offset} bytes")
        return results

    # -- command builders ----------------------------------------------
    @staticmethod
    def cmd_read(op: int, address: int) -> bytes:
        return bytes([op]) + struct.pack("<I", normalize_address(address))

    @staticmethod
    def cmd_write(op: int, address: int, value: int) -> bytes:
        size = WRITE_OPS[op]
        if value < 0 or value >= (1 << (size * 8)):
            raise ValueError(f"value {value!r} does not fit in {size} bytes")
        return (
            bytes([op])
            + struct.pack("<I", normalize_address(address))
            + value.to_bytes(size, "little")
        )

    @staticmethod
    def cmd_simple(op: int) -> bytes:
        return bytes([op])

    @staticmethod
    def cmd_state(op: int, slot: int) -> bytes:
        if not 0 <= slot <= 0xFF:
            raise ValueError("savestate slot must be 0..255")
        return bytes([op, slot])

    # -- simple queries -------------------------------------------------
    def status(self) -> int:
        return int(self.request(bytes([OP_STATUS]), [parse_u32])[0])

    def status_name(self) -> str:
        return STATUS_NAMES.get(self.status(), "unknown")

    def version(self) -> str:
        return str(self.request(bytes([OP_VERSION]), [parse_cstring])[0])

    def title(self) -> str:
        return str(self.request(bytes([OP_TITLE]), [parse_cstring])[0])

    def game_id(self) -> str:
        return str(self.request(bytes([OP_ID]), [parse_cstring])[0])

    def uuid(self) -> str:
        return str(self.request(bytes([OP_UUID]), [parse_cstring])[0])

    def game_version(self) -> str:
        return str(self.request(bytes([OP_GAMEVERSION]), [parse_cstring])[0])

    def probe(self) -> ProbeResult:
        status = self.status()
        return ProbeResult(
            status=status,
            version=self.version(),
            title=self.title(),
            game_id=self.game_id(),
            uuid=self.uuid(),
            game_version=self.game_version(),
        )

    def probe_or_none(self) -> Optional[ProbeResult]:
        """Probe, swallowing PINE errors (used by detection)."""
        try:
            return self.probe()
        except PineError:
            return None

    # -- reads / writes -------------------------------------------------
    def read(self, address: int, size: int) -> int:
        op = {1: OP_READ8, 2: OP_READ16, 4: OP_READ32, 8: OP_READ64}[size]
        raw = self.request(self.cmd_read(op, address), [parse_bytes(size)])[0]
        assert isinstance(raw, bytes)
        return int.from_bytes(raw, "little")

    def read8(self, address: int) -> int:
        return self.read(address, 1)

    def read16(self, address: int) -> int:
        return self.read(address, 2)

    def read32(self, address: int) -> int:
        return self.read(address, 4)

    def read64(self, address: int) -> int:
        return self.read(address, 8)

    def read_f32(self, address: int) -> float:
        return struct.unpack("<f", struct.pack("<I", self.read32(address)))[0]

    def write(self, address: int, value: int, size: int, *, verify: bool = False) -> Optional[int]:
        op = {1: OP_WRITE8, 2: OP_WRITE16, 4: OP_WRITE32, 8: OP_WRITE64}[size]
        self.request(self.cmd_write(op, address, value), [])
        if verify:
            got = self.read(address, size)
            if got != value:
                raise PineError(
                    f"write verification failed at 0x{address:08X}: "
                    f"wrote 0x{value:X}, read back 0x{got:X}"
                )
            return got
        return None

    def write8(self, address: int, value: int, *, verify: bool = False) -> Optional[int]:
        return self.write(address, value, 1, verify=verify)

    def write16(self, address: int, value: int, *, verify: bool = False) -> Optional[int]:
        return self.write(address, value, 2, verify=verify)

    def write32(self, address: int, value: int, *, verify: bool = False) -> Optional[int]:
        return self.write(address, value, 4, verify=verify)

    def write64(self, address: int, value: int, *, verify: bool = False) -> Optional[int]:
        return self.write(address, value, 8, verify=verify)

    def write_f32(self, address: int, value: float, *, verify: bool = False) -> Optional[int]:
        bits = struct.unpack("<I", struct.pack("<f", float(value)))[0]
        self.write32(address, bits, verify=False)
        if verify:
            got = self.read32(address)
            if got != bits:
                raise PineError(
                    f"float write verification failed at 0x{address:08X}: "
                    f"wrote 0x{bits:08X}, read back 0x{got:08X}"
                )
            return got
        return None

    # -- batched reads / writes ----------------------------------------
    def read_many32(self, addresses: Iterable[int]) -> list[int]:
        addresses = list(addresses)
        if not addresses:
            return []
        payload = b"".join(self.cmd_read(OP_READ32, addr) for addr in addresses)
        raw = self.request(payload, [parse_bytes(4)] * len(addresses))
        return [int.from_bytes(item, "little") for item in raw]  # type: ignore[arg-type]

    def read_many64(self, addresses: Iterable[int]) -> list[int]:
        addresses = list(addresses)
        if not addresses:
            return []
        payload = b"".join(self.cmd_read(OP_READ64, addr) for addr in addresses)
        raw = self.request(payload, [parse_bytes(8)] * len(addresses))
        return [int.from_bytes(item, "little") for item in raw]  # type: ignore[arg-type]

    def write_many32(self, writes: Iterable[tuple[int, int]]) -> None:
        """Batch writes. NOT atomic: a failure may leave earlier writes done."""
        payload = b"".join(
            self.cmd_write(OP_WRITE32, addr, value) for addr, value in writes
        )
        if payload:
            self.request(payload, [])

    # -- savestates -----------------------------------------------------
    def save_state(self, slot: int) -> None:
        self.request(self.cmd_state(OP_SAVESTATE, slot), [])

    def load_state(self, slot: int) -> None:
        self.request(self.cmd_state(OP_LOADSTATE, slot), [])


# ---------------------------------------------------------------------------
# CLI / diagnostics
# ---------------------------------------------------------------------------
def _diagnose(slot: int) -> int:
    print(f"platform        : {sys.platform}")
    print(f"host XDG_RUNTIME: {os.environ.get('XDG_RUNTIME_DIR')!r}")
    pids = pcsx2_pids()
    print(f"PCSX2 processes : {pids or 'none'}")
    for pid in pids:
        runtime = runtime_dir_for_pid(pid)
        try:
            host_stat = os.stat(runtime)
            sandbox_stat = os.stat(f"/proc/{pid}/root{runtime}")
            private = (host_stat.st_dev, host_stat.st_ino) != (
                sandbox_stat.st_dev, sandbox_stat.st_ino,
            )
        except OSError:
            private = None
        print(f"  pid {pid}: comm={_pid_comm(pid)!r} runtime={runtime!r} "
              f"private_runtime={private}")
    print("socket candidates:")
    for path in socket_candidates(slot):
        print(f"  {'FOUND' if _is_socket(path) else '     '} {path}")
    found = find_pine_socket(slot)
    print(f"selected        : {found or 'none'}")
    return 0 if found else 1


def _main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Minimal PCSX2 PINE client")
    parser.add_argument("--slot", type=int, default=DEFAULT_SLOT)
    parser.add_argument("--path", help="explicit AF_UNIX socket path")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int)
    parser.add_argument("--timeout", type=float, default=1.0)
    parser.add_argument("--transport", choices=("tcp", "unix"), default=None)
    parser.add_argument("--diagnose", action="store_true")
    parser.add_argument("--info", action="store_true", help="status/version/title/id/uuid")
    parser.add_argument("--read32", metavar="ADDR")
    parser.add_argument("--read64", metavar="ADDR")
    parser.add_argument("--write32", nargs=2, metavar=("ADDR", "VALUE"))
    parser.add_argument("--write64", nargs=2, metavar=("ADDR", "VALUE"))
    parser.add_argument("--save-state", type=int, metavar="SLOT")
    parser.add_argument("--load-state", type=int, metavar="SLOT")
    args = parser.parse_args(argv)

    if args.diagnose:
        return _diagnose(args.slot)

    client = PineClient(
        path=args.path,
        slot=args.slot,
        host=args.host,
        port=args.port,
        timeout=args.timeout,
        transport=args.transport,
    )
    try:
        client.connect()
        if args.info:
            probe = client.probe()
            print(f"status      : {probe.status_name} ({probe.status})")
            print(f"version     : {probe.version}")
            print(f"title       : {probe.title!r}")
            print(f"game id     : {probe.game_id!r}")
            print(f"uuid (CRC)  : {probe.uuid!r}")
            print(f"game version: {probe.game_version!r}")
        if args.read32:
            address = int(args.read32, 0)
            print(f"0x{address:08X} = 0x{client.read32(address):08X}")
        if args.read64:
            address = int(args.read64, 0)
            print(f"0x{address:08X} = 0x{client.read64(address):016X}")
        if args.write32:
            address, value = (int(item, 0) for item in args.write32)
            got = client.write32(address, value, verify=True)
            print(f"wrote 0x{got:08X} to 0x{address:08X} (verified)")
        if args.write64:
            address, value = (int(item, 0) for item in args.write64)
            got = client.write64(address, value, verify=True)
            print(f"wrote 0x{got:016X} to 0x{address:08X} (verified)")
        if args.save_state is not None:
            client.save_state(args.save_state)
            print(f"save state slot {args.save_state} requested")
        if args.load_state is not None:
            client.load_state(args.load_state)
            print(f"load state slot {args.load_state} requested")
        if not any([
            args.info, args.read32, args.read64, args.write32, args.write64,
            args.save_state is not None, args.load_state is not None,
        ]):
            print(f"status: {client.status_name()}")
        return 0
    except PineError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(_main())
