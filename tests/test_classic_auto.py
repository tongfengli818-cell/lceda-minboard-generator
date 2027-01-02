"""可调 Classic 的常规回归。真实 CLI 寻路测试离线运行，原生客户端另在验收流程重开。"""

import copy
import json
import shutil
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from minboard.__main__ import parser, run
from minboard.chips import C8, R8, Conflict
from minboard.pill.autoroute import Fanout, paths, solve
from minboard.pill.design import AUTO, CLASSIC, project_name
from minboard.pill.design import build as original
from minboard.pill.flex import NOMINAL, build, ports
from minboard.pill.guide import guide

try:
    import shapely

    GEOMETRY = int(shapely.__version__.split(".")[0]) >= 2
except ImportError:
    GEOMETRY = False


def refs(plan):
    return {p["ref"]: p for p in plan["board"]["parts"]}


class ClassicAutoTests(unittest.TestCase):
    def test_market_board_port_coverage_and_reserved_pins(self):
        """表中只统计确实能接触的 GPIO。P1/P2、SWD、背面焊点不重复。"""
        for chip, count, pins, power in [(C8, 37, 20, 3), (R8, 51, 28, 4)]:
            with self.subTest(chip=chip.name):
                plan = build(chip, NOMINAL[chip.name])
                parts = refs(plan)
                self.assertEqual(plan["profile"], AUTO)
                self.assertEqual(len(parts["P1"]["pads"]), pins)
                self.assertEqual(len(parts["P2"]["pads"]), pins)
                self.assertEqual(len(parts["U1"]["pads"]), len(chip.pins))
                self.assertEqual(sum(p["net"] == "+3V3" for p in parts["U1"]["pads"]), power)
                self.assertEqual(sum(p["net"] == "GND" for p in parts["U1"]["pads"]), power + 1)
                self.assertEqual([q["net"] for q in parts["P3"]["pads"]], ["+3V3", "PA13", "PA14", "GND"])
                self.assertEqual([q["net"] for q in parts["P4"]["pads"]], ["PB2", "PD1", "PD0"])
                self.assertFalse(parts["P4"]["fit"])
                self.assertEqual(parts["P4"]["layer"], 2)
                rows = ports(plan)
                self.assertEqual(len(rows), count)
                self.assertEqual(len({r["mcu"] for r in rows}), count)
                self.assertEqual(len({(r["port"], r["number"]) for r in rows}), count)
                mapped = {r["gpio"]: r for r in rows}
                self.assertIn("USB", mapped["PA12"]["note"])
                self.assertIn("SWD", mapped["PA13"]["note"])
                self.assertIn("HSE", mapped["PD0"]["note"])
                self.assertIn("LSE", mapped["PC14"]["note"])
                self.assertEqual(mapped["PA13"]["mcu"], 34 if chip == C8 else 46)
                self.assertEqual(mapped["PA14"]["mcu"], 37 if chip == C8 else 49)
                if chip == R8:
                    self.assertEqual(mapped["PC0"]["mcu"], 8)
                    self.assertEqual(mapped["PD2"]["mcu"], 54)
                    self.assertEqual(parts["C16"]["value"], "100n")
                else:
                    self.assertNotIn("PC0", mapped)
                    self.assertNotIn("C16", parts)

    def test_c8_uses_r02_circuit_and_connectors(self):
        fixed = original(CLASSIC)
        fresh = build(C8, NOMINAL[C8.name])
        self.assertEqual(fresh["board"]["nets"], fixed["board"]["nets"])
        for ref in ("P1", "P2", "P3", "P4", "J1", "JP1", "U1", "X1", "X2"):
            self.assertEqual(
                {k: v for k, v in refs(fresh)[ref].items() if k != "symbol_pitch"}, refs(fixed)[ref]
            )

    def test_detect_altered_or_partial_native_rules(self):
        """给核对器注入更宽松的间距、局部例外及同名重复网络，重铺前后一起改也须拒绝。"""
        from minboard import readback

        baseline = json.loads(Path(readback.__file__).with_name("pill").joinpath("r02_rules.json").read_bytes())
        plan = build(R8, NOMINAL[R8.name])
        good = {k: baseline[k] for k in ("configuration", "pairs", "regions")}
        good["nets"] = [dict(baseline["net"], name=net) for net in plan["board"]["nets"]]

        def check(initial, after):
            return readback.rule_evidence(plan, {"initialRules": initial, "finalRules": after})

        proof = check(good, good)
        self.assertEqual(proof["default_nets"], 65)
        self.assertEqual(
            proof["configuration_sha256"], "b67fdd91b33d2e9773a3b745903f8bdfa5831abffa4e8f287461ede60826cfa7"
        )
        changes = []
        for field in ("status", "content"):
            x = copy.deepcopy(good)
            table = x["configuration"]["config"]["Spacing"]["Safe Spacing"]["safeClearance"]["tables"]["1"]
            if field == "status":
                table["status"] = 0
            else:
                table["content"][0][0] = 0.10
            changes.append(x)
        for key in ("nets", "pairs", "regions", "duplicate"):
            x = copy.deepcopy(good)
            if key == "nets":
                x["nets"][0]["Track"] = "other"
            if key == "pairs":
                x["pairs"]["Safe Spacing"] = [{}]
            if key == "regions":
                x["regions"].append({})
            if key == "duplicate":
                x["nets"][1] = x["nets"][0]
            changes.append(x)
        for bad in [None, {}, *changes]:
            with self.assertRaises(Conflict):
                check(good, bad)
            with self.assertRaises(Conflict):
                check(bad, bad)

    def test_channel_fault_precedes_routing_retries(self):
        from minboard.pill.dynamic import check_channels

        p = build(R8, (80, 35.56))
        rows = [{"ref": ref, "channel": f"$1I{i}"} for i, ref in enumerate(refs(p), 1)]
        response = {"sch": copy.deepcopy(rows), "pcb": rows, "after": {"violations": []}}
        check_channels(p, response)
        target = next(row for row in response["sch"] if row["ref"] == "P2")
        target["channel"] = "$1a3"
        with self.assertRaises(Conflict) as err:
            check_channels(p, response)
        self.assertEqual(err.exception.issue["code"], "CLASSIC_NETLIST")
        self.assertEqual(err.exception.issue["channels"][0][0], "P2")
        response["sch"] = rows
        response["after"]["violations"].append("Netlist Error")
        with self.assertRaises(Conflict):
            check_channels(p, response)

    def test_size_limits_and_rigid_footprints(self):
        for cpu in (C8, R8):
            w, h = NOMINAL[cpu.name]
            small = build(cpu, (w, h))
            a = refs(small)
            for dw, dh in ((0.005, 0.539), (6.67, 2.55), (20.32, 10.16)):
                sample = build(cpu, (round(w + dw, 3), round(h + dh, 3)))
                b = refs(sample)
                self.assertNotEqual(project_name(small), project_name(sample))
                self.assertEqual(small["board"]["nets"], sample["board"]["nets"])
                self.assertEqual(b["J1"]["x"], 0)
                self.assertAlmostEqual(b["P3"]["x"] - a["P3"]["x"], dw)
                self.assertAlmostEqual(b["U1"]["x"] - a["U1"]["x"], dw / 2)
                self.assertAlmostEqual(b["U1"]["y"] - a["U1"]["y"], dh / 2)
                self.assertAlmostEqual(b["P1"]["y"] - b["P2"]["y"], sample["board"]["row_pitch_mm"])
                pitch = sample["board"]["row_pitch_mm"] / 2.54
                self.assertAlmostEqual(pitch, round(pitch))
                for ref in a:
                    for u, v in zip(a[ref]["pads"], b[ref]["pads"], strict=True):
                        self.assertAlmostEqual(v["x"] - u["x"], b[ref]["x"] - a[ref]["x"], places=5)
                        self.assertAlmostEqual(v["y"] - u["y"], b[ref]["y"] - a[ref]["y"], places=5)
                        self.assertEqual(
                            {k: v[k] for k in v if k not in ("x", "y")},
                            {k: u[k] for k in u if k not in ("x", "y")},
                        )
            for size in ((w - 0.001, h), (w, h - 0.001), (w + 20.321, h), (w, h + 10.161)):
                with self.assertRaises(Conflict) as error:
                    build(cpu, size)
                self.assertEqual(error.exception.issue["code"], "CLASSIC_SIZE")

    def test_reject_wrong_pin_and_header_order(self):
        p = build(R8, NOMINAL[R8.name])
        for ref in ("U1", "P1", "P2", "P3", "P4"):
            test = copy.deepcopy(p)
            refs(test)[ref]["pads"][7 if ref == "U1" else 0]["net"] = "GND" if ref != "P1" else "PA15"
            with self.assertRaises(Conflict):
                ports(test)

    def test_grouped_top_fanout_at_each_row_spacing(self):
        for cpu in (C8, R8):
            w, h = NOMINAL[cpu.name]
            for i in range(5):
                m = Fanout(build(cpu, (w, round(h + i * 2.54, 2))))
                breakout = [
                    "PB12",
                    "PB13",
                    "PB14",
                    "PB15",
                    "PA8",
                    "PA9",
                    "PA10",
                    "PA11",
                    "PA12",
                    "PA13",
                    "PA14",
                ]
                if cpu == R8:
                    breakout.extend(["PC6", "PC7", "PC8", "PC9"])
                for net in breakout:
                    port = m.pin("P3" if net in ("PA13", "PA14") else "P2", net)
                    self.assertIn(m.pin("U1", net), m.groups[port])
                    self.assertTrue(
                        any(
                            n == net
                            and layer == 1
                            and list(m.xy(port)) in pts
                            and list(m.xy(m.pin("U1", net))) in pts
                            for n, layer, width, pts in m.tracks
                        )
                    )
                self.assertEqual(len(m.returns), 3 if cpu == C8 else 4)
                self.assertTrue(all(w >= 0.35 for n, face, w, q in m.tracks if n == "+5V" and len(q) > 6))

    def test_guide_uses_r8_identity_and_actual_size(self):
        p = build(R8, (80, 35.56))
        with TemporaryDirectory() as tmp:
            guide(
                Path(tmp),
                ports(p),
                "test.eprj3",
                {"profile": AUTO, "revision": 2, "segments": 0, "vias": 0},
                {},
                plan=p,
            )
            html = (Path(tmp) / "index.html").read_text(encoding="utf-8")
            for entry in ("STM32F103R8T6", "51 路", "46 路", "各 28 针", "80 × 35.56", "27.94 mm", "PD2"):
                self.assertIn(entry, html)
            self.assertNotIn("STM32F103C8T6", html)
            self.assertNotIn("@@", html)

    def test_failed_native_check_never_publishes(self):
        with TemporaryDirectory() as tmp:
            out = Path(tmp) / "candidate"
            args = parser().parse_args(
                ["--profile", AUTO, "--chip", C8.name, "--size", "53.34x22.86", "-o", str(out)]
            )
            with (
                patch("minboard.pill.dynamic.route_board", side_effect=Conflict("ROUTE_DRC", "重铺未通过")),
                self.assertRaises(Conflict),
            ):
                run(args)
            self.assertFalse(out.exists())
            args.reference = Path("not-used.json")
            with self.assertRaises(Conflict) as err:
                run(args)
            self.assertEqual(err.exception.issue["code"], "CLASSIC_REFERENCE")
            self.assertFalse(out.exists())

    def test_search_rejects_displaced_via(self):
        m = Fanout(build(C8, NOMINAL[C8.name]))
        with self.assertRaises(Conflict) as err:
            paths(m, ["PA7 770,230,1 771,230,2"])
        self.assertEqual(err.exception.issue["code"], "VIA_POSITION")


