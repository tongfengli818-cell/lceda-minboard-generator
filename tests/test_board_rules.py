"""将调板中遇到的失效情形保留为小型反例。测试不调用客户端，也不读用户工程。"""

import contextlib
import io
import json
from pathlib import Path
import subprocess
import sys
import unittest
from unittest.mock import patch

from minboard.__main__ import main
from minboard.chips import Conflict
from minboard.rules import RULES, report, routing_plan
from tests.test_classic_auto import GEOMETRY

SAMPLE = Path(__file__).resolve().parents[1] / "examples/rules-probe.json"


def call(*args):
    stream = io.StringIO()
    with contextlib.redirect_stdout(stream):
        status = main(["rules", *args])
    result = json.loads(stream.getvalue())
    return status, result


class CommandTests(unittest.TestCase):
    def test_discover_without_eda(self):
        with patch("subprocess.run", side_effect=AssertionError):
            rc, data = call("list")
        self.assertEqual(rc, 0)
        self.assertEqual({r["id"] for r in data["rules"]}, set(RULES))
        self.assertFalse(data["acceptance"]["allow_rule_changes"])

    def test_schema_discovery_without_geometry_engine(self):
        code, data = call("list")
        self.assertEqual(code, 0)
        schema = data["probe_schema"]
        required = schema["required"]
        self.assertEqual(set(required), {"units", "tracks", "min_gap_mm", "via_pad_mm"})
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(schema["$defs"]["layer"]["enum"], [1, 2])
        self.assertEqual(data["commands"]["suggest_entry"][-2:], ["--suggest-track", "0"])
        self.assertFalse(data["suggestion"]["mutates_input"])
        self.assertEqual(call("plan", "--chip", "R8", "--suggest-track", "0")[0], 2)

    def test_plan_targets_and_step(self):
        for model, pins, count in (("C8", 37, 3), ("R8", 51, 4)):
            p = routing_plan(model, None)
            self.assertFalse(p["native_passed"])
            self.assertEqual(len(p["pin_map"]), pins)
            self.assertEqual(len(p["vss_corridors_mm"]), count)
            self.assertEqual(set(p["top_group"]) & set(p["usb_trunks"]), set())
        self.assertEqual(routing_plan("C8", "60x25.399")["row_pitch_mm"], 15.24)
        self.assertEqual(routing_plan("C8", "60x25.4")["row_pitch_mm"], 17.78)
        self.assertEqual(routing_plan("R8", "80x35.56")["generate"][5], "80x35.56")

    def test_failure_is_machine_readable(self):
        rc, result = call("plan", "--chip", "R8", "--size", "73.659x40")
        self.assertEqual(rc, 2)
        self.assertEqual(result["error"]["limits"]["length_mm"], [73.66, 93.98])
        self.assertEqual(call("check", "missing", "--eda", "foo")[1]["error"]["code"], "RULE_ARGUMENT")
        self.assertEqual(call("list", "--ignore-drc")[0], 2)

    def test_reject_missing_and_duplicate_checks(self):
        for checks in ([], [{"id": "NATIVE_DRC", "status": "pass"}] * 2):
            with self.assertRaises(Conflict):
                report("native", checks)

    def test_success_is_not_native_by_default(self):
        rows = [{"id": key, "status": "pass"} for key in RULES]
        self.assertFalse(report("saved_geometry", rows)["native_passed"])
        rows[-1]["status"] = "not_run"
        self.assertFalse(report("native", rows)["ok"])


