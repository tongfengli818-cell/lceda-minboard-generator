"""解读专业版为本生成器导出的毫米制制造层，仅支持已验证的指令子集。

读取程序刚生成的内存包，不解压文件，不把任意用户 Gerber 当作同一格式。保留极性顺序，
遇到未知命令、光圈、单位、坐标格式或未闭合状态就中止，避免漏铜或丢字后仍给出通过。
"""

import re
import zipfile
from io import BytesIO
from math import atan2, ceil, cos, dist, sin, tau

import shapely
from shapely.affinity import rotate, translate
from shapely.geometry import LineString, Point, Polygon, box

from ..chips import Conflict


def require(ok, message):
    if not ok:
        raise Conflict("ARTWORK", message)


def read_layers(blob, *, allow_no_npth=False):
    """只取已知层。验证大小与重名，防止部分读取导致缺层。"""
    files = [
        "Gerber_TopLayer.GTL", "Gerber_BottomLayer.GBL",
        "Gerber_TopSilkscreenLayer.GTO", "Gerber_BottomSilkscreenLayer.GBO",
        "Gerber_TopSolderMaskLayer.GTS", "Gerber_BottomSolderMaskLayer.GBS",
        "Gerber_BoardOutlineLayer.GKO", "Drill_PTH_Through.DRL", "Drill_NPTH_Through.DRL",
        "Drill_PTH_Through_Via.DRL", "FlyingProbeTesting.json",
    ]
    with zipfile.ZipFile(BytesIO(blob)) as z:
        require(len(z.infolist()) <= 64 and sum(p.file_size for p in z.infolist()) <= 32 << 20,
                "原生制造数据大小超出支持范围。")
        # 矩形核心板没有非金属化孔。编辑器可省略空钻带，若有文件仍须逐孔核对。
        if allow_no_npth and "Drill_NPTH_Through.DRL" not in z.namelist():
            files.remove("Drill_NPTH_Through.DRL")
        for name in files:
            require(z.namelist().count(name) == 1, f"制造层 {name} 缺失或重名。")
        return {name: z.read(name).decode("utf-8-sig") for name in files}


def aperture(kind, args):
    """光圈尺寸均为 mm。斜放的矩形以中心旋转，阻焊圆角由四个角圆的圆心与直径还原。"""
    if kind == "C":
        d, = args
        return Point(0, 0).buffer(d / 2, quad_segs=32)
    if kind == "O":
        w, h = args
        dx, dy = max(w - h, 0) / 2, max(h - w, 0) / 2
        return LineString([(-dx, -dy), (dx, dy)]).buffer(min(w, h) / 2, quad_segs=32)
    if kind in ("R", "Rect"):
        w, h, angle = args if kind == "Rect" else (*args, 0)
        return rotate(box(-w/2, -h/2, w/2, h/2), angle, origin=(0, 0))
    if kind == "RoundRect":
        d, x, y, u, v = args
        return Polygon([(x, y), (u, v), (-x, -y), (-u, -v)]).buffer(d / 2, quad_segs=24)
    raise Conflict("ARTWORK", f"暂不支持光圈 {kind}。")


def arc(start, end, delta):
    """G03 的 I/J 为相对起点的圆心偏移。弧段按最多 0.01 mm 细分，保留原始端点。"""
    cx, cy = start[0]+delta[0], start[1]+delta[1]
    r = dist(start, (cx, cy))
    require(0 < r < 500 and abs(r-dist(end, (cx, cy))) < .0001, "圆弧半径不一致。")
    first = atan2(start[1]-cy, start[0]-cx)
    span = (atan2(end[1]-cy, end[0]-cx)-first) % tau or tau
    count = max(1, ceil(span * r / .01))
    for i in range(1, count):
        angle = first + span*i/count
        yield (cx+r*cos(angle), cy+r*sin(angle))
    yield end


# 专业版当前 G01/G03 记录显式包含两轴和操作码。只接受该坐标精度。
DRAW = re.compile(r"G0([13])X(-?\d+)Y(-?\d+)(?:I(-?\d+)J(-?\d+))?D0([123])\*")
TOOLS = re.compile(r"%ADD(\d+)(\w+),([X\d.-]+)\*%")
RECT = "%AMRect*21,1,$1,$2,0,0,$3*%"
ROUND = ("%AMRoundRect*1,1,$1,$2,$3*1,1,$1,$4,$5*1,1,$1,0-$2,0-$3*1,1,$1,0-$4,0-$5*"
         "20,1,$1,$2,$3,$4,$5,0*20,1,$1,$4,$5,0-$2,0-$3,0*20,1,$1,0-$2,0-$3,0-$4,0-$5,0*"
         "20,1,$1,0-$4,0-$5,$2,$3,0*4,1,4,$2,$3,$4,$5,0-$2,0-$3,0-$4,0-$5,$2,$3,0*%")


