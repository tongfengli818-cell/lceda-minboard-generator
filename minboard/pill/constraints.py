"""Classic R02 的机械和布线约束。数值仅供本方案，不替代专业版的生效规则。

设计、回读和 CLI 查询复用同一组常量。所有距离以毫米计，层号 1 顶层、2 底层。
"""

from ..chips import C8, R8

NOMINAL = {C8.name: (53.34, 22.86), R8.name: (73.66, 30.48)}
EXTENT = (20.32, 10.16)
STEP = 2.54
HEADER_INSET = 7.62  # 上下两端合计预留给丝印、边缘和引出
TRACK_MM = 0.16
EDGE_MM = 0.30
GAP_MM = 0.154
VIA_PAD_MM = 0.115
VIA_DRILL_MM = 0.30
VIA_OUTER_MM = (0.50, 0.65)
USB_NETS = ("PA11", "PA12")
USB_PITCH_MM = 0.50
USB_WIDTH_MM = 0.17
SWD_NETS = ("PA13", "PA14")
# 只约束本方案 U1 的数字电源去耦。模拟滤波与备份电源另有拓扑。
VSS_CAPS = {
    C8.name: {23: "C7", 35: "C8", 47: "C9"},
    R8.name: {18: "C16", 31: "C7", 47: "C8", 63: "C9"},
}


def upper_io(large):
    """朝 P2 的成组 GPIO 只走顶层。USB 有单独的连接器同名脚换位段。"""
    extra = ("PC6", "PC7", "PC8", "PC9") if large else ()
    return ("PB12", "PB13", "PB14", "PB15", *extra, "PA8", "PA9", "PA10")


def limits(model):
    """返回外形和排距边界。只移动器件组，不缩放封装和实体孔距。"""
    w, h = NOMINAL[model]
    return {
        "length_mm": [w, round(w + EXTENT[0], 2)],
        "height_mm": [h, round(h + EXTENT[1], 2)],
        "max_decimals": 3, "pin_pitch_mm": STEP, "row_step_mm": STEP, "combined_inset_mm": HEADER_INSET,
    }
