"""可编辑的常规器件和原生网络标识。引脚端点、针号和物理盘分开存储。"""

from ..eprj import Document, compact, ids, uid
from ..schematic import attr, base, box, line, part_id
from .design import C8
from ..chips import R8


# 每项为引脚外端点、朝器件的方向、标注。U1 按端口重组，不能把排列序号当物理针号。
def io_functions():
    """按用途显示常用别名；引脚号仍由 DS5319 脚序唯一确定。"""
    return {
        "OSC_IN": "PD0 / OSC_IN",
        "OSC_OUT": "PD1 / OSC_OUT",
        "PA0": "PA0 / WKUP",
        "PA4": "PA4 / NSS",
        "PA5": "PA5 / SCK",
        "PA6": "PA6 / MISO",
        "PA7": "PA7 / MOSI",
        "PA9": "PA9 / TX1",
        "PA10": "PA10 / RX1",
        "PA11": "PA11 / USB_DM",
        "PA12": "PA12 / USB_DP",
        "PA13": "PA13 / SWDIO",
        "PA14": "PA14 / SWCLK",
        "PA15": "PA15 / JTDI",
        "PB2": "PB2 / BOOT1",
        "PB3": "PB3 / JTDO",
        "PB4": "PB4 / NJTRST",
        "PC13": "PC13 / TAMPER",
        "PC14": "PC14 / OSC32_IN",
        "PC15": "PC15 / OSC32_OUT",
    }


# 四边芯片从方框到真实电气端点为四格，导线从端点起另计。
QUAD_PIN = 20


def quad_pins(part):
    """按 DS5319 顶视图从左上角 1 脚逆时针编号。单位为 10 mil，线端间隔两格。"""
    cpu = R8 if part["package"] == "LQFP64" else C8
    count = len(cpu.pins) // 4
    pitch = part["symbol_pitch"]
    span = (count - 1) * pitch // 2
    outer = span + 50
    positions = []
    for index, name in enumerate(cpu.pins):
        side, offset = divmod(index, count)
        t = span - offset * pitch
        # rotation 是从引脚电气端点朝向本体的方向。
        point = ((-outer, t, 0), (-t, -outer, 90), (outer, -t, 180), (t, outer, 270))[side]
        positions.append((*point, name))
    return positions


def quad_pin(doc, pid, number, where):
    """四面同一排距。竖向针名随针脚旋转，引脚号留在本体以外，型号放在方框中间。"""
    x, y, angle, name = where
    pin = doc.add(
        "PIN",
        {**base(doc), "partId": pid, "display": True, "x": x, "y": y, "length": QUAD_PIN,
         "rotation": angle, "color": None, "pinShape": "NONE"},
        uid("pin", pid, number),
    )
    dx, dy = {0: (1, 0), 90: (0, 1), 180: (-1, 0), 270: (0, -1)}[angle]
    turn = 90 if dy else 0
    inside, outside = ("LEFT", "RIGHT") if dx + dy > 0 else ("RIGHT", "LEFT")
    attr(doc, pin, "Pin Name", name, x + dx * (QUAD_PIN + 3), y + dy * (QUAD_PIN + 3), inside + "_MIDDLE", 7,
         partId=pid, rotation=turn)
    attr(doc, pin, "Pin Number", number, x + dx * (QUAD_PIN - 2) - bool(dy), y + dy * (QUAD_PIN - 2) + bool(dx),
         outside + "_BOTTOM", 6, partId=pid, rotation=turn)
    attr(doc, pin, "Pin Type", "Undefined", partId=pid)


