"""接收自有的双层板局部 JSON，示例见 examples/rules-probe.json。

仅解析毫米数值和封闭的几何字段。局部尺寸及净距来自调用方，不能影响 Classic 板生成。
"""

from copy import deepcopy
import math

import shapely
from shapely.geometry import LineString, Point, Polygon

from .chips import Conflict
from .rules import probe_schema
from .pill.geometry import pad_axis, pad_shape
from .trace_rules import branch, edges, on_layer, reference, spacing


def require(valid, field):
    if not valid:
        raise Conflict("PROBE_INPUT", "请核对局部几何字段。", field=field)


def fields(row, kind):
    require(isinstance(row, dict), kind)
    schema = probe_schema()
    spec = schema if kind == "root" else schema["$defs"][kind]
    missing = set(spec["required"]) - row.keys()
    unknown = row.keys() - spec["properties"].keys()
    if missing or unknown:
        raise Conflict("PROBE_FIELDS", "缺少必需字段或字段不支持。",
                       object=kind, missing=sorted(missing), unknown=sorted(unknown))


def number(v, name, *, positive=False):
    require(type(v) in (float, int) and math.isfinite(v) and (not positive or v > 0), name)
    return v


def name_of(s):
    require(isinstance(s, str) and s.strip() and s == s.strip(), "net")
    return s


def face_of(layer, *, both=False):
    require(type(layer) is int and layer in ((1, 2, 3) if both else (1, 2)), "layer")
    return layer


def point(p):
    require(isinstance(p, list) and len(p) == 2, "xy_mm")
    return [number(v, "xy_mm") for v in p]


def polyline(row, minimum):
    require(isinstance(row, list) and len(row) >= minimum, "points_mm")
    pts = [point(p) for p in row]
    require(all(p != q for p, q in zip(pts, pts[1:])), "zero_length")
    return pts


def index(i, seq):
    require(type(i) is int and 0 <= i < len(seq), "index")
    return i


def probe_geometry(data, *, snapshot=None):
    """位置按输入顺序标记为 T0、V0、P0 等。没有提供的局部关系不出具通过结论。"""
    fields(data, "root")
    require(data["units"] == "mm", "units")
    for k in ("tracks", "pads", "vias"):
        require(isinstance(data.get(k, []), list), k)
    require(data["tracks"], "tracks")
    items, axes, tracks, vias, holes = {}, {}, [], [], []
    for i, row in enumerate(data["tracks"]):
        fields(row, "track")
        net = name_of(row["net"])
        face = face_of(row["layer"])
        width = number(row["width_mm"], "width_mm", positive=True)
        pts = polyline(row["points_mm"], 2)
        tracks.append((net, face, width, pts))
        axis = LineString(pts)
        axes[f"T{i}"] = axis, width / 2
        items[f"T{i}"] = net, face, axis.buffer(width / 2, quad_segs=24)
    for i, row in enumerate(data.get("pads", [])):
        fields(row, "pad")
        x, y = point(row["xy_mm"])
        w, h = point(row["size_mm"])
        shape = row["shape"]
        require(w > 0 and h > 0 and (shape == "rect" or (shape == "circle" and w == h)), "pad")
        angle = number(row.get("angle_deg", 0), "angle_deg")
        face = face_of(row["layer"], both=True)
        if face == 3 or "drill_mm" in row:
            d = number(row.get("drill_mm"), "drill_mm", positive=True)
            require(face == 3 and d < min(w, h), "pad.drill_mm")
            holes.append(Point(x, y).buffer(d / 2, quad_segs=24))
        pad = dict(x=x, y=y, w=w, h=h, a=angle, shape="ELLIPSE" if shape == "circle" else "RECT")
        axes[f"P{i}"] = pad_axis(pad)
        metal = pad_shape(pad)
        items[f"P{i}"] = name_of(row["net"]), face, metal
    for i, row in enumerate(data.get("vias", [])):
        fields(row, "via")
        net = name_of(row["net"])
        x, y = point(row["xy_mm"])
        outer = number(row["outer_mm"], "outer_mm", positive=True)
        drill = number(row["drill_mm"], "drill_mm", positive=True)
        require(outer > drill, "outer_mm")
        vias.append((net, x, y, drill, outer))
        holes.append(Point(x, y).buffer(drill / 2, quad_segs=24))
        axes[f"V{i}"] = Point(x, y), outer / 2
        items[f"V{i}"] = net, 3, Point(x, y).buffer(outer / 2, quad_segs=24)
    require(all(not g.is_empty and g.is_valid for _, _, g in items.values()), "copper")
    gap = number(data["min_gap_mm"], "min_gap_mm", positive=True)
    clearance = number(data["via_pad_mm"], "via_pad_mm", positive=True)
    rows = [edges(items), *spacing(items, gap, clearance, axes=axes)]
    if "group" in data:
        g = data["group"]
        fields(g, "group")
        require(isinstance(g["nets"], list) and g["nets"], "group.nets")
        names = [name_of(net) for net in g["nets"]]
        require(len(names) == len(set(names)), "group.nets")
        rows.append(on_layer(tracks, vias, names, face_of(g["layer"])))
    if "branch" in data:
        b = data["branch"]
        fields(b, "branch")
        rows.append(branch(tracks, vias, index(b["trunk"], tracks), index(b["via"], vias), index(b["outlet"], tracks)))
    if "reference" in data:
        r = data["reference"]
        fields(r, "reference")
        require(isinstance(r["tracks"], list) and r["tracks"], "reference.tracks")
        indices = [index(i, tracks) for i in r["tracks"]]
        require(len(indices) == len(set(indices)), "reference.tracks")
        require(isinstance(r["regions"], list), "reference.regions")
        areas = []
        for poly in r["regions"]:
            fields(poly, "region")
            require(isinstance(poly.get("holes_mm", []), list), "holes_mm")
            area = Polygon(polyline(poly["outline_mm"], 3), [polyline(h, 3) for h in poly.get("holes_mm", [])])
            require(area.is_valid and area.area > 0, "region")
            areas.append(area)
        plane = shapely.union_all(areas).difference(shapely.union_all(holes)) if areas else Polygon()
        rows.append(reference(tracks, indices, plane, face_of(r["layer"])))
    if snapshot is not None:
        snapshot.update(items=items, tracks=tracks)
    return rows


