"""C8 固定尺寸模板。每次从器件、引脚和本模板布线重新生成可编辑文件。

只允许与复核时完全相同的焊盘和铜层组合。不能将本模板缩放到另一块板，
也不能以编译结果或模板校验替代嘉立创专业版的连通性及 DRC。
"""

import json
from hashlib import sha256
from math import isclose
from pathlib import Path

from ..chips import C8, Conflict
from ..eprj import compact
from .design import CLASSIC, MINI, PROFILE, board_size, fingerprint

# 路径由本项目绘制，POURED 是在专业版中对同一组路径重铺后导出的两层结果。
# 更新位置或导线时必须重新铺铜，再对原生项目完整复核。摘要用于识别装错模板。
COPPER_SHA256 = "19b3cf2a71a512307e1cff12347b4694c3c6ac52f8d3c32e8078710dfd9d5702"


CLASSIC_R01 = ("c8-classic-copper.json", "8a5e75d19dfe40205a3d7cdfd9211d8aca947f5907dc506689e1ef96a673b885")
TEMPLATES = {
    CLASSIC: ("c8-classic-r02-copper.json", "656d20f8fe8ed17c354af3d5cb9b4189e2aa89ab48cf4765db39b1e557ef0fbc"),
    PROFILE: ("c8-plus-copper.json", COPPER_SHA256),
    MINI: ("c8-mini-copper.json", "7eb6e78e8bac1a6bd32911624a4145ce2e19b89a13b02b84fa3cd40f153a12f0"),
}


def require_profile(target, size, reference, profile=PROFILE):
    """用完整型号和板框匹配，拒绝把外部参考、R8 或任意尺寸套用到固定板。"""
    w, h = board_size(profile)
    if profile not in TEMPLATES or target.name != C8.name or tuple(size) != (w, h) or reference is not None:
        raise Conflict(
            "PROFILE_CONSTRAINT",
            f"{profile} 仅支持 STM32F103C8T6、{w:g}x{h:g} mm 和内置电路。自定义迁移请用 core。",
        )


def verified_copper(plan):
    """检查模板版本、针网、正交或 45 度线段和实铜关联。导线及过孔尺寸为 mm。"""
    if plan.get("profile") not in TEMPLATES:
        raise Conflict("PROFILE_CONSTRAINT", "没有对应的核心板布线模板。")
    filename, expected = TEMPLATES[plan["profile"]]
    if plan["profile"] == CLASSIC and "revision" not in plan:
        # 旧版项目没有 revision。仅选用对应旧铜层，仍须严格比较焊盘、装配与模板摘要。
        filename, expected = CLASSIC_R01
    elif "revision" in plan and (
        plan["profile"] != CLASSIC or type(plan["revision"]) is not int or plan["revision"] != 2
    ):
        raise Conflict("PROFILE_REVISION", "无法匹配该修订的铜层。")
    try:
        copper = json.loads(Path(__file__).with_name(filename).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise Conflict("COPPER_FILE", "找不到匹配的 C8 铜层模板，或数据损坏。") from exc
    if sha256(compact(copper).encode()).hexdigest() != expected:
        raise Conflict("COPPER_DATA", "铜层与复核时的模板不同，拒绝沿用旧覆铜。")
    if fingerprint(plan) != copper["geometry"] or set(copper["filled"]) != {"1", "2"}:
        raise Conflict("COPPER_MISMATCH", "板框、焊盘、针网或覆铜不匹配，拒绝复用布线。")
    nets = plan["board"]["nets"]
    for name, layer, width, points in copper["tracks"]:
        if name not in nets or layer not in (1, 2) or width <= 0 or len(points) < 2:
            raise Conflict("TRACK", "线路层、网络或线宽无效。")
        for (x, y), (u, v) in zip(points, points[1:]):
            dx, dy = abs(x - u), abs(y - v)
            if (not dx and not dy) or (dx and dy and not isclose(dx, dy, abs_tol=1e-6)):
                raise Conflict("TRACK_ANGLE", f"{name} 存在零长度或非 45° 走线。")
    w, h = board_size(plan["profile"])
    for name, x, y, drill, outer in copper["vias"]:
        if name not in nets or not (0 < drill < outer and 0 < x < w and 0 < y < h):
            raise Conflict("VIA", "过孔无效。")
    return copper
