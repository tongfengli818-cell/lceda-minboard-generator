"""Classic 板的电气意图与几何检查。生成、离线核对与 CLI 复查共用相同计算。"""

import hashlib
import json
from math import dist
from pathlib import Path

import shapely
from shapely.geometry import LineString, Point

from ..chips import R8
from ..trace_rules import branch, check, edges, on_layer, reference, spacing, xy
from .constraints import GAP_MM, STEP, SWD_NETS, USB_NETS, USB_PITCH_MM, USB_WIDTH_MM, VIA_PAD_MM, VSS_CAPS, upper_io
from .flex import ports
from .geometry import pad_shape, shapes
from .plane import planes


def solids(plan, cu, *, axes=None):
    """按实际焊盘与孔环取图形。两个 USB 定位孔都无编号，需赋予不同的内部标记。"""
    items = {}
    for i, (key, net, mask, body) in enumerate(shapes(plan, cu, axes=axes)):
        if key != "禁布":
            items[key if not key.endswith(".") else f"{key}NPTH{i}"] = net, mask, body
    return items


def drill_clearance(parts, vias):
    """从参考区中扣除钻孔，禁止用过孔环中心的空孔充当连续参考地。"""
    holes = [Point(x, y).buffer(d / 2, quad_segs=24) for _, x, y, d, _ in vias]
    for p in parts:
        for pad in p["pads"]:
            d = pad["drill"]
            if d:
                holes.append(pad_shape(dict(pad, w=pad["slot"] or d, h=d,
                                           shape="OVAL" if pad["slot"] else "ELLIPSE")))
    return shapely.union_all(holes)


def header_checks(plan, parts):
    """实测同排孔距、跨排间距及针网分布，保留复用脚的物理位置。"""
    terminals = ports(plan)
    failures = []
    for ref in ("P1", "P2"):
        pads = parts[ref]["pads"]
        for a, b in zip(pads, pads[1:]):
            if abs(a["x"] - b["x"] - STEP) > 1e-6 or abs(a["y"] - b["y"]) > 1e-6:
                failures.append({"object": ref, "pin": b["pad"], "xy_mm": [b["x"], b["y"]]})
    pitch = parts["P1"]["y"] - parts["P2"]["y"]
    if abs(pitch - plan["board"]["row_pitch_mm"]) > 1e-6 or abs(pitch / STEP - round(pitch / STEP)) > 1e-6:
        failures.append({"objects": ["P1", "P2"], "actual_mm": pitch})
    return check("GPIO_HEADERS", {
        "gpio": len(terminals), "pitch_mm": STEP, "row_pitch_mm": round(pitch, 6),
        "by_port": {ref: sum(t["port"] == ref for t in terminals) for ref in ("P1", "P2", "P3", "P4")},
    }, failures)


def usb_checks(tracks, bottom):
    """主干按确定的端点成组，Type-C 连接器两面同名脚之间的局部换层不计入主干。"""
    rail = [LineString(t[3]) for t in tracks[:2]]
    center = rail[0].distance(rail[1])
    widths = [t[2] for t in tracks[:2]]
    data = {"nets": [t[0] for t in tracks[:2]], "layers": [t[1] for t in tracks[:2]], "widths_mm": widths,
            "min_axis_mm": round(center, 6), "min_gap_mm": round(center - sum(widths) / 2, 6),
            "lengths_mm": [round(t.length, 6) for t in rail]}
    ok = (data["nets"] == list(USB_NETS) and data["layers"] == [1, 1] and widths == [USB_WIDTH_MM] * 2
          and abs(center - USB_PITCH_MM) < 1e-6)
    return [check("USB_TRUNKS", data, [] if ok else [data]), reference(tracks, (0, 1), bottom, 2)]


def clock_branch(tracks, vias, pads):
    """从实际 PD1 背面焊点找换层孔，再对照 U1 到晶振的主干。"""
    def touches(points, ref):
        pad = pads[ref]
        return min(dist((pad["x"], pad["y"]), p) for p in (points[0], points[-1])) < 1e-5

    top = [k for k, (n, face, _, path) in enumerate(tracks)
           if n == "PD1" and face == 1 and touches(path, "U1.6")]
    back = [k for k, (n, face, _, path) in enumerate(tracks)
            if n == "PD1" and face == 2 and touches(path, "P4.2")]
    if len(top) == len(back) == 1:
        ends = tracks[back[0]][3]
        matches = [j for j, (n, x, y, _, _) in enumerate(vias)
                   if n == "PD1" and min(dist((x, y), pt) for pt in (ends[0], ends[-1])) < 1e-5]
        if len(matches) == 1:
            return branch(tracks, vias, top[0], matches[0], back[0])
    return check("BRANCH_VIA", {"top": top, "bottom": back},
                 [{"net": "PD1", "objects": ["U1.6", "P4.2"], "reason": "ambiguous_branch"}])


