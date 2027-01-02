"""为最小系统板创建自包含的原理图符号、器件实例和真实带网名导线。

页面坐标显式使用本地工程的 Y 轴向上约定。导线落在符号 PIN 外端点，
每个网络名称写在 WIRE 的 NET 属性上，图注文字不参与连通。
"""

from .eprj import Document, ids, properties, uid


def base(doc):
    return {"locked": False, "zIndex": len(doc.lines), "yAxisDirection": "up"}


def font(size, align, color=None):
    return {"rotation": 0, "color": color, "fillColor": None, "fontFamily": None,
            "fontSize": size, "strikeout": False, "underline": False, "italic": False,
            "fontWeight": False, "align": align, "version": "2.0"}


def attr(doc, parent, key, value, x=None, y=None, align="LEFT_MIDDLE", size=7, **more):
    doc.add("ATTR", {**base(doc), **font(size, align), "parentId": parent,
            "key": key, "value": str(value), "keyVisible": False, "valueVisible": x is not None,
            "x": x, "y": y, **more})


def text(doc, x, y, value, size=9, color="#345369"):
    doc.add("TEXT", {**base(doc), **font(size, "LEFT_MIDDLE", color),
            "x": x, "y": y, "value": value})


def style(dashed=False, color=None):
    return {"strokeColor": color, "strokeStyle": "DOT_DASH" if dashed else "SOLID",
            "fillColor": None, "strokeWidth": 1, "fillStyle": "NONE"}


def box(doc, left, top, right, bottom, dashed=False, color=None, **more):
    doc.add("RECT", {**base(doc), "dotX1": left, "dotY1": top, "dotX2": right, "dotY2": bottom,
            "radiusX": 0, "radiusY": 0, "rotation": 0, **style(dashed, color), **more})


def line(doc, pid, points):
    doc.add("POLY", {**base(doc), "partId": pid, "closed": False,
            "points": [{"x": x, "y": y} for x, y in points], **style()})


def pin_layout(part):
    """引脚外端坐标，原理图按类型排版。U1 左侧自上而下、右侧自下而上。"""
    kind = part["ref"][0]
    count = len(part["pads"])
    if kind == "U":
        return [(-90, -15 * i, 0) if i < count // 2 else (90, -15 * (count - i - 1), 180)
                for i in range(count)]
    if kind == "J":
        return [(-20, -15 * i, 0) for i in range(count)]
    # Y 向上的符号坐标中，顶针从 20 向内到 10，底针从 -20 向内到 -10。
    return [(0, 20, 270), (0, -20, 90)]


def part_id(obj):
    # 原理图子件与其变体符号共同标识，避免同封装而不同行距的引脚混用。
    if "symbol_pitch" in obj:
        return uid("part", obj["package"], obj["symbol_pitch"])
    return uid("part", obj["package"])


