"""把原生重铺后导出的制造文件与原理图、封装和 PCB 对照。独立从铜层与孔壁求连通。

地铜从 GTL/GBL 恢复，信号不借用布线器的连通分量。反过来再核对每根线的实际位置和宽度，
避免某一版的 Gerber 被用于另一版。此处仅处理本生成器 Classic 的约定格式。
"""

import json
import zipfile
from collections import Counter, defaultdict
from hashlib import sha256
from itertools import pairwise
from math import dist

import shapely
from shapely.geometry import LineString, Point, Polygon

from ..chips import Conflict
from .artwork import drills, image, primitives, read_layers, require
from .constraints import GAP_MM
from .geometry import frame, pad_shape
from .plane import usb_return

# Gerber 4.5 为 0.00001 mm，探针表按 0.0001 mil 写出。只容许坐标的末位舍入。
POS = .000025


def holes_match(holes, expected, kind):
    """逐个比对孔心、孔径、槽端。板上偶然有相同的孔数不足以证明采用了相同的封装。"""
    pending = list(holes)
    require(len(pending) == len(expected), f"{kind} 孔数不一致。")
    for shape in expected:
        i = min(range(len(pending)), key=lambda j: shape.centroid.distance(pending[j].centroid))
        actual = pending.pop(i)
        require(shape.hausdorff_distance(actual) <= POS, f"{kind} 中心、孔径或槽长不一致。")


def read_drills(files, pads, cu):
    """辅助 Via 文件是 PTH 的子集，只作交叉核对，绝不重复扣孔。"""
    pth = list(drills(files["Drill_PTH_Through.DRL"]))
    npth = list(drills(files["Drill_NPTH_Through.DRL"])) if "Drill_NPTH_Through.DRL" in files else []
    vias = list(drills(files["Drill_PTH_Through_Via.DRL"]))
    plated, bare = [], []
    for pad in pads.values():
        d = pad["drill"]
        if d:
            p = dict(pad, w=pad["slot"] or d, h=d, shape="OVAL" if pad["slot"] else "ELLIPSE")
            (bare if pad["npth"] else plated).append(pad_shape(p))
    circles = [Point(x, y).buffer(d/2, quad_segs=32) for _, x, y, d, _ in cu["vias"]]
    holes_match(vias, circles, "过孔钻带")
    holes_match(pth, plated+circles, "金属化")
    holes_match(npth, bare, "非金属化")
    return pth, npth, vias


def probes(files, pads):
    """探针表中通孔出现两次并落在同一坐标，两个无编号定位孔用位置区分。"""
    data = json.loads(files["FlyingProbeTesting.json"])
    require(data["lengthUnit"] == "mil" and data["pins"]["fields"][:7] ==
            ["PIN_NO", "PIN_NAME", "PIN_X", "PIN_Y", "LAYER", "PIN_TYPE", "NET_NAME"],
            "未识别的探针坐标或字段。")
    seen = Counter()
    for _, ref, x, y, face, typ, net, *_ in data["pins"]["rows"]:
        xy = x*.0254, y*.0254
        key = ref.replace("_", ".")
        if ref.endswith("_999"):
            candidates = [k for k, p in pads.items() if p["npth"] and k.split(".")[0] == ref.split("_")[0]]
            key = min(candidates, key=lambda k: dist(xy, pads[k]["xy"]))
        p = pads[key]
        require(dist(p["xy"], xy) < POS and typ == ("DIP" if p["drill"] else "SMD")
                and face == ("T" if p["surface"] == 1 else "B"), f"探针 {key} 位置或封装面不符。")
        require(net == p["net"] if p["net"] else net.startswith("NET_"), f"探针 {key} 网络不符。")
        seen[key] += 1
    require(seen == Counter({k: 2 if p["drill"] else 1 for k, p in pads.items()}), "探针端点缺失或重复。")


