"""C8 Classic R02 单页排版。所有电气锚点以 5 单位为一格，等于 50 mil。

四列共用边界。引脚序、接线语义、封装及真实器件均沿用经典板模型。
常量坐标仅用于这一种已验证的符号表，不按板框缩放器件和导线。
"""

from ..schematic import box, text

COLUMNS = ((15, 395), (405, 710), (720, 1100), (1110, 1495))


def panel(s, col, top, bottom, title):
    """按共同列线收框，保留相同的模块间隙。"""
    left, right = COLUMNS[col]
    s.area(left, top, right, bottom, title)


def connector_panel(s,top):
    """可调版按实际板端针号纵向列出两排排针。标签、物理脚号、复用说明各自成列。"""
    from .symbols import io_functions
    count=len(s.parts["P1"]["pads"])
    panel(s,1,top,240,f"02    双排引出    /    2 × {count} · 2.54 mm")
    mcu = {q["net"]: q["pad"] for q in s.parts["U1"]["pads"]}
    names = {k:v.partition(" / ")[2] for k,v in io_functions().items()}
    names.update({"PC13":"LED / TAMPER", "VB":"后备电源", "GND":"公共地",
                  "+3V3":"稳压输出", "+5V":"5 V 电源", "NRST":"复位输入"})
    x=535
    for ref,start in (("P1",top-85), ("P2", top-85-(count*10+100))):
        s.at(ref,x,start,align=(x-10,start+40,x-10,start+26,"LEFT_MIDDLE"))
        text(s.doc,430,start+26,"网络",9)
        text(s.doc,565,start+26,"芯片脚号",9)
        text(s.doc,620,start+26,"板载或复用功能",9)
        for pad in s.parts[ref]["pads"]:
            i,net=pad["pad"],pad["net"]
            px,py=s.ends[ref,i]
            pair = count==20 and ref=="P1" and i>=19
            # 地符号放在相邻线段以外。C8 的 P1.19、P1.20 仍使用 R02 的同一条地母线。
            end=x-45
            if net=="GND" and not pair:
                end=x-(50 if i==count else 75)
            s.path(net,(px,py),(end,py))
            if pair and i==19:
                continue
            if pair:
                s.path(net,(end,py+10),(end,py))
            s.mark(net,end,py)
            s.label_columns[end,py]=430
            if net not in ("+3V3","+5V","GND","VB"):
                text(s.doc,565,py,f"U1.{mcu[net]}",7)
            if net in names:
                text(s.doc,620,py,names[net],7)
    text(s.doc,425,306,"正面朝上，USB 在左，P1 在上，P2 在下。",10)
    text(s.doc,425,284,"两排均从 SWD 端的方盘开始编号。",10)
    text(s.doc,425,262,"PA13、PA14 见 P3，PB2、PD1、PD0 见 P4。",10)


def quad_panel(s, top):
    """可调 Classic 使用四面实体脚序。各边与工程其它区域共用真实的网络标识。"""
    from ..chips import C8, R8
    from .symbols import QUAD_PIN, quad_pins

    part = s.parts["U1"]
    cpu = R8 if part["package"] == "LQFP64" else C8
    panel(s, 0, top, 240, "01    主控    /    " + part["package"] + "    ·    顶视图")
    cx, cy = 205, top - (335 if cpu == R8 else 280)
    # 未寻路的临时工程与本次正式版使用同一方向。只在复算历史工程时还原旧标注。
    legacy = "routing" in s.plan and s.plan["routing"].get("revision", 1) < 4
    pins = quad_pins(part)
    half = -pins[0][0] - QUAD_PIN
    # 型号锚在矩形几何中心，位号单独放在左上角框外，留出顶部每条竖向引脚。
    s.at("U1", cx, cy, align=(cx - half + 4, cy + half + 14, cx, cy, "CENTER_MIDDLE"))
    for pad, (_, _, angle, _) in zip(part["pads"], pins, strict=True):
        i, net = pad["pad"], pad["net"]
        x, y = s.ends["U1", i]
        direction = (angle + 180) % 360
        dx, dy = {0:(1,0), 90:(0,1), 180:(-1,0), 270:(0,-1)}[direction]
        # 地的第一条横杠宽于普通端口的尖端，错开 50 mil，避免擦到相邻网络的轮廓。
        length = (130 if net == "GND" else 135) - max(abs(x-cx),abs(y-cy))
        end = x + dx * length, y + dy * length
        s.path(net, (x,y), end)
        s.mark(net, *end, "Right")
        # 水平外部网名同列起笔。竖向网名向上读，以靠近芯片的字边对齐，位置与文字长度无关。
        anchor = "LEFT_MIDDLE"
        if dx:
            label = (cx + (160 if dx == 1 else -180), y)
        elif legacy and dy < 0:
            label = (x, cy - 185)
        else:
            label = (x, cy + 160 * dy)
            if dy < 0:
                anchor = "RIGHT_MIDDLE"
        s.radial[end] = (direction, *label, anchor)

    # 电气关联表取自同一封装的脚号，与板上方位或主控安装角度无关。
    text(s.doc, 35, top-52, "1 脚在左上，沿左、下、右、上四边逆时针编号。", 10)
    y = cy - (235 if cpu == R8 else 210)
    step = 29 if cpu == R8 else 20
    columns = (35, 110, 190, 260)
    for x, title in zip(columns, ("供电组","电源脚","地脚","去耦电容"), strict=True):
        text(s.doc, x, y, title, 10, "#1D4F69")
    for rail, ground, caps in (
        ("VDD_1", "VSS_1", "C7"), ("VDD_2", "VSS_2", "C8"), ("VDD_3", "VSS_3", "C9"),
        ("VDD_4", "VSS_4", "C16"), ("VDDA", "VSSA", "C10  /  C14"), ("VBAT", None, "C1")
    ):
        if rail not in cpu.pins:
            continue
        y -= step
        pair = (rail, str(cpu.pins.index(rail)+1), str(cpu.pins.index(ground)+1) if ground else "GND", caps)
        for x, field in zip(columns, pair, strict=True):
            text(s.doc, x, y, field, 10)
    text(s.doc, 35, 284, "PA13、PA14 用于 SWD。", 10)
    text(s.doc, 35, 262, "PA15、PB3、PB4 默认复用 JTAG。", 10)