def pin_table(p):
    pkg = p["package"]
    if pkg in ("LQFP48", "LQFP64") and p.get("symbol_pitch") == 10:
        return quad_pins(p)
    if pkg == "LQFP64":
        # 显示顺序按端口分组，返回顺序始终严格跟随 chips.R8 的物理脚表。
        group = {f"PA{i}": (-120, -i * 20, 0) for i in range(16)}
        group.update({f"PC{i}": (-120, -340 - i * 20, 0) for i in range(13)})
        group.update({f"PB{i}": (120, -i * 20, 180) for i in range(16)})
        for key, y in zip(("PC13", "PC14", "PC15", "PD2"), (-340, -360, -380, -400), strict=True):
            group[key] = (120, y, 180)
        for key, y in zip(("OSC_IN", "OSC_OUT", "NRST", "BOOT0"), (-620, -640, -680, -715), strict=True):
            group[key] = (-120, y, 0)
        rails = ("VBAT", "VDDA", "VDD_1", "VDD_2", "VDD_3", "VDD_4", "VSSA", "VSS_1", "VSS_2", "VSS_3", "VSS_4")
        for key, y in zip(rails, (-445, -480, -515, -530, -545, -560, -600, -615, -630, -645, -660), strict=True):
            group[key] = (120, y, 180)
        names = io_functions()
        return [(*group[k], names.get(k, k)) for k in R8.pins]
    if pkg == "LQFP48":
        group = {f"PA{i}": (-120, -i * 20, 0) for i in range(16)}
        group.update({f"PB{i}": (120, -i * 20, 180) for i in range(16)})
        for key, y in zip(
            ("PC13", "PC14", "PC15", "OSC_IN", "OSC_OUT", "NRST", "BOOT0"),
            (-340, -360, -380, -420, -440, -480, -515),
            strict=True,
        ):
            group[key] = (-120, y, 0)
        for key, y in zip(
            ("VBAT", "VDDA", "VDD_1", "VDD_2", "VDD_3", "VSSA", "VSS_1", "VSS_2", "VSS_3"),
            (-345, -380, -415, -430, -445, -470, -485, -500, -515),
            strict=True,
        ):
            group[key] = (120, y, 180)
        names = io_functions()
        return [(*group[k], names.get(k, k)) for k in C8.pins]
    if pkg.startswith("HDR") or pkg == "TP3-P2.54":
        return [(-25, -p.get("symbol_pitch",25) * i, 0, str(i + 1)) for i in range(len(p["pads"]))]
    if pkg == "USB4105":
        # 顶视口焊盘序，不把 Type-C 连接器内部成对的 VBUS/GND 触点重复拆盘。
        rows = [
            (-85, -120, "A1/B12"),
            (-85, 0, "A4/B9"),
            (-85, -80, "B8 SBU2"),
            (-85, -25, "A5 CC1"),
            (-85, -55, "B7 D−"),
            (-85, -40, "A6 D+"),
            (85, -55, "A7 D−"),
            (85, -40, "B6 D+"),
            (85, -25, "B5 CC2"),
            (85, -80, "A8 SBU1"),
            (85, 0, "A9/B4"),
            (85, -120, "A12/B1"),
            (-85, -135, "SH1"),
            (85, -135, "SH2"),
            (-85, -150, "SH3"),
            (85, -150, "SH4"),
        ]
        return [(x, y, 0 if x < 0 else 180, name) for x, y, name in rows]
    if pkg == "SOT23-5":
        return [
            (-60, 0, 0, "IN"),
            (0, -45, 90, "GND"),
            (-60, -20, 0, "CE"),
            (60, -20, 180, "NC"),
            (60, 0, 180, "OUT"),
        ]
    if pkg == "JP2X3":
        pitch = p.get("symbol_pitch",25)
        return [
            (x, y, 0 if x < 0 else 180, str(i * 2 + j + 1))
            for i, y in enumerate((pitch, 0, -pitch))
            for j, x in enumerate((-30, 30))
        ]
    if pkg == "SOT23-LDO":
        return [(0, -45, 90, "GND"), (60, 0, 180, "OUT"), (-60, 0, 0, "IN")]
    if pkg == "SOT23-CC":
        return [(-40, 15, 0, "A1"), (-40, -15, 0, "A2"), (40, 0, 180, "K")]
    if pkg == "SOIC8-208":
        return [(-65, -i * 25, 0, name) for i, name in enumerate(("/CS", "DO", "/WP", "GND"))] + [
            (65, -75 + i * 25, 180, name) for i, name in enumerate(("DI", "CLK", "/HOLD", "VCC"))
        ]
    if pkg == "SKRP" and p.get("symbol_pitch") == 10:
        return [(-25, 5, 0, "1"), (-25, -5, 0, "2"), (25, 5, 180, "3"), (25, -5, 180, "4")]
    if pkg == "SKRP":
        return [(-15, 25, 270, "1"), (15, 25, 270, "2"), (-15, -25, 90, "3"), (15, -25, 90, "4")]
    if pkg in ("X3225", "X3225-YSX321SL", "X3215", "X3215-FC135"):
        ls = [(-30, 0, 0, "X1"), (-10, -25, 90, "CASE"), (30, 0, 180, "X2"), (10, -25, 90, "CASE")]
        return ls if pkg in ("X3225", "X3225-YSX321SL") else [ls[0], ls[2]]
    if pkg in ("FB0402", "SJ-OPEN", "D-SOD323"):
        return (
            [(20, 0, 180, "K"), (-20, 0, 0, "A")]
            if pkg == "D-SOD323"
            else [(-20, 0, 0, "1"), (20, 0, 180, "2")]
        )
    if pkg == "LED0603":
        return [(0, -20, 90, "K"), (0, 20, 270, "A")]
    return [(0, 20, 270, "1"), (0, -20, 90, "2")]


