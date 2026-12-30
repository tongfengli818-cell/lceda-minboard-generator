"""默认核心板布线路径、输入边界和原生失败时的输出保护。"""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from minboard.__main__ import parser, run, write_plan
from minboard.audit import audit
from minboard.chips import C8, R8, Conflict
from minboard.eprj import export
from minboard.layout import layout
from minboard.migrate import example, migrate
from minboard.routing import arrange, check_fill, copper


def core(cpu, width):
    plan = migrate(example(cpu), cpu)
    plan.update(schema=3, board=layout(plan, (float(width), 40.0)))
    return plan


class RouteTests(unittest.TestCase):
    def test_paths_follow_each_package(self):
        for cpu, width in ((C8, 25), (R8, 30)):
            plan = core(cpu, width)
            original = json.dumps(plan["board"]["nets"])
            arrange(plan)
            b = plan["board"]
            self.assertEqual(json.dumps(b["nets"]), original)
            traces = copper(plan)
            self.assertEqual({net for net, layer, _, _ in traces["tracks"] if layer == 2},
                             {"UART_TX", "UART_RX"})
            self.assertEqual(sum(net != "GND" for net, *_ in traces["vias"]), 4)
            for part in b["parts"]:
                for p in part["pads"]:
                    if p["net"] and p["net"] != "GND":
                        self.assertTrue(any(net == p["net"] and (p["x"], p["y"]) in path
                                            for net, _, _, path in traces["tracks"]))

    def test_reject_size_and_reassigned_io(self):
        plan = core(C8, 25)
        plan["pins"][29]["net"] = "ALT"
        for candidate in (plan, core(C8, 26), core(R8, 31)):
            with self.assertRaises(Conflict) as exc:
                arrange(candidate)
            self.assertEqual(exc.exception.issue["code"], "ROUTE_SCOPE")

    def test_no_copper_from_unverified_fill(self):
        for bad in ({}, {"1": [], "2": []}, {"1": [[[1, 2, "L", 3, 4]]]}):
            with self.assertRaises(Conflict):
                check_fill(bad)

    def test_detect_missing_segment(self):
        # 这里只使用虚构矩形检查复算逻辑，不作为原生实铜或 DRC 证据。
        with TemporaryDirectory() as temp:
            folder = Path(temp)
            plan = core(C8, 25)
            arrange(plan)
            plan["filled"] = {k: [[["R", 1, 2, 3, 4]]] for k in ("1", "2")}
            write_plan(folder, example(C8), plan)
            pcb = export(folder, plan).parent / "pcb/Layout.epcb2"
            audit(folder)
            rows = pcb.read_bytes().splitlines(True)
            rows.remove(next(row for row in rows if b'"type":"LINE"' in row))
            pcb.write_bytes(b"".join(rows))
            with self.assertRaises(Conflict):
                audit(folder)

    @patch("minboard.readback.inspect_copy")
    def test_failed_drc_does_not_publish(self, inspect):
        inspect.return_value = {"after": {"state": "failed", "count": 1, "rats": 0}}
        with TemporaryDirectory() as temp:
            dest = Path(temp) / "board"
            args = parser().parse_args(["--route", "--chip", C8.name, "--size", "25x40", "-o", str(dest)])
            with self.assertRaises(Conflict) as exc:
                run(args)
            self.assertEqual(exc.exception.issue["code"], "ROUTE_DRC")
            self.assertFalse(dest.exists())