def main_io(s):
    """两组 GPIO、两列排针及 USB 口共用首脚基线，主控和排针各自等长引出。"""
    if s.plan["profile"] == "classic-auto":
        quad_panel(s, 940)
        connector_panel(s, 940)
        return
    panel(s, 0, 940, 240, "01    主控    /    LQFP48")
    s.at("U1", 205, 855)
    for p in s.parts["U1"]["pads"]:
        i, net = p["pad"], p["net"]
        x, y = s.ends["U1", i]
        if net in ("+3V3", "GND"):
            s.path(net, (x, y), (350, y))
        else:
            s.stub("U1", i, "Right" if x > 205 else "Left", 25 if net in ("VBAT", "VDDA") else 10)
    for net, y, end in (("+3V3", 410, 450), ("GND", 385, 325)):
        s.path(net, (350, y), (350, end))
        s.mark(net, 350, end)
    text(s.doc, 35, 284, "PA13、PA14 用于 SWD。", 10)
    text(s.doc, 35, 262, "PA15、PB3、PB4 默认复用 JTAG。", 10)

    panel(s, 1, 940, 240, "02    双排引出    /    2.54 mm")
    for ref, x in (("P1", 520), ("P2", 665)):
        s.at(ref, x, 855)
        for i in range(1, 21):
            if ref == "P1" and i >= 19:
                # 两个相邻地脚共用母线。右列第 2 脚的地符号让开下方第 3 脚的 +5V。
                px, py = s.ends[ref, i]
                s.path("GND", (px, py), (x - 45, py))
                if i == 20:
                    s.path("GND", (x - 45, py + 25), (x - 45, py), (x - 45, py - 10))
                    s.mark("GND", x - 45, py - 10)
            else:
                s.stub(ref, i, length=55 if (ref, i) == ("P2", 2) else 20)
    text(s.doc, 425, 306, "正面朝上，USB 在左，P1 在上，P2 在下。", 10)
    text(s.doc, 425, 284, "两排 1 脚均在 SWD 端。", 10)
    text(s.doc, 425, 262, "VB 为后备电源输入。", 10)


def usb(s):
    """USB 正反两面 D± 成对同网。两个 CC 口各自下拉，共地不共阻。"""
    panel(s, 2, 940, 550, "03    USB Type-C    /    USB 2.0 FS")
    s.at("J1", 910, 855)
    for side, contacts in ((-1, (2, 4, 6, 5)), (1, (11, 9, 8, 7))):
        for i in contacts:
            s.stub("J1", i, "Left" if side < 0 else "Right", 20)
        # 上下两组外壳脚在同侧就近并入端子地，保留 SBU1/2 的原生 NC。
        x = 910 + side * 105
        for y in (735, 720, 705):
            s.path("GND", (910 + side * 85, y), (x, y))
        s.path("GND", (x, 735), (x, 695))
        s.mark("GND", x, 695)
    for x, ref, name in ((805, "R8", "CC1"), (910, "R9", "CC2")):
        s.at(ref, x, 615, align="right")
        s.path(name, (x, 635), (x, 645), (x - 15, 645))
        s.mark(name, x - 15, 645)
        s.path("GND", (x, 595), (x, 585))
        s.mark("GND", x, 585)
    s.at("R7", 1015, 615, align="right", angle=180)
    s.path("+3V3", (1015, 635), (1015, 645))
    s.mark("+3V3", 1015, 645)
    s.path("PA12", (1015, 595), (1015, 585), (1000, 585))
    s.mark("PA12", 1000, 585)


