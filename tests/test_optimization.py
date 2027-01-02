"""路线选择和异常恢复的可复现实例。不依赖当前编辑器里打开的工程。"""

import copy
import json
import shutil
import subprocess
import unittest
from unittest.mock import patch

from minboard import readback
from minboard.chips import C8, R8, Conflict
from minboard.pill.autoroute import Fanout, bundles, paths, solve
from minboard.pill.flex import NOMINAL, build

try:
    import shapely

    GEOMETRY = int(shapely.__version__.split(".")[0]) >= 2
except ImportError:
    GEOMETRY = False


class SessionTests(unittest.TestCase):
    @patch("minboard.readback.subprocess.run")
    def test_only_explicit_invoke_timeout_is_retryable(self, run):
        for code, want in [("INVOKE_TIMEOUT", "INVOKE_TIMEOUT"), ("FAILED", "NATIVE_CHECK")]:
            raw = json.dumps(dict(ok=False, error=dict(code=code, message="原始日志不回传")))
            run.return_value = subprocess.CompletedProcess([], 1, raw.encode("utf-8"))
            with self.assertRaises(Conflict) as caught:
                readback.call("client", "invoke")
            self.assertEqual(caught.exception.issue["code"], want)
            self.assertNotIn("原始日志", str(caught.exception.issue))
        run.side_effect = subprocess.TimeoutExpired("client", timeout=1)
        with self.assertRaises(Conflict) as caught:
            readback.call("client", "session", "close")
        self.assertEqual(caught.exception.issue["code"], "CLI_READBACK")

    @patch("minboard.readback._verify_once")
    def test_retry_once_and_never_swallow_a_failed_check(self, call):
        timeout = Conflict("INVOKE_TIMEOUT", "超时")
        call.side_effect = [timeout, {"ok": True}]
        self.assertEqual(readback.verify(None, None), {"ok": True, "timeout_retries": 1})
        call.reset_mock()
        call.side_effect = [timeout, timeout, {"ok": True}]
        with self.assertRaises(Conflict):
            readback.verify(None, None)
        self.assertEqual(call.call_count, 2)
        call.reset_mock()
        call.side_effect = [Conflict("NATIVE_CHECK", "有飞线"), {"ok": True}]
        with self.assertRaisesRegex(Conflict, "有飞线"):
            readback.verify(None, None)
        self.assertEqual(call.call_count, 1)

    def test_group_members_follow_real_pads(self):
        for cpu in (C8, R8):
            fan = Fanout(build(cpu, NOMINAL[cpu.name]))
            groups = list(bundles(fan))
            self.assertGreaterEqual(len(groups), 2)
            self.assertEqual(len(set(sum(groups, []))), sum(map(len, groups)))
            for group in groups:
                self.assertGreater(len(group), 1)
                headers = [next(k for k in fan.board["nets"][n] if k.startswith(("P1.", "P2."))) for n in group]
                self.assertEqual(len({h.split(".")[0] for h in headers}), 1)
                self.assertEqual(sorted(headers, key=lambda k: fan.xy(k)[0]), headers)
                # 芯片侧只按本地焊盘位置，排针侧按实际物理次序，改变网名不能改变顺序。
                pads = [fan.pads[fan.pin("U1", n)] for n in group]
                along = "dy" if abs(pads[0]["dx"]) > abs(pads[0]["dy"]) else "dx"
                coords = [p[along] for p in pads]
                self.assertIn(coords, [sorted(coords), sorted(coords, reverse=True)])


@unittest.skipUnless(GEOMETRY, "可调板需要 Shapely 2")
class SelectionTests(unittest.TestCase):
    def test_bend_excludes_pads_and_tees(self):
        from shapely.geometry import LineString, Point, Polygon
        from minboard.pill.quality import _turns

        line = LineString([(0, 0), (1, 0), (1, 1), (2, 1)])
        self.assertEqual(_turns([line], Polygon()), 2)
        branch = LineString([(1, 1), (0, 1)])
        self.assertEqual(_turns([line, branch], Point(1, 0).buffer(.1)), 0)
        self.assertEqual(_turns([line, LineString([(1, .5), (2, .5)])], Polygon()), 2)

    def test_hole_or_narrow_slit_removes_full_width_coverage(self):
        from shapely.geometry import box
        from minboard.pill.quality import measure

        board = {"board": {"parts": []}}
        cu = dict(tracks=[["S", 1, .2, [(0, 0), (8, 0)]]], vias=[])
        good = {2: box(-1, -1, 9, 1)}
        self.assertEqual(measure(board, cu, ground=good)["total"]["support_pct"], 100)
        slit = {2: good[2].difference(box(3, .04, 4, 1.2))}
        bad = measure(board, cu, ground=slit)
        self.assertLess(bad["total"]["covered_mm"], 7)
        cu["vias"] = [["GND", 4, 0, .3, .55]]
        q = measure(board, cu, ground=good)["total"]
        self.assertAlmostEqual(q["covered_mm"], 7.5, places=3)
        self.assertEqual((q["vias"], q["ground_vias"]), (0, 1))

    def test_each_measurement_has_its_own_veto(self):
        from minboard.pill.quality import changes

        base = dict(vias=5, bends=12, bottom_mm=30, length_mm=100, support_pct=60)
        self.assertFalse(changes(base, base)[0])
        improved = dict(vias=4, bends=10, bottom_mm=28, length_mm=99, support_pct=61)
        self.assertTrue(changes(base, improved)[0])
        for key in base:
            trial = dict(improved)
            trial[key] = base[key] + (-1 if key == "support_pct" else 1)
            self.assertEqual(changes(base, trial), (False, [key]))

    def test_partial_repair_restores_whole_branch(self):
        from minboard.pill.optimize import preserve

        start = ["A 0,0,1 1,0,1", "A 1,0,1 2,0,1", "B 1,1,1 1,2,1"]
        old = {n: dict(exposed_mm=10, covered_mm=6, length_mm=12, bottom_mm=1, vias=2) for n in ("A", "B")}
        new = copy.deepcopy(old)
        new["A"]["covered_mm"] -= 1
        trial = ["A 1", "A 2", "B 3"]
        self.assertEqual(preserve(start, trial, old, new), start[:2]+["B 3"])
        with self.assertRaises(Conflict):
            preserve(start, trial[:2], old, new)

    @unittest.skipUnless(shutil.which("pwsh"), "需要 PowerShell 7.2+")
    def test_real_warm_start_never_moves_a_locked_track(self):
        from minboard.pill.geometry import validate

        plan = build(C8, NOMINAL[C8.name])
        fan = Fanout(plan)
        rows = solve(fan, 7)
        proposal = solve(fan, 7, start=rows, effort=1)
        self.assertNotEqual(proposal, rows)
        self.assertEqual(sorted(r.split()[0] for r in proposal), sorted(r.split()[0] for r in rows))
        locked = copy.deepcopy(fan.tracks[:fan.protected])
        cu = paths(fan, proposal)
        self.assertEqual(cu["tracks"][:fan.protected], locked)
        data = validate(plan, cu)
        self.assertEqual(data["nets"], len(plan["board"]["nets"])-1)
