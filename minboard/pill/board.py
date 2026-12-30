"""C8 Plus、Mini 和 Classic 原生双面 PCB。所有形状先以毫米描述，落盘时统一转 mil。"""

from ..eprj import Document, ids, properties, uid
from ..pcb import add_net, layers, local_pad, mil, poly
from .design import AUTO, CLASSIC, MINI, has_board_link


def trace(doc, layer, points, width=0.13):
    """本体轮廓只上丝印或装配层，不能用无网络铜线代替。"""
    path = []
    for i, (x, y) in enumerate(points):
        if i == 1:
            path.append("L")
        path.extend((mil(x), mil(y)))
    doc.add(
        "POLY",
        dict(
            partitionId="",
            groupId="",
            netName="",
            layerId=layer,
            width=mil(width),
            path=path,
            locked=False,
            zIndex=-1,
            polyType="NORMAL",
        ),
    )


def rectangle(doc, x, y, w, h, layer=3):
    a, b, c, d = x - w / 2, y + h / 2, x + w / 2, y - h / 2
    trace(doc, layer, [(a, b), (c, b), (c, d), (a, d), (a, b)])


def footprint(p, *, revision=1):
    """独立封装内以未旋转局部坐标定义所有焊盘和孔，避免将实例变换重复两次。"""
    pkg = p["package"]
    d = Document("FOOTPRINT", ids(p)["Footprint"], dict(title=pkg, description="", tags=[], source=""))
    layers(d)
    add_net(d, "")
    for pad in p["pads"]:
        i = pad["pad"]
        npth = pad["npth"]
        shape = dict(padType=pad["shape"], width=mil(pad["w"]), height=mil(pad["h"]))
        if pad["shape"] == "RECT":
            shape["radius"] = 0
        hole = None
        if pad["drill"]:
            hole = dict(
                holeType="SLOT" if pad["slot"] else "ROUND",
                width=mil(pad["slot"] or pad["drill"]),
                height=mil(pad["drill"]),
                cornerRadius=0,
            )
        test = pkg == "TP3-P2.54"
        # 手焊点、开路跳线和定位孔不印锡膏。实体测试点必须保留有网络的盘和阻焊开窗。
        dry = test or pkg == "SJ-OPEN"
        paste = mil(-0.62) if dry else None
        d.add(
            "PAD",
            dict(
                groupId="",
                layerId=12 if hole else 1,
                locked=False,
                zIndex=i,
                netName="",
                num="" if npth else str(i),
                centerX=mil(pad["dx"]),
                centerY=mil(pad["dy"]),
                padAngle=pad["local_angle"],
                hole=hole,
                defaultPad=shape,
                specialPad=[],
                padOffsetX=0,
                padOffsetY=0,
                relativeAngle=0,
                plated=not npth,
                padType="TEST" if test else "NORMAL",
                topSolderExpansion=None,
                bottomSolderExpansion=None,
                topPasteExpansion=paste,
                bottomPasteExpansion=paste,
                connectMode="DIRECT" if not npth else None,
                spokeWidth=None,
                spokeSpace=None,
                spokeAngle=None,
                padLen=0,
            ),
            local_pad(pkg, i),
        )
    if pkg == "LQFP64":
        # LQFP64 本体为 10 mm 正方形。1 脚保留倒角和圆点，四边中段让开扇出。
        for x, y in ((-1, 1), (1, 1), (1, -1), (-1, -1)):
            corner = [(-4.93, 4.3), (-4.3, 4.93)] if (x, y)==(-1, 1) else [(4.93*x, 4.93*y)]
            trace(d, 3, [(4.93*x, 2.8*y), *corner, (2.8*x, 4.93*y)], .12)
        trace(d, 3, [(-6.35, 4.27), (-6.35, 4.31)], .36)
        rectangle(d, 0, 0, 10, 10, 9)
    elif pkg == "LQFP48":
        if revision == 2:
            # 仅在四角画出等长定位线，保留 1 脚倒角。中段让开扇出孔，装配层保留完整本体。
            for x, y in ((-1, 1), (1, 1), (1, -1), (-1, -1)):
                corner = [(-3.43, 2.80), (-2.80, 3.43)] if (x, y) == (-1, 1) else [(3.43 * x, 3.43 * y)]
                trace(d, 3, [(3.43 * x, 1.50 * y), *corner, (1.50 * x, 3.43 * y)], 0.12)
        else:
            trace(
                d,
                3,
                [(-3.43, 2.80), (-2.80, 3.43), (3.43, 3.43), (3.43, -3.43), (-3.43, -3.43), (-3.43, 2.80)],
                0.12,
            )
        # 再加一个位于本体之外的 1 脚圆点，装好芯片仍能辨认方向。
        trace(d, 3, [(-4.85, 3.27), (-4.85, 3.31)], 0.36)
        rectangle(d, 0, 0, 7, 7, 9)
    elif pkg.startswith("HDR"):
        n = len(p["pads"])
        y = -3.3 if n == 4 else 0
        rectangle(d, 0, 0, n * 2.54 - 0.12, 2.36, 9)
        if n == 4:
            # 弯排针翻到竖排后，塑壳在插针孔的右侧。
            rectangle(d, 0, y, 10.05, 2.48)
            for i in range(4):
                x = 2.54 * (i - 1.5)
                trace(d, 3, [(x, -1.16), (x, -2.03)])
        else:
            # 仅外侧连续标线，内侧需给斜放 MCU 及电容的焊盘让位。
            pass
    elif pkg == "JP2X3":
        rectangle(d, 0, 0, 7.52, 4.98)
        rectangle(d, 0, 0, 7.62, 5.08, 9)
        trace(d, 3, [(-3.76, 0), (3.76, 0)])
    elif pkg == "USB4105":
        rectangle(d, 3.675, 0, 7.35, 8.94, 9)
        for s in (1, -1):
            trace(d, 3, [(0.5, 4.47 * s), (1.38, 4.47 * s)])
            trace(d, 3, [(3.77, 4.47 * s), (5.42, 4.47 * s)])
    elif pkg == "SKRP":
        rectangle(d, 0, 0, 4.2, 3.2, 9)
        rectangle(d, 0, 0, 2.55, 2.48)
        if revision == 2:
            # 复位键下方有背面供电换层孔，按键定位线与钻孔分开。
            trace(d, 3, [(-0.42, 0.10), (0.42, 0.10)], 0.16)
        else:
            trace(d, 3, [(-0.30, 0), (0.30, 0)], 0.64)
    elif pkg == "SOIC8-208":
        rectangle(d, 0, 0, 5.28, 5.28, 9)
        trace(
            d, 3, [(-1.67, 1.78), (-1.37, 2.08), (1.66, 2.08), (1.66, -1.96), (-1.67, -1.96), (-1.67, 1.78)]
        )
        trace(d, 3, [(-1.21, 1.32), (-1.21, 1.46)], 0.32)
    elif pkg == "SOT23-5":
        rectangle(d, 0, 0, 2.95, 1.6, 9)
        trace(d, 3, [(-1.46, -0.28), (-1.46, 0.29), (1.46, 0.29), (1.46, -0.28)])
        trace(d, 3, [(-1.08, -0.16), (-1.01, -0.16)], 0.26)
    elif pkg.startswith("SOT23"):
        rectangle(d, 0, 0, 2.95, 1.5, 9)
        trace(d, 3, [(-1.45, 0.8), (-1.45, 0), (-0.65, 0)])
        trace(d, 3, [(1.32, 0.66), (1.32, 0.15)])
    elif pkg in ("LED0603", "D-SOD323"):
        x = 0.16 if pkg == "LED0603" else 0.50
        trace(d, 3, [(-x, -0.46), (-x, 0.46)], 0.16)
        trace(d, 3, [(x, -0.36), (-x, 0), (x, 0.36)], 0.12)
        rectangle(d, 0, 0, 1.6 if pkg == "LED0603" else 1.8, 0.8 if pkg == "LED0603" else 1.25, 9)
    elif pkg in ("X3225", "X3225-YSX321SL"):
        rectangle(d, 0, 0, 3.2, 2.5, 9)
        if revision == 2:
            # 晶体背面的 PD1 过孔穿过封装中心。定位标识分上下两段让孔。
            for sign in (-1, 1):
                trace(d, 3, [(0, 0.42 * sign), (0, 1.05 * sign)])
        else:
            trace(d, 3, [(-0.16, -0.57), (-0.16, 0.45)])
            trace(d, 3, [(0.16, -0.57), (0.16, 0.45)])
        trace(d, 3, [(-1.55, 0), (-0.65, 0)])
    elif pkg in ("X3215", "X3215-FC135"):
        rectangle(d, 0, 0, 3.2, 1.5, 9)
        rectangle(d, 0, 0, 0.85, 0.48)
        if pkg == "X3215-FC135":
            # 厂方的阴影区需无线路和铜皮。约束挂到封装上，移动晶振时一起移动。
            d.add(
                "REGION",
                dict(
                    groupId=0,
                    layerId=1,
                    locked=False,
                    regionType="PROHIBIT",
                    prohibitType=["TRACK", "VIA", "FILL", "COPPER"],
                    width=mil(0.05),
                    path=[["R", mil(-0.75), mil(0.90), mil(1.50), mil(1.80), 0, 0]],
                ),
            )
    elif pkg not in ("TP3-P2.54", "SJ-OPEN"):
        size = (1.6, 0.8) if pkg == "C0603" else (1.0, 0.5)
        rectangle(d, 0, 0, *size, 9)
    return d


