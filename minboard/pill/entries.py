"""按同网导线、焊盘与孔环的铜边修整入口，不挪元件、孔位和 USB 主干。"""

from math import dist, hypot

import numpy as np
import shapely
from shapely.geometry import LineString, Point

from .geometry import shapes


def notches(copper):
    """找出金属外的锐角缺口。统一外环顺时针、孔洞逆时针后，两者均表现为左转超过 90°。"""
    result = []
    for ring in shapely.get_rings(shapely.get_parts(shapely.normalize(copper))):
        xy = shapely.get_coordinates(ring)[:-1]
        edge = np.roll(xy, -1, axis=0) - xy
        prev = np.roll(edge, 1, axis=0)
        dot = (edge * prev).sum(axis=1)
        cross = prev[:, 0] * edge[:, 1] - prev[:, 1] * edge[:, 0]
        # 曲线已离散，略过接近零的毛刺和与正交角相差不到约 0.1° 的舍入噪声。
        sharp = (cross > 1e-10) & (dot < -0.002 * cross)
        for p, c, d in zip(xy[sharp], cross[sharp], dot[sharp], strict=True):
            result.append((Point(p), round(float(-d / hypot(c, d)), 3)))
    return result


def simplify(points):
    """合并零长段和同向直段。相邻段只能同向或转 45°，不能为了避开一个盘角再造直角。"""
    out = []
    for x, y in points:
        end = [round(float(x), 7), round(float(y), 7)]
        if out and dist(out[-1], end) < 1e-6:
            continue
        if len(out) >= 2:
            a, b = out[-2:]
            u, v = b[0] - a[0], b[1] - a[1]
            i, j = end[0] - b[0], end[1] - b[1]
            dot, cross = i * u + j * v, abs(i * v - j * u)
            if dot < cross - 1e-6:
                return None
            if cross < dot * 1e-6:
                out.pop()
        out.append(end)
    return out if len(out) > 1 else None


def bends(a, b):
    """以毫米为单位构造两点间的直线、斜线或平移过的折线，给入盘段留出直行距离。"""
    x, y = a
    dx, dy = b[0] - x, b[1] - y
    i, j = (1 if dx >= 0 else -1), (1 if dy >= 0 else -1)
    diag = min(abs(dx), abs(dy))
    side = max(abs(dx), abs(dy)) - diag
    if diag < 1e-7 or side < 1e-7:
        yield [a, b]
        return
    sx, sy = (i, 0) if abs(dx) > abs(dy) else (0, j)
    p = x + i * diag, y + j * diag
    q = x + sx * side, y + sy * side
    yield [a, p, b]
    yield [a, q, b]
    for s in (0.26, 0.44, 0.66, 0.98):
        if side > 2 * s + 0.13 and diag < 1.1:
            first = x + 2 * sx * s - i * s, y + 2 * sy * s - j * s
            length = side - 2 * s
            yield [a, first, (first[0] + sx * length, first[1] + sy * length), b]
        if diag > s + 0.13:
            yield [a, (x + i * s, y + j * s), (q[0] + i * s, q[1] + j * s), b]
        if side > s + 0.13:
            yield [a, (x + sx * s, y + sy * s), (p[0] + sx * s, p[1] + sy * s), b]


def terminals(a, base):
    """优先原端点和同网的邻近孔心。矩形焊盘可沿两根局部轴线调整入盘位置。"""
    origin = Point(a)
    yield a
    for key, g in base:
        if key.startswith("T") or g.distance(origin) > 0.91:
            continue
        center = g.centroid
        if center.distance(origin) > 1.06:
            continue
        yield center.coords[0]
        if g.covers(origin) and len(g.exterior.coords) == 5:
            corners = list(g.exterior.coords)[:4]
            for p, q in zip(corners, corners[1:] + corners[:1], strict=True):
                for weight in (0.35, 0.5, 0.65, 0.75):
                    yield (
                        center.x * (1 - weight) + (p[0] + q[0]) * 0.5 * weight,
                        center.y * (1 - weight) + (p[1] + q[1]) * 0.5 * weight,
                    )