def ground_checks(plan, tracks, vias, pads, ground, bottom):
    """核对每个数字 VSS 专用地孔到相应电容负端间的实铜。完整 GND 接通另由连通分量复算。"""
    loops, failures = [], []
    for pin, ref in VSS_CAPS[plan["target"]].items():
        vss, cap = f"U1.{pin}", f"{ref}.2"
        a, b = pads[vss], pads[cap]
        source, target = (a["x"], a["y"]), (b["x"], b["y"])
        ends = [q[-1] for n, face, _, q in tracks if n == "GND" and face == 1 and dist(q[0], source) < 1e-5]
        ids = [(j, (x, y)) for j, (n, x, y, _, _) in enumerate(vias)
               if n == "GND" and any(dist((x, y), p) < 1e-5 for p in ends)]
        if len(ids) != 1 or a["net"] != "GND" or b["net"] != "GND":
            failures.append({"objects": [vss, cap], "xy_mm": source, "reason": "missing_vss_via"})
            continue
        index, start = ids[0]
        # 从孔壁而非空孔中心开始计算，路径上其他钻孔仍必须从实际铜区扣除。
        line = LineString([start, target])
        path = LineString([line.interpolate(vias[index][3] / 2).coords[0], target])
        gap = path.difference(bottom)
        row = {"objects": [vss, f"V{index}", cap], "layer": 2, "via_xy_mm": start,
               "return_mm": round(path.length, 6), "gap_mm": round(gap.length, 6)}
        loops.append(row)
        if gap.length > 1e-6:
            failures.append({**row, "xy_mm": xy(gap.representative_point())})
    direct, missing = 0, []
    for label, pad in pads.items():
        if pad["net"] != "GND" or pad["drill"]:
            continue
        face = pad["face"]
        if ground[face].intersection(pad_shape(pad)).area > 1e-7:
            direct += 1
        else:
            missing.append({"object": label, "layer": face, "xy_mm": [pad["x"], pad["y"]]})
    return [check("DECOUPLING_RETURN", {"loops": loops}, failures),
            check("GROUND_CONTACT", {"smd_in_pour": direct, "stitch_vias": sum(v[0] == "GND" for v in vias)}, missing)]


def classic(plan, cu, *, ground=None):
    """只接受生成器求出的实体图元及原生实铜，其他工程使用独立的局部检查接口。"""
    parts = {p["ref"]: p for p in plan["board"]["parts"]}
    pads = {f"{p['ref']}.{a['pad']}": dict(a, face=p["layer"])
            for p in parts.values() for a in p["pads"] if a["pad"]}
    tracks, vias = cu["tracks"], cu["vias"]
    axes = {}
    items = solids(plan, cu, axes=axes)
    if ground is None:
        ground = planes(cu["filled"])
    group = upper_io(plan["target"] == R8.name) + SWD_NETS
    bottom = ground[2].difference(drill_clearance(parts.values(), vias))
    return [
        header_checks(plan, parts), *spacing(items, GAP_MM, VIA_PAD_MM, axes=axes), edges(items),
        on_layer(tracks, vias, group, 1), *usb_checks(tracks, bottom),
        clock_branch(tracks, vias, pads), *ground_checks(plan, tracks, vias, pads, ground, bottom),
    ]


def native_checks(result, nets):
    """只接收本次由 verify() 实读的结果。离线命令不读取此前保存的通过标记。"""
    if result is None:
        return [{"id": k, "status": "not_run", "measured": {}, "issues": []}
                for k in ("R02_RULES", "NATIVE_DRC")]
    rules = result["rules"]
    raw = json.loads(Path(__file__).with_name("r02_rules.json").read_bytes())
    ref = json.dumps(raw["configuration"], ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    unchanged = (rules["configuration_sha256"] == hashlib.sha256(ref.encode("utf8")).hexdigest()
                 and rules["unchanged_on_repour"] and rules["default_nets"] == nets
                 and not rules["net_pair_overrides"] and not rules["region_overrides"])
    data = {k: result[k] for k in ("client", "pcb", "after_repour", "schematic_issues", "board_link", "pins", "nets")}
    ok = (result["ok"] and data["board_link"] and data["nets"] == nets and data["schematic_issues"] == 0
          and all(data[k]["drc"] == "passed" and data[k]["issues"] == data[k]["ratlines"] == 0
                  for k in ("pcb", "after_repour")))
    return [check("R02_RULES", rules, [] if unchanged else [rules]),
            check("NATIVE_DRC", data, [] if ok else [data])]