def label(d, string, x, y, size, angle=0, bottom=False, stroke=0.12):
    """PCB 字符高度为实际字高标称值，专业版底层制版已自动翻面，不再添加第二次镜像。"""
    d.add(
        "STRING",
        dict(
            partitionId="",
            groupId="",
            layerId=4 if bottom else 3,
            text=string,
            x=mil(x),
            y=mil(y),
            angle=angle,
            fontSize=mil(size),
            fontFamily="Arial",
            strokeWidth=mil(stroke),
            bold=False,
            italic=False,
            origin="CENTER_MIDDLE",
            reverse=False,
            expansion=0,
            mirror=False,
            locked=False,
            zIndex=-1,
        ),
    )


def compact_name(s):
    return {"+5V": "5V", "+3V3": "3V3", "GND": "GND", "NRST": "RST"}.get(
        s, s[1:] if s.startswith("P") else s
    )


def legend(doc, parts, *, mini=False):
    """每个侧针的丝印都直接取自身针网，不能另存一份自由文字表。"""
    for y_line in (19.20, 1.58):
        trace(doc, 3, [(0.28, y_line), (50.84, y_line)])
    for key, y in (("P1", 20.02), ("P2", 0.76)):
        for p in parts[key]["pads"]:
            s = compact_name(p["net"])
            for is_back in (False, True):
                label(doc, s, p["x"], y, 0.78 if len(s) <= 2 else 0.73, bottom=is_back, stroke=0.115)
    for p, s in zip(parts["P3"]["pads"], ("3V3", "DIO", "CLK", "GND"), strict=True):
        label(doc, s, 51.56, p["y"], 0.73)
        label(doc, s, 49.10, p["y"], 0.84, bottom=True)
    for p, s in zip(parts["P4"]["pads"], ("B2", "D1", "D0"), strict=True):
        label(doc, s, p["x"], p["y"] + 1.25, 0.7, bottom=True)
    # 精简版把板名放在原用户键附近。删掉的按键、焊桥和 Flash 不留下丝印。
    top = [("RST", 15.35, 16.0, 0.81), ("BOOT", 15.4, 4.92, 0.72)]
    back = [("STM32F103C8T6", 14.10, 9.94, 0.91)]
    if mini:
        top.append(("C8 MINI", 40.8, 8.52, 0.98))
        back.append(("C8 MINI  /  01", 14.10, 8.39, 0.72))
    else:
        top.extend([("KEY", 40.78, 10.50, 0.67), ("B2", 37.80, 14.35, 0.67)])
        back.extend(
            [
                ("C8 PLUS  /  01", 14.10, 8.39, 0.72),
                ("FLASH", parts["U3"]["x"], parts["U3"]["y"], 0.72),
                ("SB1", 7.63, 15.95, 0.66),
            ]
        )
    top.append(("PWR", 37.45, 5.18, 0.65))
    if not mini:
        top.extend([("C8", 26.3, 10.98, 1.10), ("PLUS", 26.3, 10.09, 0.57)])
    back.extend([("P4", 25.72, 15.34, 0.68), ("SWD", 49.1, 4.62, 0.68)])
    for s, x, y, h in top:
        label(doc, s, x, y, h)
    for s, x, y, h in back:
        label(doc, s, x, y, h, bottom=True)


