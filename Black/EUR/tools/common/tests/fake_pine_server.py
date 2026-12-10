#!/usr/bin/env python3
"""Fake PINE server mirroring pcsx2/PINE.cpp semantics.

Used by the Linux tests to validate the client framing and the apply/detect
orchestration without touching a real emulator.

Extras over the feasibility prototype:
* ``ignore_writes`` simulates a server whose writes are dropped, so the client
  read-back mismatch can be exercised (``PARTIAL_LIVE_FAILED``).
* ``delay`` adds latency before each reply, exercising ``PineTimeout``.

Supports AF_UNIX (Linux) and TCP 127.0.0.1 (Windows path) transports.
"""

from __future__ import annotations

import argparse
import os
import socket
import struct
import sys
import threading
import time
from dataclasses import dataclass, field

DEFAULT_SLOT = 28011
MAX_IPC_SIZE = 650_000
MAX_REPLY_SIZE = 450_000

OP_READ = {0: 1, 1: 2, 2: 4, 3: 8}
OP_WRITE = {4: 1, 5: 2, 6: 4, 7: 8}
OP_VERSION = 8
OP_SAVESTATE = 9
OP_LOADSTATE = 0x0A
OP_TITLE = 0x0B
OP_ID = 0x0C
OP_UUID = 0x0D
OP_GAMEVERSION = 0x0E
OP_STATUS = 0x0F


class Fail(Exception):
    pass


def ram_mapped(address: int) -> bool:
    """PINE's vtlb_ramWrite only direct-maps RAM.

    0x0/0x8/0xA are direct RAM mirrors. 0x2 is deliberately *not* mapped,
    matching pcsx2/Memory.cpp's vtlb_VMapUnmap(0x20000000, 0x60000000).
    """
    address &= 0xFFFF_FFFF
    if (address & 0xE000_0000) in (0x0000_0000, 0x8000_0000, 0xA000_0000):
        return (address & 0x1FFF_FFFF) < 0x0200_0000
    if 0x7000_0000 <= address < 0x7000_4000:
        return True
    return False


def phys(address: int) -> int:
    if 0x7000_0000 <= address < 0x7000_4000:
        return 0x7000_0000 + (address & 0x3FFF)
    return address & 0x1FFF_FFFF


