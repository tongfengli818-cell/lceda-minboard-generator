"""在成组布线后补接地通孔。优先处理被信号围住的地焊盘，再兼顾换层回流和接口屏蔽。"""

import shapely
from shapely.geometry import Point, box
from shapely.ops import nearest_points

from ..chips import Conflict
from .geometry import frame, shapes, validate
from .plane import RADIUS, usb_return


def stitch(plan, cu, *, preflight=False, prediction=None):
    """在可同时接触两面实铜的位置缝合。预测只用于选点，交付时另查原生重铺的真实轮廓。"""
    items = list(shapes(plan, cu))
    b = plan["board"]
    border = frame(b)
    # 以现有铜边向外保守扩张，含 0.55 mm 孔环和工艺净空。地盘也禁止盘中孔。
    blocked = []
    fill = {1: [], 2: []}
    center_offset = 0.35814  # 由 R02 原生重铺的区域中心线测得，仅用于预测
    for key, net, mask, shape in items:
        gap = 0.73 if not b.get("rectangular_core") and key in ("T0", "T1", "禁布") else 0.49
        blocked.append(shape.buffer(gap, quad_segs=8))
        if net != "GND":
            for layer, obstacles in fill.items():
                if mask & layer:
                    obstacles.append(shape.buffer(center_offset, quad_segs=8))
    # 地孔无需穿过标号或排针框。在器件中缝和正反两面的丝印外保留定位空间。
    refs = {p["ref"]: p for p in b["parts"]}
    core = b.get("rectangular_core", False)
    if core:
        blocked.extend(b["via_keepouts"])
    else:
        for ref in ("P1", "P2"):
            header = refs[ref]
            y = header["y"]
            pads = header["pads"]
            blocked.append(box(pads[-1]["x"] - 1.6, y - 1.60, pads[0]["x"] + 1.6, y + 1.60))
            label_y = y + (2.53 if ref == "P1" else -2.53)
            blocked.extend(box(p["x"] - 1.11, label_y - 0.66, p["x"] + 1.11, label_y + 0.66) for p in pads)
        for ref, dx, dy in (
            ("U2", 0.68, 1.84),
            ("D3", 1.1, 1.84),
            ("SW1", 1.58, 1.58),
            ("D1", 0.77, 0.64),
            ("D2", 0.77, 0.64),
            ("D4", 1.03, 0.8),
        ):
            x, y = refs[ref]["x"], refs[ref]["y"]
            blocked.append(box(x - dx, y - dy, x + dx, y + dy))
    room = border.buffer(-0.78).difference(shapely.union_all(blocked))
    zones = {}
    for layer, obstacles in fill.items():
        field = border.buffer(-center_offset).difference(shapely.union_all(obstacles))
        zones[layer] = sorted(shapely.get_parts(field), key=lambda g: -g.area)
    holes = [g.centroid for k, n, face, g in items if n == "GND" and face == 3]

    def attach(point, reach, pitch, area=None):
        """优先就近复用相同连片内的通孔。候选圆心离开全部焊盘和已有异网铜边。"""
        if any(point.distance(v) < pitch and (area is None or area.covers(v)) for v in holes):
            return
        # 只保留有面积的候选；两面恰好相切时会产生混合维度的线、点，不能落孔。
        space = room.intersection(point.buffer(reach)).buffer(0)
        if space.is_empty:
            return
        if area is not None:
            space = space.intersection(area).buffer(0)
        if space.is_empty:
            return
        _, near = nearest_points(point, space)
        # 在同一电气区内尽量对齐目标，保留孔间工艺净空，四舍五入误差小于预留余量。
        x, y = round(near.x, 2), round(near.y, 2)
        candidate = Point(x, y)
        if any(candidate.distance(v) < 0.94 for v in holes):
            return
        holes.append(candidate)
        cu["vias"].append(["GND", x, y, 0.30, 0.55])

    main = zones[2][0]
    # 靠地铜直接连接器件。若某面被信号割成多个岛，选与主参考地相交的位置再打孔。
    for key, n, layer, g in items:
        if n != "GND" or layer == 3 or key.startswith("T") or (not core and key.startswith("U1.")):
            continue
        region = next((a for a in zones[layer] if a.intersects(g)), None)
        if region is None:
            continue
        allowed = region.intersection(main).buffer(0) if layer == 1 else region
        if region is not zones[layer][0] and not any(region.covers(v) for v in holes):
            attach(g.centroid, 5, 1.15, allowed)
        if core:
            attach(g.centroid, 2.25, 1.7, allowed)
        elif key.startswith(("C", "X", "J", "U2", "R8.", "R9.", "D2", "SW1")):
            attach(g.centroid, 1.95, 1.55, allowed)
    # 信号过孔两侧的返回电流尽量就地换层。长排针边缘补地，不向密集扇出内部硬塞孔。
    for k, n, face, g in items:
        if k.startswith("V") and n != "GND":
            attach(g.centroid, 1.75, 2.05, main)
    for ref, dy in (() if core else (("P1", 1.87), ("P2", -1.87))):
        for pad in refs[ref]["pads"][3::5]:
            attach(Point(pad["x"] + 1.27, pad["y"] + dy), 0.22, 4.5, main)
    if preflight:
        # 用完整图元连通分量判断，绝不把过孔落在“有铜”处等同于接回主地。
        predicted = {
            layer: shapely.union_all(areas).buffer(RADIUS, quad_segs=8) for layer, areas in zones.items()
        }
        validate(plan, cu, ground=predicted)
        reference = {} if core else usb_return(cu, predicted)
        if any(m["gap_mm"] for m in reference.values()):
            raise Conflict("USB_RETURN", "预计 USB 主干参考面不连续。", detail=reference)
        if prediction is not None:
            # 只允许优化器据此预选。POURED 仍必须来自这份工程的专业版重铺。
            prediction.update(predicted)
    return cu
