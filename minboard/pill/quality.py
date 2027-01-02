"""给已布通的 Classic 方案量线、量孔和量底层地。只比较同一电路、封装和板框的合法解。

正面线段去掉本网络的盘内及孔环内部分，再沿实际线宽在底层最大一片钻后 GND 上取交集。
这能识别压在狭缝、过孔或碎铜上的线段。指标不含介质参数，不代表阻抗或电磁仿真。
"""

from collections import Counter, defaultdict
from itertools import pairwise
from math import hypot

import shapely
from shapely.geometry import LineString, Point, Polygon

from ..chips import Conflict
from .geometry import shapes
from .plane import planes
from .policy import drill_clearance


def _turns(lines, contacts):
    """先把 T 形分支拆成节点，再数度为 2 的转角。折点落在同网盘孔内的部分不计。"""
    neighbors = defaultdict(set)
    for line in shapely.get_parts(shapely.union_all(lines)):
        for a, b in pairwise(line.coords):
            if a != b:
                neighbors[a].add(b)
                neighbors[b].add(a)
    count = 0
    for p, ends in neighbors.items():
        if len(ends) != 2 or contacts.covers(Point(p)):
            continue
        a, b = ends
        dx, dy = a[0] - p[0], a[1] - p[1]
        u, v = b[0] - p[0], b[1] - p[1]
        if abs(dx * v - dy * u) > 1e-5 * hypot(dx, dy) * hypot(u, v):
            count += 1
    return count


def bottom_region(plan, cu, ground):
    """合并实铺、GND 铜线、焊盘、孔环，减全板圆孔与金属化槽。不能把不同岛的面积相加。"""
    bottom = [ground[2]]
    for _, net, mask, geom in shapes(plan, cu):
        if net == "GND" and mask & 2:
            bottom.append(geom)
    holes = drill_clearance(plan["board"]["parts"], cu["vias"])
    parts = shapely.get_parts(shapely.union_all(bottom).difference(holes))
    return max(parts, key=lambda geom: geom.area, default=Polygon())


def _contacts(plan, cu):
    """通孔盘同时占两层，SMD 只切掉其所在层的内部线段。"""
    regions = defaultdict(list)
    bare = {"tracks": [], "vias": cu["vias"]}
    for _, net, mask, body in shapes(plan, bare):
        if net and net != "GND":
            for layer in (1, 2):
                if mask & layer:
                    regions[net, layer].append(body)
    return {key: shapely.union_all(group) for key, group in regions.items()}


def measure(plan, cu, *, ground=None):
    """统一用 mm。长度按铜线中心线计，含电源、排除地线、孔深及铺铜，孔数分地与非地。"""
    if ground is None:
        ground = planes(cu["filled"])
    region = bottom_region(plan, cu, ground)
    if region.is_empty:
        raise Conflict("ROUTE_PLANE", "缺少可测量的底层主地铜。")
    contacts, axes, inset = _contacts(plan, cu), defaultdict(list), {}
    via = Counter(n for n, *_ in cu["vias"])
    rows = defaultdict(Counter)
    for net, layer, width, points in cu["tracks"]:
        if net == "GND":
            continue
        path = LineString(points)
        axes[net, layer].append(path)
        exposed = path.difference(contacts.get((net, layer), Polygon()))
        row = rows[net]
        row["length_mm"] += path.length
        row["bottom_mm"] += path.length if layer == 2 else 0.0
        row["exposed_mm"] += exposed.length
        if layer == 1:
            if width not in inset:
                # 参考区向内退半个线宽，中心线在内时才把整条线宽计作有地覆盖。
                inset[width] = region.buffer(-width / 2, quad_segs=16)
            row["covered_mm"] += exposed.intersection(inset[width]).length
    for (net, layer), lines in axes.items():
        rows[net]["bends"] += _turns(lines, contacts.get((net, layer), Polygon()))
    for net, count in via.items():
        if net != "GND":
            rows[net]["vias"] = count

    def summary(row):
        exposed = row["exposed_mm"]
        return {
            "length_mm": round(row["length_mm"], 4), "bottom_mm": round(row["bottom_mm"], 4),
            "bends": row["bends"], "vias": row["vias"],
            "exposed_mm": round(exposed, 4), "covered_mm": round(row["covered_mm"], 4),
            "support_pct": round(100 * row["covered_mm"] / exposed, 4) if exposed else None,
        }

    totals = Counter()
    for row in rows.values():
        totals.update(row)
    return {
        "total": {**summary(totals), "ground_vias": via["GND"], "main_ground_mm2": round(region.area, 4)},
        "net": {net: summary(rows[net]) for net in sorted(rows)},
    }


def changes(before, after):
    """所有项都朝好方向时才替换原走法。这里不用加权总分抵消新增过孔或损失的参考地。"""
    if before["support_pct"] is None or after["support_pct"] is None:
        return False, ["unmeasurable"]
    more = [k for k in ("vias", "bends", "bottom_mm", "length_mm") if after[k] > before[k]]
    if after["support_pct"] < before["support_pct"]:
        more.append("support_pct")
    better = any(after[k] != before[k] for k in ("vias", "bends", "bottom_mm", "length_mm", "support_pct"))
    return better and not more, more if more or better else ["unchanged"]
