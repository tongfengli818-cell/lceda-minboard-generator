"""按已核对的板级坐标生成两层 PCB、封装焊盘和每一条 PAD_NET 关系。"""

from .eprj import Document, ids, properties, uid
from .layout import rotated
from .silk import silk

# 文件格式用 mil。毫米只在序列化边界转换一次，绝不与原理图坐标混用。
def mil(mm):
    return round(mm / 0.0254, 6)


def layers(doc, *, show_bottom_silk=True):
    """注册需要的层，只有 TOP / BOTTOM 两个走线层。未指定制造叠层与阻抗。"""
    active = ["TOP", "BOTTOM", "TOP_SILK", "BOT_SILK", "TOP_SOLDER_MASK",
              "BOT_SOLDER_MASK", "TOP_PASTE_MASK", "BOT_PASTE_MASK",
              "TOP_ASSEMBLY", "BOT_ASSEMBLY", "OUTLINE", "MULTI", "DOCUMENT", "MECHANICAL"]
    colors = {1: "#e53935", 2: "#2865d6", 3: "#f8d66b", 4: "#74b4ca",
              5: "#b43fb6", 6: "#7a31b8", 11: "#c152e8", 12: "#b4bdc8"}
    for num, kind in [*enumerate(active, 1), (47, "HOLE")]:
        color = colors.get(num, "#a8b6c0")
        doc.keyed("LAYER", [num], {"layerId": num, "layerType": kind,
                  "layerName": kind.replace("_", " ").title(), "use": True,
                  "show": num in (1, 2, 3, 11, 12, 47) or (num == 4 and show_bottom_silk), "locked": False,
                  "activeColor": color, "activateTransparency": 1,
                  "inactiveColor": "#636b74", "inactiveTransparency": 1})
    doc.add("ACTIVE_LAYER", {"layerId": 1}, "ACTIVE_LAYER")
    doc.add("CANVAS", {"originX": 0, "originY": 0, "unit": "mil", "gridXSize": 5, "gridYSize": 5,
                       "snapXSize": 1, "snapYSize": 1, "altSnapXSize": 1, "altSnapYSize": 1,
                       "gridType": "GRID", "multiGridType": "NONE", "multiGridRatio": 5,
                       "highlightValue": 0.5, "layerBrightness": "NORMAL"}, "CANVAS")


def add_net(doc, net):
    doc.keyed("NET", [net], {"netType": None, "specialColor": None, "retLine": True,
              "differentialName": None, "isPositiveNet": False, "equalLengthGroupName": None})


def local_pad(package, n):
    """封装焊盘局部 ID 与顶层 PAD_NET 复合键第四项必须一致。"""
    return uid(package, "pad", n)


def poly(doc, layer, path, outline=False):
    doc.add("POLY", {"partitionId": "", "groupId": "", "layerId": layer, "netName": "",
            "width": mil(0.1), "path": path, "locked": False, "zIndex": -1,
            "polyType": "BOARD_OUTLINE" if outline else "NORMAL"})


def footprint(part):
    """把毫米绝对坐标逆旋转到封装局部坐标。位号实例上的旋转只生效一次。"""
    package = part["package"]
    doc = Document("FOOTPRINT", ids(part)["Footprint"],
                   {"title": package, "description": "", "tags": [], "source": ""})
    layers(doc)
    add_net(doc, "")
    angle = part["angle"]
    for pad in part["pads"]:
        n = pad["pad"]
        x, y = rotated(pad["x"] - part["x"], pad["y"] - part["y"], -angle % 360)
        w, h = pad["w"], pad["h"]
        if angle % 180:
            w, h = h, w
        drill = mil(pad["drill"])
        hole = {"holeType": "ROUND", "width": drill, "height": drill, "cornerRadius": 0} if drill else None
        shape = {"width": mil(w), "height": mil(h)}
        if drill and n != 1:
            shape.update(padType="ELLIPSE")
        else:
            shape.update(padType="RECT", radius=0)
        doc.add("PAD", {"groupId": "", "layerId": 12 if hole else 1, "locked": False, "zIndex": n,
                "netName": "", "num": str(n), "centerX": mil(x), "centerY": mil(y),
                "padAngle": 0, "hole": hole, "defaultPad": shape, "specialPad": [],
                "padOffsetX": 0, "padOffsetY": 0, "relativeAngle": 0, "plated": True,
                "padType": "NORMAL", "topSolderExpansion": None, "bottomSolderExpansion": None,
                "topPasteExpansion": None, "bottomPasteExpansion": None, "connectMode": "DIRECT" if part.get("solid") else None,
                "spokeSpace": None, "spokeWidth": None, "spokeAngle": None, "padLen": 0},
                local_pad(package, n))
    # 仅画避开焊盘的定位图形。U1 左上角带倒角，排针以方盘标记 1 脚。
    if package.startswith("LQFP"):
        a, cut = mil((part["w"] - 3.0) / 2), mil(0.65)
        poly(doc, 3, [-a, a - cut, "L", -a + cut, a, a, a, a, -a, -a, -a, -a, a - cut])
    elif package.startswith("HDR"):
        half = mil(len(part["pads"]) * 1.27)
        poly(doc, 3, ["R", -half, 50, 2 * half, 100, 0, 0])
    else:
        for y in [-0.67, 0.67]:
            poly(doc, 3, [mil(-0.38), mil(y), "L", mil(0.38), mil(y)])
    return doc


