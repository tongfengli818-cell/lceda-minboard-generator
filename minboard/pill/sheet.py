"""单页核心板原理图，采用 50 mil 锚点、短母线和同高端口。"""

from ..eprj import Document, ids, properties, uid
from ..schematic import attr, base, box, part_id, text, wire
from .design import AUTO, CLASSIC, MINI, POWER, has_board_link
from .symbols import marker, pin_table


def instance_id(sheet, ref):
    """给可调版物理器件保留数字开头的混合 ID，避免字母加纯数字被识别为通道前缀。"""
    # P2 的 a624874816763427 会在专业版被派生为 $1a3，C11 的 cfcda… 也有此现象。
    # 固定前缀后仍有 14 个十六进制位区分实例，Document.add 继续严格检查重复。
    return "1c" + uid(sheet, ref)[2:]


class Sheet:
    """按器件的真实引脚索引连线。装配和几何检查沿用同一个板级器件表。"""

    def __init__(self, plan, identity):
        self.doc = Document(
            "SCH_PAGE",
            identity["sheet"],
            {"title": "MCU", "schematic": identity["sch"], "source": "", "zIndex": 1},
        )
        self.linked = has_board_link(plan)
        self.plan = plan
        self.classic = plan["profile"] == CLASSIC
        self.mini = plan["profile"] in (MINI, CLASSIC)
        self.parts = {p["ref"]: p for p in plan["board"]["parts"]}
        self.ends = {}
        self.label_columns = {}
        self.radial = {}
        # 记住图页中物理器件实际的创建次序。网络标识另建，不占用器件通道编号。
        self.channels = {}
        self.links = []
        self.marks = []

    def area(self, x, top, end, bottom, title):
        box(self.doc, x, top, end, bottom, True, "#607B8B")
        text(self.doc, x + 12, top - 16, title, 11, "#1D4F69")

    def at(self, r, x, y, *, align="above", angle=0):
        """只允许明确的 0° / 180° 元件方向。元件旋转不改变物理脚号和文字朝向。"""
        p = self.parts[r]
        d = self.doc
        cid = instance_id(d.key, r) if self.plan["profile"] == AUTO else uid(d.key, r)
        settings = {
            "Symbols": "[]",
            "Footprints": "[]",
            "Devices": "[]",
            "pinClass": {},
            "differentialPairClass": {},
            **properties(p),
        }
        d.add(
            "COMPONENT",
            {
                **base(d),
                "partId": part_id(p),
                "x": x,
                "y": y,
                "rotation": angle,
                "isMirror": False,
                "attrs": settings,
            },
            cid,
        )
        for key, value in ids(p).items():
            attr(d, cid, key, value)
        attr(d, cid, "Unique ID", uid("instance", r))
        attr(d, cid, "Value", p["value"])
        if not p["fit"]:
            attr(d, cid, "Add into BOM", "no")
        # 未装配仍转 PCB，否则选装元件的焊盘会在下一次 ECO 时消失。
        attr(d, cid, "Convert to PCB", "yes")
        # PCB 的原生 Name 按元件数值求值，附加 DNP 会触发导入变更。
        # 关联版把装配说明移到图注，原理图和 PCB 均在实例属性中保留 Add into BOM=no。
        legacy_dnp = not self.linked and not p["fit"] and r not in ("P4", "SB1")
        value = p["value"] + (" DNP" if legacy_dnp else "")
        if align == "above":
            loc = (x, y + 42, x, y + 28, "CENTER_MIDDLE")
        elif align == "right":
            loc = (x + 12, y + 6, x + 12, y - 6, "LEFT_MIDDLE")
        elif align == "left":
            loc = (x - 12, y + 6, x - 12, y - 6, "RIGHT_MIDDLE")
        elif align == "horizontal":
            # 横接的两端器件把位号和数值分列贴在导线上方。旧输出回读时保留生成时的标注。
            if self.plan["profile"] == AUTO and ("routing" not in self.plan or "revision" in self.plan["routing"]):
                loc = (x - (20 if len(r) == 2 else 24), y + 13, x + 3, y + 13, "LEFT_MIDDLE")
            else:
                loc = (x, y + 15, x, y - 16, "CENTER_MIDDLE")
        else:
            loc = align
        a, b, c, f, g = loc
        attr(d, cid, "Designator", r, a, b, g, 9)
        attr(d, cid, "Name", value, c, f, g, 8)
        s = -1 if angle else 1
        for i, (dx, dy, _, _) in enumerate(pin_table(p), 1):
            pos = x + dx * s, y + dy * s
            assert pos[0] % 5 == 0 and pos[1] % 5 == 0
            self.ends[r, i] = pos
            if not p["pads"][i - 1]["net"]:
                # 原生 NO_CONNECT 依附于实例引脚，而非两条交叉的装饰线。
                attr(
                    d, cid + "-" + uid("pin", part_id(p), i), "NO_CONNECT", "yes", *pos, valueVisible=False
                )
        self.channels[r] = f"$1I{len(self.channels) + 1}"

    def path(self, net, *pts):
        """建立轴向线段，稍后在真实分叉点切开，防止端点压在线中却未建接点。"""
        for a, b in zip(pts, pts[1:]):
            if a == b:
                continue
            if a[0] != b[0] and a[1] != b[1]:
                raise ValueError((net, a, b))
            self.links.append((net, a, b))

    def mark(self, net, x, y, side="Left"):
        tag = ("Ground" if net == "GND" else "Power") if net in POWER else side
        self.marks.append((tag, net, x, y))

    def stub(self, r, i, side="Left", length=25):
        x, y = self.ends[r, i]
        net = self.parts[r]["pads"][i - 1]["net"]
        end = x + length * (1 if side == "Right" else -1)
        self.path(net, (x, y), (end, y))
        self.mark(net, end, y, side)

    def bank(self, refs, xs, y, xt, *, net=None):
        """平行电容共用上下母线，供电和回流均从中部接入。"""
        upper = net or self.parts[refs[0]]["pads"][0]["net"]
        for r, x in zip(refs, xs, strict=True):
            self.at(r, x, y, align="right")
            self.path(upper, (x, y + 20), (x, y + 30))
            self.path("GND", (x, y - 20), (x, y - 30))
        self.path(upper, (xs[0], y + 30), (xs[-1], y + 30))
        self.path("GND", (xs[0], y - 30), (xs[-1], y - 30))
        for sign, n in ((1, upper), (-1, "GND")):
            self.path(n, (xt, y + 30 * sign), (xt, y + 40 * sign))
            self.mark(n, xt, y + 40 * sign)

    def finish(self):
        """同网交点分段，交叉异网不相接。每个端点必须有实际图元承接。"""
        if self.channels.keys() != self.parts.keys():
            raise ValueError(self.parts.keys() - self.channels.keys())
        positions = {}

        def add(xy, net):
            if positions.setdefault(xy, net) != net:
                raise ValueError(("short", xy, net, positions[xy]))

        for tag, n, x, y in self.marks:
            add((x, y), n)
            marker(self.doc, tag, n, x, y, label_x=self.label_columns.get((x, y)),
                   radial=self.radial.get((x, y)))
        for (r, i), pt in self.ends.items():
            add(pt, self.parts[r]["pads"][i - 1]["net"])
        for n, a, b in self.links:
            add(a, n)
            add(b, n)
        seen = set()
        nodes = set()
        for n, a, b in self.links:
            lo, hi = sorted((a, b))
            linepts = sorted(p for p in positions if lo[0] <= p[0] <= hi[0] and lo[1] <= p[1] <= hi[1])
            for p in linepts:
                add(p, n)
                nodes.add(p)
            for x, y in zip(linepts, linepts[1:]):
                if (x, y) not in seen:
                    wire(self.doc, n, [(*x, *y)], None, None, "LEFT_MIDDLE")
                    seen.add((x, y))
        if any(p not in nodes and n for p, n in positions.items()):
            raise ValueError([(p, n) for p, n in positions.items() if p not in nodes and n])
        return self.doc


