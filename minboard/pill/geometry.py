"""Classic 的毫米级铜边与连通检查。搜索网格不替代真实焊盘，静态结果不能替代客户端。"""

import itertools
import json
from collections import defaultdict
from math import isclose

import shapely
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, box

from ..chips import Conflict
from .constraints import EDGE_MM, GAP_MM, TRACK_MM, VIA_DRILL_MM, VIA_OUTER_MM, VIA_PAD_MM


def pad_shape(p):
    """检查旋转矩形、圆盘和 USB 外壳槽的投影；NPTH 无网络且不能穿线。"""
    x, y, w, h = (p[k] for k in ("x", "y", "w", "h"))
    if p["shape"] == "ELLIPSE":
        return Point(x, y).buffer(w / 2, quad_segs=32)
    if p["shape"] == "OVAL":
        delta = (w - h) / 2
        shape = LineString([(x - delta, y), (x + delta, y)]).buffer(h / 2, quad_segs=32)
    else:
        shape = box(x - w / 2, y - h / 2, x + w / 2, y + h / 2)
    return rotate(shape, p["a"], origin=(x, y))


def pad_axis(p):
    """以中心或线段加半径表达圆形及长圆焊盘。矩形直接返回旋转后的实边与零半径。"""
    x, y, w, h = (p[k] for k in ("x", "y", "w", "h"))
    if p["shape"] == "ELLIPSE":
        return Point(x, y), w / 2
    if p["shape"] == "OVAL":
        dx = (w - h) / 2
        core = LineString([(x - dx, y), (x + dx, y)])
        return rotate(core, p["a"], origin=(x, y)), h / 2
    return pad_shape(p), 0.0


def shapes(plan, cu, *, axes=None):
    """返回 (图元标记，网络，层掩码，平面铜形状)。通孔在顶底同时占位。"""
    for part in plan["board"]["parts"]:
        ref = part["ref"]
        for p in part["pads"]:
            key = f"{ref}.{p['pad']}"
            if axes is not None:
                # 无编号定位孔在同一器件上可有多个，必须保留各自的实物坐标。
                if key.endswith("."):
                    key += f"NPTH{len(axes)}"
                axes[key] = pad_axis(p)
            yield key, p["net"], 3 if p["drill"] else part["layer"], pad_shape(p)
        if ref == "X2":
            x, y = part["x"], part["y"]
            yield "禁布", "", 1, box(x - 0.75, y - 0.9, x + 0.75, y + 0.9)
    for i, (net, layer, width, points) in enumerate(cu["tracks"]):
        axis = LineString(points)
        if axes is not None:
            axes[f"T{i}"] = axis, width / 2
        yield f"T{i}", net, layer, axis.buffer(width / 2, quad_segs=24)
    for i, (net, x, y, drill, outer) in enumerate(cu["vias"]):
        center = Point(x, y)
        if axes is not None:
            axes[f"V{i}"] = center, outer / 2
        yield f"V{i}", net, 3, center.buffer(outer / 2, quad_segs=24)


def frame(board):
    w, h = board["width_mm"], board["height_mm"]
    if board.get("rectangular_core"):
        return box(0, 0, w, h)
    return Polygon(
        [(0, 0.4), (0.4, 0), (w - 0.4, 0), (w, 0.4), (w, h - 0.4), (w - 0.4, h), (0.4, h), (0, h - 0.4)]
    )


def assembly(plan):
    """从封装本体轮廓检查同面装配与异件钻孔。只做二维投影，不假设三维高度。"""
    from .board import footprint

    board = plan["board"]
    border = frame(board).buffer(0.00001)
    bodies, holes = [], []
    for part in board["parts"]:
        ref = part["ref"]
        for pad in part["pads"]:
            d = pad["drill"]
            if d:
                hole = dict(pad, w=pad["slot"] or d, h=d, shape="OVAL" if pad["slot"] else "ELLIPSE")
                holes.append((ref, pad_shape(hole)))
        if not part["fit"]:
            continue
        # P3 是弯排针，装配层标出针座；另以丝印矩形给出的偏置塑壳检查实际插拔端。
        shapes = []
        for line in footprint(part, revision=2).lines[1:]:
            header, raw = line.rstrip("|\n").split("||", 1)
            if json.loads(header)["type"] != "POLY":
                continue
            poly = json.loads(raw)
            if poly["layerId"] != (3 if ref == "P3" else 9) or len(poly["path"]) != 11:
                continue
            xy = [v * 0.0254 for v in poly["path"] if v != "L"]
            body = Polygon(zip(xy[::2], xy[1::2], strict=True))
            shapes.append(translate(rotate(body, part["angle"], origin=(0, 0)), part["x"], part["y"]))
        if len(shapes) != 1 or not border.covers(shapes[0]):
            raise Conflict("ASSEMBLY", f"{ref} 缺少唯一的本体投影或本体超出板框。")
        bodies.append((ref, part["layer"], shapes[0]))
    for i, (ref, layer, body) in enumerate(bodies):
        for peer, face, other in bodies[:i]:
            if layer == face and body.intersection(other).area > 1e-7:
                raise Conflict("ASSEMBLY", f"{ref} 与 {peer} 同面本体投影重叠。")
        for peer, hole in holes:
            if peer != ref and body.intersects(hole):
                raise Conflict("ASSEMBLY", f"{peer} 的钻孔穿过 {ref} 本体。")
    return {"bodies": len(bodies), "drilled_pads": len(holes), "collisions": 0}


