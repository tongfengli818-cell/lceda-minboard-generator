"""C8 Classic 的物理针序、跳帽方向、双面装配与原生工程防回归测试。"""

import tempfile
import unittest
from pathlib import Path

from minboard.__main__ import parser, run
from minboard.audit import audit, stream
from minboard.chips import Conflict
from minboard.pill.design import CLASSIC, CLASSIC_SIZE, PROJECT_NAMES, build, port_map
from minboard.pill.native import export
from minboard.pill.template import verified_copper


class ClassicTests(unittest.TestCase):
    def setUp(self):
        self.plan = build(CLASSIC)
        self.parts = {p["ref"]: p for p in self.plan["board"]["parts"]}
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.out = Path(tmp.name) / "经典小板"

    def args(self, size="53.34x22.86"):
        return parser().parse_args(
            ["--chip", "STM32F103C8T6", "--size", size, "--profile", CLASSIC, "-o", str(self.out)]
        )

    def nets(self, r, axis=None):
        pins = self.parts[r]["pads"]
        if axis:
            pins = sorted(pins, key=lambda p: p[axis])
        return [p["net"] for p in pins]

    def test_header_order_in_physical_space(self):
        # 用实际坐标独立核对照片方向，避免设计和验收共用被翻转的针序。
        upper = "GND GND +3V3 NRST PB11 PB10 PB1 PB0 PA7 PA6 PA5 PA4 PA3 PA2 PA1 PA0 PC15 PC14 PC13 VB"
        lower = "PB12 PB13 PB14 PB15 PA8 PA9 PA10 PA11 PA12 PA15 PB3 PB4 PB5 PB6 PB7 PB8 PB9 +5V GND +3V3"
        for ref, spec in (("P1", upper), ("P2", lower)):
            self.assertEqual(self.nets(ref, "x"), spec.split())
            for j, pad in enumerate(self.parts[ref]["pads"]):
                self.assertAlmostEqual(pad["x"], 50.8 - 2.54 * j)
                self.assertEqual(pad["drill"], 1)
        self.assertAlmostEqual(self.parts["P1"]["y"] - self.parts["P2"]["y"], 15.24)
        self.assertEqual(self.nets("P3", "y"), ["+3V3", "PA13", "PA14", "GND"])
        self.assertEqual(self.nets("P4", "x"), ["PB2", "PD1", "PD0"])
        self.assertEqual(self.parts["P4"]["layer"], 2)
        self.assertFalse(self.parts["P4"]["fit"])
        self.assertEqual(len({p["gpio"] for p in port_map(self.plan)}), 37)
        self.parts["P1"]["pads"][-1]["net"] = "+5V"
        with self.assertRaises(Conflict):
            port_map(self.plan)

    def test_jumper_geometry_and_shared_io(self):
        pins = self.parts["JP1"]["pads"]
        rows = sorted({p["y"] for p in pins}, reverse=True)
        self.assertEqual(len(rows), 2)
        for y, signal in zip(rows, ("BOOT0", "B1_SEL"), strict=True):
            row = sorted([p for p in pins if p["y"] == y], key=lambda p: p["x"])
            self.assertEqual([p["net"] for p in row], ["GND", signal, "+3V3"])
            self.assertAlmostEqual(row[1]["x"] - row[0]["x"], 2.54)
        self.assertEqual(self.nets("R6"), ["B1_SEL", "PB2"])
        self.assertEqual(self.nets("R3"), ["BOOT0", "GND"])
        self.assertEqual(self.nets("R1"), ["+3V3", "LED_B"])
        self.assertEqual(self.nets("D1"), ["PC13", "LED_B"])
        self.assertEqual(self.nets("SW1"), ["NRST", "NRST", "GND", "GND"])
        self.assertFalse(set(self.parts) & {"SW2", "SW3", "U3", "SB1"})

    def test_both_usb_orientations_and_ldo(self):
        self.assertEqual(
            self.nets("J1")[:12],
            ["GND", "VBUS", "", "CC1", "PA11", "PA12", "PA11", "PA12", "CC2", "", "VBUS", "GND"],
        )
        for pin in self.parts["J1"]["pads"][12:16]:
            self.assertGreater(pin["slot"], 0)
            self.assertEqual(pin["net"], "GND")
        for r, cc in [("R8", "CC1"), ("R9", "CC2")]:
            self.assertEqual(self.nets(r), [cc, "GND"])
            self.assertEqual(self.parts[r]["value"], "5.1k")
        self.assertEqual(self.nets("D4"), ["+5V", "VBUS"])
        self.assertEqual(self.nets("R7"), ["PA12", "+3V3"])
        self.assertEqual(self.parts["R7"]["value"], "1.5k")
        self.assertEqual(self.nets("U2"), ["+5V", "GND", "+5V", "", "+3V3"])
        self.assertEqual(self.parts["U2"]["layer"], 2)

    def test_crystals_and_direct_routes(self):
        self.assertEqual(self.parts["X1"]["package"], "X3225-YSX321SL")
        self.assertEqual({(p["w"], p["h"]) for p in self.parts["X1"]["pads"]}, {(1.4, 1.2)})
        self.assertEqual({(p["w"], p["h"]) for p in self.parts["X2"]["pads"]}, {(1.0, 1.8)})
        self.assertEqual(self.parts["X2"]["package"], "X3215-FC135")
        self.assertEqual(self.nets("X1"), ["PD0", "GND", "PD1", "GND"])
        self.assertEqual(self.nets("X2"), ["PC14", "PC15"])
        cu = verified_copper(self.plan)
        for x, pin, cap in (("X1", 1, "C3"), ("X1", 3, "C5"), ("X2", 1, "C4"), ("X2", 2, "C6")):
            pad = self.parts[x]["pads"][pin - 1]
            net = pad["net"]
            self.assertEqual(self.nets(cap), [net, "GND"])
            self.assertEqual(self.parts[cap]["layer"], 2)
            self.assertEqual(self.parts[cap]["value"], "16p" if x == "X1" else "6p")
            mcu = next(p for p in self.parts["U1"]["pads"] if p["net"] == net)
            direct = [path for name, layer, _, path in cu["tracks"] if layer == 1 and name == net]
            self.assertTrue(
                any(p[0] == [mcu["x"], mcu["y"]] and p[-1] == [pad["x"], pad["y"]] for p in direct)
            )
        for n in ("PB12", "PB13", "PB14", "PB15"):
            routes = [(layer, len(path)) for net, layer, _, path in cu["tracks"] if net == n]
            self.assertEqual(routes, [(1, 4)])
            self.assertFalse(any(v[0] == n for v in cu["vias"]))

    def test_native_profile_and_pin_guide(self):
        outcome = run(self.args())
        self.assertEqual(tuple(outcome["size_mm"]), CLASSIC_SIZE)
        stats = audit(self.out)
        self.assertEqual(
            [stats[k] for k in ("parts", "numbered_pads", "connected_pins", "nc", "npth", "gpio")],
            [37, 185, 182, 3, 2, 37],
        )
        self.assertEqual(stats["wire_net_labels"], "hidden")
        self.assertEqual((stats["power_flags"], stats["ground_flags"]), (40, 17))
        html = (self.out / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("@@", html)
        self.assertNotIn("按住 BOOT", html)
        self.assertNotIn("SB1", html)
        self.assertIn("<small>20</small>GND", html)
        self.assertIn("<small>01</small>VB", html)
        self.assertIn("53.34 × 22.86", html)
        self.assertIn("3–5", html)
        docs = stream(self.out / PROJECT_NAMES[CLASSIC] / "pcb/Layout.epcb2")
        zones = [
            r
            for kind, data in docs.values()
            if kind == "FOOTPRINT"
            for r in data.get("REGION", {}).values()
        ]
        self.assertEqual(len(zones), 1)
        self.assertEqual(zones[0]["regionType"], "PROHIBIT")
        self.assertEqual(set(zones[0]["prohibitType"]), {"COPPER", "TRACK", "VIA", "FILL"})

    def test_wrong_board_or_stale_copper_fails(self):
        with self.assertRaises(Conflict):
            run(self.args("52.81x20.78"))
        self.assertFalse(self.out.exists())
        with self.assertRaises(Conflict):
            export(self.out, self.plan, verified_copper(build()))
        self.parts["X2"]["x"] += 0.01
        with self.assertRaises(Conflict):
            verified_copper(self.plan)
