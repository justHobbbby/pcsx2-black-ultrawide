"""T02 - ELF FOV address unit tests for BLACK (Japan).

Locks the FOV persistence addresses from ARCHITECTURE.md 1.2, D14 and R1 against
the real decompressed ELF, and checks the shared profile contract.

The ELF is not distributed with the project. Point the test at a copy with
BLACK_ELF:

    BLACK_ELF=/tmp/opencode/black-feasibility/SLPM_663.54.elf \
        python3 -m unittest tools.common.tests.test_elf_addresses -v

When the ELF is absent, the checked-in fixture testdata/elf_fov_words.json is
still validated and only the binary read is skipped (with a clear reason).

Python 3 standard library only.
"""

import copy
import hashlib
import json
import os
import re
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[3]
COMMON_DIR = PROJECT_ROOT / "tools" / "common"
TESTDATA_DIR = Path(__file__).resolve().parent / "testdata"
PROFILE_PATH = COMMON_DIR / "black_profile.json"
FIXTURE_PATH = TESTDATA_DIR / "elf_fov_words.json"

# Default location used by the feasibility work. Override with BLACK_ELF.
DEFAULT_ELF_PATH = Path("/tmp/opencode/black-feasibility/SLPM_663.54.elf")
ELF_PATH = Path(os.environ.get("BLACK_ELF", str(DEFAULT_ELF_PATH)))

# The decompressed ELF maps EE virtual address 0x00100000 at file offset 0xFF000.
ELF_FILE_OFFSET_DELTA = 0xFF000

# Six verified words (ARCHITECTURE.md 1.2). 0x0015816C is the mtc1 that must
# never be patched; asserting it here proves the negative case on the binary.
EXPECTED_WORDS = {
    0x0010FE2C: 0x3C01428C,  # lui at,0x428C   spawn / level init base (70.0)
    0x0010FE30: 0x44810000,  # mtc1 at,f0
    0x0010FE60: 0xE6E00750,  # swc1 f0,0x750(s7)
    0x0010FE70: 0xE6E00700,  # swc1 f0,0x700(s7)
    0x00158168: 0x3C01428C,  # lui at,0x428C   ADS / zoom setter base (70.0)
    0x0015816C: 0x44816000,  # mtc1 at,f12      <- NOT a lui; never patch
}
# Optional cross-check from ARCHITECTURE.md 1.2 (next instruction after the
# setter). Kept separate so the six-word contract stays precise.
OPTIONAL_WORDS = {
    0x00158170: 0x3C020041,  # lui v0,0x41
}

EXPECTED_INIT_ADDR = "0x0010FE2C"
EXPECTED_ADS_ADDR = "0x00158168"
EXPECTED_ORIGINAL_WORD = "3C01428C"
LEGACY_MTC1_ADDR = "0x0015816C"
MTC1_WORD = "44816000"

ELF_AVAILABLE = ELF_PATH.is_file()
SKIP_REASON = (
    "ELF not found at {path} (override with BLACK_ELF); the binary word read "
    "is skipped, but the checked-in fixture and profile assertions still ran"
).format(path=ELF_PATH)


def word_hex(value):
    """Bare uppercase 8-digit hex, matching profile/pnach/ELF fixture style."""
    return "{:08X}".format(value)


def read_elf_word(data, vaddr):
    """Return the 32-bit word at EE virtual address vaddr, decoded little-endian.

    Deliberately uses int.from_bytes(..., "little"). Using chunk.hex() here
    would print 8C42013C for the word 3C01428C because the file is LE; that
    byte-swapped value must never be fed to the profile assertions.
    """
    offset = vaddr - ELF_FILE_OFFSET_DELTA
    if offset < 0 or offset + 4 > len(data):
        raise ValueError(
            "vaddr 0x{:08X} maps outside the ELF (file offset {}; size {})".format(
                vaddr, offset, len(data)
            )
        )
    chunk = data[offset:offset + 4]
    return int.from_bytes(chunk, "little")


def load_json(path):
    with open(path, "r", encoding="ascii") as handle:
        return json.load(handle)


def load_profile():
    # Read via the module-level constant so tests can be pointed at a mutated
    # copy without touching the real contract file.
    return load_json(PROFILE_PATH)


def load_fixture():
    return load_json(FIXTURE_PATH)


