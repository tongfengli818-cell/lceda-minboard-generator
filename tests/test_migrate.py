"""与手工记录的两款芯片关键脚位、全部网络及边界条件对照。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from minboard.chips import C8, R8, Conflict, chip
from minboard.migrate import example, migrate, read_reference

EXAMPLES = Path(__file__).resolve().parents[1] / "examples"

# 按数据手册的封装图独立汇总目标网表。表外的脚在此案例应全部悬空。
C8_NETS = {
    "VCC3V3": {1, 9, 24, 36, 48}, "GND": {8, 23, 35, 47},
    "SWDIO": {34}, "SWCLK": {37}, "NRST": {7}, "BOOT0": {44},
    "BOOT1": {20}, "UART_TX": {30}, "UART_RX": {31},
}
R8_NETS = {
    "VCC3V3": {1, 13, 19, 32, 48, 64}, "GND": {12, 18, 31, 47, 63},
    "SWDIO": {46}, "SWCLK": {49}, "NRST": {7}, "BOOT0": {60},
    "BOOT1": {28}, "UART_TX": {42}, "UART_RX": {43},
}


def expected_map(groups):
    """把人工表反转为脚号 → 网络，用于全量核对。"""
    return {n: net for net, pins in groups.items() for n in pins}


class MigrationTests(unittest.TestCase):
    def setUp(self):
        self.ref = read_reference(EXAMPLES / "r8-uart.json")

    def assert_conflict(self, code, data):
        with self.assertRaises(Conflict) as error:
            migrate(data, C8)
        self.assertEqual(error.exception.issue["code"], code)
        return error.exception.issue

    def test_all_pads_in_both_directions(self):
        for source in (self.ref, example(C8)):
            for target, count, groups in ((C8, 48, C8_NETS), (R8, 64, R8_NETS)):
                with self.subTest(source=source["chip"], target=target.name):
                    result = migrate(source, target)
                    self.assertEqual(len(result["pins"]), count)
                    self.assertEqual(len(set(target.pins)), count)
                    for i, row in enumerate(result["pins"], 1):
                        self.assertEqual(row["pad"], i)
                        self.assertEqual(row["net"], expected_map(groups).get(i))
                    reverse = {r["signal"]: r for r in result["changes"]}
                    if source is self.ref and target == C8:
                        self.assertEqual(reverse["VDD_4"]["change"], "removed_supply")
                        self.assertEqual(reverse["VSSA"]["to"], 8)
                        self.assertEqual(reverse["PB1"]["to"], 19)
                    if source["chip"] == C8.name and target == R8:
                        self.assertEqual(reverse["VSS_4"]["change"], "added_supply")

    def test_unique_missing_input(self):
        data = read_reference(EXAMPLES / "r8-require-pc0.json")
        issue = self.assert_conflict("SIGNAL_UNAVAILABLE", data)
        self.assertEqual(issue["missing"], [{"signal": "PC0", "net": "ADC_IN10",
                                             "source_pad": 8, "same_number_on_target": "VSSA"}])
        self.assertEqual(migrate(data, R8)["pins"][7]["net"], "ADC_IN10")

    def test_all_missing_signals_reported(self):
        for n, label in [(8, "PC0"), (54, "PD2")]:
            self.ref["connections"].append([n, label, "IN_" + label])
            self.ref["unused"].remove(n)
        issue = self.assert_conflict("SIGNAL_UNAVAILABLE", self.ref)
        self.assertEqual([e["source_pad"] for e in issue["missing"]], [8, 54])
        self.assertIsNone(issue["missing"][1]["same_number_on_target"])

    def test_bad_pin_and_mandatory_connection(self):
        self.ref["connections"][0][1] = "VDD_1"
        self.assert_conflict("PIN_MISMATCH", self.ref)
        self.ref["connections"][0] = [1, "VBAT", "GND"]
        self.assert_conflict("CORE_MISMATCH", self.ref)
        self.ref["connections"].pop(0)
        self.ref["unused"].append(1)
        self.assert_conflict("CORE_OPEN", self.ref)

    def test_ambiguity(self):
        for pad in [True, -1, 0, 65, "5", None, 1.5]:
            with self.subTest(pad=pad):
                self.assert_conflict("INVALID_PAD", {**self.ref, "unused": [pad]})
        self.assert_conflict("DUPLICATE_PAD", {**self.ref, "unused": [1]})
        self.assert_conflict("UNACCOUNTED_PADS", {**self.ref, "unused": []})
        self.assert_conflict("REFERENCE_SCHEMA", {**self.ref, "inferred": True})
        with self.assertRaises(Conflict):
            chip("STM32F103")

    def test_protected_and_custom_nets(self):
        row = self.ref["connections"][9]
        for invalid, code in [("GND", "NET_COLLISION"), ("UART_RX", "NET_COLLISION"),
                              ("5V+", "NET_NAME"), ("<b>", "NET_NAME")]:
            row[2] = invalid
            self.assert_conflict(code, self.ref)
        row[2] = "PROBE_TX"
        self.assertEqual(migrate(self.ref, C8)["pins"][29]["net"], "PROBE_TX")
        self.ref["connections"].append([5, "OSC_IN", "XTAL"])
        self.assert_conflict("RESERVED_PIN", self.ref)

    def test_duplicate_key_in_file(self):
        with TemporaryDirectory() as temp:
            f = Path(temp) / "参考.json"
            f.write_text('{"unused": [], "unused": [1]}', encoding="utf-8")
            with self.assertRaises(Conflict) as err:
                read_reference(f)
            self.assertEqual(err.exception.issue["code"], "DUPLICATE_KEY")

    def test_repeatable_and_read_only(self):
        saved = json.dumps(self.ref)
        self.assertEqual(migrate(self.ref, C8), migrate(self.ref, C8))
        self.assertEqual(json.dumps(self.ref), saved)
