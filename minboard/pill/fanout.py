"""Classic 约束扇出。先求 USB、晶体、供电和成组 IO，再交由两层寻路器完成其他针网。"""

from ..chips import R8, Conflict
from .constraints import SWD_NETS, TRACK_MM, USB_NETS, USB_PITCH_MM, USB_WIDTH_MM, VIA_DRILL_MM, VSS_CAPS, upper_io
from .design import CLASSIC, build
from .template import verified_copper


class Fanout:
    """所有点均为毫米。预接端子按真正已连接的分组提供给寻路器，不能仅凭同名合并。"""

    def __init__(self, plan, *, crystal_via=False, revision=4):
        # 旧版保存的是寻路器的原始坐标。按记录的算法版本还原，避免回读时改变原铜形。
        # 第 4 版保持第 3 版的物理布线，调整原理图下排网名锚点。两者要能逐字节复算。
        self.revision = revision
        self.model = plan["target"]
        self.board = plan["board"]
        self.large = plan["target"] == R8.name
        self.parts = {p["ref"]: p for p in self.board["parts"]}
        self.pads = {
            f"{p['ref']}.{q['pad']}": dict(q, layer=3 if q["drill"] else p["layer"])
            for p in self.parts.values()
            for q in p["pads"]
        }
        self.mid = self.board["height_mm"] / 2
        self.tracks, self.vias = [], []
        self.groups = {}
        self.returns = []
        self.usb()
        self.clocks()
        self.supply()
        self.escape()
        self.debug_port()
        if crystal_via:
            # 六格排距时 X1.4 靠近引出排针，走线可能把外壳地分成孤岛。
            # 在两焊盘外侧预留同一处缝合孔，随晶体平移，让两层实铜直接接地。
            if self.large or self.board["row_pitch_mm"] != 15.24:
                raise Conflict("ROUTE_DATA", "当前排距不适用窄板晶体地孔。")
            x, y = self.xy("X1.4")
            self.via("GND", x + 1.09, y + 0.89, 0.55)

    def xy(self, point):
        if isinstance(point, str):
            pad = self.pads[point]
            return pad["x"], pad["y"]
        return point

    def pin(self, ref, net):
        return next(k for k in self.board["nets"][net] if k.startswith(ref + "."))

    def group(self, *keys):
        """将物理上已接通的焊盘作为一棵子树，后续接入可选择任一端。"""
        nets = {self.pads[k]["net"] for k in keys}
        if len(nets) != 1 or "" in nets:
            raise Conflict("FANOUT_NET", f"预接端子跨网 {keys}")
        merged = sorted(set(keys).union(*(self.groups.get(k, ()) for k in keys)))
        for k in merged:
            self.groups[k] = merged

    def line(self, net, *pts, layer=1, width=TRACK_MM):
        path = []
        for p in pts:
            if isinstance(p, str) and self.pads[p]["net"] != net:
                raise Conflict("FANOUT_NET", f"{p} 与 {net} 不一致")
            point = [round(v, 7) for v in self.xy(p)]
            if path and point == path[-1]:
                continue
            path.append(point)
        if len(path) > 1:
            self.tracks.append([net, layer, width, path])

    def via(self, net, x, y, outer=0.55):
        self.vias.append([net, round(x, 7), round(y, 7), VIA_DRILL_MM, outer])
        return x, y

    def usb(self):
        """D− 和 D+ 同层成对引至 MCU 内侧，外端留给排针。先保留返回电流的底层通道。"""
        mid = self.mid
        for i, net in enumerate(USB_NETS):
            cpu = self.pin("U1", net)
            x, y = self.xy(cpu)
            # 两条线中距 0.50，折角错位按 (sqrt(2)-1)*0.50 计算，斜段铜边也保持净距。
            tx = x + 0.7748737 + 0.1464466 * i
            ty = y + tx - x
            y0 = mid - USB_PITCH_MM / 2 + USB_PITCH_MM * i
            x0 = tx - 1.75 - 0.2928932 * i
            self.line(net, f"J1.{7 - i}", (x0, y0), (tx, y0 + x0 - tx), (tx, ty), cpu, width=USB_WIDTH_MM)
        self.line("PA11", "J1.5", (5.8, mid + 0.75), (5.55, mid + 0.5), (5.55, mid), (5.8, mid - 0.25), "J1.7")
        high = self.via("PA12", 6.25, mid + 0.25, 0.5)
        low = self.via("PA12", 6.25, mid - 0.75, 0.5)
        self.line("PA12", "J1.6", high)
        self.line("PA12", low, high, layer=2)
        self.line("PA12", "J1.8", low)
        self.line("PA12", "J1.8", (9.27, mid - 0.75), "R7.1")
        self.line("CC1", "J1.4", (8.55, mid + 1.25))
        self.line("CC2", "J1.9", (8.55, mid - 1.25))
        self.group("J1.4", "R8.1")
        self.group("J1.9", "R9.1")
        self.group("J1.5", "J1.7", self.pin("U1", "PA11"))
        self.group("J1.6", "J1.8", "R7.1", self.pin("U1", "PA12"))

    def clocks(self):
        """以 R02 晶振组为基准。晶体、负载、引脚和禁布区同移，按实物盘边处理最后的转角。"""
        classic = verified_copper(build(CLASSIC))
        sx, sy = self.xy("X1.1")
        dx, dy = sx - 32.57, sy - 14.75
        for net, layer, width, path in classic["tracks"][22:30]:
            pts = [(x + dx, y + dy) for x, y in path]
            x, y = pts[-1]
            if self.revision >= 2 and net == "PC15" and layer == 1:
                # 把斜段移到 X2.2 的开窗以外，末段垂直入盘，避免在盘角和禁布区间挤出尖角。
                pts[-3:] = [(x - 0.26, y + 1.38), (x, y + 1.12), (x, y)]
            if self.revision >= 2 and net == "PD1":
                # 从已有孔心转折。顶层晶体与背面负载的盘宽不同，分别从直边进入。
                h = 0.36 if layer == 1 else 0.70
                turn = [(x - 1.11, y - 0.85), (x - 1.11 + h, y - 0.85 + h), (x, y - 0.85 + h)]
                pts[-2:] = turn if layer == 1 else turn[1:]
            self.line(net, *pts, layer=layer, width=width)
        for net, x, y, drill, diameter in classic["vias"][7:11]:
            self.via(net, x + dx, y + dy, diameter)
        for net in ("PC14", "PC15", "PD0", "PD1"):
            self.group(*(p for p in self.board["nets"][net] if not p.startswith("P")))
        self.protected = len(self.tracks)
        self.line("NRST", "SW1.1", "SW1.2", width=0.2)
        self.group("SW1.1", "SW1.2")
        if self.revision >= 2:
            self.clock_ports()

    def clock_ports(self):
        """把外接焊点的支路放在底层，避免重新从振荡器脚拉出一段与主干重合的顶层线。"""
        ux, uy = self.xy(self.pin("U1", "PD1"))
        px, py = self.xy("P4.2")
        # R8 取两条对角线交点。C8 的交点距 MCU 太近，改在 PD0 转折后再换层。
        step = ((px - ux) + (py - uy)) / 2 if self.large else 1.08
        x, y = self.via("PD1", ux + step, uy + step)
        self.line("PD1", (x, y), (px + py - y, y), "P4.2", layer=2)
        self.group("P4.2", "X1.3")
        # PD0 负载与 X1.1 同坐标，沿用原有换层孔，背面由负载端直出。
        a, b = self.xy("X1.1")
        u, v = self.xy("P4.3")
        turn = (u, b + a - u) if self.large else (a - v + b, v)
        self.line("PD0", "X1.1", turn, "P4.3", layer=2)
        self.group("P4.3", "X1.1")

    def supply(self):
        """输入 5V 贴近下排外侧走，LDO 输出向 MCU 辐射，保留 USB 正下方的回流。"""
        m = self.mid
        self.line("+3V3", "JP1.1", "JP1.2", width=0.25)
        self.group("JP1.1", "JP1.2")
        self.line(
            "+5V",
            "U2.1",
            (11.70, m - 4.63),
            (12, m - 4.33),
            (12, m - 3.03),
            (11.70, m - 2.73),
            "U2.3",
            layer=2,
            width=0.25,
        )
        self.line("+5V", "U2.1", "C11.1", layer=2, width=0.35)
        self.line("+5V", "D4.1", (5.7, m - 5.95), (8.33, m - 5.95), "C11.1", layer=2, width=0.38)
        header = self.pin("P2", "+5V")
        x, y = self.xy(header)
        rail = y - 3.00
        # 5 V 从相邻两排针的中点穿出，随排针中心偏移重新选通道。
        xs = [p["x"] + 1.27 for p in self.parts["P2"]["pads"]]
        xs.append(min(xs) - 2.54)
        gap = min(xs, key=lambda v: abs(v - 11.0))
        self.line(
            "+5V",
            "U2.1",
            (11, m - 4.63 - (0.82 if gap >= 11 else 1)),
            (gap, m - 4.63 - (0.82 if gap >= 11 else 1) - abs(gap - 11)),
            (gap, rail + 0.98),
            (gap + 0.98, rail),
            (x - 3.00, rail),
            header,
            layer=2,
            width=0.38,
        )
        self.group(*self.board["nets"]["+5V"])
        self.line("+3V3", "U2.5", "C12.1", layer=2, width=0.35)
        v = self.via("+3V3", 13.7, m - 3.68)
        self.line("+3V3", "R7.2", (9.8, m - 2.68), (10.30, m - 3.18), (13.20, m - 3.18), v, width=0.23)
        self.line("+3V3", v, (13.7, m - 4.63), layer=2, width=0.25)
        # LDO 主干与输出电容同面，先直达主控下角的去耦。避开 VSS 孔和 USB 回流区。
        _, y0 = self.xy("C12.1")
        x1, y1 = self.xy("C8.1")
        rail = y1 - (0.75 if self.large else 0.645)
        x0 = self.xy("C12.1")[0]
        self.line(
            "+3V3",
            "C12.1",
            (x0 + y0 - rail, rail),
            (x1 - 0.4, rail),
            (x1, rail + 0.4),
            "C8.1",
            layer=2,
            width=0.35,
        )
        # 从去耦正端直接到最近的 VDD，回流侧和负端留在同一片底层地里。
        vdd = "U1.48" if self.large else "U1.36"
        x, y = self.xy(vdd)
        via = self.via("+3V3", x + 0.84, y, 0.52)
        self.line("+3V3", vdd, via, width=0.25)
        self.line("+3V3", via, (via[0], y1 + via[0] - x1), "C8.1", layer=2, width=0.30)
        self.group("U2.5", "C12.1", "R7.2", "C8.1", vdd)
        self.line("VDDA", "FB1.2", "C14.1", "C10.1", layer=2, width=0.25)
        self.group("FB1.2", "C14.1", "C10.1")
        # 电源灯两侧有 VB、PC13 与调试口。先给阴极留出贯通地铜的孔位，避免绕线后孤立。
        gx, gy = self.xy("D2.1")
        self.via("GND", gx + 1.1, gy)
        # 供电脚间距 0.50 mm。密脚 VSS 从端部沿长轴直接落地，避开同网盘中孔。
        for k in self.board["nets"]["GND"]:
            if not k.startswith("U1."):
                continue
            x, y = self.xy(k)
            index = int(k[3:])
            side = (index - 1) // (16 if self.large else 12)
            dx, dy = ((-1, -1), (-1, 1), (-1, -1), (1, -1))[side]
            d = (0.74, 0.69, 0.86, 0.73)[side]
            if self.large and index == 18:
                dx, dy, d = 1, -1, 0.74
            via = self.via("GND", x + dx * d, y + dy * d, 0.52)
            self.line("GND", k, via, width=0.20)
            # 负端与对应 VSS 之间预留给底层实铜，防止其他网从去耦回路中间穿过。
            caps = VSS_CAPS[self.model]
            if index in caps:
                self.returns.append((via, self.xy(caps[index] + ".2")))

    def escape(self):
        """按封装实际顺序安排长段，双面排针均用斜入盘，过密或过短时留给搜索器。"""
        narrow = self.board["row_pitch_mm"] == 15.24
        signals = upper_io(self.large)
        for i, net in enumerate(signals):
            h, u = self.pin("P2", net), self.pin("U1", net)
            x0, y0 = self.xy(h)
            x1, y1 = self.xy(u)
            lane = self.mid - (4.645 + i * 0.36 if narrow else 5.20 + i * 0.38)
            extra = (x1 - x0) - (y1 - y0)
            if extra <= 0:
                # 远离板边时，朝管脚长轴直出，垂直接排针，避免短折返。
                self.line(net, h, (x0, y0 - extra), u)
            elif narrow and net == "PA10":
                self.line(net, h, (x0 + extra, y0), u)
            elif narrow and i < 2 and x0 + lane - y0 < 8.5:
                # Type-C 固定脚占用局部通道。两条线同时抬高，45 度段铜边净距按法向保持。
                lower = lane - 0.475
                bend = max(7.95 + i * 0.15, x0 + lower - y0)
                self.line(
                    net,
                    h,
                    (x0 + lower - y0, lower),
                    (bend, lower),
                    (bend + 0.475, lane),
                    (x1 + lane - y1, lane),
                    u,
                )
            else:
                self.line(net, h, (x0 + lane - y0, lane), (x1 + lane - y1, lane), u)
            self.group(h, u)

    def debug_port(self):
        """两根 SWD 走外侧顶层，不纵切主地。下层 5V 在更靠板边的一道，避免长距离上下叠线。"""
        edge = self.board["width_mm"]
        for i, net in enumerate(SWD_NETS):
            mcu = self.pin("U1", net)
            swd = self.pin("P3", net)
            x0, y0 = self.xy(mcu)
            x1, y1 = self.xy(swd)
            pad, y = self.xy(self.pin("P2", "PA15" if i else "PA12"))
            gap = pad + 1.27
            rail = y - 2.23 + i * 0.68
            # 斜入、斜出分别按邻近方盘和圆盘的铜边让位。SWCLK 从左接入，SWDIO 从右接入。
            if i:
                start = [(x0, y0 - 0.67)]
                knee = y0 - 0.67 - abs(x0 - gap)
            else:
                # SWDIO 与 D+ 并行短引，绕过最近的 VSS 孔，从 D+ 与 PA15 之间穿出。
                ground = "U1.47" if self.large else "U1.35"
                gx, gy = self.xy(ground)
                x, y2 = gx - 1.50, gy - 1.22
                start = [(x, y0 - x0 + x), (x, y2)]
                knee = y2 - (gap - x)
                self.usb_breakout(x - 0.48)
            chamfer = 0.42 if i else 0.82
            if i:
                x = x1 - 1.56
                window = [pad["x"] + 1.27 for pad in self.parts["P2"]["pads"]]
                right = x if x > max(window) else min(window, key=lambda u: abs(u - x))
                if abs(right - x) < 0.24:
                    x = right
                end = [] if x == right else [(right, y + 1.0), (x, y + 1.0 + abs(right - x))]
                end.extend([(x, y1 - (x1 - x)), swd])
            else:
                right = edge - 1.25
                end = [(right, y1 - 1.48), (right - 1.48, y1), swd]
            self.line(
                net,
                mcu,
                *start,
                (gap, knee),
                (gap, rail + chamfer),
                (gap + chamfer, rail),
                (right - chamfer, rail),
                (right, rail + chamfer),
                *end,
            )
            self.group(mcu, swd)

    def usb_breakout(self, escape):
        """排针分支从 MCU 焊盘的外侧直接扇出，避免由接口、上拉或主干中部拉出长支路。"""
        for net in ("PA11", "PA12"):
            mcu = self.pin("U1", net)
            port = self.pin("P2", net)
            u, v = self.xy(mcu)
            x, y = self.xy(port)
            bend = x if net == "PA11" else escape
            if self.revision >= 2 and net == "PA12":
                # 从圆盘外起斜段，避开斜线在圆盘边缘形成的窄缝。
                bend = min(bend, x - 0.77)
            self.line(net, mcu, (bend, v - u + bend), (bend, y + abs(x - bend)), port)
            self.group(mcu, port)