def match_artwork(rows, layer, pads, cu):
    """逐个匹配圆孔环、斜焊盘和导线。返回的图形均来自制造层，网名只用来标注和比对。"""
    flashes = {k: (p["xy"], p["net"], pad_shape(p)) for k, p in pads.items() if layer & p["mask"]}
    rings = {f"V{i}": ((x, y), n, Point(x, y).buffer(d/2, quad_segs=32))
             for i, (n, x, y, _, d) in enumerate(cu["vias"])}
    tracks = [(a, b, w, n) for n, face, w, path in cu["tracks"] if face == layer for a, b in pairwise(path)]
    records = []
    for kind, clear, shape, coord in rows:
        require(not clear, "当前 Classic 铜层不应含负片图元。")
        if kind == "Copper":
            records.append((kind, "GND", "", shape))
        elif kind == "Track":
            require(tracks and coord, "出现多余的导线。")
            a, b = coord

            def error(item):
                p, q = item[:2]
                return min(max(dist(a, p), dist(b, q)), max(dist(a, q), dist(b, p)))

            index = min(range(len(tracks)), key=lambda j: error(tracks[j]))
            require(error(tracks[index]) <= POS, "Gerber 导线端点与 PCB 不符。")
            _, _, width, net = tracks.pop(index)
            strip = LineString(coord).buffer(width/2, quad_segs=24)
            require(shape.hausdorff_distance(strip) < POS, "导线宽度与 PCB 不符。")
            records.append((kind, net, "", shape))
        else:
            require(kind in ("Pad", "Via") and coord, "铜层含无法识别的图元。")
            pool = flashes if kind == "Pad" else rings
            require(pool, "出现多余的焊盘或过孔。")
            key = min(pool, key=lambda k: dist(coord, pool[k][0]))
            center, net, wanted = pool.pop(key)
            # 专业版部分 USB 槽盘的铜外形沿长轴单边增加 0.001 mm，钻带仍按真实尺寸核对。
            limit = .0011 if kind == "Pad" and pads[key]["slot"] else POS
            require(dist(center, coord) < POS and wanted.hausdorff_distance(shape) < limit,
                    f"{key} 的铜外形、方向或位置不符。")
            records.append((kind, net, key, shape))
    require(not flashes and not rings and not tracks, "制造层缺少焊盘、过孔或导线。")
    return records


def connectivity(views, pads, pth, npth):
    """仅从两层钻后铜形求连通。只有金属化孔壁能连层，每个孔在各面须恰好接触一个铜块。"""
    pieces, links, sides = {}, {}, {}
    drilled = shapely.union_all(pth)
    bare = shapely.union_all(npth)
    for layer, view in views.items():
        copper = shapely.union_all([g for _, _, _, g in view["records"]])
        require(bare.is_empty or bare.distance(copper) >= GAP_MM - .00001, "定位孔与铜边相交或净空不足。")
        surface = copper.difference(drilled)
        side = list(shapely.get_parts(surface))
        sides[layer] = shapely.STRtree(side)
        for i, part in enumerate(side):
            key = layer, i
            pieces[key], links[key] = part, {key}
    for bore in pth:
        around = []
        for layer in (1, 2):
            ids = sides[layer].query(bore, predicate="dwithin", distance=1e-6)
            require(len(ids) == 1, "金属化孔壁未连续接触两面铜。")
            around.append((layer, int(ids[0])))
        merged = links[around[0]] | links[around[1]]
        for key in merged:
            links[key] = merged
    blocks, nets = defaultdict(set), defaultdict(set)
    for layer, view in views.items():
        for kind, net, ref, shape in view["records"]:
            if kind != "Pad":
                continue
            # 空脚视为各自独立的网络，禁止两只 NC 意外短接后被空字符串掩盖。
            name = net or "NC." + ref
            ids = [i for i in sides[layer].query(shape) if pieces[layer, i].intersection(shape).area > .001]
            require(len(ids) == 1, f"{ref} 没有唯一的钻后焊盘铜块。")
            group = min(links[layer, int(ids[0])])
            blocks[group].add(name)
            nets[name].add(group)
    expected = {p["net"] or "NC." + k for k, p in pads.items() if not p["npth"]}
    require(nets.keys() == expected, "制造层缺少端点。")
    require(all(len(v) == 1 for v in blocks.values()), "制造铜块把不同网络短接在一起。")
    require(all(len(v) == 1 for v in nets.values()), "同一网络被分成多片不连通的铜。")
    require(set(blocks) == {min(v) for v in links.values()}, "存在未接任何端子的孤立铜块。")
    clearance = float("inf")
    for key, body in pieces.items():
        layer, idx = key
        for j in sides[layer].query(body, predicate="dwithin", distance=.6):
            other = layer, int(j)
            if j > idx and links[key] is not links[other]:
                clearance = min(clearance, body.distance(pieces[other]))
    require(clearance >= GAP_MM-.00001 and clearance < float("inf"), "制造层异网间距未通过。")
    nc = sum(n.startswith("NC.") for n in nets)
    return dict(nets=len(nets)-nc, nc=nc, numbered_pads=sum(not p["npth"] for p in pads.values()),
                min_clearance_mm=round(clearance, 5), shorts=0, opens=0, floating=0)


