"""将嘉立创专业版的实心覆铜记录还原到毫米平面，与走线、焊盘和通孔一起校验。"""

from math import atan2, ceil, cos, hypot, radians, sin, tan

import shapely
from shapely.geometry import LineString, Polygon, box

from ..chips import Conflict
from ..routing import check_fill

# R02 的两面实心铜使用 8 mil 扫描宽度。POURED 给出区域和边线的中心路径，坐标单位 10 mil。
UNIT = 0.254
RADIUS = 8 * 0.0254 / 2


def contour(path):
    """识别直线、矩形和有向圆弧。弧线按不超过 0.02 mm 的弧长细分。"""
    if path[0] == "R":
        x, y, w, h = [v * UNIT for v in path[1:5]]
        return box(x, y - h, x + w, y)
    ring = [(path[0] * UNIT, path[1] * UNIT)]
    i = 2
    while i < len(path):
        if path[i] == "L":
            i += 1
            continue
        if path[i] == "ARC":
            a = radians(path[i + 1])
            i += 2
            x, y = ring[-1]
            u, v = path[i] * UNIT, path[i + 1] * UNIT
            if not 0 < abs(a) < 6.283186:
                raise Conflict("ROUTE_ARC", "原生地铜圆弧角度无效。")
            d = 2 * tan(a / 2)
            cx, cy = (x + u) / 2 - (v - y) / d, (v + y) / 2 + (u - x) / d
            r = hypot(x - cx, y - cy)
            start = atan2(y - cy, x - cx)
            steps = min(1024, max(1, ceil(abs(a) * r / 0.02)))
            for k in range(1, steps):
                theta = start + a * k / steps
                ring.append((cx + r * cos(theta), cy + r * sin(theta)))
        ring.append((path[i] * UNIT, path[i + 1] * UNIT))
        i += 2
    return Polygon(ring).buffer(0)


def planes(filled):
    """同一区域内的孔洞按奇偶关系处理。不同区域取并集，不能用外框冒充整面 GND。"""
    check_fill(filled)
    out = {}
    try:
        for layer, groups in filled.items():
            regions = []
            for group in groups:
                region = Polygon()
                for path in group:
                    region = region.symmetric_difference(contour(path))
                regions.append(region)
            out[int(layer)] = shapely.union_all(regions).buffer(RADIUS, quad_segs=16)
    except (TypeError, IndexError, ValueError, ArithmeticError, shapely.errors.GEOSException) as exc:
        raise Conflict("ROUTE_FILL", "无法还原双层原生地铜。") from exc
    return out


def usb_return(cu, ground):
    """核实 D−、D+ 从接口换脚区之后到 MCU 扇入之前的底面参考，单列两端局部避空。"""
    # 底层可能被电源隔成几片。必须是同一片实铜同时承接两条线，无需按全板面积猜测。
    trunks = [LineString(pts) for _, _, _, pts in cu["tracks"][:2]]
    bottom = max(
        shapely.get_parts(ground[2]), key=lambda g: sum(path.intersection(g).length for path in trunks)
    )
    result = {}
    for net, layer, width, pts in cu["tracks"][:2]:
        if net not in ("PA11", "PA12") or layer != 1 or len(pts) < 4:
            raise Conflict("USB_ROUTE", "缺少同层 USB 主干。")
        path = LineString(pts)
        rail = path
        result[net] = {"length_mm": round(path.length, 4), "gap_mm": round(rail.difference(bottom).length, 4)}
    return result