def main_io(s):
    """MCU 以端口分组；P1 和 P2 均从对应版本的方焊盘开始编号。"""
    s.area(15, 1100, 470, 415, "01    主控   /   LQFP48")
    s.at("U1", 245, 1015)
    for p in s.parts["U1"]["pads"]:
        i, net = p["pad"], p["net"]
        x, y = s.ends["U1", i]
        if net in ("+3V3", "GND"):
            s.path(net, (x, y), (395, y))
        elif net in ("VBAT", "VDDA"):
            s.stub("U1", i, "Right", 65)
        else:
            s.stub("U1", i, "Right" if x > 245 else "Left")
    s.path("+3V3", (395, 570), (395, 610))
    s.mark("+3V3", 395, 610)
    s.path("GND", (395, 545), (395, 485))
    s.mark("GND", 395, 485)
    text(s.doc, 30, 443, "PA13 / PA14 连接 SWD，PA15、PB3、PB4 默认复用 JTAG。", 9)
    s.area(480, 1100, 905, 415, "02    两侧排针   /   2.54 mm")
    for name, x in (("P1", 635), ("P2", 840)):
        s.at(name, x, 1015)
        for i, pad in enumerate(s.parts[name]["pads"], 1):
            if s.classic and name == "P1" and i in (19, 20):
                # USB 端的两只地脚共用一个真正的地符号，避免相邻两个名称相压。
                px, py = s.ends[name, i]
                s.path("GND", (px, py), (555, py))
                if i == 20:
                    s.path("GND", (555, py + 25), (555, py))
                    s.mark("GND", 555, py)
            else:
                s.stub(name, i, length=80 if pad["net"] == "GND" else 25)
    text(s.doc, 500, 481, "元件面朝上，USB 在左。P1 在上，P2 在下。", 10)
    end = "SWD" if s.classic else "USB"
    text(s.doc, 500, 453, f"两排 1 脚都在 {end} 端。VB 为后备电源输入。", 9)


