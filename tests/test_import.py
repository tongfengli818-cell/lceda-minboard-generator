"""用独立拷出的 .esch2 验证真实文件读取，不能借用上一次生成的 JSON。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from minboard.__main__ import parser, run
from minboard.chips import C8, R8, Conflict
from minboard.importer import reference
from minboard.migrate import example, migrate
from .test_audit import mutate
from .test_migrate import EXAMPLES


class SheetImportTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)

    def generate(self, source, name="原图"):
        path = self.folder / name
        result = run(parser().parse_args(["--chip", R8.name, "--size", "30x40", "-o", str(path),
                                          "--reference", str(source)]))
        index = path / result["project"]
        page = self.folder / (name + ".esch2")
        page.write_bytes((index.parent / "sch/Main/MCU.esch2").read_bytes())
        return index, page

    def test_native_source_standalone(self):
        index, page = self.generate(EXAMPLES / "r8-uart.json")
        original = page.read_bytes()
        expected = migrate(example(R8), C8)
        for source, kind in ((index, "eprj3"), (page, "esch2")):
            data, fmt = reference(source, C8)
            self.assertEqual(fmt, kind)
            self.assertEqual(migrate(data, C8), expected)
        self.assertEqual(page.read_bytes(), original)

    def test_four_inputs_same_design_and_round_trip(self):
        """工程只编码目标设计。迁移历史必须可查，但不得污染工程内文档 ID。"""
        source = EXAMPLES / "r8-uart.json"
        index, page = self.generate(source)

        def build(name, model, size, ref=None):
            folder = self.folder / name
            args = ["--chip", model, "--size", size, "-o", str(folder)]
            if ref:
                args.extend(["--reference", str(ref)])
            generated = run(parser().parse_args(args))
            return folder / generated["project"]

        def native(entry):
            root = entry.parent
            return {p.relative_to(root): p.read_bytes() for p in root.rglob("*") if p.is_file()}

        initial = native(index)
        entries = [build(str(i), C8.name, "25x40", obj)
                   for i, obj in enumerate([None, source, page, index])]
        for item in entries[1:]:
            self.assertEqual(native(entries[0]), native(item))
        self.assertNotEqual((entries[0].parents[1] / "plan.json").read_bytes(),
                            (entries[1].parents[1] / "plan.json").read_bytes())
        reverse = build("还原", R8.name, "30x40", entries[2])
        self.assertEqual(initial, native(reverse))
        self.assertEqual(initial, native(index))

    def test_no_loss_of_io_order_or_custom_names(self):
        data = example(R8)
        data["connections"].reverse()
        for row in data["connections"]:
            if row[1] == "PA9":
                row[2] = "CUSTOM_TX"
        file = self.folder / "changed.json"
        file.write_text(json.dumps(data), encoding="utf-8")
        _, page = self.generate(file)
        plan = migrate(reference(page, C8)[0], C8)
        self.assertEqual(plan["io"], ["UART_RX", "CUSTOM_TX"])
        self.assertEqual(plan["pins"][29]["net"], "CUSTOM_TX")

    def test_no_general_io(self):
        data = example(R8)
        data["connections"] = [r for r in data["connections"] if r[0] not in (42, 43)]
        data["unused"].extend([42, 43])
        file = self.folder / "minimal.json"
        file.write_text(json.dumps(data), encoding="utf-8")
        _, page = self.generate(file)
        self.assertEqual(migrate(reference(page, C8)[0], C8)["io"], [])

    def test_pc0_failure_through_schematic(self):
        index, page = self.generate(EXAMPLES / "r8-require-pc0.json")
        for source in (index, page):
            with self.assertRaises(Conflict) as issue:
                migrate(reference(source, C8)[0], C8)
            self.assertEqual(issue.exception.issue["code"], "SIGNAL_UNAVAILABLE")
            self.assertEqual(issue.exception.issue["missing"][0]["same_number_on_target"], "VSSA")

    def test_unknown_peripheral_and_wrong_value(self):
        _, page = self.generate(EXAMPLES / "r8-uart.json")
        original = page.read_bytes()
        mutate(page, "ATTR", lambda p: p["key"] == "Designator" and p["value"] == "C5",
               lambda p: p.update(value="L1"))
        with self.assertRaisesRegex(Conflict, "未知或重复位号"):
            reference(page, C8)
        page.write_bytes(original)
        mutate(page, "ATTR", lambda p: p["key"] == "Value" and p["value"] == "4.7uF",
               lambda p: p.update(value="470pF"))
        with self.assertRaises(Conflict):
            reference(page, C8)

    def test_no_silent_fallback(self):
        for name in ("missing.esch2", "wrong.eprj3", "unknown.txt"):
            with self.assertRaises(Conflict):
                reference(self.folder / name, C8)
        index, _ = self.generate(EXAMPLES / "r8-uart.json")
        data = json.loads(index.read_bytes())
        data["profile"]["sheets"]["extra"] = {}
        index.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(Conflict, "参考图页"):
            reference(index, C8)