def inspect_layers(files, plan, cu):
    """封装物理盘、孔、阻焊开窗和两面丝印分别核对，同一组图形也用于原尺寸分层预览。"""
    pads = {}
    for part in plan["board"]["parts"]:
        for i, pad in enumerate(part["pads"]):
            name = str(pad["pad"]) if not pad["npth"] else f"hole{i}"
            pads[part["ref"]+"."+name] = dict(pad, xy=(pad["x"], pad["y"]), surface=part["layer"],
                                             mask=3 if pad["drill"] else part["layer"])
    probes(files, pads)
    pth, npth, vias = read_drills(files, pads, cu)
    holes = shapely.union_all([*pth, *npth])
    rings = shapely.union_all(vias)
    edges = list(primitives(files["Gerber_BoardOutlineLayer.GKO"]))
    core = plan["board"].get("rectangular_core", False)
    sides = 4 if core else 8
    require(len(edges) == sides and all(not neg and xy and xy[1] == edges[(i+1) % sides][3][0]
                                    for i, (_, neg, _, xy) in enumerate(edges)), "板框不闭合。")
    outline = Polygon([row[3][0] for row in edges])
    require(outline.is_valid and frame(plan["board"]).symmetric_difference(outline).area < 1e-6,
            "制造层外形与板框不符。")
    views, result, pours = {}, {}, {}
    for layer, side in ((1, "Top"), (2, "Bottom")):
        suffix = side[0]
        art = primitives(files[f"Gerber_{side}Layer.G{suffix}L"])
        all_records = match_artwork(art, layer, pads, cu)
        records = [r for r in all_records if r[0] != "Pad" or not pads[r[2]]["npth"]]
        pours[layer] = shapely.union_all([g for k, _, _, g in records if k == "Copper"])
        require(not pours[layer].is_empty, "漏掉了一面地铜。")
        silk = image(primitives(files[f"Gerber_{side}SilkscreenLayer.G{suffix}O"]))
        windows = list(primitives(files[f"Gerber_{side}SolderMaskLayer.G{suffix}S"]))
        mask = image(windows)
        pending = {key: p["xy"] for key, p in pads.items() if layer & p["mask"]}
        for _, neg, _, coord in windows:
            require(pending and not neg and coord, "阻焊开窗数量或类型异常。")
            key = min(pending, key=lambda k: dist(coord, pending[k]))
            require(dist(pending.pop(key), coord) <= POS, "焊盘开窗中心不匹配。")
        require(not pending and not mask.is_empty, "缺少制造层阻焊开窗。")
        require(not silk.is_empty and outline.covers(silk) and outline.covers(mask), "丝印或阻焊开窗缺失或越界。")
        require(silk.disjoint(mask) and rings.disjoint(mask), "丝印或过孔覆盖焊盘开窗。")
        views[layer] = dict(records=records, silk=silk, mask=mask, outline=outline, drilled=holes,
                            pour=pours[layer])
        result[side.lower()] = dict(openings=len(windows), silk_gap_mm=round(silk.distance(mask), 5),
                                    silk_on_mask_mm2=0, via_ink=sum(g.intersects(silk) for g in vias),
                                    pour_mm2=round(pours[layer].area, 4))
    result["connectivity"] = connectivity(views, pads, pth, npth)
    result["drills"] = dict(plated=len(pth), npth=len(npth), vias=len(vias))
    result["usb"] = {} if core else usb_return(cu, {k: g.difference(holes) for k, g in pours.items()})
    require(all(r["gap_mm"] == 0 for r in result["usb"].values()), "制造层 USB 参考地存在中断。")
    return result, views


def inspect_fabrication(blob, plan, cu):
    """生成审计与预览共用的结果。格式异常时不给出图形或通过标记。"""
    try:
        files = read_layers(blob, allow_no_npth=plan["board"].get("rectangular_core", False))
        report, views = inspect_layers(files, plan, cu)
        return dict(report, schema=1, gerber_sha256=sha256(blob).hexdigest()), views
    except Conflict:
        raise
    except (ValueError, TypeError, LookupError, AttributeError, ArithmeticError, RuntimeError,
            zipfile.BadZipFile, shapely.errors.GEOSException) as exc:
        raise Conflict("ARTWORK", "制造文件结构与当前支持的专业版格式不一致。") from exc
