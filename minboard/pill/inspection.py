"""将同一次工程的针网、制造层与原生检查整理为可离线交叉定位的审阅页。"""

import json
from collections import defaultdict
from hashlib import sha256
from html import escape
from pathlib import Path

import shapely

from .fabrication import inspect_fabrication


def path_data(geometry):
    """只简化显示层，几何验算始终使用未简化的原始图形。孔洞按奇偶填充。"""
    geom = geometry.simplify(.001, preserve_topology=True)
    commands = []
    for shape in shapely.get_parts(geom):
        if shape.geom_type != "Polygon" or shape.is_empty:
            continue
        for ring in (shape.exterior, *shape.interiors):
            points = " ".join(f"{x:.4f},{y:.4f}" for x, y in list(ring.coords)[:-1])
            commands.append(f"M{points}Z")
    return "".join(commands)


def board_svg(view, layer):
    """两面按实物翻面方向显示。铜形、丝印字形和孔来自原生制造层，不用字体重画丝印。"""
    _, _, w, h = view["outline"].bounds
    side = "元件面" if layer == 1 else "背面"
    matrix = f"translate(0 {h}) scale(1 -1)" if layer == 1 else f"translate({w} {h}) scale(-1 -1)"
    pieces = [f'<svg xmlns="http://www.w3.org/2000/svg" class="board" viewBox="0 0 {w} {h}" '
              f'width="1800" height="{round(1800*h/w)}" role="img" aria-label="{side}原生制造层">'
              f'<g transform="{matrix}" fill-rule="evenodd">']

    def draw(body, color, cls, net=None, key=None):
        tag = f' data-net="{escape(net, quote=True)}"' if net else ""
        if key:
            tag += f' data-pin="{escape(key, quote=True)}"'
        title = " · ".join(filter(None, (key, net)))
        pieces.append(f'<path class="{cls}" fill="{color}"{tag} d="{path_data(body)}">'
                      f'<title>{escape(title)}</title></path>')

    draw(view["outline"], "#0c3036", "substrate")
    draw(view["pour"], "#15544f", "plane", "GND")
    tracks = defaultdict(list)
    for kind, net, key, shape in view["records"]:
        if kind == "Track":
            tracks[net].append(shape)
    for net, strips in sorted(tracks.items()):
        draw(shapely.union_all(strips), "#51aaa1", "line", net)
    for kind, net, key, shape in view["records"]:
        if kind == "Via":
            draw(shape, "#6fbbb2", "via", net, key)
        if kind == "Pad":
            draw(shape, "#ffce77", "pad", net, key)
    draw(view["drilled"], "#051d24", "bore")
    draw(view["silk"], "#f6fff7", "ink")
    pieces.append("</g></svg>")
    return "".join(pieces)


def context(plan, native, fab, routing):
    """数据源在调用处已经通过图页、封装、原生网表与物理盘核验。这里不推断缺失的连接。"""
    b = plan["board"]
    parts = {}
    for part in b["parts"]:
        pads = {}
        for p in part["pads"]:
            if p["npth"]:
                continue
            pads[str(p["pad"])] = [p["net"], p["x"], p["y"], p["w"], p["h"], p["drill"], p["slot"]]
        parts[part["ref"]] = dict(package=part["package"], value=part["value"], layer=part["layer"],
                                  fit=part["fit"], role=part["role"], pads=pads)
    aliases = {}
    if b.get("rectangular_core"):
        for pin in plan["pins"]:
            if pin["net"]:
                aliases.setdefault(pin["net"], []).append(pin["signal"])
    return dict(target=plan["target"], package=plan["package"], width=b["width_mm"], height=b["height_mm"],
                core=b.get("rectangular_core", False), aliases=aliases,
                parts=parts, nets=b["nets"], native=native, fab=fab, routing=routing)


def review_template(core):
    """按输出类型选择同目录证据。核心板提供外围变更表，Classic 才生成画板规则检查。"""
    template = Path(__file__).with_name("inspection.html").read_text(encoding="utf-8")
    guide = '<a href="report.html">迁移核对单</a>' if core else '<a href="index.html">引脚速查</a>'
    review = ('<a href="peripheral-review.csv">外围变更</a>' if core
              else '<a href="design-check.json">画板规则</a>')
    return template.replace("@@GUIDE@@", guide).replace("@@REVIEW@@", review)


def inspection(folder, plan, cu, native, routing, blob, images):
    """原生制造包留在本次本地输出。页面只嵌入需要显示的数字、文字和离线矢量图。"""
    report, views = inspect_fabrication(blob, plan, cu)
    report["pcb_sha256"] = routing["pcb_sha256"]
    data = context(plan, native, report, routing)
    payload = json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
    template = review_template(plan["board"].get("rectangular_core", False))
    sheet = ""
    if "原理图" in images:
        sheet = '<a href="schematic.png" target="_blank" rel="noopener">原理图原图 ↗</a>'
    for number, label in [(1, "TOP"), (2, "BOTTOM")]:
        svg = board_svg(views[number], number)
        template = template.replace(f"@@{label}@@", svg)
    doc = template.replace("@@SHEET@@", sheet).replace("@@DATA@@", payload.replace("<", "\\u003c"))
    (folder / "inspection.html").write_text(doc, encoding="utf-8", newline="\n")
    (folder / "gerber.zip").write_bytes(blob)
    report["inspection_sha256"] = sha256((folder / "inspection.html").read_bytes()).hexdigest()
    return report
