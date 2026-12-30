"""可独立复用的双层板几何检查，既供 CLI 局部试算，也供 Classic 整板生成。

输入为实际毫米几何。顶层掩码 1、底层 2、双层通孔 3。局部试算没有完整网表，
只能证明传入的局部关系，绝不以局部通过代替全板连通或原生 DRC。
"""

from math import dist

import shapely
from shapely.geometry import LineString, Point
from shapely.ops import nearest_points

from .pill.landing import acute_edges


def xy(point):
    return [round(point.x, 6), round(point.y, 6)]


def check(rule_id, measured, issues):
    """固定字段供调用方按状态分支，故障保留对象、位置和原始数值。"""
    return {"id": rule_id, "status": "fail" if issues else "pass", "measured": measured, "issues": issues}


def edges(items):
    issues = acute_edges(items)
    return check("EDGE_ANGLE", {"acute_notches": len(issues)}, issues)


def copper_edges(core, peer, radius, other):
    """沿两处最近点的法线退至真实铜边。相交时返回同一个重叠点，供调用方定位。"""
    a, b = nearest_points(core, peer)
    length = a.distance(b)
    if length == 0:
        return [xy(a), xy(a)]
    first = min(radius, length)
    last = max(first, length - other)
    dx, dy = (b.x - a.x) / length, (b.y - a.y) / length
    return [[round(a.x + dx * d, 9), round(a.y + dy * d, 9)] for d in (first, last)]


def spacing(items, threshold, via_pad, *, axes):
    """直线、圆弧端帽、孔环及长圆孔按实际半径计算，避免用离散圆弧的弦高放大净距。"""
    keys = list(items)
    bounds = max(0.5, threshold, via_pad)
    bodies = [axes[k][0] for k in keys]
    largest = max(axes[k][1] for k in keys)
    # 空间索引只负责找可能相邻的中心几何，查询半径必须另外计入两件的铜宽。
    near = shapely.STRtree(bodies).query(bodies, predicate="dwithin",
                                          distance=[bounds + axes[k][1] + largest for k in keys])
    errors = [[], []]
    closest = [None, None]
    best = [float("inf"), float("inf")]
    for i, j in sorted(zip(*near)):
        if i >= j:
            continue
        a, b = keys[i], keys[j]
        n, face, _ = items[a]
        m, other, _ = items[b]
        if not (face & other):
            continue
        same = int(bool(n and n == m))
        # 空网定位孔互相独立。图元的数字索引与 TVS1.1 等实体焊盘名须分开处理。
        types = {key[0] for key in (a, b) if key[1:].isdecimal()}
        if same and ("V" not in types or "T" in types):
            continue
        limit = via_pad if same else threshold
        core, ra = axes[a]
        peer, rb = axes[b]
        # 仅去掉浮点减法的尾数，直接对照输入的限值，不更改工艺或客户规则。
        gap = round(max(0.0, core.distance(peer) - ra - rb), 12)
        if gap > bounds:
            continue
        bad = gap < limit
        if not bad and gap >= best[same]:
            continue
        data = {"objects": [a, b], "nets": [n, m], "layer_mask": face & other,
                "gap_mm": gap, "edges_mm": copper_edges(core, peer, ra, rb)}
        if bad:
            errors[same].append(data)
        if gap < best[same]:
            best[same], closest[same] = gap, data
    return [
        check(rule, {"limit_mm": limit, "closest": closest[i], "search_radius_mm": bounds}, errors[i])
        for i, (rule, limit) in enumerate((("COPPER_GAP", threshold), ("VIA_PAD", via_pad)))
    ]


def on_layer(tracks, vias, nets, face):
    """保护指定信号组的同层长段。只有列明的网络受约束，避免误伤必要的连接器换脚区。"""
    issues, lengths = [], {}
    for net in nets:
        total = 0.0
        for k, (name, layer, _, path) in enumerate(tracks):
            if name != net:
                continue
            if layer != face:
                issues.append({"net": net, "layer": layer, "object": f"T{k}", "xy_mm": path[0]})
            total += LineString(path).length
        for k, (name, x, y, _, _) in enumerate(vias):
            if name == net:
                issues.append({"net": net, "object": f"V{k}", "xy_mm": [x, y]})
        if not total:
            issues.append({"net": net, "reason": "missing_track"})
        lengths[net] = round(total, 5)
    return check("GROUP_LAYER", {"layer": face, "length_mm": lengths}, issues)


def branch(tracks, vias, trunk, via, outlet):
    """换层孔要落在指定主干的中心线上，另一面支路以孔心为端点。"""
    net, face, _, path = tracks[trunk]
    vnet, x, y, _, _ = vias[via]
    peer, other, _, end = tracks[outlet]
    offset = LineString(path).distance(Point(x, y))
    stub = min(dist((x, y), p) for p in (end[0], end[-1]))
    data = {"objects": [f"T{trunk}", f"V{via}", f"T{outlet}"], "net": net, "xy_mm": [x, y],
            "nets": [net, vnet, peer], "layers": [face, other],
            "axis_offset_mm": round(offset, 7), "outlet_offset_mm": round(stub, 7)}
    ok = net == vnet == peer and face != other and max(offset, stub) < 1e-5
    return check("BRANCH_VIA", data, [] if ok else [data])


def reference(tracks, indices, ground, layer):
    """检查整条线的实际宽度投影，不能只测中心线，也不能把两座分开的地岛相加。"""
    rails = [(idx, LineString(tracks[idx][3])) for idx in indices]
    face = max(shapely.get_parts(ground), key=lambda g: sum(line.intersection(g).length for _, line in rails),
               default=shapely.Polygon())
    errors, values = [], []
    for idx, line in rails:
        net, signal_layer, width, pts = tracks[idx]
        covered = face.covers(line)
        gap = line.difference(face).length
        margin = line.distance(face.boundary) - width / 2 if covered else None
        data = {"object": f"T{idx}", "net": net, "layer": signal_layer, "width_mm": width,
                "center_gap_mm": round(gap, 6),
                "edge_margin_mm": round(margin, 6) if margin is not None else None}
        if signal_layer == layer or margin is None or margin < -1e-6:
            affected = line.buffer(width / 2).difference(face)
            spot = affected.representative_point() if not affected.is_empty else Point(pts[0])
            errors.append({**data, "xy_mm": xy(spot), "reference_layer": layer})
        values.append(data)
    return check("SOLID_RETURN", {"layer": layer, "tracks": values}, errors)