@dataclass
class FakePineServer:
    path: str | None = None
    tcp_port: int | None = None
    state: int = 0  # 0 running, 1 paused, 2 shutdown
    title: str = "BLACK (Europe)"
    game_id: str = "SLES-53886"
    uuid: str = "ADDFF505"
    game_version: str = "1.00"
    version: str = "PCSX2 v2.8.2-fake"
    chunk_size: int | None = None
    duration: float | None = None
    delay: float = 0.0
    ignore_writes: bool = False
    mem: bytearray = field(default_factory=lambda: bytearray(0x0200_0000))
    writes: list[tuple[int, bytes]] = field(default_factory=list)
    writes_ignored: int = 0
    saves: list[int] = field(default_factory=list)
    loads: list[int] = field(default_factory=list)
    packets: int = 0
    _stop: threading.Event = field(default_factory=threading.Event)
    _thread: threading.Thread | None = None
    _listener: socket.socket | None = None
    _ready: threading.Event = field(default_factory=threading.Event)

    @property
    def valid_vm(self) -> bool:
        return self.state in (0, 1)

    @property
    def address(self) -> str:
        if self.tcp_port is not None:
            return f"tcp://127.0.0.1:{self.tcp_port}"
        assert self.path is not None
        return self.path

    # -- lifecycle ------------------------------------------------------
    def start(self) -> "FakePineServer":
        if self._thread is not None and self._thread.is_alive():
            return self
        if self.tcp_port is not None:
            self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._listener.bind(("127.0.0.1", self.tcp_port))
            self.tcp_port = self._listener.getsockname()[1]
        else:
            if not self.path:
                raise ValueError("path or tcp_port is required")
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass
            self._listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            self._listener.bind(self.path)
        self._listener.listen(8)
        self._listener.settimeout(0.2)
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()
        self._ready.wait(2.0)
        return self

    def stop(self) -> None:
        self._stop.set()
        if self._listener is not None:
            try:
                self._listener.close()
            except OSError:
                pass
            self._listener = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None
        if self.path:
            try:
                os.unlink(self.path)
            except FileNotFoundError:
                pass

    def __enter__(self) -> "FakePineServer":
        if self._thread is None or not self._thread.is_alive():
            self.start()
        return self

    def __exit__(self, *_exc) -> None:
        self.stop()

    # -- server loop ----------------------------------------------------
    def _accept_loop(self) -> None:
        self._ready.set()
        deadline = None if self.duration is None else time.monotonic() + self.duration
        while not self._stop.is_set():
            if deadline is not None and time.monotonic() > deadline:
                break
            assert self._listener is not None
            try:
                conn, _addr = self._listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(0.2)
                self._serve_connection(conn)
            finally:
                try:
                    conn.close()
                except OSError:
                    pass
        self._stop.set()

    def _recv_exact(self, conn: socket.socket, size: int) -> bytes | None:
        data = bytearray()
        while len(data) < size:
            if self._stop.is_set():
                return None
            try:
                chunk = conn.recv(size - len(data))
            except socket.timeout:
                continue
            except OSError:
                return None
            if not chunk:
                return None
            data += chunk
        return bytes(data)

    def _send_all(self, conn: socket.socket, data: bytes) -> bool:
        if not self.chunk_size:
            try:
                conn.sendall(data)
                return True
            except OSError:
                return False
        for offset in range(0, len(data), self.chunk_size):
            try:
                conn.sendall(data[offset:offset + self.chunk_size])
            except OSError:
                return False
            time.sleep(0.001)
        return True

    def _serve_connection(self, conn: socket.socket) -> None:
        while not self._stop.is_set():
            header = self._recv_exact(conn, 4)
            if header is None:
                return
            length = struct.unpack_from("<I", header, 0)[0]
            if length < 4 or length > MAX_IPC_SIZE:
                return
            payload = self._recv_exact(conn, length - 4)
            if payload is None:
                return
            self.packets += 1
            reply = self._handle(payload)
            if self.delay:
                # Sleep in small slices so stop() stays responsive.
                deadline = time.monotonic() + self.delay
                while time.monotonic() < deadline and not self._stop.is_set():
                    time.sleep(0.01)
            if not self._send_all(conn, reply):
                return

    # -- command handling ----------------------------------------------
    def _read(self, address: int, size: int) -> bytes:
        if not self.valid_vm:
            raise Fail("no valid VM")
        if not ram_mapped(address):
            raise Fail("unmapped")
        offset = phys(address)
        return bytes(self.mem[offset:offset + size])

    def _write(self, address: int, data: bytes) -> None:
        if not self.valid_vm:
            raise Fail("no valid VM")
        self.writes.append((address, data))
        if self.ignore_writes:
            self.writes_ignored += 1
            return
        if not ram_mapped(address):
            # PINE.cpp ignores vtlb_ramWrite's false return; no-op but success.
            return
        offset = phys(address)
        self.mem[offset:offset + len(data)] = data

    def _handle(self, payload: bytes) -> bytes:
        out = bytearray()
        index = 0
        try:
            while index < len(payload):
                opcode = payload[index]
                index += 1

                if opcode in OP_READ:
                    size = OP_READ[opcode]
                    if index + 4 > len(payload):
                        raise Fail("short read")
                    address = struct.unpack_from("<I", payload, index)[0]
                    index += 4
                    out += self._read(address, size)

                elif opcode in OP_WRITE:
                    size = OP_WRITE[opcode]
                    if index + 4 + size > len(payload):
                        raise Fail("short write")
                    address = struct.unpack_from("<I", payload, index)[0]
                    index += 4
                    value = payload[index:index + size]
                    index += size
                    self._write(address, value)

                elif opcode == OP_VERSION:
                    raw = (self.version + "\x00").encode("utf-8")
                    out += struct.pack("<I", len(raw)) + raw

                elif opcode == OP_TITLE:
                    if not self.valid_vm:
                        raise Fail("no valid VM")
                    raw = (self.title + "\x00").encode("utf-8")
                    out += struct.pack("<I", len(raw)) + raw

                elif opcode == OP_ID:
                    if not self.valid_vm:
                        raise Fail("no valid VM")
                    raw = (self.game_id + "\x00").encode("utf-8")
                    out += struct.pack("<I", len(raw)) + raw

                elif opcode == OP_UUID:
                    if not self.valid_vm:
                        raise Fail("no valid VM")
                    raw = (self.uuid + "\x00").encode("utf-8")
                    out += struct.pack("<I", len(raw)) + raw

                elif opcode == OP_GAMEVERSION:
                    if not self.valid_vm:
                        raise Fail("no valid VM")
                    raw = (self.game_version + "\x00").encode("utf-8")
                    out += struct.pack("<I", len(raw)) + raw

                elif opcode == OP_STATUS:
                    out += struct.pack("<I", self.state)

                elif opcode in (OP_SAVESTATE, OP_LOADSTATE):
                    if not self.valid_vm:
                        raise Fail("no valid VM")
                    if index + 1 > len(payload):
                        raise Fail("short state command")
                    slot = payload[index]
                    index += 1
                    (self.saves if opcode == OP_SAVESTATE else self.loads).append(slot)

                else:
                    raise Fail("unimplemented opcode")

        except Fail:
            return struct.pack("<I", 5) + b"\xFF"

        reply_length = 5 + len(out)
        if reply_length >= MAX_REPLY_SIZE:
            return struct.pack("<I", 5) + b"\xFF"
        return struct.pack("<I", reply_length) + b"\x00" + bytes(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fake PCSX2 PINE server")
    parser.add_argument("--path", default=None, help="AF_UNIX socket path")
    parser.add_argument("--tcp", action="store_true", help="listen on TCP 127.0.0.1")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--state", type=int, default=0, choices=(0, 1, 2))
    parser.add_argument("--title", default=None)
    parser.add_argument("--id", dest="game_id", default=None)
    parser.add_argument("--uuid", default=None)
    parser.add_argument("--duration", type=float, default=None)
    parser.add_argument("--delay", type=float, default=0.0)
    parser.add_argument("--ignore-writes", action="store_true")
    parser.add_argument("--chunk-size", type=int, default=None)
    args = parser.parse_args(argv)

    if args.path is None and not args.tcp:
        args.path = os.environ.get("PINE_FAKE_PATH", "/tmp/pcsx2-fake.sock")

    server = FakePineServer(
        path=None if args.tcp else args.path,
        tcp_port=args.port if args.tcp else None,
        state=args.state,
        title=args.title or FakePineServer.title,
        game_id=args.game_id or FakePineServer.game_id,
        uuid=args.uuid or FakePineServer.uuid,
        chunk_size=args.chunk_size,
        duration=args.duration,
        delay=args.delay,
        ignore_writes=args.ignore_writes,
    )
    server.start()
    print(f"READY {os.getpid()} {server.address}", flush=True)
    try:
        while server._thread and server._thread.is_alive():
            time.sleep(0.1)
    except KeyboardInterrupt:
        pass
    finally:
        server.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
