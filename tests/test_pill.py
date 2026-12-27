"""市售接口模板测试。除成功生成外，必须阻断换脚、强行缩放和旧覆铜误用。"""

import csv
import json
import tempfile
import unittest
from pathlib import Path

from minboard.__main__ import parser, run
from minboard.audit import audit, stream
from minboard.chips import Conflict
from minboard.pill.design import MINI, NAME, PROJECT_NAMES, build, port_map
from minboard.pill.native import export
from minboard.pill.template import verified_copper


class PillTests(unittest.TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.dest = self.root / "板子"

    def args(self):
        return parser().parse_args(
            [
                "--profile",
                "c8-plus",
                "--chip",
                "STM32F103C8T6",
                "--size",
                "52.81x20.78",
                "-o",
                str(self.dest),
            ]
        )

    def test_native_output_and_docs(self):
        result = run(self.args())
        self.assertEqual((result["profile"], result["routed"]), ("c8-plus", True))
        actual = audit(self.dest)
        self.assertEqual(
            [actual[key] for key in ("gpio", "numbered_pads", "connected_pins", "nc", "npth")],
            [37, 203, 201, 2, 2],
        )
        self.assertEqual(
            [
                actual[key]
                for key in (
                    "power_flags",
                    "ground_flags",
                    "segments",
                    "vias",
                    "filled_layers",
                )
            ],
            [54, 23, 408, 68, 2],
        )
        self.assertEqual((actual["parts"], actual["fitted"]), (44, 38))
        with (self.dest / "pin-map.csv").open(encoding="utf-8-sig") as f:
            ports = {r[0]: r[1:] for r in list(csv.reader(f))[1:]}
        self.assertEqual(len(ports), 37)
        html = (self.dest / "index.html").read_text(encoding="utf-8")
        for port in ports:
            self.assertIn(f'id="{port}"', html)
            self.assertIn(f'href="#{port}"', html)
        self.assertNotIn("@@", html)
        self.assertIn("PD01_REMAP", ports["PD0"][-1])
        self.assertEqual(ports["PB2"][:3], ["20", "P4", "1"])
        self.assertEqual(ports["PD1"][:3], ["6", "P4", "2"])
        self.assertEqual(ports["PD0"][:3], ["5", "P4", "3"])
        self.assertEqual(ports["PA13"][:3], ["34", "P3", "2"])
        self.assertEqual(ports["PA14"][:3], ["37", "P3", "3"])

    def test_pad_order_and_polarity(self):
        plan = build()
        p = {d["ref"]: d for d in plan["board"]["parts"]}

        def nets(ref):
            return [z["net"] for z in p[ref]["pads"]]

        self.assertEqual(nets("U1")[7:9], ["GND", "VDDA"])
        self.assertEqual(nets("U2"), ["GND", "+3V3", "+5V"])
        self.assertEqual(nets("D4"), ["+5V", "VBUS"])
        self.assertEqual(
            nets("J1")[:12],
            [
                "GND",
                "VBUS",
                "",
                "CC1",
                "PA11",
                "PA12",
                "PA11",
                "PA12",
                "CC2",
                "",
                "VBUS",
                "GND",
            ],
        )
        self.assertEqual(nets("R8"), ["CC1", "GND"])
        self.assertEqual(nets("R9"), ["CC2", "GND"])
        self.assertEqual(nets("R7"), ["PA12", "+3V3"])
        self.assertEqual(nets("P1")[:4], ["+5V", "GND", "+3V3", "NRST"])
        self.assertEqual(nets("P2")[-3:], ["+5V", "GND", "+3V3"])
        self.assertEqual(nets("P3"), ["+3V3", "PA13", "PA14", "GND"])
        self.assertEqual(p["P4"]["layer"], 2)
        p["P4"]["pads"][0]["net"] = "PD0"
        with self.assertRaises(Conflict):
            port_map(plan)

    def test_no_guessing_or_overwrite(self):
        for key, value in [
            ("size", "52x20"),
            ("chip", "STM32F103R8T6"),
            ("reference", self.root / "foreign.esch2"),
        ]:
            args = self.args()
            setattr(args, key, value)
            with self.assertRaises(Conflict) as error:
                run(args)
            self.assertEqual(error.exception.issue["code"], "PROFILE_CONSTRAINT")
            self.assertFalse(self.dest.exists())
        run(self.args())
        with self.assertRaises(Conflict) as error:
            run(self.args())
        self.assertEqual(error.exception.issue["code"], "OUTPUT_EXISTS")
        self.assertTrue(audit(self.dest)["ok"])

    def test_wire_labels_leave_symbols_and_ports_visible(self):
        """4.1.140 仅设置 valueVisible=False 仍会沿导线绘字，回归需检查两种颜色。"""
        run(self.args())
        path = self.dest / NAME / "sch/Main/MCU.esch2"
        (sheet,) = (page for kind, page in stream(path).values() if kind == "SCH_PAGE")
        labels = [a for a in sheet["ATTR"].values() if a["key"] == "NET"]
        self.assertEqual({a["parentId"] for a in labels}, sheet["WIRE"].keys())
        self.assertEqual(len(labels), 271)
        for a in labels:
            self.assertEqual((a["color"], a["fillColor"], a["valueVisible"]), ("none", "none", False))
            self.assertTrue(a["value"])
        names = [a for a in sheet["ATTR"].values() if a["key"] == "Name"]
        self.assertTrue({"GND", "VBUS", "+5V", "+3V3", "PA0", "PB2"} <= {a["value"] for a in names})
        self.assertTrue(all(a["valueVisible"] and a["color"] != "none" for a in names))
        self.assertEqual(audit(self.dest)["wire_net_labels"], "hidden")
        # 真正删掉或漏隐藏一个网名都应被检查器拦住。
        original = path.read_text(encoding="utf-8")
        for field in ("color", "fillColor"):
            changed = original.replace(f'"{field}":"none"', f'"{field}":null', 1)
            self.assertNotEqual(changed, original)
            path.write_text(changed, encoding="utf-8", newline="\n")
            with self.assertRaises(Conflict):
                audit(self.dest)

    def test_mini_retains_every_gpio_and_removes_unused_branches(self):
        """精简支路必须从双端同时删除；针序、防倒灌和必要的上下拉不能随之丢失。"""
        args = self.args()
        args.profile = MINI
        result = run(args)
        self.assertEqual(result["profile"], MINI)
        self.assertTrue(result["routed"])
        self.assertEqual(
            [result[k] for k in ("gpio", "parts", "fitted", "numbered_pads", "nc")], [37, 35, 34, 177, 2]
        )
        self.assertEqual(
            [result[k] for k in ("power_flags", "ground_flags", "segments", "vias")], [41, 18, 345, 64]
        )
        plan = build(MINI)
        nets = plan["board"]["nets"]
        parts = {p["ref"]: p for p in plan["board"]["parts"]}
        self.assertEqual(
            {p["ref"] for p in build()["board"]["parts"]} - parts.keys(),
            {"R1", "R2", "R4", "R10", "SW2", "D1", "SB1", "C13", "U3"},
        )
        self.assertEqual([p for p in parts if not parts[p]["fit"]], ["P4"])
        self.assertFalse({"KEY", "LED_B"}.intersection(nets))
        self.assertEqual(set(nets["VBUS"]), {"J1.2", "J1.11", "D4.2"})
        self.assertIn("D4.1", nets["+5V"])
        self.assertIn("U2.3", nets["+5V"])
        self.assertEqual(set(nets["PB2"]), {"U1.20", "P4.1", "R6.1"})
        self.assertIn("R6.2", nets["GND"])
        for gpio in ("PA0", "PA4", "PA5", "PA6", "PA7"):
            self.assertEqual(len(nets[gpio]), 2)

        def physical(p):
            return {(r["gpio"], r["mcu"], r["port"], r["number"]) for r in port_map(p)}

        self.assertEqual(physical(plan), physical(build()))
        index = (self.dest / "index.html").read_text(encoding="utf-8")
        self.assertIn("C8 MINI", index)
        self.assertFalse(any(token in index for token in ("@@", "KEY", "Flash", "SB1", "蓝灯")))
        (pcb,) = (
            data
            for kind, data in stream(self.dest / PROJECT_NAMES[MINI] / "pcb/Layout.epcb2").values()
            if kind == "PCB"
        )
        silk = {t["text"] for t in pcb["STRING"].values()}
        self.assertIn("C8 MINI", silk)
        self.assertFalse(silk.intersection({"FLASH", "SB1", "KEY", "PLUS"}))
        self.assertEqual(audit(self.dest)["wire_net_labels"], "hidden")

    def test_mini_cannot_borrow_plus_copper(self):
        for plan, other in ((build(MINI), build()), (build(), build(MINI))):
            with self.assertRaises(Conflict):
                export(self.dest, plan, verified_copper(other))
            self.assertFalse(self.dest.exists())
        args = self.args()
        args.profile = MINI
        args.size = "52.81x19"
        with self.assertRaises(Conflict):
            run(args)
        self.assertFalse(self.dest.exists())

    def test_reject_stale_copper(self):
        plan = build()
        copper = verified_copper(plan)
        plan["board"]["width_mm"] += 0.01
        with self.assertRaises(Conflict):
            verified_copper(plan)
        copper["vias"].pop()
        with self.assertRaises(Conflict):
            export(self.dest, build(), copper)
        self.assertFalse(self.dest.exists())

    def test_audit_detects_removed_signal_or_pour(self):
        run(self.args())
        pcb = self.dest / NAME / "pcb/Layout.epcb2"
        origin = pcb.read_text(encoding="utf-8")
        for target in ("LINE", "POURED", "VIA", "PAD_NET"):
            rows = origin.splitlines(keepends=True)
            i = next(i for i, r in enumerate(rows) if json.loads(r.partition("||")[0])["type"] == target)
            del rows[i]
            pcb.write_text("".join(rows), encoding="utf-8", newline="\n")
            with self.assertRaises(Conflict):
                audit(self.dest)
        pcb.write_text(origin, encoding="utf-8", newline="\n")
        self.assertTrue(audit(self.dest)["ok"])