@unittest.skipUnless(GEOMETRY, "实铜检查需要 Shapely 2")
class GeometryTests(unittest.TestCase):
    def test_outline_has_exact_four_chamfers(self):
        from minboard.pill.geometry import frame

        for w, h in NOMINAL.values():
            edge = frame({"width_mm": w, "height_mm": h})
            self.assertEqual(edge.bounds, (0, 0, w, h))
            self.assertAlmostEqual(edge.area, w * h - 0.32, places=6)
            self.assertIn((0.4, h), edge.exterior.coords)

    def test_via_in_pad_is_always_rejected(self):
        from minboard.pill.geometry import validate

        p = build(C8, NOMINAL[C8.name])
        x, y = Fanout(p).xy("C7.2")
        with self.assertRaises(Conflict) as caught:
            validate(p, {"tracks": [], "vias": [["GND", x, y, 0.30, 0.55]]})
        self.assertEqual(caught.exception.issue["code"], "COPPER_CLEARANCE")
        self.assertIn("同网盘中孔", str(caught.exception.issue))

    def test_assembly_body_and_other_side_holes(self):
        from minboard.pill.geometry import assembly

        for chip, count in ((C8, 36), (R8, 37)):
            p = build(chip, NOMINAL[chip.name])
            self.assertEqual(assembly(p)["bodies"], count)
            part = refs(p)
            for target in ("U1", "P1"):
                capacitor = part["C8"]
                other = part[target] if target == "U1" else part[target]["pads"][0]
                capacitor.update(x=other["x"], y=other["y"], layer=1 if target == "U1" else 2)
                with self.assertRaises(Conflict) as err:
                    assembly(p)
                self.assertEqual(err.exception.issue["code"], "ASSEMBLY")

    @unittest.skipUnless(shutil.which("pwsh"), "窄板寻路测试需要 PowerShell 7.2 以上")
    def test_narrow_board_crystal_case_needs_a_stitch(self):
        """宽度变化时台阶排距不动，X1.4 须靠焊盘外侧的一颗地孔接回底层。"""
        from minboard.pill.dynamic import strategies
        from minboard.pill.stitch import stitch

        p = build(C8, (63.720, 24.997))
        seed, reserved = strategies(p)[1]
        self.assertTrue(reserved)
        model = Fanout(p, crystal_via=reserved)
        x, y = model.xy("X1.4")
        cu = stitch(p, paths(model, solve(model, seed)), preflight=True)
        self.assertTrue(
            any(
                n == "GND" and abs(xx - x - 1.09) < 1e-6 and abs(yy - y - 0.89) < 1e-6
                for n, xx, yy, *_ in cu["vias"]
            )
        )
        with self.assertRaises(Conflict):
            Fanout(build(R8, NOMINAL[R8.name]), crystal_via=True)

    def test_first_revision_narrow_board_replays(self):
        """旧检测件仍能按原算法还原预留地孔，不能拿新扇出替换旧的已验收坐标。"""
        from minboard.pill.stitch import stitch

        if not shutil.which("pwsh"):
            self.skipTest("旧路径回放测试需要 PowerShell 7.2 以上")
        plan = build(C8, (69.419, 24.731))
        model = Fanout(plan, revision=1, crystal_via=True)
        cu = stitch(plan, paths(model, solve(model, 13)), preflight=True)
        self.assertEqual(sum(t[0] == "PD1" and t[1] == 1 for t in cu["tracks"]), 2)

    def test_clock_port_via_is_on_trunk(self):
        """检查两个封装里的支路都从主干中心直接换到底层，另查负载端和孔心的物理关系。"""
        from shapely.geometry import LineString, Point

        for cpu in (C8, R8):
            plan = build(cpu, NOMINAL[cpu.name])
            fan = Fanout(plan)
            top, = [LineString(t[3]) for t in fan.tracks if t[:2] == ["PD1", 1]]
            self.assertIn("P4.2", fan.groups["U1.6"])
            for n, x, y, *_ in fan.vias:
                if n == "PD1":
                    self.assertLess(top.distance(Point(x, y)), 1e-6)

    def test_entry_review_finds_only_the_acute_notch(self):
        """直线斜入方盘时即使没有转角，铜边仍然可能出现一个锐角。"""
        from shapely.geometry import LineString, box

        from minboard.pill.entries import notches

        pad = box(-0.5, -0.3, 0.5, 0.3)
        self.assertFalse(notches(pad.union(LineString([(0, 0), (1, 0)]).buffer(0.08))))
        self.assertEqual(len(notches(pad.union(LineString([(0, 0), (1, 1)]).buffer(0.08)))), 1)

    def test_plane_holes_are_subtracted_from_native_fill(self):
        from shapely.geometry import Point

        from minboard.pill.plane import planes

        square = [0, 0, "L", 40, 0, 40, 40, 0, 40]
        void = [10, 10, "L", 20, 10, 20, 20, 10, 20]
        areas = planes({"1": [[square, void]], "2": [[square]]})
        self.assertFalse(areas[1].covers(Point(3.81, 3.81)))
        self.assertTrue(areas[2].covers(Point(3.81, 3.81)))
        with self.assertRaises(Conflict):
            planes({"2": [[square]]})

    def test_return_must_use_same_continuous_region(self):
        from shapely.geometry import box

        from minboard.pill.plane import usb_return

        cu = {
            "tracks": [
                ["PA11", 1, 0.17, [[1, 3], [4, 3], [7, 3], [9, 3]]],
                ["PA12", 1, 0.17, [[1, 4], [4, 4], [7, 4], [9, 4]]],
            ]
        }
        solid = box(0, 0, 10, 6)
        good = usb_return(cu, {2: solid})
        self.assertEqual([r["gap_mm"] for r in good.values()], [0, 0])
        bad = usb_return(cu, {2: solid.difference(box(4, 0, 5, 6))})
        self.assertTrue(all(r["gap_mm"] > 0 for r in bad.values()))

    @unittest.skipUnless(shutil.which("pwsh"), "寻路测试需要 PowerShell 7.2 以上")
    def test_actual_solver_at_nominal_and_changed_pitch(self):
        """实跑 C# 搜索器，检查真实铜边、分组走线及预计连通。此测试不调用客户端。"""
        from minboard.pill.geometry import validate
        from minboard.pill.stitch import stitch

        for chip, size, seed in [
            (C8, NOMINAL[C8.name], 7),
            (R8, NOMINAL[R8.name], 7),
            (C8, (60, 27.94), 13),
            (R8, (80, 35.56), 7),
        ]:
            with self.subTest(chip=chip.name, size=size):
                plan = build(chip, size)
                model = Fanout(plan)
                rows = solve(model, seed)
                cu = stitch(plan, paths(model, rows), preflight=True)
                summary = validate(plan, cu)
                self.assertGreaterEqual(summary["min_clearance_mm"], 0.154)
                self.assertEqual(summary["nets"], len(plan["board"]["nets"]) - 1)
                self.assertTrue(all(n != "PA13" and n != "PA14" for n, *_ in cu["vias"]))
                self.assertGreaterEqual(sum(n == "GND" for n, *_ in cu["vias"]), 12)
                # 逐网、逐面复核焊盘与孔环合并后的凹角，排除只看走线中心线会漏掉的尖角。
                from collections import defaultdict

                import shapely

                from minboard.pill.entries import notches
                from minboard.pill.geometry import shapes

                groups = defaultdict(list)
                for _, net, mask, shape in shapes(plan, cu):
                    for face in (1, 2):
                        if net and mask & face:
                            groups[net, face].append(shape)
                for key, copper in groups.items():
                    self.assertFalse(notches(shapely.union_all(copper)), key)
                # 功能性故障注入，断开扇出后应按端点实际几何报错。
                cu["tracks"] = [t for t in cu["tracks"] if t[0] != "PB15"]
                with self.assertRaises(Conflict) as caught:
                    validate(plan, cu)
                self.assertEqual(caught.exception.issue["code"], "COPPER_OPEN")


if __name__ == "__main__":
    unittest.main()
