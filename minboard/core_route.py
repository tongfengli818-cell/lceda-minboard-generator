"""非固定核心板的双层寻路。与 Classic 共用搜索、地铜预测和真实铜边检查。

只有焊盘、器件文字和孔位避让参与寻路。候选用预测地选点，工程交付必须基于编辑器重铺。
"""

from collections import Counter
from math import isfinite
import re

from .chips import Conflict
from .progress import progress
from .silk import silk


def libraries():
    try:
        import shapely
        if not hasattr(shapely, "get_parts"):
            raise ImportError
    except ImportError as exc:
        raise Conflict("ROUTER_RUNTIME", "动态寻路需要安装 requirements-classic.txt 中的依赖。") from exc


def mask_segments(board):
    """圆头避孔带来自当前摆放及丝印。不得让寻路改动任一焊盘在板上的位置。"""
    labels, notes = silk(board)
    for mark in [*labels.values(), *notes]:
        x, y, w, h = mark.bounds()
        yield x-w/2, y, x+w/2, y, h/2+.27
    for part in board["parts"]:
        x, y = part["x"], part["y"]
        if part["ref"].startswith("J"):
            a, z = part["pads"][0], part["pads"][-1]
            yield a["x"], a["y"], z["x"], z["y"], 1.58
        elif part["ref"] == "U1":
            # 对应 pcb.footprint 的 1 脚倒角，保持 U1 丝印轮廓可见。
            d = (part["w"]-3)/2
            ring = [(x-d, y+d-.65), (x-d+.65, y+d), (x+d, y+d), (x+d, y-d), (x-d, y-d), (x-d, y+d-.65)]
            for a, b in zip(ring, ring[1:]):
                yield *a, *b, .28
        else:
            # 0603 中部两道定位线，避免地孔被元件本体覆盖。
            yield x, y, x, y, .97


def as_copper_plan(plan):
    """核心板的 w/h 已含角度。只补真实圆盘形状，不对竖放阻容再次旋转。"""
    libraries()
    from shapely.geometry import LineString, Point

    parts = []
    b = plan["board"]
    for part in b["parts"]:
        pads = []
        for p in part["pads"]:
            kind = "ELLIPSE" if p["drill"] and p["pad"] != 1 else "RECT"
            pads.append(dict(p, a=0, shape=kind, npth=False, slot=0, layer=3 if p["drill"] else 1))
        parts.append(dict(part, layer=1, fit=True, pads=pads))
    limits = []
    for x, y, a, c, r in mask_segments(b):
        axis = Point(x, y) if (x, y) == (a, c) else LineString([(x, y), (a, c)])
        limits.append(axis.buffer(r+.025))
    return dict(plan, board=dict(b, parts=parts, rectangular_core=True, via_keepouts=limits))


def request(board, *, ground, reverse):
    """所有空脚都是障碍，只有镀通孔焊盘能从任意一层接入。"""
    nets = [n for n in board["nets"] if n != "GND" or ground]
    net_ids = {n: i for i, n in enumerate(nets)}
    for n, idx in net_ids.items():
        power = n in ("VCC3V3", "GND")
        weight = 1.5 if n in ("SWCLK", "SWDIO") else .9 if power else 1
        yield f"N {idx} {n} {int(power)} {weight}"
    terminals = []
    for part in board["parts"]:
        for p in part["pads"]:
            x, y, layer, net = (p[k] for k in ("x", "y", "layer", "net"))
            idx = net_ids.get(net, -1)
            if p["shape"] == "ELLIPSE":
                yield f"B {idx} 2 {layer} {x} {y} {x} {y} {p['w']/2}"
            else:
                yield f"B {idx} 0 {layer} {x} {y} {p['w']} {p['h']} 0"
            if idx != -1:
                terminals.append(f"T {idx} {part['ref']}.{p['pad']} {x} {y} {layer}")
    for line in mask_segments(board):
        yield "B -1 5 3 " + " ".join(map(str, line))
    yield from (reversed(terminals) if reverse else terminals)