def usb(s):
    """同向插入与翻面插入的数据脚成对同网。CC1、CC2 分设下拉。"""
    s.area(915, 1100, 1765, 795, "03    USB Type-C   /   5 V 输入与 3.3 V 稳压")
    s.at("J1", 1100, 1015)
    for i in (1, 2, 4, 5, 6, 7, 8, 9, 11, 12):
        x, y = s.ends["J1", i]
        if i in (1, 12):
            xx = x + (-20 if x < 1100 else 20)
            for dy in (0, 15, 30):
                s.path("GND", (x, y - dy), (xx, y - dy))
            s.path("GND", (xx, y), (xx, y - 40))
            s.mark("GND", xx, y - 40)
        else:
            s.stub("J1", i, "Left" if x < 1100 else "Right", 20)
    s.at("D4", 1400 if s.mini else 1360, 1015, align="horizontal")
    if s.mini:
        # 电流路径从左到右，稳压器的输入电容和 D4 共用一个 +5V 标识。
        s.path("VBUS", (1315, 1030), (1315, 1015), s.ends["D4", 2])
        s.mark("VBUS", 1315, 1030)
        s.path("+5V", s.ends["D4", 1], (1480, 1015))
    else:
        s.at("SB1", 1360, 960, align="horizontal")
        for t, n in ((-1, "VBUS"), (1, "+5V")):
            xx = 1360 + 45 * t
            s.path(n, (1360 + 20 * t, 960), (xx, 960), (xx, 1030))
            s.path(n, (1360 + 20 * t, 1015), (xx, 1015))
            s.mark(n, xx, 1030)
    s.at("U2", 1590, 1015)
    if s.classic:
        # ME6211 的 CE 高有效。NC 留原生无连接标记。
        s.path("+5V", s.ends["U2", 3], (1510, 995), (1510, 1015))
    for cap, x, n, px in (("C11", 1480, "+5V", 1530), ("C12", 1700, "+3V3", 1650)):
        s.at(cap, x, 975, align="right")
        s.path(n, (px, 1015), (x, 1015))
        s.path(n, (x, 1030), (x, 995))
        s.mark(n, x, 1030)
        s.path("GND", (x, 955), (x, 940))
        if not s.mini:
            s.mark("GND", x, 940)
    s.path("GND", (1590, 970), (1590, 940))
    if s.mini:
        s.path("GND", (1480, 940), (1700, 940))
        s.path("GND", (1590, 940), (1590, 930))
        s.mark("GND", 1590, 930)
    else:
        s.mark("GND", 1590, 940)
    for r, x, n in (("R8", 1320, "CC1"), ("R9", 1410, "CC2"), ("R7", 1500, "PA12")):
        if s.mini and r == "R7":
            s.at(r, x, 870, angle=180, align="right")
            s.path("+3V3", (x, 890), (x, 900))
            s.mark("+3V3", x, 900)
            s.path("PA12", (x, 850), (x, 835), (x - 15, 835))
            s.mark("PA12", x - 15, 835)
            continue
        s.at(r, x, 870, align="right")
        s.path(n, (x, 890), (x, 900), (x - 15, 900))
        s.mark(n, x - 15, 900)
        if r == "R7":
            s.path("+3V3", (x, 850), (x, 835), (1545, 835))
            s.mark("+3V3", 1545, 835)
        else:
            s.path("GND", (x, 850), (x, 835))
            s.mark("GND", x, 835)
    if s.mini:
        text(s.doc, 1580, 873, "PA11  /  USB D−", 10)
        text(s.doc, 1580, 846, "PA12  /  USB D+", 10)
        return
    text(s.doc, 1580, 890, "SB1 默认开路，保留防倒灌。", 9)
    text(s.doc, 1580, 863, "PA11 为 D−，PA12 为 D+。", 9)
    text(s.doc, 1580, 836, "断开 USB 后再复用这两脚。", 9)