def direct(points):
    """两端几乎同轴时每次试移 0.01 mm，利用焊盘内的余量把整段拉直。"""
    x, y = points[0]
    u, v = points[-1]
    for i, j in ((1, 0), (1, 1), (0, 1), (-1, 1)):
        error = (u - x) * j - (v - y) * i
        if abs(error) > 0.26:
            continue
        ax, ay = (-j, i) if not i or not j else (j, 0)
        for step in range(-16, 17):
            delta = step * 0.01
            offset = delta - error / (ax * j - ay * i)
            yield simplify([(x + ax * delta, y + ay * delta), (u + ax * offset, v + ay * offset)])


def proposals(points, base, others):
    """尝试拉直或只改入口附近最多三段。同网叠走时允许把支路缩到主干中心线。"""
    if len(points) > 2:
        yield from direct(points)
    for reverse in (False, True):
        arm = points[::-1] if reverse else points
        start = Point(arm[0])
        ends = list(terminals(arm[0], base))
        for i, p in enumerate(arm[1:4], 1):
            if i + 1 < len(arm):
                yield simplify(arm[i:][::-1] if reverse else arm[i:])
            if i > 1 and start.distance(Point(arm[i - 1])) > 1.55:
                break
            for a in ends:
                for segment in bends(a, p):
                    q = simplify(segment + arm[i + 1:])
                    if q:
                        yield q[::-1] if reverse else q
            for line in others:
                if line.distance(start) < 0.09 and i <= 2:
                    vertices = list(line.coords)
                    for a, b in zip(vertices, vertices[1:]):
                        link = LineString([a, b])
                        if link.length < 0.55 or link.distance(start) > 1.68:
                            continue
                        # 分支落在主干的直段，避开两端已有拐点。
                        for d in (0.24, link.length - 0.24):
                            meet = link.interpolate(d)
                            if meet.distance(start) > 1.76:
                                continue
                            for segment in bends(meet.coords[0], p):
                                q = simplify(segment + arm[i + 1:])
                                if q:
                                    yield q[::-1] if reverse else q
                foot = line.interpolate(line.project(Point(p)))
                if foot.distance(start) > 1.8:
                    continue
                x, y = foot.coords[0]
                dx, dy = abs(x - p[0]), abs(y - p[1])
                if min(dx, dy, abs(dx - dy)) > 1e-7:
                    continue
                q = simplify([(x, y)] + arm[i:])
                if q:
                    yield q[::-1] if reverse else q


def score(body, edge, points, shared):
    """按缺口数量、锐角程度、叠走量、折点数、长度依次比较，单纯变短不触发改线。"""
    sharp = notches(body)
    duplicate = edge.intersection(shared).length
    return len(sharp), sum(round(c * 10) for _, c in sharp), int(duplicate * 10), len(points), round(edge.length, 4)


