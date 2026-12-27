"""复核 C8 的版本兼容性、实际成图的电气锚点和局部走线几何。"""

import json
import math
import tempfile
import unittest
from collections import Counter
from pathlib import Path

from minboard.audit import audit, stream
from minboard.chips import Conflict
from minboard.pill.design import CLASSIC, MINI, build, port_map, project_name
from minboard.pill.native import export
from minboard.pill.template import verified_copper


class ClassicRevisionTests(unittest.TestCase):
    def setUp(self):
        self.new = build(CLASSIC)
        self.old = build(CLASSIC, revision=1)
        self.cu = verified_copper(self.new)

    def test_fitted_parts_and_all_pins_are_unchanged(self):
        # 位置和朝向能变，针网、料号、封装与选装状态都要与旧图一致。
        self.assertEqual(port_map(self.new), port_map(self.old))
        self.assertEqual(self.new["board"]["nets"], self.old["board"]["nets"])
        fixed = {"J1", "JP1", "P1", "P2", "P3", "P4", "SW1", "X1", "X2", "U1", "U2", "D1", "D2"}
        for a, b in zip(self.old["board"]["parts"], self.new["board"]["parts"], strict=True):
            if a["ref"] in fixed:
                self.assertEqual(a, b)
            for key in ("ref", "value", "package", "layer", "fit", "role"):
                self.assertEqual(a[key], b[key])
            for pa, pb in zip(a["pads"], b["pads"], strict=True):
                for k in set(pa) - {"x", "y", "a"}:
                    self.assertEqual(pa[k], pb[k])

    def test_legacy_and_current_are_reproducible_and_separate(self):
        self.assertNotIn("revision", self.old)
        self.assertEqual(self.new["revision"], 2)
        self.assertNotEqual(project_name(self.old), project_name(self.new))
        with tempfile.TemporaryDirectory() as tmp:
            for p, segments in ((self.old, 290), (self.new, 278)):
                folder = Path(tmp) / project_name(p)
                export(folder, p, verified_copper(p))
                (folder / "plan.json").write_text(json.dumps(p), encoding="utf-8")
                self.assertEqual(audit(folder)["segments"], segments)
            with self.assertRaises(Conflict):
                export(Path(tmp) / "mixed", self.old, self.cu)
        with self.assertRaises(Conflict):
            build(MINI, revision=2)
        # JSON 数值 2.0 在 Python 中与 2 相等，导出和验铜必须一致地要求整数修订号。
        for invalid in (3, 2.0, "2", True):
            with self.subTest(revision=invalid), self.assertRaises(Conflict):
                verified_copper(dict(self.new, revision=invalid))
        with self.assertRaises(Conflict):
            verified_copper(dict(self.old, revision=2))

    def test_schematic_owner_is_the_pcb_board(self):
        # 单看索引里的同名板子会漏掉 SCH 实体丢失 board 的情况。
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            f = export(folder, self.new, self.cu)
            (folder / "plan.json").write_text(json.dumps(self.new), encoding="utf-8")
            profile = json.loads(f.read_text(encoding="utf-8"))["profile"]
            config = f.parent / "sch/Main/Main.ecfg"
            head, body = config.read_text(encoding="utf-8").splitlines()
            raw = json.loads(head.partition("||")[2].removesuffix("|"))
            meta = json.loads(body.partition("||")[2])
            owner = next(iter(profile["sheets"].values()))["schematic_uuid"]
            board = next(iter(profile["pcbs"].values()))["board"]
            self.assertEqual((raw["docType"], raw["uuid"]), ("SCH", owner))
            self.assertIn(board, profile["boards"])
            self.assertEqual(meta["board"], board)
            self.assertEqual(profile["schematics"][owner]["board"], board)
            config.write_text(head + "\n" + body.replace(board, ""), encoding="utf-8")
            with self.assertRaises(Conflict):
                audit(folder)

    def test_channel_ids_match_schematic_insertion_order(self):
        # JP1、U2 等实例在物理装配表与原理图中的顺序不同。只有按图页顺序匹配才能通过导入检查。
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            f = export(folder, self.new, self.cu)
            (folder / "plan.json").write_text(json.dumps(self.new), encoding="utf-8")
            pcb_path = f.parent / "pcb/Layout.epcb2"
            (pcb,) = (d for k, d in stream(pcb_path).values() if k == "PCB")
            props = {
                a["value"]: pcb["COMPONENT"][a["parentId"]]["attrs"]
                for a in pcb["ATTR"].values()
                if a["key"] == "Designator"
            }
            self.assertEqual(props["U1"]["Channel ID"], "$1I1")
            self.assertEqual(props["R8"]["Channel ID"], "$1I5")
            self.assertEqual(props["P4"]["Channel ID"], "$1I37")
            self.assertEqual(len({p["Channel ID"] for p in props.values()}), 37)
            data = pcb_path.read_text(encoding="utf-8").replace('"$1I37"', '"$1I1"')
            pcb_path.write_text(data, encoding="utf-8", newline="\n")
            with self.assertRaises(Conflict) as error:
                audit(folder)
            self.assertIn("通道号", error.exception.issue["message"])

    def test_sheet_grid_and_junctions(self):
        # 直接读取绘图文件。相同网名可能掩盖视觉上的交叉未接，故还需查实际导线的分段。
        with tempfile.TemporaryDirectory() as tmp:
            f = export(Path(tmp), self.new, self.cu)
            docs = stream(f.parent / "sch/Main/MCU.esch2")
        (sheet,) = (d for kind, d in docs.values() if kind == "SCH_PAGE")
        rects = list(sheet["RECT"].values())
        self.assertEqual(Counter(r["strokeStyle"] for r in rects), {"SOLID": 1, "DOT_DASH": 11})
        columns = {(15, 395), (405, 710), (720, 1100), (1110, 1495)}
        for row in (940, 230):
            self.assertEqual({(r["dotX1"], r["dotX2"]) for r in rects if r["dotY1"] == row}, columns)
        links = []
        points = Counter()
        for line in sheet["LINE"].values():
            x, y, u, v = (line[k] for k in ("startX", "startY", "endX", "endY"))
            self.assertTrue((x == u) ^ (y == v))
            self.assertTrue(all(i % 5 == 0 for i in (x, y, u, v)))
            links.append((min(x, u), min(y, v), max(x, u), max(y, v)))
            points.update(((x, y), (u, v)))
        self.assertEqual(len(links), len(sheet["WIRE"]))
        self.assertEqual(len(links), len(set(links)))
        for x, y, u, v in links:
            self.assertFalse(
                any(x <= a <= u and y <= b <= v and (x, y) != (a, b) != (u, v) for a, b in points)
            )
            if x == u:
                self.assertFalse(any(j == k and h < x < i and y < j < v for h, j, i, k in links))
        # 稳压器输入和地母线的十字交点必须各有四条实际相连的线段。
        self.assertEqual(points[1235, 855], 4)
        self.assertEqual(points[1335, 790], 4)

    def test_aligned_groups_and_copper(self):
        parts = {p["ref"]: p for p in self.new["board"]["parts"]}
        for axis, group in (
            ("y", ["R7", "R9"]),
            ("x", ["R8", "R9"]),
            ("y", ["FB1", "C14", "C10"]),
            ("x", ["C1", "C9"]),
            ("y", ["R3", "C9"]),
            ("y", ["C11", "C12"]),
        ):
            self.assertEqual(len({parts[ref][axis] for ref in group}), 1)
        vias = {name: (x, y) for name, x, y, _, _ in self.cu["vias"]}
        for i, j in (("PA3", "PA4"), ("PA8", "PA9")):
            self.assertEqual(vias[i][1], vias[j][1])
        self.assertEqual(self.cu["tracks"][:6], verified_copper(self.old)["tracks"][:6])
        for name in ("PA0", "PA1", "PA2"):
            (track,) = (t for t in self.cu["tracks"] if t[0] == name)
            self.assertEqual((track[1], len(track[3])), (1, 4))
            self.assertLessEqual(max(y for x, y in track[3]), 19.05)
        for name, layer, width, path in self.cu["tracks"]:
            self.assertTrue(all(math.dist(a, b) >= 0.24999 for a, b in zip(path, path[1:])))
            for a, b, c in zip(path, path[1:], path[2:]):
                dot = sum((y - x) * (z - y) for x, y, z in zip(a, b, c, strict=True))
                self.assertAlmostEqual(dot / math.dist(a, b) / math.dist(b, c), math.sqrt(0.5), places=5)