def classic_legend(d, parts, *, revision):
    """正面模仿经典板按孔分格，底面也保留可读的排针、SWD 和补充 IO。"""
    names = {"GND": "G", "+3V3": "3.3", "NRST": "R"}
    for ref, baseline in (("P1", 21.58), ("P2", 1.28)):
        part = parts[ref]
        x, y = part["x"], part["y"]
        rectangle(d, x, y, 50.8, 2.48)
        for i in range(1, 20):
            edge = x + (i - 10) * 2.54
            trace(d, 3, [(edge, y - 1.24), (edge, y + 1.24)], 0.12)
        for pad in part["pads"]:
            name = names.get(pad["net"], compact_name(pad["net"]))
            for bottom in (False, True):
                label(d, name, pad["x"], baseline, 0.84 if len(name) < 3 else 0.78, bottom=bottom)
    for pad, name in zip(parts["P3"]["pads"], ("3V3", "SWDIO", "SWCLK", "GND"), strict=True):
        label(d, name, 50.86, pad["y"], 0.84, bottom=True)
    for pad, name in zip(parts["P4"]["pads"], ("B2", "D1", "D0"), strict=True):
        label(d, name, pad["x"], 17.57, 0.68, bottom=True)
    if revision == 2:
        # BOOT0 / BOOT1 与排针上的 B0 / B1 是不同功能。按真实行名标明，
        # 两个挡位只在对应的外侧针列下各标一次，装上跳帽也能看清。
        for i in (0, 1):
            pad = parts["JP1"]["pads"][i]
            label(d, f"BOOT{i}", 18.90, pad["y"], 0.68)
        for number, pin in (("0", 5), ("1", 1)):
            label(d, number, parts["JP1"]["pads"][pin - 1]["x"], 11.43, 0.82)
        for msg, x, y, size in (
            ("RESET", 18.90, 8.08, 0.78),
            ("STM32", 40.76, 12.63, 1.05),
            ("F103C8T6", 40.76, 11.35, 0.73),
            ("PWR", 44.75, 16.85, 0.72),
            ("PC13", 44.75, 6.01, 0.72),
        ):
            label(d, msg, x, y, size)
        label(d, "C8   /   R02", 13.50, 11.43, 0.82, bottom=True)
        return
    for i, y in enumerate((16, 13.46)):
        label(d, "0", 9.13, y, 0.77)
        label(d, "1", 17.88, y, 0.77)
        label(d, f"B{i}", 19.44, y, 0.74)
    for msg, x, y, size in (
        ("BOOT", 13.50, 11.41, 0.80),
        ("RESET", 18.16, 8.06, 0.82),
        ("STM32", 40.76, 12.91, 1.12),
        ("F103C8T6", 40.76, 11.60, 0.73),
        ("PWR", 44.64, 16.83, 0.72),
        ("PC13", 44.64, 6.04, 0.72),
    ):
        label(d, msg, x, y, size)
    label(d, "C8  /  TYPE-C", 12.8, 11.33, 0.85, bottom=True)