def assert_profile_contract(testcase, profile):
    """Assert the profile never points at the legacy mtc1 address.

    Called with the real profile and with deliberately mutated copies, so this
    doubles as the negative-test guard.
    """
    testcase.assertIn("fov", profile, "profile is missing the fov section")
    fov = profile["fov"]

    testcase.assertEqual(
        fov.get("init_addr"),
        EXPECTED_INIT_ADDR,
        "fov.init_addr must be the spawn/level init lui at 0x0010FE2C",
    )
    testcase.assertEqual(
        fov.get("ads_addr"),
        EXPECTED_ADS_ADDR,
        "fov.ads_addr must be the ADS/zoom setter lui at 0x00158168 (D14)",
    )
    testcase.assertEqual(
        fov.get("original_word"),
        EXPECTED_ORIGINAL_WORD,
        "fov.original_word must be the original lui word 3C01428C",
    )

    # Negative guards: the legacy handoff address must never be a patch target,
    # and the original word must never be the mtc1 encoding.
    testcase.assertNotEqual(
        fov.get("ads_addr"),
        LEGACY_MTC1_ADDR,
        "fov.ads_addr must not be 0x0015816C (that instruction is mtc1, not lui)",
    )
    testcase.assertNotEqual(
        fov.get("init_addr"),
        LEGACY_MTC1_ADDR,
        "fov.init_addr must not be 0x0015816C",
    )
    testcase.assertNotEqual(
        fov.get("original_word"),
        MTC1_WORD,
        "fov.original_word must not be the mtc1 word 44816000",
    )

    # The FOV patch address set is exactly the two verified lui sites
    # (ARCHITECTURE.md 15.5 invariant 3).
    testcase.assertEqual(
        {fov.get("init_addr"), fov.get("ads_addr")},
        {EXPECTED_INIT_ADDR, EXPECTED_ADS_ADDR},
        "the FOV patch address set must be exactly {0x0010FE2C, 0x00158168}",
    )
    testcase.assertNotEqual(
        fov.get("init_addr"),
        fov.get("ads_addr"),
        "the two FOV patch addresses must be distinct",
    )


class ElfFixtureTests(unittest.TestCase):
    """Fixture assertions. These run even when the real ELF is absent."""

    def test_fixture_provenance(self):
        fixture = load_fixture()
        self.assertEqual(fixture.get("schema"), 1)
        self.assertEqual(fixture.get("elf_name"), "SLPM_663.54.elf")
        self.assertRegex(
            fixture.get("elf_sha256", ""),
            re.compile(r"^[0-9a-f]{64}$"),
            "elf_sha256 must be a lowercase 64-char SHA-256 hex digest",
        )
        self.assertIs(fixture.get("elf_in_repo"), False,
                      "the ELF must not be redistributed in the repo")
        self.assertEqual(fixture.get("byte_order"), "little-endian")
        self.assertIn("0xFF000", fixture.get("file_offset_rule", ""),
                      "fixture must record the vaddr - 0xFF000 offset rule")
        self.assertIn("extraction_command", fixture)
        self.assertIn("date", fixture)

    def test_fixture_required_words(self):
        words = load_fixture()["words"]
        for vaddr, expected in EXPECTED_WORDS.items():
            key = word_hex(vaddr)
            with self.subTest(vaddr=key):
                self.assertIn(key, words, "fixture is missing " + key)
                self.assertEqual(
                    words[key].upper(),
                    word_hex(expected),
                    "fixture word {} must be {} (LE-decoded)".format(
                        key, word_hex(expected)
                    ),
                )

    def test_fixture_optional_word(self):
        # The checked-in fixture records the six contract words; the optional
        # 0x00158170 cross-check is verified against the real ELF when present
        # and here only when the fixture happens to include it.
        words = load_fixture()["words"]
        for vaddr, expected in OPTIONAL_WORDS.items():
            key = word_hex(vaddr)
            if key not in words:
                continue
            with self.subTest(vaddr=key):
                self.assertEqual(words[key].upper(), word_hex(expected))

    def test_fixture_original_word_is_lui_not_mtc1(self):
        words = load_fixture()["words"]
        self.assertEqual(words["0010FE2C"].upper(), EXPECTED_ORIGINAL_WORD)
        self.assertEqual(words["00158168"].upper(), EXPECTED_ORIGINAL_WORD)
        # The mtc1 at 0x0015816C is the trap that must never be overwritten.
        self.assertEqual(words["0015816C"].upper(), MTC1_WORD)
        self.assertNotEqual(words["0015816C"].upper(), EXPECTED_ORIGINAL_WORD)


