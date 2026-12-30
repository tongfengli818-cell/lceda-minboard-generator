"""铜边最终复核。按同层实物并集找缺口，只微调仍有问题的走线，原有焊盘、孔位与分支不动。"""

from collections import defaultdict
from math import acos, degrees, dist

import shapely
from shapely.geometry import LineString, Point

from .entries import bends, notches, simplify


def acute_edges(items):
    """对同网金属合并后按外缘找尖角。图元名只用于定位，不靠编号或标称转角判定。"""
    groups = defaultdict(list)
    for key, (net, mask, shape) in items.items():
        if net:
            for face in (1, 2):
                if face & mask:
                    groups[net, face].append((key, shape))
    result = []
    for (net, face), group in groups.items():
        for pt, cosine in notches(shapely.union_all([g for _, g in group])):
            result.append({
                "net": net, "layer": face, "xy_mm": [round(pt.x, 6), round(pt.y, 6)],
                "angle_deg": round(degrees(acos(cosine)), 2),
                "objects": [k for k, g in group if g.distance(pt) < 0.0001],
            })
    return result


def approaches(points, base, joins):
    """候选中间点以毫米计。圆盘先沿半径退出，矩形盘先从直边退出，再以 45° 接回原主干。"""
    for reverse in (False, True):
        arm = points[::-1] if reverse else points
        start = Point(arm[0])
        for key, g in base:
            if key.startswith("T") or g.distance(start) > 1.1:
                continue
            x, y = g.centroid.coords[0]
            # 与固定主干共用的过孔，从孔心引出可避免支路从孔环侧面切过。
            if key.startswith("V"):
                for junction in joins:
                    for i in range(1, len(arm)):
                        section = LineString(arm[i - 1:i + 1])
                        if section.distance(junction) > 1e-5:
                            continue
                        # 三岔前留一段直线。若在交点才转向，支路可能与斜段夹出 45° 的凹口。
                        for gap in (0.30, 0.45, 0.60, 0.85):
                            pos = section.project(junction) - gap
                            if pos <= 0:
                                break
                            for path in bends((x, y), section.interpolate(pos).coords[0]):
                                q = simplify(path + arm[i:])
                                if q:
                                    yield q[::-1] if reverse else q
                for i in range(1, min(5, len(arm))):
                    for path in bends((x, y), arm[i]):
                        q = simplify(path + arm[i + 1:])
                        if q:
                            yield q[::-1] if reverse else q
            if not g.covers(start):
                continue
            for i in range(1, min(4, len(arm))):
                u, v = arm[i]
                if g.covers(Point(u, v)):
                    continue
                dx, dy = u - x, v - y
                sx, sy = (1 if dx > 0 else -1), (1 if dy > 0 else -1)
                # 斜向走线按盘边法向长度选起折点。只尝试向目标前进的出盘方向。
                for ax, ay in ((sx, 0), (0, sy), (sx, sy)):
                    if dx * ax + dy * ay < 0.4 * dist((x, y), (u, v)):
                        continue
                    if len(g.exterior.coords) == 5 and ax and ay:
                        continue
                    scale = dist((ax, ay), (0, 0))
                    shaft = LineString([(x, y), (x + 3 * ax, y + 3 * ay)])
                    reach = shaft.intersection(g).length
                    for extra in (0.12, 0.23, 0.38, 0.55, 0.78, 1.05):
                        d = (reach + extra) / scale
                        exit_xy = x + ax * d, y + ay * d
                        for tail in bends(exit_xy, (u, v)):
                            q = simplify([(x, y)] + tail + arm[i + 1:])
                            if q:
                                yield q[::-1] if reverse else q
                if len(g.exterior.coords) != 5 or i > 1:
                    break