def ensure(ok):
    if not ok:
        raise Conflict("CORE_PATH", "走线记录与核心板针网、孔尺寸或双层格点不符。")


def decode(board, rows, ground):
    """把整数格点还原为 45°/正交线与同位置换层。拒绝附带外来指令或非板内格点。"""
    ensure(isinstance(rows, list) and 1 <= len(rows) <= 256)
    tracks, vias, counts = [], [], Counter()
    for row in rows:
        ensure(isinstance(row, str) and 1 <= len(row) <= 6000)
        cells = row.split()
        ensure(len(cells) >= 2)
        net = cells[0]
        ensure(net in board["nets"] and (ground or net != "GND"))
        counts[net] += 1
        width = .25 if net in ("VCC3V3", "GND") else .16
        layer, path = 0, []
        for cell in cells[1:]:
            ensure(re.fullmatch(r"[0-9]{1,4},[0-9]{1,4},[12]", cell, re.ASCII))
            i, j, z = map(int, cell.split(","))
            point = (i/20, j/20)
            ensure(point[0] <= board["width_mm"] and point[1] <= board["height_mm"])
            if layer and layer != z:
                ensure(path[-1] == point)
                if len(path) > 1:
                    tracks.append((net, layer, width, path))
                vias.append([net, *point, .30, .55])
                path = []
            path.append(point)
            layer = z
        if len(path) > 1:
            tracks.append((net, layer, width, path))
        elif len(cells) == 2:
            # 已有同网线恰好穿过新端子格点，搜索树允许零增量。不能凭一个点伪造连接。
            x, y = path[0]
            ensure(any(p["net"] == net and (layer == 1 or p["drill"]) and
                       abs(p["x"]-x) <= .025001 and abs(p["y"]-y) <= .025001
                       for obj in board["parts"] for p in obj["pads"]))

            def through(a, b):
                return (min(a[0], b[0]) <= x <= max(a[0], b[0]) and min(a[1], b[1]) <= y <= max(a[1], b[1])
                        and abs((x-a[0])*(b[1]-a[1]) - (y-a[1])*(b[0]-a[0])) < 1e-8)

            ensure(any(n == net and face == layer and any(through(a,b) for a,b in zip(pts,pts[1:]))
                       for n, face, _, pts in tracks))
    ensure(counts == Counter({k: len(v)-1 for k, v in board["nets"].items() if k != "GND" or ground}))
    return {"tracks": tracks, "vias": vias}


def replay(plan, grid):
    """复核仅重放数值，不启动搜索进程。补地孔单独校验，重铺后另查实铜与钻孔。"""
    ensure(type(grid) is dict and grid.keys()-{"repairs"} == {"version", "seed", "ground", "paths", "stitches"})
    ensure(type(grid["version"]) is int and grid["version"] == 1 and type(grid["ground"]) is bool)
    ensure(type(grid["seed"]) is int and 0 < grid["seed"] < 65536)
    cu = decode(plan["board"], grid["paths"], grid["ground"])
    holes = grid["stitches"]
    ensure(isinstance(holes, list) and len(holes) <= 256)
    for h in holes:
        ensure(isinstance(h, list) and len(h) == 2 and all(type(n) in (float, int) and 0 < n < 200
                                                             and isfinite(n) and round(n, 2) == n for n in h))
        cu["vias"].append(["GND", *h, .30, .55])
    repairs = grid.get("repairs", [])
    ensure(type(repairs) is list and len(repairs) <= 12)
    seen = set()
    for pair in repairs:
        ensure(type(pair) is list and len(pair) == 3 and type(pair[0]) is str and pair[0] not in seen)
        stub(plan, cu, *pair)
        seen.add(pair[0])
    return dict(cu, filled=plan.get("filled", {}))


def mark(plan):
    for part in plan["board"]["parts"]:
        part["solid"] = True
    plan["board"]["routed"] = True