def auto_legend(doc, parts, width, height):
    """针序标注取自焊盘。P1、P2 随排距移动，型号位于双晶体与指示灯之间。"""
    mid = height/2
    names = {"GND":"G", "+3V3":"3.3", "NRST":"R"}
    for ref, sign in (("P1",1), ("P2",-1)):
        part = parts[ref]
        count = len(part["pads"])
        x, y = part["x"], part["y"]
        rectangle(doc, x, y, count*2.54, 2.48)
        for i in range(1, count):
            edge = x+(i-count/2)*2.54
            trace(doc, 3, [(edge,y-1.24), (edge,y+1.24)], .12)
        for pad in part["pads"]:
            name = names.get(pad["net"], compact_name(pad["net"]))
            for bottom in (False, True):
                label(doc, name, pad["x"], y+sign*2.53, .84 if len(name)<3 else .74, bottom=bottom)
    for pad, name in zip(parts["P3"]["pads"], ("3V3","SWDIO","SWCLK","GND"), strict=True):
        label(doc, name, width-2.48, pad["y"], .84, bottom=True)
    for pad in parts["P4"]["pads"]:
        label(doc, compact_name(pad["net"]), pad["x"], pad["y"]+1.09, .68, bottom=True)
    for i in (0, 1):
        label(doc, f"BOOT{i}", 18.90, parts["JP1"]["pads"][i]["y"], .68)
    for name, pin in (("0",5), ("1",1)):
        label(doc, name, parts["JP1"]["pads"][pin-1]["x"], mid, .82)
    mark = (parts["X2"]["x"]+parts["D1"]["x"])/2+.38
    kind = parts["U1"]["value"]
    for name,x,y,size in (("RESET",18.90, parts["SW1"]["y"],.78), ("STM32",mark,mid+1.2,1.05),
                          (kind[5:],mark,mid-.08,.73), ("PWR",width-8.59,mid+5.42,.72),
                          ("PC13",width-8.59,mid-5.42,.72)):
        label(doc, name, x, y, size)
    label(doc, kind[9:11]+"  /  CLASSIC", 13.50, mid, .72, bottom=True)