def validate(plan, cu, *, ground=None):
    """查全体铜边、孔环、非地网络的真实连接分量；给出地铜时连同地网一起复算。"""
    b = plan["board"]
    nets = set(b["nets"])
    for n, layer, width, pts in cu["tracks"]:
        if n not in nets or layer not in (1, 2) or not TRACK_MM <= width <= 0.6 or len(pts) < 2:
            raise Conflict("TRACK", f"{n} 线层、端点或线宽不符。")
        for p, q in itertools.pairwise(pts):
            dx, dy = (abs(x - y) for x, y in zip(p, q, strict=True))
            if max(dx, dy) < 1e-6 or (dx and dy and not isclose(dx, dy, abs_tol=1e-6)):
                raise Conflict("TRACK_ANGLE", f"{n} 走线不是直线或 45 度。", points=[p, q])
    for n, x, y, hole, outer in cu["vias"]:
        if n not in nets or hole != VIA_DRILL_MM or not VIA_OUTER_MM[0] <= outer <= VIA_OUTER_MM[1]:
            raise Conflict("VIA", "通孔网络或尺寸错误。", net=n)
    items = list(shapes(plan, cu))
    edge = frame(b).buffer(-EDGE_MM)
    if ground:
        for layer in (1, 2):
            items.extend(("*", "GND", layer, area) for area in shapely.get_parts(ground[layer]))
    copper = [row[3] for row in items]
    tree = shapely.STRtree(copper)
    near = tree.query(copper, predicate="dwithin", distance=0.26)
    groups = [{i} for i in range(len(items))]
    issues = []
    smallest = 1
    for i, (k, n, face, g) in enumerate(items):
        if k != "*" and not edge.covers(g):
            issues.append((k, n, "板边"))
    for i, j in zip(*near):
        if i >= j:
            continue
        k, n, face, g = items[i]
        h, m, z, f = items[j]
        if not (face & z):
            continue
        gap = g.distance(f)
        if k == "禁布" or h == "禁布":
            # FC-135 的两侧焊盘紧邻禁布边，中央不能有任何走线、过孔或铺铜侵入。
            if (h if k == "禁布" else k).startswith(("T", "V", "*")) and g.intersection(f).area > 1e-7:
                issues.append((k, h, "晶体禁布"))
            continue
        if n == m and n:
            if (
                (k.startswith("V") or h.startswith("V"))
                and not k.startswith(("T", "*"))
                and not h.startswith(("T", "*"))
                and gap < VIA_PAD_MM
            ):
                issues.append((k, h, "同网盘中孔", round(gap, 4)))
            if gap < 1e-6 and groups[i] is not groups[j]:
                combined = groups[i] | groups[j]
                for member in combined:
                    groups[member] = combined
        else:
            smallest = min(smallest, gap)
            if round(gap, 12) < GAP_MM:
                issues.append((k, n, h, m, round(gap, 5)))
    if issues:
        raise Conflict("COPPER_CLEARANCE", "实物铜边、孔环或板边检查未通过。", collisions=issues[:15])
    sets = defaultdict(set)
    for i, (k, n, face, g) in enumerate(items):
        if n and (ground or n != "GND") and k != "*":
            sets[n].add(min(groups[i]))
    broken = {n: [[items[i][0] for i in sorted(groups[j])] for j in v] for n, v in sets.items() if len(v) > 1}
    if broken:
        raise Conflict("COPPER_OPEN", "铜层存在未接通的端点或独立线段。", groups=broken)
    # 核心板在 layout 已逐个核对轴向封装包络。Classic 另含 USB、晶体等实际机械体。
    checked = {"envelopes": len(b["parts"])} if b.get("rectangular_core") else assembly(plan)
    return {"nets": len(sets), "min_clearance_mm": round(smallest, 5), "assembly": checked}