def suggest_entry(data, track):
    """只试算明确指定的一条入盘线。保留原判定，候选经所有已传入的局部条件复检后才给出。"""
    from .pill.entries import adjust

    state = {}
    rows = probe_geometry(data, snapshot=state)
    i = index(track, state["tracks"])
    key = f"T{i}"
    missed = [hit for row in rows if row["id"] == "EDGE_ANGLE" for hit in row["issues"]
              if key in hit["objects"]]
    if not missed:
        return rows, {"status": "no_matching_notch", "object": key}
    # 只交给寻路器一份可变副本。限制改动为该走线的 points_mm，禁止修改孔径和工艺参数。
    tracks = [list(t) for t in state["tracks"]]
    before = tracks[i][3]
    original = state["items"].copy()
    adjust(i, tracks, state["items"], {1: [], 2: []}, finish=True, min_gap=data["min_gap_mm"])
    after = tracks[i][3]
    rejected = {"status": "no_solution", "object": key}
    if before == after:
        return rows, rejected
    # 局部试算不了解窗外连接。已知的接触对象不能增减，未落在铜上的截断端点不能漂移。
    def touches(items):
        net, face, strip = items[key]
        return {k for k, (n, layer, metal) in items.items()
                if k != key and n == net and face & layer and metal.intersects(strip)}

    contacts = touches(original)
    if contacts != touches(state["items"]):
        return rows, rejected
    for j in (0, -1):
        if before[j] != after[j] and not any(
            original[k][2].covers(Point(before[j])) and original[k][2].covers(Point(after[j]))
            for k in contacts if not k.startswith("T")
        ):
            return rows, rejected
    for a, b in zip(after, after[1:]):
        dx, dy = abs(a[0] - b[0]), abs(a[1] - b[1])
        if min(dx, dy, abs(dx - dy)) > 1e-6:
            return rows, rejected
    trial = deepcopy(data)
    trial["tracks"][i]["points_mm"] = after
    checks = probe_geometry(trial)
    if any(row["status"] != "pass" for row in checks):
        return rows, rejected
    # JSON Patch 的 test 让调用方能拦截自上次检查后发生的任何局部输入变化。
    return rows, {"status": "local_pass", "object": key, "native_passed": False,
                  "patch": [{"op": "test", "path": "", "value": data},
                            {"op": "replace", "path": f"/tracks/{i}/points_mm", "value": after}],
                  "checks": checks}
