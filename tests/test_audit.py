"""在局部副本中故意破坏结构合法的文件，确认静态检查可以指出真实差异。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from minboard.__main__ import parser, run
from minboard.audit import audit
from minboard.chips import C8, R8, Conflict


def mutate(file, kind, predicate, change):
    """按记录语义改一处，保留正确的记录分隔符与 JSON 结构。"""
    records = file.read_text(encoding="utf-8").splitlines()
    for idx, line in enumerate(records):
        head, raw = line.split("||", 1)
        header, value = json.loads(head), json.loads(raw[:-1])
        if header["type"] == kind and predicate(value):
            change(value)
            records[idx] = head + "||" + json.dumps(value, ensure_ascii=False, separators=(",", ":")) + "|"
            file.write_text("\n".join(records) + "\n", encoding="utf-8", newline="\n")
            return
    raise AssertionError(f"没有找到要变更的 {kind}")


class ReadbackTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name) / "工程核验"
        response = run(parser().parse_args(["--chip", C8.name, "--size", "25x40", "-o", str(self.folder)]))
        self.index = self.folder / response["project"]
        self.pcb = self.index.parent / "pcb/Layout.epcb2"
        self.sch = self.index.parent / "sch/Main/MCU.esch2"

    def rejected(self, msg):
        with self.assertRaisesRegex(Conflict, msg):
            audit(self.folder)

    def test_coverage_and_other_direction(self):
        self.assertEqual(audit(self.folder), {"ok": True, "parts": 14, "physical_pads": 78,
                         "net_assigned": 46, "open": 32, "nets": 9, "index_links": True,
                         "hidden_designators": ["C6"]})
        other = self.folder.parent / "R8"
        run(parser().parse_args(["--reference", str(self.folder / "reference.json"), "--chip", R8.name,
                                 "--size", "26x36", "-o", str(other)]))
        self.assertEqual(audit(other)["physical_pads"], 96)
        self.assertEqual(audit(other)["net_assigned"], 50)
        self.assertEqual(audit(other)["open"], 46)

    def test_wrong_swd_pin(self):
        mutate(self.pcb, "PAD_NET", lambda p: p["padNet"] == "SWDIO",
               lambda p: p.update(padNet="SWCLK"))
        self.rejected("U1.34")

    def test_moved_wire_endpoint(self):
        mutate(self.sch, "LINE", lambda p: True, lambda p: p.update(startX=p["startX"] + 5))
        self.rejected("没有接到任何引脚")

    def test_broken_net_label(self):
        mutate(self.sch, "ATTR", lambda p: p["key"] == "NET" and p["value"] == "NRST",
               lambda p: p.update(value="GND"))
        self.rejected("U1.7")

    def test_reversed_part(self):
        mutate(self.pcb, "COMPONENT", lambda p: p["angle"] == 270, lambda p: p.update(angle=90))
        self.rejected("J2")

    def test_missing_parent(self):
        mutate(self.pcb, "META", lambda p: "board" in p, lambda p: p.update(board="0000000000000000"))
        self.rejected("上级文档")

    def test_library_difference(self):
        mutate(self.sch, "PAD", lambda p: True, lambda p: p.update(centerX=p["centerX"] + 1))
        self.rejected("内嵌器件库不一致")

    def test_same_corruption_in_both_libraries(self):
        for file in (self.sch, self.pcb):
            mutate(file, "PAD", lambda p: True, lambda p: p.update(centerX=p["centerX"] + 1))
        self.rejected("U1.1 焊盘位置")

    def test_changed_board_width(self):
        mutate(self.pcb, "POLY", lambda p: p.get("polyType") == "BOARD_OUTLINE",
               lambda p: p["path"].__setitem__(3, 1000))
        self.rejected("板框尺寸")

    def test_changed_plan_is_not_oracle(self):
        file = self.folder / "plan.json"
        data = json.loads(file.read_text(encoding="utf-8"))
        data["board"]["parts"][0]["pads"][0]["net"] = "GND"
        file.write_text(json.dumps(data), encoding="utf-8")
        self.rejected("复算不符")