def crystals(s):
    # 留出地符号下方名称与模块边框之间的空隙。
    divider = 590 if s.mini else 600
    clocks = "HSE 3225   ·   LSE 3215" if s.classic else "HSE 与 LSE"
    s.area(915, 785, 1395, divider, "04    外部时钟   /   " + clocks)
    for x, r, caps, nets in (
        (1035, "X1", ("C3", "C5"), ("PD0", "PD1")),
        (1275, "X2", ("C4", "C6"), ("PC14", "PC15")),
    ):
        s.at(r, x, 695, align=(x, 736, x, 722, "CENTER_MIDDLE"))
        for side, cap, n in zip((-1, 1), caps, nets, strict=True):
            xx = x + side * 50
            s.at(cap, xx, 655, align="right")
            s.path(n, (x + side * 30, 695), (x + side * 65, 695))
            s.mark(n, x + side * 65, 695, "Left" if side < 0 else "Right")
            s.path(n, (xx, 695), (xx, 675))
            s.path("GND", (xx, 635), (xx, 630))
        s.path("GND", (x - 50, 630), (x + 50, 630))
        if r == "X1":
            for dx in (-10, 10):
                s.path("GND", (x + dx, 670), (x + dx, 630))
        s.path("GND", (x, 630), (x, 625))
        s.mark("GND", x, 625)
    s.area(1405, 785, 1765, divider, "05    RTC 后备供电")
    s.at("D3", 1575, 685)
    for i in (1, 2):
        s.stub("D3", i, length=75 if i == 1 else 35)
    s.at("C1", 1680, 650, align="right")
    s.path("VBAT", (1615, 685), (1680, 685))
    s.path("VBAT", (1680, 670), (1680, 705))
    s.mark("VBAT", 1680, 705)
    s.path("GND", (1680, 630), (1680, 625))
    s.mark("GND", 1680, 625)
    text(s.doc, 1420, 626, "VB 经双肖特基管隔离。", 9)
    s.area(915, divider - 10, 1765, 415, "06    数字去耦与模拟电源滤波")
    s.bank(["C7", "C8", "C9", "C15"], [970, 1060, 1150, 1240], 500, 1105)
    s.bank(["C10", "C14"], [1540, 1660], 500, 1600, net="VDDA")
    s.at("FB1", 1455, 530, align="horizontal")
    s.path("+3V3", (1435, 530), (1390, 530), (1390, 540))
    s.mark("+3V3", 1390, 540)
    s.path("VDDA", (1475, 530), (1540, 530))
    text(s.doc, 958, 430, "C7、C8、C9 对应 U1 的 24、36、48 脚。", 8)
    text(s.doc, 1385, 430, "VSSA 与数字地共地。", 8)