def supply(s):
    """电源按 VBUS、肖特基、稳压器、负载顺序阅读，输入输出电容同高。"""
    panel(s, 3, 940, 750, "04    供电    /    5 V 转 3.3 V")
    s.at("D4", 1185, 855, align="horizontal")
    s.path("VBUS", s.ends["D4", 2], (1140, 855), (1140, 870))
    s.mark("VBUS", 1140, 870)
    s.at("U2", 1335, 855)
    s.path("+5V", s.ends["D4", 1], s.ends["U2", 1])
    s.path("+5V", s.ends["U2", 3], (1255, 835), (1255, 855))
    s.path("+3V3", s.ends["U2", 5], (1435, 855))
    for x, cap, rail in ((1235, "C11", "+5V"), (1435, "C12", "+3V3")):
        s.at(cap, x, 815, align="right")
        # 纵横两条线均穿过 C11 上端节点，必须显式分段才生成实接点。
        s.path(rail, (x, 835), (x, 855), (x, 870))
        s.mark(rail, x, 870)
        s.path("GND", (x, 795), (x, 790))
    s.path("GND", (1235, 790), (1435, 790))
    s.path("GND", s.ends["U2", 2], (1335, 790), (1335, 780))
    s.mark("GND", 1335, 780)

    panel(s, 3, 740, 550, "05    后备供电    /    RTC")
    s.at("D3", 1300, 645)
    for pin, length in ((1, 60), (2, 25)):
        s.stub("D3", pin, length=length)
    s.at("C1", 1400, 615, align="right")
    s.path("VBAT", s.ends["D3", 3], (1400, 645))
    s.path("VBAT", (1400, 635), (1400, 660))
    s.mark("VBAT", 1400, 660)
    s.path("GND", (1400, 595), (1400, 585))
    s.mark("GND", 1400, 585)
    text(s.doc, 1130, 577, "VB 与 +3V3 经双肖特基管隔离。", 10)


def clocks_and_bypass(s):
    """两组晶体共用中轴和负载电容列。左右两根线各自接到真实振荡端口。"""
    panel(s, 2, 540, 240, "06    外部时钟    /    HSE 3225    ·    LSE 3215")
    for y, ref, caps, nets in (
        (465, "X1", ("C3", "C5"), ("PD0", "PD1")),
        (330, "X2", ("C4", "C6"), ("PC14", "PC15")),
    ):
        s.at(ref, 910, y, align=(910, y + 36, 910, y + 23, "CENTER_MIDDLE"))
        for side, cap, n in zip((-1, 1), caps, nets, strict=True):
            x = 910 + side * 60
            s.at(cap, x, y - 30, align="right")
            s.path(n, (910 + side * 30, y), (910 + side * 80, y))
            s.mark(n, 910 + side * 80, y, "Left" if side < 0 else "Right")
            s.path(n, (x, y), (x, y - 10))
            s.path("GND", (x, y - 50), (x, y - 55))
        s.path("GND", (850, y - 55), (970, y - 55))
        if ref == "X1":
            for x in (900, 920):
                s.path("GND", (x, y - 25), (x, y - 55))
        s.path("GND", (910, y - 55), (910, y - 60))
        s.mark("GND", 910, y - 60)

    panel(s, 3, 540, 240, "07    数字去耦与模拟电源滤波")
    s.bank(["C7", "C8", "C9", "C15"], [1180, 1260, 1340, 1420], 455, 1300)
    text(s.doc, 1130, 375, "C7、C8、C9 分别对应 U1 的 24、36、48 脚。", 10)
    s.bank(["C10", "C14"], [1340, 1420], 305, 1380, net="VDDA")
    s.at("FB1", 1260, 335, align="horizontal")
    s.path("+3V3", (1240, 335), (1180, 335), (1180, 345))
    s.mark("+3V3", 1180, 345)
    s.path("VDDA", (1280, 335), (1340, 335))


