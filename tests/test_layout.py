"""量测摆位结果，按封装图的顶视方向检查四个角和外围接线。"""

from itertools import combinations
import unittest

from minboard.chips import C8, R8, Conflict
from minboard.layout import dimensions, layout
from minboard.migrate import example, migrate

# 坐标相对于封装中心。各边首末编号按 ST DS5319 图 52、56 手工取值。
CORNERS = {
    C8: {1: (-4.25, 2.75), 12: (-4.25, -2.75), 13: (-2.75, -4.25),
         24: (2.75, -4.25), 25: (4.25, -2.75), 36: (4.25, 2.75),
         37: (2.75, 4.25), 48: (-2.75, 4.25)},
    R8: {1: (-5.75, 3.75), 16: (-5.75, -3.75), 17: (-3.75, -5.75),
         32: (3.75, -5.75), 33: (5.75, -3.75), 48: (5.75, 3.75),
         49: (3.75, 5.75), 64: (-3.75, 5.75)},
}


class LayoutTests(unittest.TestCase):
    def test_footprint_orientation_and_clearance(self):
        for chip in (C8, R8):
            for size in ((25, 40), (28.013, 33.002), (40, 30)):
                with self.subTest(chip=chip.name, size=size):
                    board = layout(migrate(example(R8), chip), size)
                    u = board["parts"][0]
                    for n, (x, y) in CORNERS[chip].items():
                        p = u["pads"][n - 1]
                        self.assertAlmostEqual(p["x"] - size[0] / 2, x)
                        self.assertAlmostEqual(p["y"] - size[1] / 2, y)
                    for obj in board["parts"]:
                        for a, w, limit in (("x", "w", size[0]), ("y", "h", size[1])):
                            self.assertGreaterEqual(obj[a] - obj[w] / 2, 0.5 - 1e-7)
                            self.assertLessEqual(obj[a] + obj[w] / 2, limit - 0.5 + 1e-7)
                            for p in obj["pads"]:
                                reach = abs(p[a] - obj[a]) + p[w] / 2
                                self.assertLessEqual(reach, obj[w] / 2 + 1e-7)
                    for a, b in combinations(board["parts"], 2):
                        dx = abs(a["x"] - b["x"]) - (a["w"] + b["w"]) / 2
                        dy = abs(a["y"] - b["y"]) - (a["h"] + b["h"]) / 2
                        self.assertGreaterEqual(max(dx, dy), 0.35 - 1e-7)

    def test_core_pin_groups_and_bom(self):
        for origin, target in [(C8, R8), (R8, C8)]:
            board = layout(migrate(example(origin), target), (25, 40))
            parts = {p["ref"]: p for p in board["parts"]}
            self.assertEqual(board["added"], ["C4"] if target == R8 else [])
            self.assertEqual(board["removed"], ["C4"] if target == C8 else [])
            self.assertEqual(len(parts), 15 if target == R8 else 14)
            self.assertEqual(parts["C5"]["anchor"], "VDD_3")
            self.assertEqual(parts["C5"]["value"], "4.7uF")
            self.assertEqual(parts["C6"]["value"], "10nF")
            self.assertEqual(parts["C7"]["value"], "1uF")
            self.assertEqual([p["net"] for p in parts["J2"]["pads"]],
                             ["VCC3V3", "SWDIO", "GND", "SWCLK", "NRST"])
            self.assertEqual([p["net"] for p in parts["J3"]["pads"]],
                             ["UART_TX", "UART_RX", "GND"])
            m = board["nets"]
            self.assertEqual(set(m["NRST"]), {"U1.7", "J2.5", "C9.1"})
            self.assertEqual(set(m["BOOT0"]), {f"U1.{44 if target == C8 else 60}", "R1.1"})
            self.assertEqual(set(m["BOOT1"]), {f"U1.{20 if target == C8 else 28}", "R2.1"})
            self.assertEqual(set(m["SWCLK"]), {f"U1.{37 if target == C8 else 49}", "J2.4"})
            self.assertEqual(set(m["SWDIO"]), {f"U1.{34 if target == C8 else 46}", "J2.2"})
            for obj in parts.values():
                if obj["ref"][0] in "CR":
                    self.assertEqual(obj["pads"][1]["net"], "GND")
                    if obj["ref"][0] == "C" and obj["ref"] != "C9":
                        self.assertEqual(obj["pads"][0]["net"], "VCC3V3")
            self.assertFalse(board["routed"])

    def test_small_or_invalid(self):
        for bad in ("25", "25x0", "-2x15", "nanx40", "2.00001x80", "2in", "300x10"):
            with self.assertRaises(Conflict):
                dimensions(bad)
        self.assertEqual(dimensions("25.2×36"), (25.2, 36))
        with self.assertRaises(Conflict) as err:
            layout(migrate(example(R8), C8), (12, 12))
        self.assertEqual(err.exception.issue["code"], "FIXED_OVERLAP")
        self.assertEqual(err.exception.issue["ref"], "J1")
        self.assertEqual(err.exception.issue["other"], "U1")

    def test_reference_order_and_resized_board(self):
        ref = example(R8)
        ref["connections"].reverse()
        board = layout(migrate(ref, C8), (30, 36))
        j3 = next(p for p in board["parts"] if p["ref"] == "J3")
        self.assertEqual(j3["pads"][0]["net"], "UART_RX")
        self.assertEqual(j3["y"], 33.73)
        self.assertEqual(j3["x"], 15)
