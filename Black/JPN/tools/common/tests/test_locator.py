#!/usr/bin/env python3
"""L05 tests: PCSX2 INI/patches/PID/socket discovery."""

from __future__ import annotations

import contextlib
import io
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
COMMON_DIR = os.path.dirname(TESTS_DIR)
for path in (TESTS_DIR, COMMON_DIR):
    if path not in sys.path:
        sys.path.insert(0, path)

import fake_pine_server  # noqa: E402
import pcsx2_locator  # noqa: E402

INI_BODY_OFF = "[EmuCore]\nEnablePINE = false\nPINESlot = 28011\n"
INI_BODY_ON = "[EmuCore]\nEnablePINE = true\nPINESlot = 28011\n"


class IsolatedHomeTests(unittest.TestCase):
    """Keep every test off the real HOME, XDG dirs and Flatpak config tree."""

    def setUp(self):
        self.tmpdir = tempfile.mkdtemp(prefix="locator-")
        self.home = os.path.join(self.tmpdir, "home")
        self.xdg_config = os.path.join(self.home, ".config")
        self.xdg_data = os.path.join(self.home, ".local", "share")
        self.xdg_runtime = os.path.join(self.tmpdir, "runtime")
        for path in (self.home, self.xdg_config, self.xdg_data,
                     self.xdg_runtime):
            os.makedirs(path)

        env = {
            "HOME": self.home,
            "XDG_CONFIG_HOME": self.xdg_config,
            "XDG_DATA_HOME": self.xdg_data,
            "XDG_RUNTIME_DIR": self.xdg_runtime,
        }
        env_patch = mock.patch.dict(os.environ, env)
        env_patch.start()
        self.addCleanup(env_patch.stop)
        home_patch = mock.patch.object(pcsx2_locator, "home",
                                       return_value=self.home)
        home_patch.start()
        self.addCleanup(home_patch.stop)

    def tearDown(self):
        shutil.rmtree(self.tmpdir, ignore_errors=True)


