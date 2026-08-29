#!/usr/bin/env python3
"""Unit tests for the Koblenz UPS decoder. No hardware required."""

import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "driver"))

import koblenz_ups as k  # noqa: E402

# Real frames from evidence/captures/03-mains-loss.log.
MAINS_OK = bytes([0x01, 0x00, 0x3C, 0x03, 0x7A, 0x7A, 0x34, 0x3C])
ON_BATTERY = bytes([0x01, 0x01, 0x64, 0x06, 0x00, 0x78, 0x22, 0x3C])
RECHARGING = bytes([0x01, 0x00, 0x1F, 0x09, 0x7B, 0x7B, 0x34, 0x3C])


class TestDecode(unittest.TestCase):
    def test_decodes_the_captured_mains_frame(self):
        state = k.decode(MAINS_OK)

        self.assertTrue(state["on_mains"])
        self.assertFalse(state["on_battery"])
        self.assertEqual(state["status_raw"], 0)
        self.assertEqual(state["input_voltage"], 122)
        self.assertEqual(state["output_voltage"], 122)
        self.assertEqual(state["output_frequency"], 60)
        self.assertEqual(state["load_percent"], 3)
        self.assertEqual(state["battery_percent"], 60)
        self.assertTrue(state["battery_percent_valid"])
        self.assertEqual(state["raw"], "01 00 3c 03 7a 7a 34 3c")

    def test_decodes_the_captured_on_battery_frame(self):
        """The AC-loss run: status bit 0 set, mains voltage collapsed to 0."""
        state = k.decode(ON_BATTERY)

        self.assertTrue(state["on_battery"])
        self.assertFalse(state["on_mains"])
        self.assertEqual(state["status_raw"], 0x01)
        self.assertEqual(state["status_unknown_bits"], 0)
        self.assertEqual(state["input_voltage"], 0)
        # The inverter holds the output up — that is the whole point of a UPS.
        self.assertEqual(state["output_voltage"], 120)
        self.assertEqual(state["output_frequency"], 60)

    def test_battery_gauge_is_marked_invalid_while_inverting(self):
        """The gauge pins near 100 on battery, so it must not be trusted there."""
        state = k.decode(ON_BATTERY)
        self.assertEqual(state["battery_percent"], 100)
        self.assertFalse(state["battery_percent_valid"])

    def test_decodes_a_recharging_frame(self):
        """Post-restore: back on mains with a visibly depleted battery."""
        state = k.decode(RECHARGING)

        self.assertTrue(state["on_mains"])
        self.assertEqual(state["battery_percent"], 31)
        self.assertTrue(state["battery_percent_valid"])
        self.assertEqual(state["input_voltage"], 123)

    def test_no_non_zero_status_ever_reads_as_on_mains(self):
        """Fail safe: an unrecognised status must never report 'on mains'."""
        for status in range(1, 256):
            frame = bytes([0x01, status]) + MAINS_OK[2:]
            state = k.decode(frame)
            self.assertFalse(state["on_mains"], f"status 0x{status:02x}")
            self.assertEqual(state["status_raw"], status)
            self.assertFalse(
                state["battery_percent_valid"], f"status 0x{status:02x}"
            )

    def test_no_low_battery_field_is_invented(self):
        """The low-battery bit needs a deep-discharge run we have not done."""
        state = k.decode(MAINS_OK)
        self.assertNotIn("low_battery", state)

    def test_byte_six_stays_unnamed(self):
        """Byte 6 is noisy on battery and unexplained; do not label it."""
        self.assertEqual(k.decode(MAINS_OK)["unknown_byte6"], 52)

    def test_state_advertises_that_decoding_is_verified(self):
        self.assertTrue(k.decode(MAINS_OK)["decode_verified"])

    def test_unknown_status_bits_are_surfaced_not_swallowed(self):
        frame = bytes([0x01, 0x81]) + MAINS_OK[2:]
        state = k.decode(frame)
        self.assertTrue(state["on_battery"])
        self.assertFalse(state["on_mains"])
        self.assertEqual(state["status_unknown_bits"], 0x80)


class FakeUPS:
    """Stands in for KoblenzUPS with a scripted reply."""

    path = "/dev/hidraw-test"

    def __init__(self, frame):
        self._frame = frame

    def read_status(self):
        return self._frame


class TestReadStatusValidation(unittest.TestCase):
    """transact() is stubbed so we exercise read_status()'s frame checking."""

    def _ups_returning(self, frame):
        ups = k.KoblenzUPS.__new__(k.KoblenzUPS)
        ups.path = "/dev/hidraw-test"
        ups.transact = lambda opcode: frame
        return ups

    def test_accepts_a_well_formed_frame(self):
        self.assertEqual(self._ups_returning(MAINS_OK).read_status(), MAINS_OK)

    def test_rejects_an_echoed_output_report(self):
        """An unknown opcode is echoed back; that must not decode as status."""
        echo = bytes([0x51, 0x31, 0x0D, 0x00, 0x00, 0x7A, 0x34, 0x3C])
        with self.assertRaises(k.UPSError):
            self._ups_returning(echo).read_status()


class TestSample(unittest.TestCase):
    def test_sample_adds_timestamp_and_device(self):
        state = k.sample(FakeUPS(MAINS_OK))
        self.assertGreater(state["timestamp"], 0)
        self.assertEqual(state["device"], "/dev/hidraw-test")
        self.assertTrue(state["on_mains"])


class TestWriteState(unittest.TestCase):
    def test_writes_valid_json_and_leaves_no_temp_files(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "state.json")
            k.write_state(path, k.decode(MAINS_OK))

            with open(path) as handle:
                self.assertTrue(json.load(handle)["on_mains"])
            self.assertEqual(os.listdir(directory), ["state.json"])

    def test_overwrite_is_atomic_and_replaces_content(self):
        with tempfile.TemporaryDirectory() as directory:
            path = os.path.join(directory, "state.json")
            k.write_state(path, {"generation": 1})
            k.write_state(path, {"generation": 2})

            with open(path) as handle:
                self.assertEqual(json.load(handle)["generation"], 2)
            self.assertEqual(os.listdir(directory), ["state.json"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