def controls(s):
    """启动选择与复位。JP1 只画真实六脚，跳帽默认状态单独标明。"""
    panel(s, 0, 230, 15, "08    启动选择    /    BOOT0、BOOT1")
    s.at("JP1", 205, 120, align=(205, 194, 205, 181, "CENTER_MIDDLE"))
    pitch = s.parts["JP1"].get("symbol_pitch",25)
    for y, rail, net in ((120+pitch, 165, "+3V3"), (120-pitch, 70, "GND")):
        s.path(net, (175, y), (160, y), (160, rail), (250, rail), (250, y), (235, y))
    s.path("+3V3", (250, 165), (270, 165), (270, 175))
    s.mark("+3V3", 270, 175)
    s.path("GND", (205, 70), (205, 60))
    s.mark("GND", 205, 60)
    s.at("R3", 120, 90, align="right")
    s.at("R6", 290, 90, align="right")
    s.path("BOOT0", (175, 120), (100, 120))
    s.path("BOOT0", (120, 120), (120, 110))
    s.mark("BOOT0", 100, 120)
    s.path("GND", (120, 70), (160, 70))
    s.path("B1_SEL", (235, 120), (290, 120), (290, 110))
    s.path("PB2", (290, 70), (290, 60), (310, 60))
    s.mark("PB2", 310, 60, "Right")
    text(s.doc, 35, 30, "默认 0 / 0，短接 3–5、4–6。", 9)

    panel(s, 1, 230, 15, "09    复位    /    NRST")
    s.at("C2", 520, 120, align="right")
    if s.plan["profile"] == "classic-auto":
        # 两侧各两只同网端子都接到实际线端，按压杆从上方朝触点下压。
        s.at("SW1", 590, 115, align=(575, 169, 575, 156, "LEFT_MIDDLE"))
        for net, x, a, b, rail in (("NRST",555,1,2,150), ("GND",625,3,4,90)):
            s.path(net, s.ends["SW1",a], (x,120), (x,110), s.ends["SW1",b])
            s.path(net, (x,120 if a==1 else 110), (x,rail), (520,rail),
                   (520,140 if a==1 else 100))
    else:
        s.at("SW1", 600, 120, align=(625, 126, 625, 114, "LEFT_MIDDLE"))
        for sign, net in ((1, "NRST"), (-1, "GND")):
            rail = 120 + sign * 30
            for x in (585, 615):
                s.path(net, (x, 120 + sign * 25), (x, rail))
            s.path(net, (520, 120 + sign * 20), (520, rail), (615, rail))
    s.path("NRST", (495, 150), (520, 150))
    s.mark("NRST", 495, 150)
    s.path("GND", (560, 90), (560, 75))
    s.mark("GND", 560, 75)


def indicators_and_ports(s):
    """两只 LED 的供电、限流和指示支路成列；调试口按真实针序逐行标功能。"""
    panel(s, 2, 230, 15, "10    电源与 PC13 指示")
    for x, r, d, n in ((850, "R5", "D2", "LED_P"), (970, "R1", "D1", "LED_B")):
        s.at(r, x, 145, align="right")
        s.at(d, x, 95, align="right")
        s.path("+3V3", (x, 165), (x, 175))
        s.mark("+3V3", x, 175)
        s.path(n, (x, 125), (x, 115))
    s.path("GND", (850, 75), (850, 60))
    s.mark("GND", 850, 60)
    s.path("PC13", (970, 75), (970, 60), (955, 60))
    s.mark("PC13", 955, 60)

    panel(s, 3, 230, 15, "11    SWD 与背面焊点")
    for ref, x, names in (
        ("P3", 1220, ("", "SWDIO", "SWCLK", "")),
        ("P4", 1400, ("BOOT1", "OSC_OUT", "OSC_IN")),
    ):
        pitch=s.parts[ref].get("symbol_pitch",25)
        s.at(ref, x, 145)
        for i, name in enumerate(names, 1):
            s.stub(ref, i, length=20)
            y=145-(i-1)*pitch
            if pitch==10:
                s.label_columns[x-45,y]=x-96
            if name:
                text(s.doc, x + 20, y, name, 7 if pitch==10 else 9)
    text(s.doc, 1315, 45, "PD0、PD1 与 X1 共用。", 9)


def draw(s):
    """用 R02 的独立版面生成原生页，R01 仍可按原样复核。"""
    box(s.doc, 0, 995, 1510, 0, color="#30566C")
    text(s.doc, 22, 967, "C8 CLASSIC     /     STM32F103C8T6    最小系统板", 17, "#1C4058")
    text(
        s.doc,
        965,
        967,
        (
            f"{s.plan['board']['width_mm']:g} × {s.plan['board']['height_mm']:g} mm"
            "     ·     USB-C     ·     8 MHz  /  32.768 kHz     ·     37 GPIO      |      REV 02"
            if s.plan["profile"] == "classic-auto"
            else "53.34 × 22.86 mm     ·     USB-C     ·     8 MHz  /  32.768 kHz     ·     37 GPIO      |      REV 02"
        ),
        12,
    )
    main_io(s)
    usb(s)
    supply(s)
    clocks_and_bypass(s)
    controls(s)
    indicators_and_ports(s)
    return s.finish()