def apply(plan, grid):
    """输出重放也检查铜边与线型。原生 DRC 和 Gerber 检查由生成入口另行执行。"""
    libraries()
    from .pill.geometry import validate
    from .pill.plane import planes

    cu = replay(plan, grid)
    mark(plan)
    actual = planes(cu["filled"]) if cu["filled"] else None
    validate(as_copper_plan(plan), cu, ground=actual)
    plan["routing_grid"] = grid


def search(plan, *, after=0):
    """优先双面实心地及附近缝合孔。目标地盘预测断开时换序，再尝试显式地网。"""
    libraries()
    from .pill.autoroute import run_search
    from .pill.stitch import stitch

    b = plan["board"]
    if b["width_mm"]*b["height_mm"] > 4100 or max(b["width_mm"], b["height_mm"]) > 110:
        raise Conflict("CORE_SIZE", "动态核心板最大边长 110 mm，面积上限 4100 mm²。可先省略 --route 预布局。")
    mark(plan)
    shaped = as_copper_plan(plan)
    reasons = []
    for seed, reverse, ground in ((7, False, False), (19, True, False), (31, False, True), (43, True, True)):
        if seed <= after:
            continue
        progress("search", f"按实际焊盘试走第 {len(reasons)+1} 组，复核铜边和预测地连通")
        try:
            rows = run_search(b, request(shaped["board"], ground=ground, reverse=reverse), seed, 84)
            cu = decode(b, rows, ground)
            count = len(cu["vias"])
            stitch(shaped, cu, preflight=True)
            grid = dict(version=1, seed=seed, ground=ground, paths=rows,
                        stitches=[v[1:3] for v in cu["vias"][count:]])
            apply(plan, grid)
            return
        except Conflict as exc:
            if exc.issue["code"] not in ("ROUTE_SEARCH", "COPPER_CLEARANCE", "COPPER_OPEN"):
                raise
            reasons.append(exc.issue)
    raise Conflict("CORE_SEARCH", "当前接口排列下未找到全部满足净空和预测地连通的候选。请调整接口或尺寸。",
                   attempts=reasons)


def inspect_core(path, index, plan, native, raw, images, comparison=None):
    """联查页只采用本次已重铺的工程，铜形从原生制造包独立恢复。"""
    from hashlib import sha256

    from .pill.geometry import validate
    from .pill.inspection import inspection
    from .pill.plane import planes
    from .pill.quality import measure
    from .routing import copper

    shaped, cu = as_copper_plan(plan), copper(plan)
    actual = planes(cu["filled"])
    validate(shaped, cu, ground=actual)
    quality = measure(shaped, cu, ground=actual)
    routed = dict(schema=1, grid="routing_grid" in plan, selected="initial",
                  groups=[], quality=quality, baseline=quality["total"], trials=[],
                  pcb_sha256=sha256((index.parent/"pcb/Layout.epcb2").read_bytes()).hexdigest())
    if comparison:
        routed.update(comparison)
    return routed, inspection(path, shaped, cu, native, routed, raw, images)


def ground_pads(plan):
    return {f"{part['ref']}.{p['pad']}": p for part in plan["board"]["parts"] for p in part["pads"]
            if p["net"] == "GND" and not p["drill"]}