def primitives(data):
    """逐个返回区段名、极性、图形、中心点或轴线。多环区域按奇偶规则恢复。"""
    lines = [s.strip() for s in data.splitlines() if s.strip()]
    require(lines and lines[-1] == "M02*" and lines.count("%MOMM*%") == lines.count("%FSLAX45Y45*%") == 1,
            "需要完整的绝对坐标毫米制 4.5 Gerber。")
    section = ""
    clear = False
    pen, last, loops = None, None, None
    tools = {}
    for row in lines[:-1]:
        if row.startswith("G04"):
            stamp = re.fullmatch(r"G04 (Copper|Pad|Via|Track) (Start|End)\*", row)
            if stamp:
                require(loops is None, "Gerber 区域跨越图元分组。")
                section = stamp[1] if stamp[2] == "Start" else ""
            continue
        if row in ("%MOMM*%", "%FSLAX45Y45*%", "G75*", RECT, ROUND):
            continue
        tool = TOOLS.fullmatch(row)
        if tool:
            num, kind, values = tool.groups()
            require(num not in tools and (kind != "Rect" or RECT in lines)
                    and (kind != "RoundRect" or ROUND in lines), "光圈重复或宏未经识别。")
            sizes = tuple(float(v) for v in values.split("X"))
            tools[num] = kind, sizes, aperture(kind, sizes)
            continue
        if row in ("%LPC*%", "%LPD*%"):
            require(loops is None, "区域内部不应改变极性。")
            clear = row == "%LPC*%"
            continue
        if re.fullmatch(r"G54D\d+\*", row):
            pen = tools[row[4:-1]]
            continue
        if row == "G36*":
            require(loops is None, "嵌套的 Gerber 区域。")
            loops = []
            continue
        if row == "G37*":
            require(loops, "空 Gerber 区域。")
            region = Polygon()
            for ring in loops:
                require(len(ring) >= 3, "原生区域轮廓不完整。")
                region = region.symmetric_difference(Polygon(ring).buffer(0))
            yield section, clear, region, None
            loops = None
            continue
        m = DRAW.fullmatch(row)
        require(m is not None, "出现尚未支持的 Gerber 指令。")
        p = int(m[2])/1e5, int(m[3])/1e5
        op = m[6]
        require((m[1] == "1" and m[4] is None) or (m[1] == "3" and m[4] and op == "1"),
                "圆弧指令缺少偏移或操作码无效。")
        if op == "2":
            if loops is not None:
                loops.append([p])
        elif op == "3":
            require(pen is not None and loops is None, "焊盘闪光指令无效。")
            yield section, clear, translate(pen[2], *p), p
        else:
            require(last is not None, "缺失走线起点。")
            ends = [p] if m[1] == "1" else list(arc(last, p, (int(m[4])/1e5, int(m[5])/1e5)))
            if loops is not None:
                require(loops, "轮廓缺少起点。")
                loops[-1].extend(ends)
            else:
                require(pen and pen[0] == "C", "仅支持圆形描边。")
                yield section, clear, LineString([last, *ends]).buffer(pen[1][0]/2, quad_segs=24), (last, p)
        last = p
    require(loops is None, "原生区域缺少结束标志。")


def image(rows):
    """按 Gerber 的正负极性交替叠印，防止文字内孔被涂成实心。"""
    from itertools import groupby

    result = Polygon()
    for clear, group in groupby(rows, key=lambda q: q[1]):
        body = shapely.union_all([q[2] for q in group])
        result = result.difference(body) if clear else result.union(body)
    return result


DRILL = re.compile(r"X([-\d.]+)Y([-\d.]+)(?:G85X([-\d.]+)Y([-\d.]+))?")


def drills(data):
    """Excellon 圆钻与长槽。槽端坐标是钻头中心，不能把槽长直接当作孔径。"""
    lines = [s.strip() for s in data.splitlines() if s.strip() and not s.startswith(";")]
    require(lines and lines[0] == "M48" and lines[-1] == "M30" and
            "METRIC,LZ,0000.00000" in lines and "G90" in lines, "钻孔层单位或格式不符。")
    tools, radius = {}, None
    for line in lines[1:-1]:
        if line in ("%", "G05", "G90", "METRIC,LZ,0000.00000"):
            continue
        defn = re.fullmatch(r"T(\d+)C([\d.]+)", line)
        if defn:
            require(defn[1] not in tools and float(defn[2]) > 0, "钻头尺寸重复或无效。")
            tools[defn[1]] = float(defn[2])/2
        elif re.fullmatch(r"T\d+", line):
            radius = tools[line[1:]]
        else:
            m = DRILL.fullmatch(line)
            require(radius and m, "未识别钻头或钻孔指令。")
            p = float(m[1]), float(m[2])
            axis = Point(p) if not m[3] else LineString([p, (float(m[3]), float(m[4]))])
            yield axis.buffer(radius, quad_segs=32)