def draw_pin(doc, pid, i, where, *, length=10, names=False, numbers=False, kind="Undefined"):
    """Pin Name 和 Pin Number 挂在 PIN 下，网表使用 Number 而非显示位置。"""
    x, y, angle, name = where
    pin = doc.add(
        "PIN",
        {
            **base(doc),
            "partId": pid,
            "display": True,
            "x": x,
            "y": y,
            "length": length,
            "rotation": angle,
            "color": None,
            "pinShape": "NONE",
        },
        uid("pin", pid, i),
    )
    left = x < 0
    direction = 1 if left else -1
    inside = ("LEFT" if left else "RIGHT") + "_MIDDLE"
    outside = ("RIGHT" if left else "LEFT") + "_BOTTOM"
    # 稳压器底部的 GND 也由真实引脚显示，避免用附加文字覆盖脚名。
    if names and angle == 90:
        attr(doc, pin, "Pin Name", name, x, y + length + 13, "CENTER_MIDDLE", 8, partId=pid)
        attr(
            doc,
            pin,
            "Pin Number",
            i,
            x - 3 if numbers else None,
            y + length - 5 if numbers else None,
            "RIGHT_MIDDLE",
            6,
            partId=pid,
        )
    else:
        attr(
            doc,
            pin,
            "Pin Name",
            name,
            x + direction * (length + 5) if names else None,
            y if names else None,
            inside,
            8,
            partId=pid,
        )
        attr(
            doc,
            pin,
            "Pin Number",
            i,
            x + direction * (length - 2) if numbers and angle in (0, 180) else None,
            y + 1 if numbers and angle in (0, 180) else None,
            outside,
            6,
            partId=pid,
        )
    attr(doc, pin, "Pin Type", kind, partId=pid)