def add_part(doc, part, identity, mark, channel):
    """以共享 Unique ID 关联原理图；焊盘网络必须按实体焊盘局部 ID 编码。"""
    ref = part["ref"]
    cid = uid(identity["pcb"], ref)
    attrs = {"Channel ID": channel, "Unique ID": uid("instance", ref), "Devices": "[]", "Footprints": "[]",
             "DeviceName": properties(part)["DeviceName"]}
    doc.add("COMPONENT", {"partitionId": "", "groupId": "", "layerId": 1, "locked": False, "zIndex": -1,
            "x": mil(part["x"]), "y": mil(part["y"]), "angle": part["angle"],
            "attrs": attrs, "footprintPrimitives": True, "pinSwap": False, "pinSwapInfo": {}}, cid)
    for key, value in (("Device", ids(part)["Device"]), ("Footprint", ids(part)["Footprint"]),
                       ("Designator", ref)):
        # 阻容丝印空间有限，保留可编辑属性，避免自动压到相邻焊盘上。
        visible = key == "Designator" and mark is not None
        doc.add("ATTR", {"partitionId": "", "groupId": "", "parentId": cid, "layerId": 3,
                "x": mil(mark.x) if visible else None, "y": mil(mark.y) if visible else None, "key": key,
                "value": value, "keyVisible": False, "valueVisible": visible, "fontFamily": "default",
                "fontSize": mil(mark.height if visible else 0.6), "strokeWidth": mil(0.12),
                "bold": False, "italic": False, "origin": "CENTER_MIDDLE",
                "angle": mark.angle if visible else 0, "reverse": False, "expansion": 0,
                "mirror": False, "locked": False, "zIndex": -1})
    for pad in part["pads"]:
        n = pad["pad"]
        doc.keyed("PAD_NET", [cid, str(n), local_pad(part["package"], n)],
                  {"partitionId": "", "padNet": pad["net"] or "", "padLen": 0, "attrsMap": {}})


def make_pcb(plan, doc_ids, *, channels):
    board = plan["board"]
    doc = Document("PCB", doc_ids["pcb"], {"title": "Layout", "parent": "", "source": "",
                                          "board": doc_ids["board"], "zIndex": None})
    layers(doc)
    for net in ("", *board["nets"]):
        add_net(doc, net)
    w, h = mil(board["width_mm"]), mil(board["height_mm"])
    poly(doc, 11, ["R", 0, h, w, h, 0, 0], outline=True)
    labels, notes = silk(board)
    for part in board["parts"]:
        add_part(doc, part, doc_ids, labels.get(part["ref"]), channels[part["ref"]])
    for mark in notes:
        doc.add("STRING", {"partitionId": "", "groupId": "", "layerId": 3,
                "text": mark.text, "x": mil(mark.x), "y": mil(mark.y), "angle": mark.angle,
                "fontSize": mil(mark.height), "fontFamily": "Arial", "strokeWidth": mil(0.11),
                "bold": False, "italic": False, "origin": "CENTER_MIDDLE",
                "reverse": False, "expansion": 0, "mirror": False, "locked": False, "zIndex": -1})
    if board["routed"]:
        from .pill.board import add_copper, label
        from .routing import copper
        from .silk import back_marks
        cu = copper(plan)
        add_copper(doc, board["width_mm"], board["height_mm"], cu)
        if plan.get("sheet_revision") == 2:
            for mark in back_marks(board, cu):
                label(doc, mark.text, mark.x, mark.y, mark.height, mark.angle, bottom=True, stroke=.11)
    return doc
