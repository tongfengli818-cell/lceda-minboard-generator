"""动态核心板入口回归。格点单独重放，不需要在测试机访问在线工程。"""

from copy import deepcopy
from importlib.util import find_spec
from pathlib import Path
import shutil
import unittest
from unittest.mock import patch

from minboard.chips import C8, Conflict
from minboard.configuration import json_input, prepare
from minboard.core_route import decode, search, replay, apply, fill_checked, local_repair
from minboard.migrate import example

EX = Path(__file__).resolve().parents[1]/"examples"


class DecodeTests(unittest.TestCase):
    def setUp(self):
        self.b = {"width_mm":12, "height_mm":8, "nets":{"TX":["J1.1", "U1.1", "R1.1"]},
                  "parts":[{"pads":[dict(x=3,y=2,net="TX",drill=0)]}]}

    def test_terminal_already_on_same_trace(self):
        cu = decode(self.b, ["TX 20,40,1 100,40,1", "TX 60,40,1"], False)
        self.assertEqual(cu, {"tracks":[("TX",1,.16,[(1,2),(5,2)])],"vias":[]})

    def test_unconnected_point_is_not_a_trace(self):
        for line in ["TX 20,40,2 100,40,2", "TX 20,41,1 100,41,1", "TX 20,40,1 40,40,1"]:
            with self.assertRaises(Conflict):
                decode(self.b,[line,"TX 60,40,1"],False)

    def test_invalid_grid_record(self):
        for cell in ["20,40,3","-1,0,1","1.5,2,1","", "240,161,1", "30,40,2", "30,40,1"]:
            with self.subTest(cell=cell), self.assertRaises(Conflict):
                decode(self.b,["TX 20,40,1 100,40,1", "TX "+cell],False)
        with self.assertRaises(Conflict):
            decode(self.b,["TX 20,40,1 100,40,1","GND 60,40,1"],False)

    def test_no_silent_rule_changes_or_suppression(self):
        p = {"routing_grid":{"seed":7}}
        error = Conflict("ROUTE_DRC","间距冲突",result={"rats":1,"violations":["Clearance"]})
        with patch("minboard.routing.build_fill",side_effect=error) as build, self.assertRaises(Conflict):
            fill_checked(p,"unused")
        build.assert_called_once()


@unittest.skipUnless(find_spec("shapely") and shutil.which("pwsh"), "需安装动态核心板依赖与 PowerShell")
class CoreRouteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cfg = json_input(EX/"c8-interfaces.json")
        _, cls.base = prepare(example(C8),C8,(32.75,42.22),{"config":cfg},generated=True)
        cls.before = deepcopy(cls.base["board"]["parts"])
        search(cls.base)

    def test_pads_and_coordinates_never_move(self):
        plan = deepcopy(self.base)
        for old, part in zip(self.before,plan["board"]["parts"],strict=True):
            self.assertEqual({**old, "solid":True}, part)
        cu = replay(plan,plan["routing_grid"])
        nets = set(plan["board"]["nets"])-{"GND"}
        self.assertTrue(nets <= {line[0] for line in cu["tracks"]})
        self.assertTrue(all(v[-2:]==[.30,.55] for v in cu["vias"]))

    def test_replay_refuses_unknown_layer_and_foreign_stitch(self):
        for key, value in [("seed",-1), ("stitches",[[99,99]]), ("ground","false"), ("version",True),
                           ("repairs",[["C1.2","U1.24",1]]), ("paths",["SWDIO 0,0,3"])]:
            p = deepcopy(self.base)
            with self.subTest(key=key), self.assertRaises(Conflict):
                apply(p, {**p["routing_grid"],key:value})

    def test_native_open_binds_two_ground_pads_only(self):
        p = deepcopy(self.base)
        pads = {f"{part['ref']}.{pad['pad']}":pad for part in p["board"]["parts"] for pad in part["pads"]}
        def position(k):
            return {s:pads[k][s]/.0254 for s in ("x","y")}
        original = deepcopy(p)
        self.assertFalse(local_repair(p,{"endpoints":[position("C1.1"),position("U1.24")]}))
        self.assertEqual(original,p)
        result = {"endpoints":[position("C1.2"),position("U1.23")]}
        self.assertTrue(local_repair(p,result))
        cu = replay(p,p["routing_grid"])
        self.assertEqual(cu["vias"],replay(original,original["routing_grid"])["vias"])
        self.assertEqual(cu["tracks"][-1][0],"GND")
        self.assertFalse(local_repair(p,result))
        self.assertEqual(original["board"], p["board"])

    def test_copper_plane_budget(self):
        p = deepcopy(self.base)
        p["board"]["width_mm"] = 120
        with self.assertRaises(Conflict) as caught:
            search(p)
        self.assertEqual(caught.exception.issue["code"],"CORE_SIZE")