def symbol(p):
    """各封装的图形独立定义。二极管、电源选择和晶振不复用电阻图形。"""
    pkg = p["package"]
    pid = part_id(p)
    d = Document("SYMBOL", ids(p)["Symbol"], dict(title=pkg, docType=2, tags=[], source="", description=""))
    d.add("PART", {"title": ""}, pid)
    attr(d, "", "Designator", p["ref"].rstrip("0123456789") + "?", partId=pid)

    def wire(*pts):
        line(d, pid, pts)

    def rect(*xy):
        box(d, *xy, partId=pid)

    named = pkg in ("LQFP48", "LQFP64", "USB4105", "SOIC8-208", "SOT23-LDO", "SOT23-5")
    pitch = p.get("symbol_pitch",25)
    head = pkg.startswith("HDR") or pkg == "TP3-P2.54"
    quad = pkg in ("LQFP48", "LQFP64") and pitch == 10
    if quad:
        half = -quad_pins(p)[0][0] - QUAD_PIN
        rect(-half, half, half, -half)
        # 1 脚标记放在本体内部，四条外边保持等长。
        wire((-half + 4, half - 14), (-half + 14, half - 4))
    elif pkg == "LQFP48":
        rect(-105, 15, 105, -530)
    elif pkg == "LQFP64":
        rect(-105, 15, 105, -730)
    elif head:
        margin = 6 if pitch==10 else 12
        rect(-10, margin, 10, -pitch * (len(p["pads"]) - 1) - margin)
        for i in range(len(p["pads"])):
            k = -pitch * i
            rect(-3, k + 3, 3, k - 3)
    elif pkg == "USB4105":
        rect(-70, 15, 70, -165)
    elif pkg == "SOIC8-208":
        rect(-50, 15, 50, -90)
    elif pkg in ("SOT23-LDO", "SOT23-5"):
        rect(-45, 20, 45, -30)
    elif pkg == "SOT23-CC":
        for y in (15, -15):
            wire((-30, y), (-10, y))
            wire((-10, y + 7), (-10, y - 7), (3, y), (-10, y + 7))
            wire((3, y + 7), (3, y - 7))
            wire((3, y), (15, y), (15, 0), (30, 0))
    elif pkg == "JP2X3":
        end = 16 if pitch==10 else 36
        rect(-15, end, 15, -end)
        for x in (-7, 7):
            for y in (-pitch, 0, pitch):
                rect(x - 3, y + 3, x + 3, y - 3)
    elif pkg == "SKRP" and pitch == 10:
        for side in (-1, 1):
            wire((side*15,-5),(side*15,5))
            wire((side*15,0),(side*10,0))
            rect(side*9-1,1,side*9+1,-1)
        wire((-11,6),(11,6))
        wire((0,6),(0,16))
        wire((-5,16),(5,16))
    elif pkg == "SKRP":
        wire((-15, 15), (15, 15))
        wire((-15, -15), (15, -15))
        wire((0, -15), (0, -7), (9, 9))
        wire((0, 15), (0, 8))
    elif pkg in ("X3225", "X3225-YSX321SL", "X3215", "X3215-FC135"):
        rect(-5, 12, 5, -12)
        for s in (1, -1):
            wire((s * 10, 12), (s * 10, -12))
            wire((s * 10, 0), (s * 20, 0))
            if pkg in ("X3225", "X3225-YSX321SL"):
                wire((-10, s * 15), (10, s * 15))
    elif pkg == "D-SOD323":
        wire((-10, 0), (-7, 0))
        wire((-7, 7), (-7, -7), (6, 0), (-7, 7))
        wire((3, 8), (6, 8), (6, -8), (9, -8))
        wire((6, 0), (10, 0))
    elif pkg == "SJ-OPEN":
        wire((-10, 0), (-5, 0), (5, 6))
        wire((5, 0), (10, 0))
    elif pkg == "FB0402":
        for x in (-10, -5, 0, 5):
            wire((x, 0), (x + 1, 4), (x + 4, 4), (x + 5, 0))
    elif pkg.startswith("R"):
        rect(-4, 10, 4, -10)
    elif pkg.startswith("C"):
        for s in (1, -1):
            wire((0, 10 * s), (0, 2 * s))
            wire((-7, 2 * s), (7, 2 * s))
    elif pkg == "LED0603":
        wire((0, 10), (0, 6))
        wire((-7, 6), (7, 6), (0, -6), (-7, 6))
        wire((-7, -6), (7, -6))
        wire((0, -6), (0, -10))
        for dy in (1, 7):
            wire((-7, dy), (-14, dy + 5), (-10, dy + 5))
            wire((-14, dy + 5), (-13, dy + 1))
    else:
        raise ValueError(pkg)
    for n, pos in enumerate(pin_table(p), 1):
        if quad:
            quad_pin(d, pid, n, pos)
            continue
        draw_pin(
            d,
            pid,
            n,
            pos,
            length=15 if named or head or pkg == "JP2X3" else 10,
            names=named,
            numbers=named or head or pkg == "JP2X3",
        )
    return d