def controls(s):
    """复位、启动和用户键各自成组。上下排焊盘分别成对连接。"""

    def switch(r, x, y, high, low):
        s.at(r, x, y, angle=180 if r == "SW3" else 0, align=(x + 26, y + 6, x + 26, y - 6, "LEFT_MIDDLE"))
        for k, n in ((1, high), (-1, low)):
            s.path(
                n, (x - 15, y + k * 25), (x - 15, y + k * 30), (x + 15, y + k * 30), (x + 15, y + k * 25)
            )

    bottom = 195 if s.mini else 205
    s.area(15, 405, 365, bottom, "07    复位")
    # 去掉预留上拉后，C2 与复位键并联，整组向上居中。
    y = 305 if s.mini else 285
    switch("SW1", 280, y, "NRST", "GND")
    if not s.mini:
        s.at("R2", 125, 335, align="right")
        if s.linked:
            text(s.doc, 205, 335, "R2 默认不装。", 9)
    s.at("C2", 125, y - 10, align="right")
    if not s.mini:
        s.path("+3V3", (125, 355), (125, 360))
        s.mark("+3V3", 125, 360)
    s.path("NRST", (95, y + 30), (265, y + 30))
    s.mark("NRST", 95, y + 30)
    s.path("NRST", (125, y + 30), (125, y + 10))
    s.path("GND", (125, y - 30), (265, y - 30))
    s.path("GND", (200, y - 30), (200, y - 45))
    s.mark("GND", 200, y - 45)
    s.area(375, 405, 730, bottom, "08    BOOT0 与 BOOT1")
    if s.classic:
        jumpers_and_leds(s)
        return
    switch("SW3", 460, 305, "+3V3", "BOOT0")
    s.path("+3V3", (460, 335), (460, 350))
    s.mark("+3V3", 460, 350)
    s.path("BOOT0", (475, 275), (530, 275), (530, 295), (545, 295))
    s.mark("BOOT0", 545, 295, "Right")
    s.at("R3", 530, 255, align="right")
    s.path("GND", (530, 235), (530, 230))
    s.mark("GND", 530, 230)
    s.at("R6", 655, 285, align="right")
    s.path("PB2", (655, 305), (655, 335), (640, 335))
    s.mark("PB2", 640, 335)
    s.path("GND", (655, 265), (655, 230))
    s.mark("GND", 655, 230)
    text(s.doc, 393, 240, "按下拉高", 9)
    if s.mini:
        s.area(740, 405, 970, bottom, "09    电源指示")
        s.at("R5", 835, 325, align="right")
        s.at("D2", 835, 275, align="right")
        s.path("+3V3", (835, 345), (835, 355))
        s.mark("+3V3", 835, 355)
        s.path("LED_P", (835, 305), (835, 295))
        s.path("GND", (835, 255), (835, 240))
        s.mark("GND", 835, 240)
        return
    s.area(15, 195, 365, 15, "09    用户按键")
    switch("SW2", 120, 100, "+3V3", "KEY")
    s.path("+3V3", (120, 130), (120, 145))
    s.mark("+3V3", 120, 145)
    s.at("R4", 260, 90, align="right")
    s.path("KEY", (135, 70), (260, 70))
    s.path("PA0", (260, 110), (260, 130), (275, 130))
    s.mark("PA0", 275, 130, "Right")
    text(s.doc, 32, 37, "PA0 按下为高电平，固件启用下拉。", 9)
    s.area(375, 195, 730, 15, "10    状态指示")
    for x, r, d, net, n in ((475, "R1", "D1", "PB2", "LED_B"), (625, "R5", "D2", "+3V3", "LED_P")):
        s.at(r, x, 120, align="right")
        s.at(d, x, 70, align="right")
        if net == "PB2":
            s.path(net, (x, 140), (x, 150), (x - 15, 150))
            s.mark(net, x - 15, 150)
        else:
            s.path(net, (x, 140), (x, 150))
            s.mark(net, x, 150)
        s.path(n, (x, 100), (x, 90))
        s.path("GND", (x, 50), (x, 45))
        s.mark("GND", x, 45)


