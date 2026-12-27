"""对照实物针序，检查丝印候选的边界、避让和空间不足时的行为。"""

from itertools import combinations
import unittest

from minboard.chips import C8, R8
from minboard.layout import layout
from minboard.migrate import example, migrate
from minboard.silk import legends, silk


class SilkTests(unittest.TestCase):
    def test_labels_and_no_overlap(self):
        for cpu, w in ((C8, 25), (R8, 30)):
            board = layout(migrate(example(cpu), cpu), (w, 40))
            labels, notes = silk(board)
            self.assertEqual([m.text for m in notes], ["3V3", "GND", "3V3", "DIO", "GND", "CLK",
                                                        "RST", "TX", "RX", "GND", cpu.name])
            self.assertLess(notes[0].x, notes[1].x)
            self.assertGreater(notes[2].y, notes[6].y)
            self.assertLess(notes[7].x, notes[8].x)
            self.assertIn("J2", labels)
            marks = [m.bounds() for m in [*labels.values(), *notes] if m.text != "U1"]
            for x, y, width, height in marks:
                self.assertGreaterEqual(min(x, w - x) - width / 2, 0.30)
                self.assertGreaterEqual(min(y, 40 - y) - height / 2, 0.30)
                for obj in board["parts"]:
                    self.assertTrue(abs(x - obj["x"]) >= (width + obj["w"]) / 2 + 0.18 or
                                    abs(y - obj["y"]) >= (height + obj["h"]) / 2 + 0.18)
            for (x, y, a, b), (xx, yy, c, d) in combinations(marks, 2):
                self.assertTrue(abs(x - xx) >= (a + c) / 2 + 0.18 or abs(y - yy) >= (b + d) / 2 + 0.18)

    def test_never_truncate_or_duplicate_net_name(self):
        for name in ("TX", "CUSTOM_LONG"):
            data = example(C8)
            for row in data["connections"]:
                if row[1] == "PA10":
                    row[2] = name
            b = layout(migrate(data, C8), (25, 40))
            self.assertEqual(legends(next(p for p in b["parts"] if p["ref"] == "J3")), [])