class ProfileContractTests(unittest.TestCase):
    """black_profile.json assertions. These run even when the ELF is absent."""

    def test_profile_contract(self):
        assert_profile_contract(self, load_profile())

    def test_profile_original_word_matches_fixture(self):
        profile = load_profile()
        words = load_fixture()["words"]
        word = profile["fov"]["original_word"].upper()
        self.assertEqual(words["0010FE2C"].upper(), word,
                         "profile original_word and fixture init word disagree")
        self.assertEqual(words["00158168"].upper(), word,
                         "profile original_word and fixture ADS word disagree")

    def test_profile_addresses_exist_in_fixture(self):
        profile = load_profile()
        words = load_fixture()["words"]
        for key in ("init_addr", "ads_addr"):
            vaddr = profile["fov"][key]
            self.assertRegex(vaddr, re.compile(r"^0x[0-9A-F]{8}$"),
                             key + " must be an 8-digit 0x-hex string")
            word_key = "{:08X}".format(int(vaddr, 16))
            self.assertIn(word_key, words,
                          "{} {} is not covered by the ELF fixture".format(key, vaddr))

    # --- negative guards: prove the checks catch a mutated profile ----------
    def test_guard_rejects_legacy_mtc1_ads_address(self):
        mutated = copy.deepcopy(load_profile())
        mutated["fov"]["ads_addr"] = LEGACY_MTC1_ADDR
        with self.assertRaises(AssertionError):
            assert_profile_contract(self, mutated)

    def test_guard_rejects_legacy_mtc1_init_address(self):
        mutated = copy.deepcopy(load_profile())
        mutated["fov"]["init_addr"] = LEGACY_MTC1_ADDR
        with self.assertRaises(AssertionError):
            assert_profile_contract(self, mutated)

    def test_guard_rejects_stale_original_word(self):
        mutated = copy.deepcopy(load_profile())
        mutated["fov"]["original_word"] = MTC1_WORD
        with self.assertRaises(AssertionError):
            assert_profile_contract(self, mutated)

    def test_guard_rejects_different_original_word(self):
        mutated = copy.deepcopy(load_profile())
        mutated["fov"]["original_word"] = "3C014296"
        with self.assertRaises(AssertionError):
            assert_profile_contract(self, mutated)


@unittest.skipUnless(ELF_AVAILABLE, SKIP_REASON)
class ElfBinaryTests(unittest.TestCase):
    """Binary assertions against the real ELF (skipped when it is absent)."""

    @classmethod
    def setUpClass(cls):
        cls.data = ELF_PATH.read_bytes()

    def test_elf_magic_and_size(self):
        self.assertEqual(self.data[:4], b"\x7fELF",
                         "not an ELF file: " + str(ELF_PATH))
        fixture = load_fixture()
        if "elf_size" in fixture:
            self.assertEqual(len(self.data), fixture["elf_size"],
                             "ELF size does not match the fixture provenance")

    def test_elf_sha256_matches_fixture(self):
        digest = hashlib.sha256(self.data).hexdigest()
        self.assertEqual(digest, load_fixture()["elf_sha256"],
                         "ELF SHA-256 does not match the fixture provenance")

    def test_required_words(self):
        for vaddr, expected in EXPECTED_WORDS.items():
            with self.subTest(vaddr=word_hex(vaddr)):
                self.assertEqual(
                    read_elf_word(self.data, vaddr),
                    expected,
                    "ELF word at 0x{:08X} must be {} (LE-decoded)".format(
                        vaddr, word_hex(expected)
                    ),
                )

    def test_optional_word(self):
        for vaddr, expected in OPTIONAL_WORDS.items():
            with self.subTest(vaddr=word_hex(vaddr)):
                self.assertEqual(read_elf_word(self.data, vaddr), expected)

    def test_little_endian_decode_not_raw_hex(self):
        # Document the trap: the raw LE bytes at 0x0010FE2C are 8C 42 01 3C;
        # chunk.hex() would yield 8C42013C, which is NOT the instruction word.
        offset = 0x0010FE2C - ELF_FILE_OFFSET_DELTA
        chunk = self.data[offset:offset + 4]
        self.assertEqual(chunk, b"\x8c\x42\x01\x3c")
        self.assertEqual(read_elf_word(self.data, 0x0010FE2C), 0x3C01428C)
        self.assertEqual(chunk.hex().upper(), "8C42013C")
        self.assertNotEqual(chunk.hex().upper(), word_hex(0x3C01428C))

    def test_fixture_words_match_elf(self):
        fixture = load_fixture()
        for key, fixture_word in fixture["words"].items():
            with self.subTest(vaddr=key):
                self.assertEqual(
                    word_hex(read_elf_word(self.data, int(key, 16))),
                    fixture_word.upper(),
                    "fixture and ELF disagree at " + key,
                )

    def test_profile_addresses_resolve_to_original_word(self):
        profile = load_profile()
        for key in ("init_addr", "ads_addr"):
            addr = int(profile["fov"][key], 16)
            with self.subTest(addr=profile["fov"][key]):
                self.assertEqual(
                    word_hex(read_elf_word(self.data, addr)),
                    EXPECTED_ORIGINAL_WORD,
                    "{} must decode to the original lui word".format(key),
                )


if __name__ == "__main__":
    unittest.main(verbosity=2)