def put_part(d, p, *, channel=None):
    """用与原理图一致的 Unique ID 绑定器件，并给每个有编号焊盘写 PAD_NET。"""
    r = p["ref"]
    cid = uid(d.key, r)
    attrs = {
        "Unique ID": uid("instance", r),
        "Devices": "[]",
        "Footprints": "[]",
        "DeviceName": properties(p)["DeviceName"],
    }
    if channel is not None:
        attrs["Channel ID"] = channel
    d.add(
        "COMPONENT",
        dict(
            partitionId="",
            groupId="",
            layerId=p["layer"],
            locked=False,
            zIndex=-1,
            x=mil(p["x"]),
            y=mil(p["y"]),
            angle=p["angle"],
            attrs=attrs,
            footprintPrimitives=True,
            pinSwap=False,
            pinSwapInfo={},
        ),
        cid,
    )
    # 同数值器件可能同时有已装和未装位，按实例覆盖 BOM，不能改共享库默认值。
    fields = {"Device": ids(p)["Device"], "Footprint": ids(p)["Footprint"], "Designator": r}
    if not p["fit"]:
        fields["Add into BOM"] = "no"
    for key, value in fields.items():
        # 高密度核心板优先给用户能接触的接口留字，内部完整位号由装配图和属性保留。
        assembly = key == "Designator"
        d.add(
            "ATTR",
            dict(
                partitionId="",
                groupId="",
                parentId=cid,
                layerId=8 + p["layer"] if assembly else p["layer"] + 2,
                x=mil(3.68 if r == "J1" else p["x"]) if assembly else None,
                y=mil(p["y"]) if assembly else None,
                key=key,
                value=value,
                keyVisible=False,
                valueVisible=assembly,
                fontFamily="default",
                fontSize=mil(0.48),
                strokeWidth=mil(0.09),
                bold=False,
                italic=False,
                origin="CENTER_MIDDLE",
                angle=0,
                reverse=False,
                expansion=0,
                mirror=False,
                locked=False,
                zIndex=-1,
            ),
        )
    for pad in p["pads"]:
        if pad["npth"]:
            continue
        num = pad["pad"]
        d.keyed(
            "PAD_NET",
            [cid, str(num), local_pad(p["package"], num)],
            dict(partitionId="", padNet=pad["net"], padLen=0, attrsMap={}),
        )