def stub(plan, cu, key, dest, mode):
    """仅允许两个真实地盘之间，或地盘至已有地孔的近距离接入，单位 mm。"""
    from math import copysign

    pads = ground_pads(plan)
    ensure(key in pads and type(mode) is int and 0 <= mode <= 2)
    pad = pads[key]
    x, y = pad["x"], pad["y"]
    if isinstance(dest, str):
        ensure(dest in pads)
        a, b = pads[dest]["x"], pads[dest]["y"]
    else:
        ensure(type(dest) is list and len(dest) == 2 and all(type(v) in (float, int) for v in dest))
        ensure(any(v[0] == "GND" and v[1:3] == dest for v in cu["vias"]))
        a, b = dest
    dx, dy = a-x, b-y
    ensure(0 < dx*dx + dy*dy <= 2.6**2)
    if mode == 0:
        # 直出时起点可沿盘中线微调，线宽不能超出盘边。
        if abs(dx) <= pad["w"]/2-.14:
            x = a
        elif abs(dy) <= pad["h"]/2-.14:
            y = b
        ensure((x == a or y == b) and (x, y) != (a, b))
        path = [(x, y), (a, b)]
    else:
        step = min(abs(dx), abs(dy))
        u, v = copysign(step, dx), copysign(step, dy)
        mid = (x+u, y+v) if mode == 1 else (a-u, b-v)
        mid = tuple(round(t, 6) for t in mid)
        path = [(x,y)] + ([mid] if mid not in ((a,b),(x,y)) else []) + [(a,b)]
    cu["tracks"].append(("GND", 1, .25, path))


def local_repair(plan, result):
    """以原生飞线的所有端点找地盘。优先芯片与就近去耦之间的短回路，穷尽后才考虑现有地孔。"""
    from math import dist

    locations = []
    for pos in result.get("endpoints") or [result.get("first")]:
        if isinstance(pos, dict) and all(type(pos.get(k)) in (int, float) for k in ("x", "y")):
            locations.append((pos["x"]*.0254, pos["y"]*.0254))
    coords = {name:(p["x"],p["y"]) for name,p in ground_pads(plan).items()}
    opened = {k for k, point in coords.items() if any(dist(point, p) < .001 for p in locations)}
    repaired = []
    for key in sorted(opened):
        grid = plan["routing_grid"]
        prev = grid.get("repairs", [])
        if len(prev) >= 12 or any(key in r[:2] for r in prev):
            continue
        # 原生报告可能以某片铜的过孔作代表。只在这个地盘旁找同网端点，所有异网障碍仍然生效。
        nearby = sorted((k for k in coords if k != key and k.split(".")[0] != key.split(".")[0]),
                        key=lambda k: (k not in opened, dist(coords[key], coords[k])))
        choices = [(k,coords[k]) for k in nearby] + [(v,v) for v in sorted(
            grid["stitches"], key=lambda v: dist(coords[key],v))]
        for dest, pos in choices:
            if dist(coords[key], pos) > 2.6:
                continue
            for mode in (0, 1, 2):
                try:
                    apply(plan, dict(grid, repairs=[*prev, [key, dest, mode]]))
                    repaired.append(key)
                    break
                except Conflict as exc:
                    if exc.issue["code"] not in ("CORE_PATH", "COPPER_CLEARANCE"):
                        raise
            else:
                continue
            break
    return repaired


def fill_checked(plan, exe):
    """原生未连通时保留失败读数。尝试就近补接或换序重搜，不修改任何 DRC 规则。"""
    from .routing import build_fill
    history = []
    for attempt in range(6):
        try:
            build_fill(plan, exe)
            return history
        except Conflict as exc:
            result = exc.issue.get("result", {})
            kinds = result.get("violations")
            if (exc.issue["code"] != "ROUTE_DRC" or not kinds or set(kinds) != {"No Connection"}
                    or not result.get("rats") or attempt >= 5):
                raise
            seed = plan["routing_grid"]["seed"]
            key = local_repair(plan, result) if attempt < 3 else []
            history.append({"seed": seed, "drc": result["count"], "ratlines": result["rats"], "local_pads": key,
                            "points_mil": result.get("endpoints", [])})
            if key:
                progress("pour", f"重铺发现 {'、'.join(key)} 所在地铜未连，短接同网端点后再查")
            else:
                if seed == 43:
                    raise
                progress("route", "原生重铺有未连通端点，保持器件位置，换序重新布线")
                search(plan, after=seed)
    raise Conflict("CORE_SEARCH", "未通过实际重铺检查。")


