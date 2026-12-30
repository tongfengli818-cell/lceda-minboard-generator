"""从实际原生图元核对可变尺寸 Classic 的针号、网络、网格和电源标识。"""

import copy
import hashlib
import itertools
import json
import unittest
from collections import Counter, defaultdict

from minboard.chips import C8, R8
from minboard.eprj import identity
from minboard.pill.design import CLASSIC, MINI, PROFILE
from minboard.pill.design import build as fixed_build
from minboard.pill.flex import NOMINAL, build, ports
from minboard.pill.sheet import sheet_and_channels
from minboard.pill.symbols import symbol


def records(document):
    """直接解析生成的原生记录，不使用绘图端缓存的 ends 或 links。"""
    rows = defaultdict(dict)
    for line in document.lines[1:]:
        head, value = line.rstrip("|\n").split("||", 1)
        h = json.loads(head)
        rows[h["type"]][h["id"]] = json.loads(value)
    return rows


def attributes(rows):
    result = defaultdict(dict)
    for value in rows["ATTR"].values():
        result[value["parentId"]][value["key"]] = value["value"]
    return result


class R8SheetTests(unittest.TestCase):
    def sheet(self, cpu=R8, size=None, plan=None):
        plan = plan or build(cpu, size or NOMINAL[cpu.name])
        doc, channels = sheet_and_channels(plan, identity(plan))
        return plan, records(doc), channels

    def test_external_columns_keep_left_anchor_and_size(self):
        """检查真实文本锚点。排针和 U1 两侧各自成列，右侧同样左对齐，换封装不缩字号。"""
        for cpu, side, headers in ((C8, 12, 39), (R8, 16, 56)):
            for size in (NOMINAL[cpu.name], (NOMINAL[cpu.name][0] + 4.01, NOMINAL[cpu.name][1] + 2.54)):
                _, rows, _ = self.sheet(cpu, size)
                fields = attributes(rows)
                external = [a for a in rows["ATTR"].values()
                            if a["key"] == "Name" and "Designator" not in fields[a["parentId"]]]
                for x, count in ((25, side), (365, side), (430, headers)):
                    labels = [a for a in external if a["x"] == x and a["y"] > 240]
                    self.assertEqual(len(labels), count)
                    self.assertTrue(all(a["align"] == "LEFT_MIDDLE" and a["fontSize"] == 7
                                        and a["valueVisible"] and a["value"] == a["value"].strip()
                                        for a in labels))

    def test_vertical_net_names_read_up_and_align_on_chip_end(self):
        """从原生端口找上下两排，避免只验固定图上的一两个文字或误改符号内部文字。"""
        for cpu, count in ((C8, 12), (R8, 16)):
            _, rows, _ = self.sheet(cpu)
            fields = attributes(rows)
            u1 = next(c for key, c in rows["COMPONENT"].items() if fields[key].get("Designator") == "U1")
            for sign, anchor in ((1, "LEFT_MIDDLE"), (-1, "RIGHT_MIDDLE")):
                markers = {k: c for k, c in rows["COMPONENT"].items()
                           if "Designator" not in fields[k] and abs(c["x"] - u1["x"]) < 80
                           and sign * (c["y"] - u1["y"]) in (130, 135)}
                names = [a for a in rows["ATTR"].values() if a["key"] == "Name" and a["parentId"] in markers]
                self.assertEqual(len(markers), count)
                self.assertEqual(len(names), count)
                self.assertEqual({a["y"] for a in names}, {u1["y"] + sign * 160})
                for a in names:
                    self.assertEqual(a["x"], markers[a["parentId"]]["x"])
                    self.assertEqual((a["rotation"], a["align"], a["fontSize"]), (90, anchor, 7))
                    self.assertEqual(a["value"].strip(), a["value"])

    def test_sheet_anchor_change_retains_older_profiles(self):
        """回读先前生成件时保留其文字，禁止把已交付的旧位置误判为用户改动。"""
        for cpu, count in ((C8, 12), (R8, 16)):
            plan = build(cpu, NOMINAL[cpu.name])
            for rev in (1, 2, 3, 4):
                plan["routing"] = {} if rev == 1 else {"revision": rev}
                _, rows, _ = self.sheet(cpu, plan=plan)
                fields = attributes(rows)
                u1 = next(c for k, c in rows["COMPONENT"].items() if fields[k].get("Designator") == "U1")
                y = u1["y"] - (185 if rev < 4 else 160)
                names = [a for a in rows["ATTR"].values() if a["key"] == "Name" and a.get("y") == y
                         and abs(a["x"] - u1["x"]) < 80 and a["rotation"] == 90]
                self.assertEqual(len(names), count)
                self.assertEqual({a["align"] for a in names}, {"LEFT_MIDDLE" if rev < 4 else "RIGHT_MIDDLE"})

    def test_discrete_labels_follow_pin_direction(self):
        """按原生图页的坐标检查分立器件文字，旋转后的电阻依然从右侧读数。"""
        for cpu in (C8, R8):
            _, rows, _ = self.sheet(cpu)
            labels = defaultdict(dict)
            for attr in rows["ATTR"].values():
                labels[attr["parentId"]][attr["key"]] = attr
            for key, instance in rows["COMPONENT"].items():
                fields = labels[key]
                ref = fields.get("Designator", {}).get("value", "")
                if ref not in ("FB1", "D4") and not ref.startswith(("C", "R")):
                    continue
                a, b = fields["Designator"], fields["Name"]
                x, y = instance["x"], instance["y"]
                self.assertEqual(a["align"], "LEFT_MIDDLE")
                self.assertEqual(b["align"], "LEFT_MIDDLE")
                if ref in ("FB1", "D4"):
                    self.assertTrue(a["x"] < x < b["x"])
                    self.assertEqual(a["y"], b["y"])
                    self.assertGreater(a["y"], y)
                else:
                    self.assertEqual(a["x"], b["x"])
                    self.assertGreater(a["x"], x)
                    self.assertTrue(a["y"] > y > b["y"])

    def test_all_physical_pins_follow_emitted_symbols_and_wires(self):
        # 从 PIN 的物理编号及实例旋转独立还原端点，再与实际 WIRE.NET 对照。
        for cpu in (C8, R8):
            with self.subTest(cpu=cpu.name):
                plan, rows, channels = self.sheet(cpu)
                attrs = attributes(rows)
                nodes = {}
                segments = []
                for line in rows["LINE"].values():
                    net = attrs[line["lineGroup"]]["NET"]
                    a = line["startX"], line["startY"]
                    b = line["endX"], line["endY"]
                    self.assertNotEqual(a, b)
                    self.assertTrue((a[0] == b[0]) ^ (a[1] == b[1]))
                    self.assertTrue(all(v % 5 == 0 for v in (*a, *b)))
                    for pos in (a, b):
                        self.assertEqual(nodes.setdefault(pos, net), net)
                    segments.append((net, a, b))
                parts = {p["ref"]: p for p in plan["board"]["parts"]}
                actual = {}
                for cid, inst in rows["COMPONENT"].items():
                    ref = attrs[cid].get("Designator")
                    if ref is None:
                        continue
                    sym = records(symbol(parts[ref]))
                    names = attributes(sym)
                    sign = -1 if inst["rotation"] == 180 else 1
                    for pin_id, pin in sym["PIN"].items():
                        number = int(names[pin_id]["Pin Number"])
                        pos = inst["x"] + sign * pin["x"], inst["y"] + sign * pin["y"]
                        actual[ref, number] = nodes.get(pos)
                        expected = parts[ref]["pads"][number - 1]["net"] or None
                        self.assertEqual(actual[ref, number], expected, (ref, number))
                        if expected is None:
                            self.assertEqual(attrs[f"{cid}-{pin_id}"].get("NO_CONNECT"), "yes")
                # Type-C 的两个 NPTH 定位孔不属于原理图电气引脚。
                expected = {
                    (p["ref"], a["pad"]) for p in parts.values() for a in p["pads"] if not a.get("npth")
                }
                self.assertEqual(set(actual), expected)
                self.assertEqual(set(channels), set(parts))
                self.assertEqual(len(set(channels.values())), len(parts))
                self.assertEqual(len(ports(plan)), 51 if cpu == R8 else 37)
                # 无图面上的导线交叉；同网分叉必须在两段中都已切为真实端点。
                for i, (net, a, b) in enumerate(segments):
                    for other, c, d in segments[i + 1 :]:
                        if (a[0] == b[0]) == (c[0] == d[0]):
                            continue
                        vertical = a[0] == b[0]
                        cross = (a[0], c[1]) if vertical else (c[0], a[1])
                        if all(min(x, y) <= p <= max(x, y) for p, x, y in zip(cross, a, b)) and all(
                            min(x, y) <= p <= max(x, y) for p, x, y in zip(cross, c, d)
                        ):
                            self.assertEqual(net, other)
                            self.assertIn(cross, (a, b))
                            self.assertIn(cross, (c, d))

    def test_r8_pin_names_and_numbers_come_from_physical_table(self):
        plan = build(R8, NOMINAL[R8.name])
        part = next(p for p in plan["board"]["parts"] if p["ref"] == "U1")
        rows = records(symbol(part))
        attrs = attributes(rows)
        actual = {int(attrs[k]["Pin Number"]): attrs[k]["Pin Name"] for k in rows["PIN"]}
        self.assertEqual(actual, dict(enumerate(R8.pins, 1)))
        self.assertEqual(len({(p["x"], p["y"]) for p in rows["PIN"].values()}), 64)

    def test_physical_top_view_rows_and_body(self):
        """从原生 PIN 字段反推顶视图方向和针距，检查方形本体及网格。"""
        for cpu in (C8, R8):
            plan, sheet, _ = self.sheet(cpu)
            part = next(p for p in plan["board"]["parts"] if p["ref"] == "U1")
            rows = records(symbol(part))
            attrs = attributes(rows)
            numbered = {int(attrs[k]["Pin Number"]): p for k, p in rows["PIN"].items()}
            size = len(cpu.pins) // 4
            [body] = list(rows["RECT"].values())
            self.assertEqual(body["dotX2"] - body["dotX1"], body["dotY1"] - body["dotY2"])
            self.assertEqual(len(numbered), len(cpu.pins))
            for edge, (angle, dx, dy) in enumerate(((0, 0, -10), (90, 10, 0), (180, 0, 10), (270, -10, 0))):
                line = [numbered[1 + edge * size + i] for i in range(size)]
                for pin in line:
                    self.assertEqual(pin["rotation"], angle)
                    self.assertEqual(pin["length"], 20)
                    self.assertEqual(pin["x"] % 5, 0)
                    self.assertEqual(pin["y"] % 5, 0)
                    x = pin["x"] + (dy != 0) * (pin["length"] if angle == 0 else -pin["length"])
                    y = pin["y"] + (dx != 0) * (pin["length"] if angle == 90 else -pin["length"])
                    self.assertEqual(
                        (x, y, x, y)[edge], (body["dotX1"], body["dotY2"], body["dotX2"], body["dotY1"])[edge]
                    )
                for a, b in itertools.pairwise(line):
                    self.assertEqual((b["x"] - a["x"], b["y"] - a["y"]), (dx, dy))
            first = numbered[1]
            self.assertTrue(first["x"] < 0 < first["y"])
            fixed = attributes(sheet)
            ref = next(k for k in sheet["COMPONENT"] if fixed[k].get("Designator") == "U1")
            inst = sheet["COMPONENT"][ref]
            labels = {a["key"]: a for a in sheet["ATTR"].values() if a["parentId"] == ref}
            for axis in ("x", "y"):
                center = (body["dot" + axis.upper() + "1"] + body["dot" + axis.upper() + "2"]) / 2
                self.assertEqual(labels["Name"][axis], inst[axis] + center)
            self.assertEqual(labels["Name"]["align"], "CENTER_MIDDLE")
            self.assertGreater(labels["Designator"]["y"], inst["y"] + body["dotY1"])
            self.assertEqual(inst["rotation"], 0)
            self.assertFalse(inst["isMirror"])

    def test_channel_id_avoids_reserved_alpha_decimal_names(self):
        """两块历史失败样本的组件 ID 曾被专业版解析成 $1a3 和 $1cfcda10。"""
        from minboard.eprj import uid
        from minboard.pill.sheet import instance_id

        for sheet, ref, old in (
            ("bc01a9da1a13b04b", "P2", "a624874816763427"),
            ("9494b48e33ce32d5", "C11", "cfcda69284690607"),
        ):
            self.assertEqual(uid(sheet, ref), old)
            self.assertRegex(instance_id(sheet, ref), r"^1c[0-9a-f]{14}$")
        for cpu in (C8, R8):
            _, rows, _ = self.sheet(cpu)
            labels = attributes(rows)
            for cid in rows["COMPONENT"]:
                if labels[cid].get("Designator"):
                    self.assertRegex(cid, r"^1c[0-9a-f]{14}$")

    def test_flags_are_native_global_net_instances(self):
        for cpu, total, ground in ((C8, 45, 20), (R8, 50, 23)):
            _, rows, _ = self.sheet(cpu)
            attrs = attributes(rows)
            flags = [a for a in attrs.values() if "Global Net Name" in a]
            self.assertEqual(len(flags), total)
            self.assertEqual(sum(a["Global Net Name"] == "GND" for a in flags), ground)
            for a in flags:
                self.assertEqual(a["Global Net Name"], a["Name"])

    def test_r8_headers_read_actual_plan_instead_of_literal_sequence(self):
        plan = build(R8, NOMINAL[R8.name])
        changed = copy.deepcopy(plan)
        header = next(p for p in changed["board"]["parts"] if p["ref"] == "P1")
        header["pads"][6]["net"], header["pads"][7]["net"] = "PC1", "PC0"
        _, rows, _ = self.sheet(plan=changed)
        attrs = attributes(rows)
        by_xy = {(c["x"], c["y"]): attrs[k] for k, c in rows["COMPONENT"].items() if "Name" in attrs[k]}
        self.assertEqual(by_xy[490, 995]["Name"], "PC1")
        self.assertEqual(by_xy[490, 985]["Name"], "PC0")

    def test_dimensions_and_four_columns_follow_new_plan(self):
        for cpu in (C8, R8):
            w, h = NOMINAL[cpu.name]
            _, rows, _ = self.sheet(cpu, (w + 5.08, h + 2.54))
            texts = [t["value"] for t in rows["TEXT"].values()]
            self.assertTrue(any(f"{w + 5.08:g} × {h + 2.54:g} mm" in t for t in texts))
            self.assertEqual(
                Counter(r["strokeStyle"] for r in rows["RECT"].values()), {"SOLID": 1, "DOT_DASH": 11}
            )
            top = 1140 if cpu == R8 else 940
            self.assertEqual(
                {(r["dotX1"], r["dotX2"]) for r in rows["RECT"].values() if r["dotY1"] == top},
                {(15, 395), (405, 710), (720, 1100), (1110, 1495)},
            )

    def test_header_rows_and_neighboring_panel_gaps_are_two_grid_steps(self):
        """检查实际符号针行和各列、行之间的相邻虚线边线，单位为 10 mil。"""
        for cpu in (C8, R8):
            plan, rows, _ = self.sheet(cpu)
            for part in plan["board"]["parts"]:
                if part["ref"] in ("P1", "P2", "P3", "P4", "JP1"):
                    levels = sorted({pin["y"] for pin in records(symbol(part))["PIN"].values()})
                    self.assertEqual(len(levels), 3 if part["ref"] == "JP1" else len(part["pads"]))
                    self.assertTrue(all(y - x == 10 for x, y in itertools.pairwise(levels)))
            rects = [r for r in rows["RECT"].values() if r["strokeStyle"] == "DOT_DASH"]
            for direction in ("horizontal", "vertical"):
                if direction == "horizontal":
                    a, b, c, d = "dotX1", "dotX2", "dotY2", "dotY1"
                else:
                    a, b, c, d = "dotY2", "dotY1", "dotX1", "dotX2"
                # 每两个边线坐标中间取一个截面，避免只检查第一列而漏掉错层分区。
                bands = sorted({r[k] for r in rects for k in (c, d)})
                for low, high in itertools.pairwise(bands):
                    intervals = sorted((r[a], r[b]) for r in rects if r[c] <= (low + high) / 2 <= r[d])
                    for before, after in itertools.pairwise(intervals):
                        self.assertEqual(after[0] - before[1], 10)

    def test_new_profile_requires_current_schema_and_revision(self):
        for key, value in (
            ("schema", 2),
            ("schema", 3.0),
            ("revision", 1),
            ("revision", 2.0),
            ("package", "QFN64"),
        ):
            plan = build(R8, NOMINAL[R8.name])
            plan[key] = value
            with self.subTest(key=key), self.assertRaises(ValueError):
                sheet_and_channels(plan, identity(plan))

    def test_legacy_sheet_bytes_remain_unchanged(self):
        # 记录于 MB v2 工作树、此次修改之前；固定模板不得因新增 profile 而漂移。
        expected = {
            (CLASSIC, 1): "ae2bee70b8d6a73c565ad8d04faec94d4a355f493918cbf42b60500f8d457b00",
            (CLASSIC, 2): "368c17deec937c86f6b4cc7db3f5e8c9508f6c6c0a37c78c7545919f6ff93547",
            (MINI, 1): "d74d2ffcc83c404374b2760667767a108b8f7a9cea9c3ad77952b8aad59f3062",
            (PROFILE, 1): "bb6d2e4fa383eeb33f6491a8a8995ef8a28fd03ccedbcaceb15c658ae0576bd0",
        }
        for (profile, revision), digest in expected.items():
            plan = fixed_build(profile, revision=revision)
            doc, _ = sheet_and_channels(plan, identity(plan))
            self.assertEqual(hashlib.sha256("".join(doc.lines).encode()).hexdigest(), digest)

    def test_sheet_does_not_modify_shared_plan(self):
        plan = build(R8, NOMINAL[R8.name])
        before = copy.deepcopy(plan)
        sheet_and_channels(plan, identity(plan))
        self.assertEqual(plan, before)


if __name__ == "__main__":
    unittest.main()
