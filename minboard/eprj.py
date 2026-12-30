"""嘉立创 EDA 专业版文件夹工程的索引、文档和内嵌器件身份。

只构造本工具的新文档。工程内所有标识按内容和用途派生，不读取用户库或账号。
记录规范参照 easyeda/easyeda-eprj3-format 和 lceda-pro doc format。
"""

from hashlib import blake2s
import json
from pathlib import Path


def compact(value):
    """紧凑 JSON 也用于 NET、LAYER 和 PAD_NET 的复合键。"""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def uid(*fields):
    """普通文档与元素 ID 为 16 位小写十六进制，各类对象使用独立前缀。"""
    return blake2s(compact(["minboard-1", *fields]).encode(), digest_size=8).hexdigest()


class Document:
    """同一个文件可含多个文档，每份文档的 ticket 和图元身份独立。"""

    def __init__(self, kind, key, meta):
        self.key = key
        self.ids = set()
        self.lines = []
        self._line({"type": "DOCHEAD"}, {"docType": kind, "uuid": key, "client": uid("client")})
        self.add("META", meta, "META")
        if kind in {"SYMBOL", "SCH_PAGE"}:
            self.add("CANVAS", {"originX": 0, "originY": 0, "yAxisDirection": "up"}, "CANVAS")

    def _line(self, header, payload):
        self.lines.append(compact(header) + "||" + compact(payload) + "|\n")

    def add(self, kind, payload, ident=None):
        """写入普通或键式图元，禁止同一份文档内发生 ID 冲突。"""
        ticket = len(self.lines)
        key = ident if ident is not None else uid(self.key, kind, ticket)
        if key in self.ids:
            raise ValueError(f"重复图元 {kind} / {key}")
        self.ids.add(key)
        self._line({"type": kind, "ticket": ticket, "id": key}, payload)
        return key

    def keyed(self, kind, keys, payload):
        return self.add(kind, payload, compact([kind, *keys]))


def ids(part):
    """同规格共享符号和封装，不同数值的电容使用各自的器件属性。"""
    package = part["package"]
    # 实体封装相同也可能使用不同针距的原理图符号。独立编号防止导入旧项目时复用错版本。
    symbol = [package, part["symbol_pitch"]] if "symbol_pitch" in part else package
    return {"Symbol": uid("symbol", symbol), "Footprint": uid("footprint", package),
            "Device": uid("device", symbol, part["value"])}


def properties(part):
    """让符号、封装和器件指向本工程内的同一组资料，不借用供应商编号。"""
    return {name + "Name": compact({"name": part["value"] if name == "Device" else part["package"],
                                    "source": "", "uuid": ident})
            for name, ident in ids(part).items()}


def device(part):
    fields = {**ids(part), **properties(part)}
    fields.pop("DeviceName")
    key = fields.pop("Device")
    fields.update({"Designator": part["ref"][0] + "?", "Value": part["value"],
                   "Name": "={Value}", "Add into BOM": "yes", "Convert to PCB": "yes"})
    return Document("DEVICE", key, {"title": part["value"], "source": "", "tags": [],
                                    "images": [], "attributes": fields})


def identity(plan):
    """固定输入重复生成相同文档身份，更换尺寸、器件或网络时更换工程内实例 ID。"""
    # 增减料属于迁移历史。同一个目标设计经由模板或参考图生成，应有相同的工程字节。
    board = plan["board"]
    key = uid(plan["target"], board["width_mm"], board["height_mm"], board["parts"])
    return {role: uid(key, role) for role in ("board", "sch", "sheet", "pcb")}


def project_index(name, doc):
    """索引与磁盘目录同名。离线生成时不伪造云端作者、修改人或同步时间。"""
    profile = {
        "boards": {doc["board"]: {"uuid": doc["board"], "title": "Board1", "zIndex": 1}},
        "schematics": {doc["sch"]: {"uuid": doc["sch"], "name": "Main", "board": doc["board"],
                                    "source": ""}},
        "sheets": {doc["sheet"]: {"uuid": doc["sheet"], "title": "MCU", "schematic_uuid": doc["sch"],
                                  "zIndex": 1, "source": ""}},
        "pcbs": {doc["pcb"]: {"uuid": doc["pcb"], "title": "Layout", "board": doc["board"],
                               "parent_uuid": "", "source": ""}},
        "panels": {}, "blockSymbols": {}, "simSchematics": {}, "simulations": {},
    }
    return {"name": name, "format": "folder", "profile": profile, "pcb_count": 1,
            "content": "", "archive": False, "cbb_project": 0, "boards": [],
            "block_symbol_attrs_groups": {}, "default_sheet": "", "branch_uuid": "",
            "config": {"defaultSheet": "", "settings": {}}}


def schematic_config(who):
    """记录原理图实体到 Board 的归属，不能把图页 UUID 当作原理图 UUID。

    缺少 Main.ecfg 时，专业版可能补出 board 为空的 SCH。单独打开的两张图
    仍可通过网表检查，但工程树内会失去关联。末条不加竖线，与客户端的 ecfg 一致。
    """
    header = compact({"type": "DOCHEAD", "ticket": 1})
    doc = compact({"docType": "SCH", "client": uid("client"), "uuid": who["sch"]})
    key = compact({"type": "META", "ticket": 1, "id": "META"})
    meta = compact({"title": "Main", "source": "", "board": who["board"], "zIndex": None})
    return f"{header}||{doc}|\n{key}||{meta}"


def write_stream(file: Path, documents):
    """严格使用 UTF-8、LF、逐条结束符。避免 Windows 默认换行增加多余字符。"""
    file.parent.mkdir(parents=True, exist_ok=True)
    with file.open("w", encoding="utf-8", newline="\n") as stream:
        for doc in documents:
            stream.writelines(doc.lines)


def export(path: Path, plan):
    """将内嵌库与两类文档分别写入同一个独立目录，输出前应在临时区调用。"""
    from .pcb import footprint, make_pcb
    from .schematic import symbol, make_sheet

    doc = identity(plan)
    name = "MinBoard-" + plan["target"]
    root = path / name
    root.mkdir()
    types = {}
    devices = {}
    for obj in plan["board"]["parts"]:
        types.setdefault(obj["package"], obj)
        devices.setdefault(ids(obj)["Device"], obj)
    lib = [symbol(p, plan) for p in types.values()]
    lib += [footprint(p) for p in types.values()]
    lib += [device(p) for p in devices.values()]
    sheet = make_sheet(plan, doc)
    write_stream(root / "sch/Main/MCU.esch2", [*lib, sheet])
    (root / "sch/Main/Main.ecfg").write_text(schematic_config(doc), encoding="utf-8", newline="\n")
    write_stream(root / "pcb/Layout.epcb2", [*lib, make_pcb(plan, doc, channels=sheet.channels)])
    index = root / (name + ".eprj3")
    index.write_text(json.dumps(project_index(name, doc), indent=2) + "\n", encoding="utf-8", newline="\n")
    return index
