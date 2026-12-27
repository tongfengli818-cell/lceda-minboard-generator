"""核对参考设计、迁移全部物理引脚，输出可追溯的差异和目标网表。"""

import json
from pathlib import Path
import re

from .chips import Chip, Conflict, PROFILE, chip, required


def _unique_keys(pairs):
    """标准 JSON 默认让同名字段的后值覆盖前值，这里把歧义视为输入错误。"""
    result = {}
    for key, value in pairs:
        if key in result:
            raise Conflict("DUPLICATE_KEY", f"参考文件重复声明字段 {key}。")
        result[key] = value
    return result


def read_reference(path: Path) -> dict:
    """只读取有明确接线和悬空清单的 JSON 参考设计，不写回源文件。"""
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=_unique_keys)
    except (json.JSONDecodeError, UnicodeError, RecursionError, OSError) as exc:
        raise Conflict("REFERENCE_READ", "无法读取参考设计，请检查文件和 UTF-8 JSON 格式。") from exc


def example(part: Chip) -> dict:
    """从芯片模板开始。附带 PA9/PA10 两路引出，固件负责选择 USART1 等功能。"""
    nets = {**required(part), "PA9": "UART_TX", "PA10": "UART_RX"}
    return {
        "profile": PROFILE,
        "chip": part.name,
        "connections": [[n, label, nets[label]] for label, n in part.pads().items() if label in nets],
        "unused": [n for label, n in part.pads().items() if label not in nets],
    }


def validate(data: dict) -> tuple[Chip, dict[str, str]]:
    """把参考封装、实际脚号和声明的管脚名三方核对，避免遗漏或错位。"""
    fields = {"profile", "chip", "connections", "unused"}
    if not isinstance(data, dict) or set(data) != fields or data["profile"] != PROFILE:
        raise Conflict("REFERENCE_SCHEMA", f"参考文件需要 profile={PROFILE}、chip、connections 和 unused。")
    source = chip(data["chip"])
    must = required(source)
    if not isinstance(data["connections"], list) or not isinstance(data["unused"], list):
        raise Conflict("REFERENCE_SCHEMA", "connections 和 unused 必须是数组。")
    seen, names, nets = set(), set(must.values()), {}

    def claim(num):
        if type(num) is not int or not 1 <= num <= len(source.pins):
            raise Conflict("INVALID_PAD", f"参考器件脚号应是 1 到 {len(source.pins)} 的整数。")
        if num in seen:
            raise Conflict("DUPLICATE_PAD", f"参考器件 U1.{num} 被重复使用。", pad=num)
        seen.add(num)
        return source.pins[num - 1]

    for row in data["connections"]:
        if not isinstance(row, list) or len(row) != 3:
            raise Conflict("REFERENCE_SCHEMA", "每一条连接都需要脚号、管脚名和网络名。")
        num, label, net = row
        actual = claim(num)
        if label != actual:
            raise Conflict("PIN_MISMATCH", f"{source.name} 的 {num} 脚应为 {actual}。", pad=num, actual=actual)
        if not isinstance(net, str) or not re.fullmatch(r"[A-Z][A-Z0-9_]{0,19}", net):
            raise Conflict("NET_NAME", f"U1.{num} 网络名须以大写字母开头，仅含大写字母、数字或下划线，最多 20 字符。")
        if label in must:
            if net != must[label]:
                raise Conflict("CORE_MISMATCH", f"U1.{num} {label} 必须连接 {must[label]}。", pad=num)
        else:
            # 本版本只把普通 IO 引出到 J3，避免占用振荡器、JTAG 或低驱动管脚。
            if not re.fullmatch(r"P[ABC](?:[0-9]|1[0-5])|PD2", label) or label in {
                "PA15", "PB3", "PB4", "PC13", "PC14", "PC15"
            }:
                raise Conflict("RESERVED_PIN", f"当前模板未开放 {label} 作为引出脚。", pad=num)
            if net in names:
                raise Conflict("NET_COLLISION", f"{label} 不能与已有网络 {net} 短接。", net=net)
            names.add(net)
        nets[label] = net

    for pad in data["unused"]:
        label = claim(pad)
        if label in must:
            raise Conflict("CORE_OPEN", f"U1.{pad} {label} 是本模板必接脚。", pad=pad)
    missed = sorted(set(source.pads().values()) - seen)
    if missed:
        raise Conflict("UNACCOUNTED_PADS", "每个参考引脚都需明确接线或列为未使用。", pads=missed)
    return source, nets


def migrate(data: dict, target: Chip) -> dict:
    """先拒绝丢失的已接信号，再按目标封装重新生成供电连接与逐脚清单。"""
    source, nets = validate(data)
    before, after = source.pads(), target.pads()
    # 源封装独有的电源对可按受控模板删除，已接的 IO 不得静默删除或改接。
    io = {k: v for k, v in nets.items() if k not in required(source)}
    missing = []
    for name, net in io.items():
        if name not in after:
            pin = before[name]
            occupied = target.pins[pin - 1] if pin <= len(target.pins) else None
            missing.append({"signal": name, "net": net, "source_pad": pin,
                            "same_number_on_target": occupied})
    if missing:
        failed = missing[0]
        msg = f"{source.name} 的 {failed['source_pad']} 脚 {failed['signal']}（{failed['net']}）在 {target.name} 未引出。"
        if failed["same_number_on_target"]:
            msg += f"目标同号脚为 {failed['same_number_on_target']}，禁止按脚号复制。"
        raise Conflict("SIGNAL_UNAVAILABLE", msg, target=target.name, missing=missing)

    final = {**required(target), **io}
    changes = []
    for label in dict.fromkeys((*source.pins, *target.pins)):
        old, new = before.get(label), after.get(label)
        if new is None:
            state = "removed_supply" if label in nets else "absent_unused"
        elif old is None:
            state = "added_supply" if label in final else "added_unused"
        else:
            state = "same" if old == new else "moved"
        changes.append({"signal": label, "from": old, "to": new,
                        "source_net": nets.get(label), "target_net": final.get(label), "change": state})
    return {
        "profile": PROFILE,
        "source": source.name, "target": target.name, "package": target.package,
        "changes": changes,
        "pins": [{"pad": n, "signal": k, "net": final.get(k)} for k, n in after.items()],
        # 保留参考文件中接口的声明顺序，封装迁移不能改变外部接口顺序。
        "io": list(io.values()),
    }