def improve(plan, exe):
    """同一布局复用 Classic 的成组搜索和逐项否决。保留首个实铺合格解，最多再重铺一个候选。"""
    from .pill.autoroute import run_search
    from .pill.geometry import validate
    from .pill.optimize import preference, signature
    from .pill.plane import planes
    from .pill.quality import changes, measure
    from .pill.stitch import stitch
    from .routing import build_fill, copper

    grid = plan["routing_grid"]
    seed, ground, start = grid["seed"], grid["ground"], grid["paths"]
    shaped = as_copper_plan(plan)
    board = shaped["board"]
    raw = list(request(board, ground=ground, reverse=seed in (19, 43)))
    groups = []
    for obj in board["parts"]:
        if obj["ref"].startswith("J"):
            # 接口按实际针序成组，单独的复位、地与供电不混作并行信号。
            signals = [p["net"] for p in obj["pads"] if p["net"] not in ("GND", "VCC3V3", "NRST")]
            if len(signals) >= 2:
                groups.append(signals)
    baseline = measure(shaped, copper(plan))
    total = baseline["total"]
    trials = []
    report = dict(groups=groups, baseline=total, baseline_net=baseline["net"], selected="initial",
                  seed=seed, baseline_sha256=signature(start), paths_sha256=signature(start), trials=trials)
    seen, options = {signature(start)}, []
    progress("optimize", "固定实际接口和器件，按排针顺序试走，比较底面占线、折点、孔数与参考地")
    for effort, method in ((1, "ordered"), (0, "shorten")):
        row = dict(method=method)
        trials.append(row)
        try:
            paths = run_search(board, raw, seed, start=start, groups=groups, effort=effort)
            row["paths_sha256"] = signature(paths)
            if row["paths_sha256"] in seen:
                row.update(status="duplicate")
                continue
            seen.add(row["paths_sha256"])
            cu = decode(board, paths, ground)
            before = len(cu["vias"])
            predicted = {}
            stitch(shaped, cu, preflight=True, prediction=predicted)
            candidate = dict(grid, paths=paths, stitches=[v[1:3] for v in cu["vias"][before:]])
            # 保留这版布局已有的短地连接。若换序后地孔被移走，不能重放原来的孔心。
            if any(type(dest) is list and dest not in candidate["stitches"]
                   for _, dest, _ in candidate.get("repairs", [])):
                row.update(status="invalid", code="RETURN_VIA")
                continue
            trial = {k:v for k,v in plan.items() if k not in ("filled", "routing_grid")}
            apply(trial, candidate)
            estimate = measure(shaped, copper(trial), ground=predicted)["total"]
            row.update(status="predicted", estimate=estimate)
            # 预测仅筛选方向，所有正式指标须在原生重铺后重算。
            if any(estimate[k] > total[k] for k in ("length_mm", "vias", "bends", "bottom_mm")):
                row.update(status="screened_out")
            elif estimate["support_pct"] is not None:
                options.append((trial, row))
        except Conflict as exc:
            if exc.issue["code"] not in ("ROUTE_SEARCH", "COPPER_CLEARANCE", "COPPER_OPEN", "CORE_PATH"):
                raise
            row.update(status="invalid", code=exc.issue["code"])
    if not options:
        return report
    trial, row = min(options, key=lambda t:preference(t[1]["estimate"]))
    try:
        progress("pour", "在隔离工程重铺改线候选，任一关键指标退化则保留原解")
        build_fill(trial, exe)
        actual = copper(trial)
        validate(shaped, actual, ground=planes(trial["filled"]))
        measured = measure(shaped, actual)["total"]
    except Conflict as exc:
        if exc.issue["code"] not in ("ROUTE_DRC", "COPPER_CLEARANCE", "COPPER_OPEN", "ROUTE_FILL"):
            raise
        row.update(status="native_rejected", code=exc.issue["code"])
        return report
    ok, reason = changes(total, measured)
    row.update(status="qualified" if ok else "regression", measured=measured, reason=reason)
    if ok:
        plan.update(routing_grid=trial["routing_grid"], filled=trial["filled"])
        report.update(selected=row["method"], paths_sha256=row["paths_sha256"])
    return report