@unittest.skipUnless(GEOMETRY, "几何检查需安装 Shapely 2")
class GeometryRuleTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(SAMPLE.read_bytes())

    def run_probe(self):
        from minboard.probe import probe_geometry
        return report("probe", probe_geometry(self.data))

    def test_stdout_and_stdin(self):
        for rc, result in (call("probe", str(SAMPLE)), self.run_pipe()):
            self.assertEqual(rc, 0)
            self.assertTrue(result["ok"])
            self.assertFalse(result["native_passed"])
            self.assertEqual(len(result["checks"]), 6)

    def run_pipe(self):
        p = subprocess.run([sys.executable, "-m", "minboard", "rules", "probe", "-"],
                           input=json.dumps(self.data).encode(), capture_output=True, timeout=20)
        self.assertEqual(p.stderr, b"")
        return p.returncode, json.loads(p.stdout)

    def test_off_axis_and_outlet_diagnosis(self):
        self.data["vias"][0]["xy_mm"][1] = 0.19
        code, result = self.run_pipe()
        self.assertEqual(code, 2)
        rule = next(c for c in result["checks"] if c["id"] == "BRANCH_VIA")
        self.assertEqual(rule["issues"][0]["objects"], ["T0", "V0", "T1"])
        self.assertEqual(rule["measured"]["axis_offset_mm"], 0.19)
        self.assertEqual(rule["action"], "reuse_trunk_centerline")

    def test_diagonal_clearance_smaller_than_straight(self):
        # 两根直段铜边净距为 0.30 mm，斜段法向净距只有 0.294975 mm。
        self.data["min_gap_mm"] = 0.298
        result = self.run_probe()
        self.assertEqual(result["failed"], ["COPPER_GAP"])
        row = next(c for c in result["checks"] if c["id"] == "COPPER_GAP")
        self.assertAlmostEqual(row["issues"][0]["gap_mm"], 0.294975, places=5)

    def test_exact_distance_between_round_vias(self):
        # 两孔连线指向离散圆弧两顶点的正中间。用折线弦代替圆周会把过小的间距判成合格。
        from math import cos, sin, pi
        self.data = dict(units="mm", min_gap_mm=0.18, via_pad_mm=0.15,
                         tracks=[self.data["tracks"][0]], vias=[])
        for i in range(2):
            self.data["vias"].append(dict(net=f"N{i}", xy_mm=[10, 10], drill_mm=0.3, outer_mm=0.55))
        for length, fail in ((0.729995, True), (0.73, False)):
            self.data["vias"][1]["xy_mm"] = [10 + length * cos(pi/96), 10 + length * sin(pi/96)]
            result = self.run_probe()
            self.assertEqual("COPPER_GAP" in result["failed"], fail)
            gap = next(r for r in result["checks"] if r["id"] == "COPPER_GAP")
            self.assertAlmostEqual(gap["measured"]["closest"]["gap_mm"], length - 0.55, places=10)

    def test_pad_entry_patch_replays_a_real_board_failure(self):
        # C8 在 69.419 × 24.731 mm 的排针 PB1 入盘。旁边的 PB0 和 PB2 决定可用的出盘方向。
        path = SAMPLE.with_name("pad-entry.json")
        raw = path.read_bytes()
        code, result = call("probe", str(path), "--suggest-track", "0")
        self.assertEqual(code, 2)
        self.assertEqual(result["failed"], ["EDGE_ANGLE"])
        self.assertEqual(result["checks"][0]["issues"][0]["net"], "PB1")
        self.assertEqual(result["checks"][0]["issues"][0]["angle_deg"], 88.57)
        proposal = result["suggestion"]
        self.assertFalse(result["native_passed"] or proposal["native_passed"])
        self.assertEqual(proposal["status"], "local_pass")
        self.assertEqual(path.read_bytes(), raw)
        guard, change = proposal["patch"]
        self.data = json.loads(raw)
        self.assertEqual(guard, {"op": "test", "path": "", "value": self.data})
        self.assertEqual(change["op"], "replace")
        self.assertEqual(change["path"], "/tracks/0/points_mm")
        self.data["tracks"][0]["points_mm"] = change["value"]
        self.assertEqual(change["value"][0], self.data["pads"][0]["xy_mm"])
        rerun, verified = self.run_pipe()
        self.assertEqual(rerun, 0)
        self.assertEqual(verified["checks"], proposal["checks"])
        self.assertFalse(verified["native_passed"])
        self.assertIn("NATIVE_DRC", verified["not_run"])
        self.assertIn("SOLID_RETURN", verified["not_run"])

    def test_proposal_cannot_hide_another_failure(self):
        from minboard.probe import suggest_entry
        data = json.loads(SAMPLE.with_name("pad-entry.json").read_bytes())
        data["group"] = {"nets": ["PB0", "PB1"], "layer": 2}
        rows, status = suggest_entry(data, 0)
        self.assertIn("GROUP_LAYER", [r["id"] for r in rows if r["status"] == "fail"])
        self.assertEqual(status, {"object": "T0", "status": "no_solution"})
        self.assertEqual(suggest_entry(data, 1)[1]["status"], "no_matching_notch")
        for bad in (-1, 2):
            with self.assertRaises(Conflict):
                suggest_entry(data, bad)

    def test_input_validation_uses_catalog_fields(self):
        self.data["tracks"][0]["extra"] = "unexpected"
        code, result = self.run_pipe()
        self.assertEqual(code, 2)
        self.assertEqual(result["error"]["object"], "track")
        self.assertEqual(result["error"]["unknown"], ["extra"])
        self.assertFalse(result["native_passed"])

    def test_same_net_hole_cannot_hide_in_pad(self):
        self.data["vias"][0]["xy_mm"] = [0, 0]
        self.assertIn("VIA_PAD", self.run_probe()["failed"])

    def test_copper_notch_at_pad(self):
        # 复现 VB 斜入矩形焊盘。每一段均为水平、竖直或 45°，并集仍有凹角。
        self.data["tracks"] = [{"net": "VB", "layer": 2, "width_mm": 0.16,
                                "points_mm": [[0.01, 0], [-2.69, 2.7], [-2.69, 8.25]]}]
        self.data["pads"] = [{"net": "VB", "layer": 2, "shape": "rect", "angle_deg": 90,
                              "xy_mm": [0, 0], "size_mm": [0.75, 1.04]}]
        for k in ("group", "branch", "reference", "vias"):
            del self.data[k]
        self.assertIn("EDGE_ANGLE", self.run_probe()["failed"])
        self.data["tracks"][0]["points_mm"] = [[0, 0], [0, 0.495], [-2.69, 3.185], [-2.69, 8.25]]
        self.assertTrue(self.run_probe()["ok"])

    def test_sliced_reference_edge_even_with_covered_center(self):
        self.data["reference"]["regions"][0]["holes_mm"] = [[[1, 2.05], [1.5, 2.05], [1.5, 2.2], [1, 2.2]]]
        result = self.run_probe()
        self.assertEqual(result["failed"], ["SOLID_RETURN"])
        error = result["checks"][-1]["issues"][0]
        self.assertEqual(error["center_gap_mm"], 0)
        self.assertLess(error["edge_margin_mm"], 0)

    def test_group_cannot_change_side(self):
        self.data["tracks"][3]["layer"] = 2
        self.assertIn("GROUP_LAYER", self.run_probe()["failed"])
        self.data["group"]["nets"].append("MISSING")
        check = next(c for c in self.run_probe()["checks"] if c["id"] == "GROUP_LAYER")
        self.assertEqual(check["issues"][-1]["reason"], "missing_track")

    def test_two_disconnected_islands_not_one_plane(self):
        self.data["tracks"][2]["points_mm"] = [[0, 2], [3, 2]]
        self.data["tracks"][3]["points_mm"] = [[0, 3], [3, 3]]
        self.data["reference"]["regions"] = [
            {"outline_mm": [[-1, y], [4, y], [4, y + 0.6], [-1, y + 0.6]]} for y in (1.7, 2.7)]
        self.assertEqual(self.run_probe()["failed"], ["SOLID_RETURN"])
        self.data["reference"]["regions"] = []
        self.assertIn("SOLID_RETURN", self.run_probe()["failed"])

    def test_drills_removed_from_reference(self):
        self.data["vias"].append({"net": "GND", "xy_mm": [1, 2.01], "outer_mm": 0.42, "drill_mm": 0.25})
        self.assertIn("SOLID_RETURN", self.run_probe()["failed"])

    def test_invalid_measurements_not_treated_as_pass(self):
        for key, bad in (("units", "mil"), ("via_pad_mm", True), ("min_gap_mm", float("nan")), ("tracks", [])):
            saved = self.data[key]
            self.data[key] = bad
            with self.assertRaises(Conflict):
                self.run_probe()
            self.data[key] = saved
        self.data["reference"]["tracks"] = [-1]
        with self.assertRaises(Conflict):
            self.run_probe()

    def test_fix_preserves_pad_and_branch(self):
        """同网支路不能靠删线躲过外缘检查。按实际孔位求新入口并保留三岔节点。"""
        from shapely.geometry import LineString, Point
        from minboard.pill.entries import adjust
        from minboard.pill.geometry import shapes
        from minboard.pill.landing import acute_edges

        fixtures = [
            ["VDD", 2, 0.25, [[33.30, 6.60], [33.4, 6.7], [33.4, 10.85], [32.85, 11.4], [32.85, 13.2]]],
            ["VDD", 2, 0.30, [[33.6188398, 7.4157525], [33.6188398, 6.9148398], [33.2995, 6.5955]]],
            ["VDD", 2, 0.25, [[35.9, 12.2], [32.85, 12.2]]],
        ]
        hole = [33.6188398, 7.4157525]
        pads = [dict(pad=i, x=x, y=y, w=0.55, h=0.58, a=0, shape="RECT", drill=0, net="VDD")
                for i, (x, y) in enumerate(((33.2995, 6.5955), (32.85, 13.2)), 1)]
        plan = {"board": {"parts": [{"ref": "C1", "layer": 2, "pads": pads}]}}
        cu = {"tracks": fixtures, "vias": [["VDD", *hole, 0.30, 0.52]]}
        items = {k: (n, f, g) for k, n, f, g in shapes(plan, cu)}
        self.assertTrue(acute_edges(items))
        keep = LineString([[30.5966068, 12.6155], [32.6395, 10.5726068], [32.6395, 9.397733]]).buffer(0.48)
        adjust(0, fixtures, items, {2: [keep]}, finish=True)
        self.assertEqual(acute_edges(items), [])
        self.assertEqual(cu["vias"][0][1:3], hole)
        self.assertLess(LineString(fixtures[0][3]).distance(Point(32.85, 12.2)), 1e-6)
        self.assertGreaterEqual(items["T0"][2].distance(keep), 0.159999)

    def test_last_retry_names_the_failing_corner(self):
        from minboard.pill.dynamic import route_board
        from minboard.pill.flex import build
        from minboard.chips import C8

        data = build(C8, (60, 26))
        exc = Conflict("COPPER_NOTCH", "缺口", locations=[{"net": "PB10", "objects": ["P1.15", "T98"]}])
        with patch("minboard.pill.dynamic.solve", side_effect=exc), self.assertRaises(Conflict) as err:
            route_board(data, "unused")
        self.assertNotIn("routing", data)
        self.assertEqual(err.exception.issue["code"], "CLASSIC_UNROUTED")
        self.assertTrue(all(a["id"] == "EDGE_ANGLE" and a["locations"][0]["net"] == "PB10"
                            for a in err.exception.issue["attempts"]))

    def test_false_native_claims_rejected(self):
        from minboard.pill.policy import native_checks
        self.assertEqual([r["status"] for r in native_checks(None, 51)], ["not_run", "not_run"])
        stage = {"ratlines": 0, "drc": "passed", "issues": 0}
        sample = dict(ok=True, board_link=True, client="test", pins=185, nets=51, schematic_issues=0,
                      pcb=stage, after_repour=dict(stage, ratlines=1),
                      rules={"configuration_sha256": "forged", "unchanged_on_repour": True})
        self.assertEqual([r["status"] for r in native_checks(sample, 51)], ["fail", "fail"])


if __name__ == "__main__":
    unittest.main()