def symbol(obj, plan):
    """原生可编辑的单单元符号。针号与针名必须绑定 PIN，独立于展示文本。"""
    kind = obj["ref"][0]
    pid = part_id(obj)
    doc = Document("SYMBOL", ids(obj)["Symbol"], {"title": obj["package"], "docType": 2,
                                                  "tags": [], "source": "", "description": ""})
    doc.add("PART", {"title": ""}, pid)
    attr(doc, "", "Designator", kind + "?", partId=pid)
    count = len(obj["pads"])
    if kind == "U":
        box(doc, -75, 15, 75, -15 * (count // 2), partId=pid)
    elif kind == "J":
        box(doc, -10, 10, 10, -15 * (count - 1) - 10, partId=pid)
    elif kind == "R":
        box(doc, -4, 10, 4, -10, partId=pid)
    else:
        for sign in (-1, 1):
            line(doc, pid, [(0, sign * 10), (0, sign * 2)])
            line(doc, pid, [(-7, sign * 2), (7, sign * 2)])
    for n, (x, y, angle) in enumerate(pin_layout(obj), 1):
        pin = doc.add("PIN", {**base(doc), "partId": pid, "display": True,
                      "x": x, "y": y, "length": 15 if kind == "U" else 10,
                      "rotation": angle, "color": None, "pinShape": "NONE"}, uid("pin", pid, n))
        name = plan["pins"][n - 1]["signal"] if kind == "U" else str(n)
        left = x < 0
        inside = ("LEFT" if left else "RIGHT") + "_MIDDLE"
        outside = ("RIGHT" if left else "LEFT") + "_BOTTOM"
        attr(doc, pin, "Pin Name", name, (-70 if left else 70) if kind == "U" else None,
             y if kind == "U" else None, inside, 7, partId=pid)
        nx = (-78 if left else 78) if kind == "U" else -12
        attr(doc, pin, "Pin Number", n, nx if kind in "UJ" else None,
             y + 1 if kind in "UJ" else None, outside, 6, partId=pid)
        # 此版未编码各管脚的驱动方向；不能用 ERC 代替电气复核。
        attr(doc, pin, "Pin Type", "Undefined", partId=pid)
    return doc


def component(doc, obj, x, y):
    """创建实例和跨原理图/PCB 的引用关系。坐标为符号原点。"""
    ref = obj["ref"]
    # 本模板只有单页。按物理器件实际加入图页的次序分配，不能根据位号或物料表排序。
    doc.channels[ref] = f"$1I{len(doc.channels) + 1}"
    cid = uid(doc.key, ref)
    settings = {"Symbols": "[]", "Footprints": "[]", "Devices": "[]",
                "pinClass": {}, "differentialPairClass": {}, **properties(obj)}
    doc.add("COMPONENT", {**base(doc), "partId": part_id(obj), "x": x, "y": y,
            "rotation": 0, "isMirror": False, "attrs": settings}, cid)
    for key, value in ids(obj).items():
        attr(doc, cid, key, value)
    attr(doc, cid, "Unique ID", uid("instance", ref))
    attr(doc, cid, "Value", obj["value"])
    if ref[0] in "UJ":
        attr(doc, cid, "Designator", ref, x, y + 42, "CENTER_MIDDLE", 9)
        attr(doc, cid, "Name", obj["value"], x, y + 27, "CENTER_MIDDLE", 8)
    else:
        attr(doc, cid, "Designator", ref, x - 10, y, "RIGHT_MIDDLE")
        attr(doc, cid, "Name", obj["value"], x + 10, y)
    return cid


def wire(doc, net, segments, label_x, label_y, align):
    """同一支路只保留一个 NET 标注，实际连接以线端与符号引脚的接点为准。"""
    wid = doc.add("WIRE", base(doc))
    for x1, y1, x2, y2 in segments:
        doc.add("LINE", {"lineGroup": wid, "yAxisDirection": "up", "startX": x1, "startY": y1,
                "endX": x2, "endY": y2, **style()})
    # 专业版仍会在没有标注坐标的线段中点补绘网名。使用原生“无颜色”隐藏两种
    # 文字颜色，保留完整网名与所属导线。明确指定坐标的信号标注仍应正常显示。
    hidden = {"color": "none", "fillColor": "none"} if label_x is None and label_y is None else {}
    attr(doc, wid, "NET", net, label_x, label_y, align, **hidden)


def with_stubs(doc, obj, x, y):
    """引出脚按原针距平行短接，留空脚不画线。"""
    cid = component(doc, obj, x, y)
    for p, (dx, dy, _) in zip(obj["pads"], pin_layout(obj), strict=True):
        if not p["net"]:
            # 仅标记经模板核对的留空引脚。真实 PIN 上的原生属性可区分有意留空与误删导线。
            pin = uid("pin", part_id(obj), p["pad"])
            attr(doc, cid + "-" + pin, "NO_CONNECT", "yes", x + dx, y + dy, valueVisible=False)
            continue
        side = -1 if dx < 0 else 1
        end = x + dx + 15 * side
        wire(doc, p["net"], [(x + dx, y + dy, end, y + dy)], end + 3 * side, y + dy,
             "RIGHT_MIDDLE" if side == -1 else "LEFT_MIDDLE")


def bank(doc, objs, xs, y):
    """并联阻容上下两根母线按每个焊接点分段，明确端点与分支。"""
    for obj, x in zip(objs, xs, strict=True):
        component(doc, obj, x, y)
    for sign, index in ((1, 0), (-1, 1)):
        nets = {p["pads"][index]["net"] for p in objs}
        if len(nets) != 1:
            raise ValueError("禁止在不同网络之间生成并联母线")
        rail = y + sign * 30
        lines = [(x, y + sign * 20, x, rail) for x in xs]
        lines.extend((a, rail, b, rail) for a, b in zip(xs, xs[1:]))
        wire(doc, nets.pop(), lines, xs[0], rail + sign * 9, "CENTER_MIDDLE")


def make_sheet(plan, doc_ids):
    """外框内分主控、数字电源、模拟与启动、接口四区，随封装与接口数量扩展。"""
    doc = Document("SCH_PAGE", doc_ids["sheet"], {"title": "MCU", "schematic": doc_ids["sch"],
                                                  "source": "", "zIndex": 1})
    doc.channels = {}
    parts = {p["ref"]: p for p in plan["board"]["parts"]}
    largest = max(len(p["pads"]) for p in parts.values() if p["ref"].startswith("J"))
    height = max(555, 15 * len(plan["pins"]) // 2 + 160, 450 + 15 * largest)
    box(doc, 0, height, 1000, 0, color="#385366")
    text(doc, 20, height - 22, plan["target"] + "    /    3.3 V    ·    HSI    ·    SWD", 12)
    # 旧工程重放须保持素材字节一致，新工程只按当前阶段标注，不在原理图上预判 DRC。
    status = "双层布线    双面铺地" if plan.get("sheet_revision") == 2 and plan["board"]["routed"] else "首版预布局    未布线"
    text(doc, 620, height - 22, status + "    外部输入仅限稳压 3.3 V", 9)

    def section(x1, top, x2, bottom, title):
        box(doc, x1, top, x2, bottom, True, "#748da1")
        text(doc, x1 + 12, top - 16, title, 9)

    section(15, height - 45, 455, 15, "01   主控    /    " + plan["package"])
    section(470, height - 45, 985, height - 180, "02   数字供电    /    C5 靠近 VDD_3")
    section(470, height - 195, 985, height - 330, "03   模拟与备用电源、复位和启动下拉")
    section(470, height - 345, 985, 15, "04   J1 电源输入      J2 调试      J3 信号引出" if "J3" in parts
            else "04   J1 电源输入      J2 调试")
    with_stubs(doc, parts["U1"], 235, height - 120)
    text(doc, 30, 32, "无引出线的管脚保留开路，详见逐脚表。", 8)
    digital = [parts[k] for k in ("C1", "C2", "C3", "C4", "C5") if k in parts]
    # 数字电容横向等距，邻近的 C3 和 C5 在物理板上都以 VDD_3 为锚点。
    # R8 有 5 颗，机械地平分 390 会得到 97.5，使四颗电容和母线偏离 5 单位网格。
    # 间距向下取到 5 的倍数，再对称放回同一中心线上。
    gaps = len(digital) - 1
    pitch = 390 // (5 * gaps) * 5
    xs = [725 - gaps * pitch // 2 + i * pitch for i in range(len(digital))]
    bank(doc, digital, xs, height - 120)
    bank(doc, [parts[k] for k in ("C6", "C7", "C8")], [515, 595, 675], height - 270)
    for ref, x in (("C9", 760), ("R1", 840), ("R2", 925)):
        bank(doc, [parts[ref]], [x], height - 270)
    for ref, x in (("J1", 600), ("J2", 750), ("J3", 945)):
        if ref in parts:
            with_stubs(doc, parts[ref], x, height - 425)
    return doc