def adjust(index, tracks, items, keep, *, finish=False, min_gap=0.16):
    """在原网局部做一次受限替换。保护原有分支的中心接点和实际连通，禁止新增回环。"""
    name, layer, width, points = tracks[index]
    key = f"T{index}"
    old = items[key][2]
    base = [
        (k, g) for k, (n, face, g) in items.items()
        if n == name and layer & face and k != key and old.distance(g) < 1.7
    ]
    others = [LineString(tracks[int(k[1:])][3]) for k, _ in base if k.startswith("T")]
    copper = shapely.union_all([g for _, g in base])
    old_union = copper.union(old)
    edge = LineString(points)
    body = shapely.union_all([g for k, g in base if not k.startswith("T")])
    shared = shapely.union_all([g for k, g in base if k.startswith("T")]).difference(body)
    overlap = edge.intersection(shared).length
    if overlap < max(0.20, width * 1.8) and not any(old.distance(p) < 0.0001 for p, _ in notches(old_union)):
        return
    joins = [
        Point(a) for t in others for a in (t.coords[0], t.coords[-1])
        if not body.covers(Point(a)) and edge.distance(Point(a)) < 1e-5
    ]
    blockers = [g for n, face, g in items.values() if n != name and layer & face and old.distance(g) < 2.1]
    blockers += keep[layer]
    touched = [part for part in shapely.get_parts(copper) if part.intersects(old)]
    if not touched:
        return
    # 移动后的端点必须有足够铜宽，不能只靠线端半圆与焊盘擦边。回放精度为 1e-7 mm。
    secure = shapely.union_all(touched).buffer(-width / 2 + 0.00015)
    shapely.prepare(secure)
    holes = sum(len(t.interiors) for t in shapely.get_parts(old_union))
    initial = best = score(old_union, edge, points, shared)
    winner = None
    seen = set()
    candidates = proposals(points, base, others)
    if finish:
        from itertools import chain
        from .landing import approaches

        candidates = chain(candidates, approaches(points, base, joins))
    for q in candidates:
        if not q or len(q) > len(points) + (3 if finish else 1):
            continue
        sig = tuple(tuple(z) for z in q)
        if sig in seen:
            continue
        seen.add(sig)
        if winner and not best[0] and not best[2] and len(q) > best[3]:
            continue
        # 不让远端已有的短段妨碍修复近端缺口，同时禁止增加新的短段。
        if any(dist(a, b) < 0.12 and not body.covers(LineString([a, b]))
               and not (finish and (a, b) in zip(points, points[1:])) for a, b in zip(q, q[1:])):
            continue
        if sum(dist(a, b) for a, b in zip(q, q[1:])) > edge.length + (0.75 if finish else 0.32):
            continue
        if any(q[j] != points[j] and not secure.covers(Point(q[j])) for j in (0, -1)):
            continue
        line = LineString(q)
        if not line.is_simple or edge.hausdorff_distance(line) > (1.8 if overlap > 0.16 else 1.06):
            continue
        if any(p.distance(line) > 1e-5 for p in joins):
            continue
        strip = line.buffer(width / 2, quad_segs=24)
        if min(shapely.distance(strip, blockers), default=float("inf")) < min_gap - 1e-6:
            continue
        if not all(strip.intersects(x) for x in touched):
            continue
        union = copper.union(strip)
        if sum(len(t.interiors) for t in shapely.get_parts(union)) > holes:
            continue
        new = score(union, line, q, shared)
        if new < best and (new[0] < initial[0] or (new[:2] == initial[:2] and new[2] < initial[2])):
            best, winner = new, (q, strip)
    if winner:
        tracks[index][3], strip = winner
        items[key] = name, layer, strip


def refine(model, copper):
    """先锁住晶体、USB、电源主干和回流预留带。局部候选还须通过整板实铜、网表和原生检查。"""
    items = {k: (n, mask, g) for k, n, mask, g in shapes({"board": model.board}, copper)}
    tracks = copper["tracks"]
    bottom = [LineString(t[-1]).buffer(0.48) for t in tracks[:2]]
    bottom.extend(LineString([a, b]).buffer(0.24) for a, b in model.returns)
    keep = {1: [], 2: bottom}
    editable = {i for i, (name, _, _, _) in enumerate(tracks)
                if i >= model.protected and name not in ("PA11", "PA12", "GND", "+5V", "PA13")}
    for i in sorted(editable):
        adjust(i, tracks, items, keep)
    if model.revision >= 3:
        # 末轮按全网并集筛选，禁止因修一处盘角而改动 USB、晶振、VSS 或电源主干。
        from .landing import acute_edges

        indexes = {int(k[1:]) for issue in acute_edges(items) for k in issue["objects"] if k.startswith("T")}
        for i in sorted(indexes & editable):
            adjust(i, tracks, items, keep, finish=True)
        if indexes:
            from ..chips import Conflict

            remaining = acute_edges(items)
            if remaining:
                raise Conflict("COPPER_NOTCH", "焊盘、过孔或分支外缘仍有锐角。", locations=remaining)
