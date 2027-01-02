"""仅在有空间的位置标出位号和接口针序。所有包络为初步估算，单位 mm。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class Mark:
    text: str
    x: float
    y: float
    height: float
    angle: int = 0

    def bounds(self):
        """为笔画和字间距留余量。默认字体最终外形仍需原生丝印检查。"""
        w, h = self.height * len(self.text) + 0.18, self.height * 1.35 + 0.1
        if self.angle == 90:
            w, h = h, w
        return (self.x, self.y, w, h)


def fits(rect, occupied, size):
    x, y, w, h = rect
    if min(x - w / 2, y - h / 2, size[0] - x - w / 2, size[1] - y - h / 2) < 0.30:
        return False
    return not any(abs(x - cx) < (w + width) / 2 + 0.18 and abs(y - cy) < (h + height) / 2 + 0.18
                   for cx, cy, width, height in occupied)


def legends(part):
    """标注以真实引出顺序为准，电源与信号使用明确短名，不截断自定义网名。"""
    abbreviations = {"VCC3V3": "3V3", "SWDIO": "DIO", "SWCLK": "CLK", "NRST": "RST",
                     "UART_RX": "RX", "UART_TX": "TX"}
    result = []
    for pad in part["pads"]:
        label = abbreviations.get(pad["net"], pad["net"])
        if len(label) > 3:
            return []
        edge = part.get("edge") or {"J1": "bottom", "J2": "right", "J3": "top"}[part["ref"]]
        dx, dy = {"bottom": (0, 2.25), "right": (-2.55, 0), "top": (0, -2.25), "left": (2.55, 0)}[edge]
        result.append(Mark(label, pad["x"] + dx, pad["y"] + dy, 0.6))
    # 如自定义网名 TX 与 UART_TX 的短名相同，整组留给接口清单说明。
    return result if len({m.text for m in result}) == len(result) else []


def candidates(obj):
    """尝试元件相邻四边，优先位号朝上或朝左。保持器件位置不变。"""
    x, y, w, h = (obj[k] for k in ("x", "y", "w", "h"))
    ref = obj["ref"]
    height = 0.68 if ref[0] == "J" else 0.6
    if obj.get("solid"):
        # 布线版在成组的去耦旁留同向位号，避开相邻的地孔。
        if ref in ("C3", "C5"):
            yield Mark(ref, x-2.35, y+0.35, height)
        if ref in ("C1", "C4", "C6", "C7"):
            yield Mark(ref, x, y-h/2-1.55, height)
        if ref in ("C8", "C9"):
            yield Mark(ref, x-2.05, y, height, 90)
        if ref == "R1":
            yield Mark(ref, x, y+2.85, height)
    if ref.startswith("J"):
        if obj["angle"] == 270:
            yield Mark(ref, x, y + h / 2 + 0.9, height)
        else:
            yield Mark(ref, x - w / 2 - 1.1, y, height)
            yield Mark(ref, x + w / 2 + 1.1, y, height)
        return
    if w < h:
        for direction in (-1, 1):
            yield Mark(ref, x + direction * (w / 2 + 0.83), y, height, 90)
    for direction in (1, -1):
        yield Mark(ref, x, y + direction * (h / 2 + 0.83), height)
    for direction in (-1, 1):
        yield Mark(ref, x + direction * (w / 2 + 0.95), y, height)


def silk(board):
    """返回位号表与独立文字。某组引脚标注放不下时整组略去，避免歧义。"""
    size = board["width_mm"], board["height_mm"]
    occupied = [(p["x"], p["y"], p["w"], p["h"]) for p in board["parts"]]
    refs, notes = {}, []
    for part in board["parts"]:
        if part["ref"].startswith("J"):
            group = legends(part)
            if all(fits(m.bounds(), occupied, size) for m in group):
                notes.extend(group)
                occupied.extend(m.bounds() for m in group)
    for part in board["parts"]:
        ref = part["ref"]
        if ref == "U1":
            # LQFP 的中心没有裸焊盘，允许在器件下方标识主控位号。
            refs[ref] = Mark(ref, part["x"], part["y"], 0.78)
            continue
        for mark in candidates(part):
            if fits(mark.bounds(), occupied, size):
                occupied.append(mark.bounds())
                refs[ref] = mark
                break
    # 标识完整型号，优先使用接口与主控之间的空白，不挤占去耦和连接器位置。
    for y in (size[1] - 7.3, 7.3):
        mark = Mark(board["parts"][0]["value"], size[0] / 2, y, 0.92)
        if fits(mark.bounds(), occupied, size):
            notes.append(mark)
            break
    return refs, notes


def back_marks(board, cu):
    """背面沿实物针序标识接口。避开通孔、钻孔和板边，翻面由专业版负责。"""
    size = board["width_mm"], board["height_mm"]
    used = [(p["x"], p["y"], p["w"], p["h"]) for part in board["parts"] for p in part["pads"] if p["drill"]]
    used.extend((x, y, drill, drill) for _, x, y, drill, _ in cu["vias"])
    marks = []

    def keep(mark):
        marks.append(mark)
        used.append(mark.bounds())

    for obj in board["parts"]:
        if obj["ref"].startswith("J"):
            group = legends(obj)
            if all(fits(m.bounds(), used, size) for m in group):
                for item in group:
                    keep(item)
    for text, height in ((board["parts"][0]["value"], .92), ("3V3   /   HSI   /   SWD", .70)):
        # 优先在上下两组排针之间找连续的居中空白。找不到时不压住过孔或移走别的标注。
        for i in range(int(size[1]*2)):
            y = size[1]/2 + (-1 if i % 2 else 1)*((i+1)//2)*.5
            mark = Mark(text, size[0]/2, y, height)
            if fits(mark.bounds(), used, size):
                keep(mark)
                break
    return marks