class SettingsTests(IsolatedHomeTests):
    def _ini(self, text, name="PCSX2.ini"):
        path = os.path.join(self.tmpdir, name)
        with open(path, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        return path

    def test_missing_ini(self):
        settings = pcsx2_locator.read_pine_settings(
            os.path.join(self.tmpdir, "nope.ini")
        )
        self.assertFalse(settings.enabled)
        self.assertEqual(settings.slot, 28011)
        self.assertIsNone(settings.ini_path)
        self.assertEqual(settings.source, "none")

    def test_disabled_ini(self):
        path = self._ini(INI_BODY_OFF)
        settings = pcsx2_locator.read_pine_settings(path)
        self.assertFalse(settings.enabled)
        self.assertEqual(settings.slot, 28011)
        self.assertEqual(settings.ini_path, path)
        self.assertEqual(settings.source, "native")

    def test_enabled_custom_slot(self):
        path = self._ini("[EmuCore]\nEnablePINE = true\nPINESlot = 28022\n")
        settings = pcsx2_locator.read_pine_settings(path)
        self.assertTrue(settings.enabled)
        self.assertEqual(settings.slot, 28022)

    def test_odd_ini_is_tolerated(self):
        path = self._ini("[EmuCore]\nEnablePINE = maybe\nPINESlot = notanumber\n")
        settings = pcsx2_locator.read_pine_settings(path)
        self.assertFalse(settings.enabled)
        self.assertEqual(settings.slot, 28011)

    def test_broken_ini_is_tolerated(self):
        path = self._ini("this is not an ini\n")
        settings = pcsx2_locator.read_pine_settings(path)
        self.assertFalse(settings.enabled)
        self.assertEqual(settings.source, "none")

    def test_flatpak_source(self):
        flatpak_dir = os.path.join(
            self.tmpdir, ".var", "app", "net.pcsx2.PCSX2", "config",
            "PCSX2", "inis",
        )
        os.makedirs(flatpak_dir)
        path = os.path.join(flatpak_dir, "PCSX2.ini")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(INI_BODY_ON)
        settings = pcsx2_locator.read_pine_settings(path)
        self.assertEqual(settings.source, "flatpak")

    def test_patches_dir_beside_ini(self):
        path = self._ini(INI_BODY_ON)
        patches = os.path.join(self.tmpdir, "patches")
        os.makedirs(patches)
        settings = pcsx2_locator.read_pine_settings(path)
        self.assertEqual(settings.patches_dir, patches)

    def test_ini_is_read_only(self):
        path = self._ini(INI_BODY_ON)
        with open(path, "rb") as handle:
            before = handle.read()
        pcsx2_locator.read_pine_settings(path)
        with open(path, "rb") as handle:
            self.assertEqual(handle.read(), before)

    def test_windows_ini_candidates(self):
        with mock.patch.object(pcsx2_locator, "_is_windows", return_value=True), \
                mock.patch.dict(os.environ, {"APPDATA": "/tmp/AppData",
                                             "USERPROFILE": "/tmp/Profile"}):
            candidates = pcsx2_locator.ini_candidates()
        self.assertIn(os.path.join("/tmp/AppData", "PCSX2", "inis", "PCSX2.ini"),
                      candidates)
        self.assertIn(
            os.path.join("/tmp/Profile", "Documents", "PCSX2", "inis", "PCSX2.ini"),
            candidates,
        )

    def test_windows_patches_candidates(self):
        with mock.patch.object(pcsx2_locator, "_is_windows", return_value=True), \
                mock.patch.dict(os.environ, {"APPDATA": "/tmp/AppData",
                                             "USERPROFILE": "/tmp/Profile"}):
            candidates = pcsx2_locator.patches_candidates()
        self.assertIn(
            os.path.join("/tmp/Profile", "Documents", "PCSX2", "patches"),
            candidates,
        )
        self.assertIn(os.path.join("/tmp/AppData", "PCSX2", "patches"), candidates)


class ProcessTests(IsolatedHomeTests):
    def test_no_processes(self):
        with mock.patch.object(pcsx2_locator.pine_client, "pcsx2_pids",
                               return_value=[]):
            self.assertEqual(pcsx2_locator.pcsx2_processes(), [])

    def test_process_entry(self):
        pid = 999999  # non-existent; helpers fall back gracefully
        with mock.patch.object(pcsx2_locator.pine_client, "pcsx2_pids",
                               return_value=[pid]):
            processes = pcsx2_locator.pcsx2_processes()
        self.assertEqual(len(processes), 1)
        self.assertEqual(processes[0].pid, pid)
        self.assertIsInstance(processes[0].private_runtime, bool)


class LocateTests(IsolatedHomeTests):
    def setUp(self):
        super().setUp()
        self.patches = os.path.join(self.tmpdir, "patches")
        os.makedirs(self.patches)
        self.ini = os.path.join(self.tmpdir, "PCSX2.ini")
        with open(self.ini, "w", encoding="utf-8") as handle:
            handle.write(INI_BODY_OFF)

        # Discovery seams: never look at the host's Flatpak/native dirs or at
        # real PCSX2 processes.  The only patches folder is the isolated one.
        patches_patch = mock.patch.object(
            pcsx2_locator, "patches_candidates",
            side_effect=lambda ini_path=None: [self.patches],
        )
        patches_patch.start()
        self.addCleanup(patches_patch.stop)
        ini_patch = mock.patch.object(
            pcsx2_locator, "ini_candidates", return_value=[],
        )
        ini_patch.start()
        self.addCleanup(ini_patch.stop)
        processes_patch = mock.patch.object(
            pcsx2_locator, "pcsx2_processes", return_value=[],
        )
        processes_patch.start()
        self.addCleanup(processes_patch.stop)
        pids_patch = mock.patch.object(
            pcsx2_locator.pine_client, "pcsx2_pids", return_value=[],
        )
        pids_patch.start()
        self.addCleanup(pids_patch.stop)

    def test_deployed_pnach(self):
        deployed = os.path.join(self.patches, "SLPM-66354_B3A9F9ED.pnach")
        with open(deployed, "w", encoding="ascii") as handle:
            handle.write("gametitle=BLACK\n")
        report = pcsx2_locator.locate(
            "SLPM-66354", "B3A9F9ED", ini_path=self.ini,
            patches_dir=self.patches,
        )
        self.assertEqual(report.deployed_pnach, deployed)
        self.assertEqual(report.patches_dir, self.patches)
        self.assertEqual(report.settings.source, "native")

    def test_missing_deployed(self):
        report = pcsx2_locator.locate(
            "SLPM-66354", "B3A9F9ED", ini_path=self.ini,
            patches_dir=self.patches,
        )
        self.assertEqual(report.patches_dir, self.patches)
        self.assertIsNone(report.deployed_pnach)
        self.assertTrue(
            any("was not found" in note for note in report.notes)
        )

    def test_socket_first_note_when_ini_disabled(self):
        path = os.path.join(self.tmpdir, "pcsx2.sock")
        with fake_pine_server.FakePineServer(path=path):
            report = pcsx2_locator.locate(
                "SLPM-66354", "B3A9F9ED", ini_path=self.ini,
                patches_dir=self.patches, explicit_socket=path,
            )
        self.assertEqual(report.chosen_socket, path)
        self.assertTrue(any("socket-first" in note for note in report.notes))

    def test_socket_candidate_order(self):
        path = os.path.join(self.tmpdir, "pcsx2.sock")
        with fake_pine_server.FakePineServer(path=path):
            report = pcsx2_locator.locate(
                "SLPM-66354", "B3A9F9ED", ini_path=self.ini,
                patches_dir=self.patches, explicit_socket=path,
            )
        self.assertEqual(report.socket_candidates[0], path)

    def test_diagnose_runs_headless(self):
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            rc = pcsx2_locator.diagnose("SLPM-66354", "B3A9F9ED")
        self.assertEqual(rc, 0)
        self.assertIn("socket candidates", buffer.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