def markers(tag):
    """docType 18 为电源与地，19 为双向网络端口。这些标识不进 BOM 或 PCB。"""
    pid = uid("marker", tag, "part")
    key = uid("marker", tag, "symbol")
    dev = uid("marker", tag, "device")
    return pid, key, dev


def net_symbol(tag):
    """自己构造带单一电气锚点的网络标识，所有图形均在相应的符号中。"""
    pid, key, dev = markers(tag)
    port = tag in ("Left", "Right")
    value = "" if port else ("GND" if tag == "Ground" else "+3V3")
    title = "Netport-BI-" + tag if port else tag + "-" + value
    d = Document(
        "SYMBOL", key, dict(title=title, docType=19 if port else 18, tags=[], source="", description="")
    )
    d.add("PART", {"title": ""}, pid)
    direction = {"Power": 90, "Ground": 270, "Left": 180, "Right": 0}[tag]
    draw_pin(d, pid, 1, (0, 0, direction, "BI" if port else "Pin1"), length=5, kind="BI" if port else "IN")
    if port:
        side = 1 if tag == "Right" else -1
        line(
            d,
            pid,
            [(x * side, y) for x, y in ((5, 0), (10, 4), (16, 4), (21, 0), (16, -4), (10, -4), (5, 0))],
        )
    elif tag == "Power":
        line(d, pid, [(-6, 5), (6, 5)])
    else:
        for w, y in ((7, -5), (4, -8), (1, -11)):
            line(d, pid, [(-w, y), (w, y)])
    attr(d, "", "Symbol", title, partId=pid)
    attr(d, pid, "Name", value, partId=pid)
    meta = {"Name": value, "Symbol": key, "SymbolName": compact(dict(name=title, uuid=key, source=""))}
    if not port:
        attr(d, pid, "Global Net Name", value, partId=pid)
        meta["Global Net Name"] = value
    return d, Document(
        "DEVICE",
        dev,
        dict(
            title=title,
            tags=["特殊器件", "网络端口" if port else "网络标识"],
            images=[],
            source="",
            attributes=meta,
        ),
    )


def marker(doc, tag, net, x, y, *, label_x=None, radial=None):
    """实例名与电源全局网络名一致。文字绕开锚点，使用常规读图方向。"""
    pid, key, dev = markers(tag)
    rotation = 0
    if radial is not None:
        # 原生端口沿所在边朝外。只旋转符号，不旋转网络和物理引脚的关联。
        direction, label_x, label_y, anchor = radial
        rotation = (direction - {"Left": 180, "Right": 0, "Power": 90, "Ground": 270}[tag]) % 360
    cid = doc.add(
        "COMPONENT",
        {
            **base(doc),
            "partId": pid,
            "x": x,
            "y": y,
            "rotation": rotation,
            "isMirror": False,
            "attrs": {"Devices": "[]", "Footprints": "[]"},
        },
    )
    attr(doc, cid, "Symbol", key)
    attr(doc, cid, "Device", dev)
    dx, dy, align = {
        "Left": (-24, 0, "RIGHT_MIDDLE"),
        "Right": (24, 0, "LEFT_MIDDLE"),
        "Power": (0, 7, "CENTER_BOTTOM"),
        "Ground": (0, -13, "CENTER_TOP"),
    }[tag]
    if radial is not None:
        # 两排竖向网名都自下而上读。上排锚首字，下排锚末字。左右横排仍以首字对齐。
        attr(doc, cid, "Name", net, label_x, label_y, anchor, 7, rotation=direction % 180)
    elif label_x is not None:
        # 密排端子采用原生左锚点，电源和地的文字也与同列信号同高，给相邻针留足间隙。
        attr(doc, cid, "Name", net, label_x, y, "LEFT_MIDDLE", 7)
    else:
        attr(doc, cid, "Name", net, x + dx, y + dy, align, 8)
    if tag in ("Power", "Ground"):
        attr(doc, cid, "Global Net Name", net)
    return cid