def jumpers_and_leds(s):
    """同一只 2×3 排针的左右两列分别控制 BOOT0、BOOT1。原理图不预短接跳帽。"""
    s.at("JP1", 545, 300, align=(545, 371, 545, 358, "CENTER_MIDDLE"))
    for y, rail, net in ((325, 345, "+3V3"), (275, 250, "GND")):
        s.path(net, (515, y), (500, y), (500, rail), (590, rail), (590, y), (575, y))
    s.path("+3V3", (590, 345), (610, 345), (610, 355))
    s.mark("+3V3", 610, 355)
    s.path("GND", (545, 250), (545, 235))
    s.mark("GND", 545, 235)
    s.path("BOOT0", (515, 300), (445, 300))
    s.mark("BOOT0", 445, 300)
    s.at("R3", 460, 270, align="right")
    s.path("BOOT0", (460, 300), (460, 290))
    s.path("GND", (460, 250), (500, 250))
    s.at("R6", 630, 275, align="right")
    s.path("B1_SEL", (575, 300), (630, 300), (630, 295))
    s.path("PB2", (630, 255), (630, 245), (645, 245))
    s.mark("PB2", 645, 245, "Right")
    text(s.doc, 390, 215, "默认 0 / 0    短接 3–5 和 4–6", 8)
    s.area(740, 405, 970, 195, "09    电源与 PC13 指示")
    for x, r, d, n in ((795, "R5", "D2", "LED_P"), (900, "R1", "D1", "LED_B")):
        s.at(r, x, 325, align="right")
        s.at(d, x, 275, align="right")
        s.path("+3V3", (x, 345), (x, 355))
        s.mark("+3V3", x, 355)
        s.path(n, (x, 305), (x, 295))
    s.path("GND", (795, 255), (795, 240))
    s.mark("GND", 795, 240)
    s.path("PC13", (900, 255), (900, 235), (885, 235))
    s.mark("PC13", 885, 235)


def compact_ports(s):
    """调试口与背面引出均是实际焊盘，不能因不计入 BOM 而删掉 P4。"""
    s.area(980, 405, 1765, 195, "10    SWD 与背面焊点")
    for r, x in (("P3", 1200), ("P4", 1530)):
        s.at(r, x, 330)
        for i in range(1, len(s.parts[r]["pads"]) + 1):
            s.stub(r, i)
    for label, y in (("SWDIO", 305), ("SWCLK", 280)):
        text(s.doc, 1240, y, label, 9)
    for label, y in (("BOOT1", 330), ("OSC_OUT", 305), ("OSC_IN", 280)):
        text(s.doc, 1570, y, label, 9)
    text(s.doc, 1415, 235, "PD0、PD1 与 X1 共用。", 9)


