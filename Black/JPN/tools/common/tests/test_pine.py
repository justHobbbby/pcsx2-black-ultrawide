#!/usr/bin/env python3
"""L04 tests: vendored PINE client protocol against the fake server."""

from __future__ import annotations

import os
import socket
import struct
import sys
import tempfile
import time
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
COMMON_DIR = os.path.dirname(TESTS_DIR)
for path in (TESTS_DIR, COMMON_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

import fake_pine_server  # noqa: E402
import pine_client  # noqa: E402


def recv_exact(sock: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = sock.recv(size - len(data))
        if not chunk:
            raise EOFError("closed")
        data += chunk
    return bytes(data)


def recv_reply(sock: socket.socket) -> tuple[int, int, bytes]:
    header = recv_exact(sock, 4)
    length = struct.unpack("<I", header)[0]
    body = recv_exact(sock, length - 4)
    return length, body[0], body[1:]


class FramingTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="pine-fake-")
        self.path = os.path.join(self.tmpdir, "pcsx2.sock")
        self.server = fake_pine_server.FakePineServer(path=self.path).start()

    def tearDown(self) -> None:
        self.server.stop()

    def test_reply_layout_read32(self) -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as raw:
            raw.connect(self.path)
            payload = bytes([pine_client.OP_READ32]) + struct.pack("<I", 0x0010FE2C)
            raw.sendall(struct.pack("<I", 4 + len(payload)) + payload)
            length, status, data = recv_reply(raw)
        self.assertEqual(length, 9)
        self.assertEqual(status, 0)
        self.assertEqual(len(data), 4)

    def test_reply_layout_write32(self) -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as raw:
            raw.connect(self.path)
            payload = (
                bytes([pine_client.OP_WRITE32])
                + struct.pack("<I", 0x0010FE2C)
                + struct.pack("<I", 0x11223344)
            )
            raw.sendall(struct.pack("<I", 4 + len(payload)) + payload)
            length, status, data = recv_reply(raw)
        self.assertEqual(length, 5)
        self.assertEqual(status, 0)
        self.assertEqual(data, b"")

    def test_reply_layout_status(self) -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as raw:
            raw.connect(self.path)
            payload = bytes([pine_client.OP_STATUS])
            raw.sendall(struct.pack("<I", 4 + len(payload)) + payload)
            length, status, data = recv_reply(raw)
        self.assertEqual(length, 9)
        self.assertEqual(status, 0)
        self.assertEqual(data, struct.pack("<I", 0))

    def test_multi_command_reply(self) -> None:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as raw:
            raw.connect(self.path)
            payload = (
                bytes([pine_client.OP_READ32])
                + struct.pack("<I", 0x0010FE2C)
                + bytes([pine_client.OP_STATUS])
            )
            raw.sendall(struct.pack("<I", 4 + len(payload)) + payload)
            length, status, data = recv_reply(raw)
        self.assertEqual(length, 13)
        self.assertEqual(status, 0)
        self.assertEqual(len(data), 8)

    def test_failed_command_reply(self) -> None:
        self.server.state = 2
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as raw:
            raw.connect(self.path)
            payload = bytes([pine_client.OP_READ32]) + struct.pack("<I", 0x0010FE2C)
            raw.sendall(struct.pack("<I", 4 + len(payload)) + payload)
            length, status, data = recv_reply(raw)
        self.assertEqual(length, 5)
        self.assertEqual(status, 0xFF)
        self.assertEqual(data, b"")

    def test_batch_failure_is_not_atomic(self) -> None:
        self.server.state = 0
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as raw:
            raw.connect(self.path)
            payload = (
                bytes([pine_client.OP_WRITE32])
                + struct.pack("<I", 0x0010FE2C)
                + struct.pack("<I", 0xAABBCCDD)
                + bytes([pine_client.OP_READ32])
                + struct.pack("<I", 0x20000000)  # raw 0x2 mirror, intentionally unmapped
            )
            raw.sendall(struct.pack("<I", 4 + len(payload)) + payload)
            length, status, data = recv_reply(raw)
        self.assertEqual(length, 5)
        self.assertEqual(status, 0xFF)
        self.assertEqual(
            self.server.mem[0x10FE2C:0x10FE30],
            struct.pack("<I", 0xAABBCCDD),
        )


class ClientTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmpdir = tempfile.mkdtemp(prefix="pine-fake-")
        self.path = os.path.join(self.tmpdir, "pcsx2.sock")
        self.server = fake_pine_server.FakePineServer(path=self.path).start()
        self.client = pine_client.PineClient(path=self.path, timeout=2.0).connect()

    def tearDown(self) -> None:
        self.client.close()
        self.server.stop()

    def test_status_and_strings(self) -> None:
        self.assertEqual(self.client.status(), 0)
        self.assertEqual(self.client.status_name(), "running")
        self.assertIn("PCSX2", self.client.version())
        self.assertEqual(self.client.game_id(), "SLPM-66354")
        self.assertEqual(self.client.uuid(), "B3A9F9ED")
        self.assertIn("BLACK", self.client.title())
        self.assertEqual(self.client.game_version(), "1.00")

    def test_probe(self) -> None:
        probe = self.client.probe()
        self.assertEqual(probe.status, 0)
        self.assertEqual(probe.status_name, "running")
        self.assertTrue(probe.game_running)
        self.assertEqual(probe.game_id, "SLPM-66354")
        self.assertEqual(probe.uuid, "B3A9F9ED")

    def test_probe_or_none(self) -> None:
        self.assertIsNotNone(self.client.probe_or_none())
        self.server.state = 2
        # Status still answers, but probe's subsequent VM reads fail.
        self.assertIsNone(self.client.probe_or_none())

    def test_write_read_widths(self) -> None:
        cases = [
            (8, 0x12, "write8", "read8"),
            (16, 0x1234, "write16", "read16"),
            (32, 0x12345678, "write32", "read32"),
            (64, 0x123456789ABCDEF0, "write64", "read64"),
        ]
        for _width, value, write_name, read_name in cases:
            address = 0x0010C000
            getattr(self.client, write_name)(address, value)
            self.assertEqual(getattr(self.client, read_name)(address), value)

    def test_float_read_write(self) -> None:
        self.client.write_f32(0x0010C100, 70.0, verify=True)
        self.assertAlmostEqual(self.client.read_f32(0x0010C100), 70.0, places=6)
        bits = struct.unpack("<I", struct.pack("<f", 70.0))[0]
        self.assertEqual(self.client.read32(0x0010C100), bits)

    def test_float_write_verify_mismatch(self) -> None:
        self.server.ignore_writes = True
        with self.assertRaises(pine_client.PineError):
            self.client.write_f32(0x0010C100, 70.0, verify=True)

    def test_verify_write(self) -> None:
        got = self.client.write32(0x0010FE2C, 0x3C01428C, verify=True)
        self.assertEqual(got, 0x3C01428C)
        self.assertEqual(
            self.server.mem[0x10FE2C:0x10FE30],
            struct.pack("<I", 0x3C01428C),
        )

    def test_verify_write_mismatch(self) -> None:
        self.server.ignore_writes = True
        with self.assertRaises(pine_client.PineError):
            self.client.write32(0x0010FE2C, 0x3C01428C, verify=True)

    def test_normalization_2xxxxxxx(self) -> None:
        self.client.write32(0x203BF03C, 0xDEADBEEF)
        self.assertEqual(self.server.writes[-1][0], 0x03BF03C)
        self.assertEqual(self.client.read32(0x203BF03C), 0xDEADBEEF)

    def test_normalization_8xxxxxxx(self) -> None:
        self.client.write32(0x8010FE2C, 0xCAFEBABE)
        self.assertEqual(self.server.writes[-1][0], 0x10FE2C)
        self.assertEqual(self.client.read32(0x8010FE2C), 0xCAFEBABE)

    def test_normalization_axxxxxxx(self) -> None:
        self.client.write32(0xA010FE2C, 0x12345678)
        self.assertEqual(self.server.writes[-1][0], 0x10FE2C)
        self.assertEqual(self.client.read32(0xA010FE2C), 0x12345678)

    def test_normalization_0010FE2C(self) -> None:
        self.client.write32(0x0010FE2C, 0x3C01428C)
        self.assertEqual(self.server.writes[-1][0], 0x10FE2C)

    def test_batch_read_write(self) -> None:
        addresses = [0x0010FE2C, 0x0010FE30, 0x0010FE60, 0x0010FE70]
        values = [0x3C01428C, 0x44810000, 0xE6E00750, 0xE6E00700]
        self.client.write_many32(zip(addresses, values))
        self.assertEqual(self.client.read_many32(addresses), values)

    def test_shutdown_failures(self) -> None:
        self.server.state = 2
        self.assertEqual(self.client.status(), 2)
        with self.assertRaises(pine_client.PineCommandError):
            self.client.read32(0x0010FE2C)
        with self.assertRaises(pine_client.PineCommandError):
            self.client.title()
        self.assertEqual(self.client.status(), 2)

    def test_paused_still_allows_writes(self) -> None:
        self.server.state = 1
        self.assertEqual(self.client.status(), 1)
        self.client.write32(0x0010FE2C, 0x3C01428C, verify=True)

    def test_save_load_state(self) -> None:
        self.client.save_state(3)
        self.client.load_state(4)
        self.assertEqual(self.server.saves, [3])
        self.assertEqual(self.server.loads, [4])

    def test_env_socket_discovery(self) -> None:
        old = os.environ.get("PCSX2_PINE_SOCKET")
        os.environ["PCSX2_PINE_SOCKET"] = self.path
        try:
            self.assertEqual(pine_client.find_pine_socket(), self.path)
        finally:
            if old is None:
                os.environ.pop("PCSX2_PINE_SOCKET", None)
            else:
                os.environ["PCSX2_PINE_SOCKET"] = old

    def test_explicit_socket_first(self) -> None:
        candidates = pine_client.socket_candidates(explicit="/tmp/explicit.sock")
        self.assertEqual(candidates[0], "/tmp/explicit.sock")

    def test_reconnect(self) -> None:
        self.client.close()
        self.assertIsNone(self.client.sock)
        self.client = pine_client.PineClient(path=self.path, timeout=2.0).connect()
        self.assertEqual(self.client.status(), 0)


class PartialReplyTests(unittest.TestCase):
    def test_chunked_replies(self) -> None:
        tmpdir = tempfile.mkdtemp(prefix="pine-fake-")
        path = os.path.join(tmpdir, "pcsx2.sock")
        with fake_pine_server.FakePineServer(path=path, chunk_size=3) as server:
            with pine_client.PineClient(path=path, timeout=2.0) as client:
                client.write32(0x0010FE2C, 0x11223344)
                self.assertEqual(client.read32(0x0010FE2C), 0x11223344)
                self.assertEqual(client.status(), 0)
                self.assertGreaterEqual(server.packets, 3)

    def test_ignore_writes_partial_readback(self) -> None:
        tmpdir = tempfile.mkdtemp(prefix="pine-fake-")
        path = os.path.join(tmpdir, "pcsx2.sock")
        with fake_pine_server.FakePineServer(path=path, ignore_writes=True) as server:
            with pine_client.PineClient(path=path, timeout=2.0) as client:
                client.write32(0x0010FE2C, 0x3C01428C)
                self.assertNotEqual(client.read32(0x0010FE2C), 0x3C01428C)
                self.assertEqual(len(server.writes), 1)
                self.assertEqual(server.writes_ignored, 1)


class TimeoutTests(unittest.TestCase):
    def test_deadline_timeout(self) -> None:
        tmpdir = tempfile.mkdtemp(prefix="pine-fake-")
        path = os.path.join(tmpdir, "pcsx2.sock")
        server = fake_pine_server.FakePineServer(path=path, delay=0.6).start()
        client = pine_client.PineClient(path=path, timeout=2.0)
        try:
            client.connect()
            client.with_deadline(0.2)
            start = time.monotonic()
            with self.assertRaises(pine_client.PineTimeout):
                client.status()
            self.assertLess(time.monotonic() - start, 0.55)
        finally:
            client.close()
            server.stop()

    def test_context_manager_closes(self) -> None:
        tmpdir = tempfile.mkdtemp(prefix="pine-fake-")
        path = os.path.join(tmpdir, "pcsx2.sock")
        with fake_pine_server.FakePineServer(path=path):
            with pine_client.PineClient(path=path, timeout=2.0) as client:
                self.assertIsNotNone(client.sock)
            self.assertIsNone(client.sock)


class TcpTransportTests(unittest.TestCase):
    def test_windows_tcp_branch(self) -> None:
        server = fake_pine_server.FakePineServer(tcp_port=0).start()
        try:
            with pine_client.PineClient(
                host="127.0.0.1", port=server.tcp_port, timeout=2.0,
                transport="tcp",
            ) as client:
                self.assertEqual(client.status(), 0)
                client.write32(0x0010FE2C, 0x3C01428C, verify=True)
                probe = client.probe()
                self.assertEqual(probe.game_id, "SLPM-66354")
        finally:
            server.stop()

    def test_socket_candidates_windows_empty(self) -> None:
        with mock.patch.object(pine_client, "_is_windows", return_value=True):
            self.assertEqual(pine_client.socket_candidates(), [])


class NormalizeTests(unittest.TestCase):
    def test_normalize(self) -> None:
        cases = {
            0x0010FE2C: 0x0010FE2C,
            0x8010FE2C: 0x0010FE2C,
            0xA010FE2C: 0x0010FE2C,
            0x203BF03C: 0x03BF03C,
            0x204CAD54: 0x04CAD54,
            0x202847B0: 0x02847B0,
            0x1FC00000: 0x1FC00000,
            0x70000000: 0x70000000,
        }
        for address, expected in cases.items():
            self.assertEqual(pine_client.normalize_address(address), expected)


class DeployedPnachTests(unittest.TestCase):
    def test_find_deployed_pnach_uses_serial_crc(self) -> None:
        tmpdir = tempfile.mkdtemp(prefix="pine-pnach-")
        expected = os.path.join(tmpdir, "SLPM-66354_B3A9F9ED.pnach")
        with open(expected, "w", encoding="ascii") as handle:
            handle.write("gametitle=x\n")
        try:
            self.assertEqual(
                pine_client.find_deployed_pnach(tmpdir, "SLPM-66354", "B3A9F9ED"),
                expected,
            )
            self.assertIsNone(
                pine_client.find_deployed_pnach(tmpdir, "SLPM-66354", "DEADBEEF")
            )
        finally:
            import shutil

            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