def make_pcb(plan, identity, copper, *, channels=None):
    """装入本版匹配的走线与地铜框，真实实铜须在专业版重铺并回读。"""
    d = Document(
        "PCB",
        identity["pcb"],
        dict(title="Layout", parent="", source="", board=identity["board"], zIndex=None),
    )
    # 双面都有排针标注，初次打开时隐藏背面文字，避免顶视图重叠。导出仍保留底面丝印。
    layers(d, show_bottom_silk=False)
    for net in ("", *plan["board"]["nets"]):
        add_net(d, net)
    w, h = plan["board"]["width_mm"], plan["board"]["height_mm"]
    cut = 0.4
    corners = [
        (0, cut),
        (cut, 0),
        (w - cut, 0),
        (w, cut),
        (w, h - cut),
        (w - cut, h),
        (cut, h),
        (0, h - cut),
        (0, cut),
    ]
    xy = [mil(v) for point in corners for v in point]
    poly(d, 11, [*xy[:2], "L", *xy[2:]], True)
    parts = {p["ref"]: p for p in plan["board"]["parts"]}
    if has_board_link(plan) and (not channels or parts.keys() != channels.keys()):
        raise ValueError("C8 R02 需要与原理图同一批生成的完整通道编号。")
    for p in parts.values():
        put_part(d, p, channel=channels[p["ref"]] if channels else None)
    if plan["profile"] == AUTO:
        auto_legend(d, parts, w, h)
    elif plan["profile"] == CLASSIC:
        classic_legend(d, parts, revision=plan.get("revision", 1))
    else:
        legend(d, parts, mini=plan["profile"] == MINI)
    return add_copper(d, w, h, copper)


def add_copper(d, w, h, copper):
    """将毫米走线、过孔和双层地铜写入同一 PCB 文档。"""
    for net, layer, width, xy in copper["tracks"]:
        for (x1, y1), (x2, y2) in zip(xy, xy[1:]):
            d.add(
                "LINE",
                dict(
                    partitionId="",
                    groupId=0,
                    netName=net,
                    layerId=layer,
                    startX=mil(x1),
                    startY=mil(y1),
                    endX=mil(x2),
                    endY=mil(y2),
                    width=mil(width),
                    locked=False,
                    zIndex=-1,
                ),
            )
    for net, x, y, drill, outer in copper["vias"]:
        d.add(
            "VIA",
            dict(
                partitionId="",
                groupId=0,
                netName=net,
                ruleName="",
                centerX=mil(x),
                centerY=mil(y),
                holeDiameter=mil(drill),
                viaDiameter=mil(outer),
                viaType="NORMAL",
                topSolderExpansion=None,
                bottomSolderExpansion=None,
                locked=False,
                unusedInnerLayers=[],
                propagationDelay=0,
            ),
        )
    pours = {}
    for layer in (1, 2):
        paths = [["R", 0, mil(h), mil(w), mil(h), 0, 0]]
        pours[layer] = d.add(
            "POUR",
            dict(
                partitionId="",
                groupId=0,
                netName="GND",
                layerId=layer,
                width=0.2,
                name="GND_" + str(layer),
                order=1,
                path=paths,
                pourType={"pourType": "SOLID", "fineness": 8},
                keepIsland=False,
                locked=False,
                zIndex=-1,
            ),
        )
    # 这两面实铜由同一布线在专业版离线重铺得到，固定模板可在打开时直接显示。
    # 图形使用原生 POURED 路径坐标系，不能按焊盘 mil 再换算一次。
    for layer, regions in copper.get("filled", {}).items():
        target = pours[int(layer)]
        fills = [
            dict(strokeWidth=0, fill=True, path=path, id=uid("copper", target, k))
            for k, path in enumerate(regions)
        ]
        d.keyed("POURED", [target], {"pourFill": fills})
    return d