def options(s):
    s.area(740, 405, 1200, 15, "11    SPI1 Flash   /   背面选装")
    s.at("U3", 970, 300)
    for i in (1, 2, 3, 4, 5, 6, 7, 8):
        s.stub("U3", i, "Left" if i <= 4 else "Right", 80 if i in (4, 8) else 25)
    s.at("R10", 855, 125, align="right", angle=180)
    s.path("+3V3", (855, 145), (855, 165))
    s.mark("+3V3", 855, 165)
    s.path("PA4", (855, 105), (855, 85), (835, 85))
    s.mark("PA4", 835, 85)
    s.at("C13", 1050, 125, align="right")
    s.path("+3V3", (1050, 145), (1050, 165))
    s.mark("+3V3", 1050, 165)
    s.path("GND", (1050, 105), (1050, 85))
    s.mark("GND", 1050, 85)
    text(s.doc, 760, 37, "U3、C13 和 R10 默认不装。装配后占用 PA4 至 PA7。", 9)
    s.area(1210, 405, 1765, 15, "12    调试口与复用引出   /   37 路可达")
    for r, x in (("P3", 1385), ("P4", 1610)):
        s.at(r, x, 295)
        for i in range(1, len(s.parts[r]["pads"]) + 1):
            s.stub(r, i)
    text(s.doc, 1650, 295, "BOOT1", 8)
    text(s.doc, 1650, 270, "OSC_OUT", 8)
    text(s.doc, 1650, 245, "OSC_IN", 8)
    text(s.doc, 1235, 160, "P3    PA13 为 SWDIO，PA14 为 SWCLK。3V3 仅作目标参考。", 10)
    text(s.doc, 1235, 130, "P4    背面焊点。PB2 与蓝灯共用，复位采样时注意电平。", 10)
    text(s.doc, 1235, 100, "PD0 / PD1    使用内部时钟，移除 X1、C3、C5，再配置 PD01_REMAP。", 10)
    text(s.doc, 1235, 70, "PC14 / PC15    释放低速时钟前移除 X2、C4、C6，并停用 LSE。", 10)
    text(s.doc, 1235, 40, "请勿向 3V3 注入 5 V。切换供电或改焊前先断电。", 10)


def sheet_and_channels(plan, identity):
    """同一次构图产生图页和通道号，避免按 BOM 顺序推算导致 PCB 导入变更。"""
    s = Sheet(plan, identity)
    if plan["profile"] == "classic-auto":
        # 新尺寸模式使用同一电路；固定模板及历史字节输出继续走原分支。
        if (type(plan["schema"]) is not int or plan["schema"] != 3
                or type(plan.get("revision")) is not int or plan.get("revision") != 2):
            raise ValueError("classic-auto 原理图需要 schema=3、revision=2")
        if plan["package"] == "LQFP64":
            from .r8_sheet import draw
        elif plan["package"] == "LQFP48":
            from .classic_sheet import draw
        else:
            raise ValueError("classic-auto 原理图仅支持 LQFP48 / LQFP64")
        return draw(s), s.channels
    if s.classic and plan.get("revision") == 2:
        from .classic_sheet import draw

        return draw(s), s.channels
    box(s.doc, 0, 1160, 1780, 180 if s.mini else 0, color="#30566C")
    title = "C8 CLASSIC" if s.classic else ("C8 MINI" if s.mini else "C8 PLUS")
    text(s.doc, 23, 1131, title + "     /     STM32F103C8T6    最小系统板", 17, "#1C4058")
    text(
        s.doc,
        1140,
        1130,
        ("53.34 × 22.86 mm     ·     " if s.classic else "")
        + "USB-C     ·     8 MHz  /  32.768 kHz     ·     2 × 20 + SWD + 3      |      REV 01",
        12,
    )
    main_io(s)
    usb(s)
    crystals(s)
    controls(s)
    if s.mini:
        compact_ports(s)
    else:
        options(s)
    return s.finish(), s.channels


def make_sheet(plan, identity):
    """仅需要图页的调用方保持原接口。"""
    return sheet_and_channels(plan, identity)[0]
