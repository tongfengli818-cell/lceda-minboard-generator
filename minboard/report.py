"""输出可离线阅读的工程核对单。所有结论来自本次计划、落盘检查和实际导图。"""

from base64 import b64encode
from html import escape
from pathlib import Path
from string import Template

from .chips import chip


CHANGES = {"same": "脚号相同", "moved": "脚号变化", "removed_supply": "移除电源对",
           "added_supply": "新增电源对", "absent_unused": "未引出 · 原未用", "added_unused": "新增 · 未用"}


def html(value):
    """允许用破折号表示空值，禁止输入内容成为页面标记。"""
    return escape(str(value)) if value is not None else "—"


def rows(values):
    return "".join("<tr>" + "".join(f"<td>{html(x)}</td>" for x in row) + "</tr>" for row in values)


def media(images, routed=False):
    if not images:
        return ""
    options = []
    for i, (title, data) in enumerate(images.items()):
        if routed and title == "PCB 预布局":
            title = "PCB 布线"
        source = "data:image/png;base64," + b64encode(data).decode("ascii")
        options.append(f'<figure><button type="button" class="zoom" aria-label="放大{html(title)}">'
                       f'<img src="{source}" alt="{html(title)}"></button>'
                       f'<figcaption>0{i + 1}　{html(title)} · 点击查看大图</figcaption></figure>')
    note = "请结合重铺后的原生检查复核走线。" if routed else "PCB 上的细线表示待布连接。"
    return ('<section><h2>工程实图</h2><p>来自本次工程的 EasyEDA Viewer 导出。'
            + note + '</p><div class="figures">' + "".join(options) + "</div></section>")


def pin_table(plan):
    output = []
    for row in plan["changes"]:
        values = (row["signal"], row["from"], row["to"], row["source_net"], row["target_net"],
                  CHANGES[row["change"]])
        has_net = bool(row["source_net"] or row["target_net"])
        flags = f'data-net="{int(has_net)}" data-diff="{int(row["change"] != "same")}"'
        output.append(f"<tr {flags}>" + "".join(f"<td>{html(v)}</td>" for v in values) + "</tr>")
    return "".join(output)


def report(path: Path, plan, checks, images):
    """核对单使用单文件内嵌 CSS、脚本和可选原始 PNG，不向外部服务请求数据。"""
    template = Template(Path(__file__).with_name("report.html").read_text(encoding="utf-8"))
    board, stats = plan["board"], checks["static"]
    source, target = plan["source"], plan["target"]
    same = source == target
    desc = []
    if board["removed"]:
        desc.append("目标封装少一对数字电源脚，删除 " + "、".join(board["removed"]) + "。")
    if board["added"]:
        desc.append("目标封装新增一对数字电源脚，补入 " + "、".join(board["added"]) + "。")
    c5 = next(p["value"] for p in board["parts"] if p["ref"] == "C5")
    desc.append(f"C5 为 {c5.replace('uF', ' µF')}，关联 VDD_3。")
    if "target_pins" in plan.get("inputs", {}):
        desc.append(f"已逐脚核对导入表的 {len(plan['pins'])} 个目标脚。")
    from .configuration import review_rows
    for ref, _, original, value, state, reason, _ in review_rows(plan):
        if "改值" in state:
            desc.append(f"{ref} 从 {original} 改为 {value}（{reason}），请人工复核。")
    labels = stats["hidden_designators"]
    desc.append("未印出的位号为 " + "、".join(labels) + "，元件仍在工程中。" if labels else "所有位号均已标出。")
    fmt = checks["format"]
    native = "未指定嘉立创 EDA CLI，本次未执行格式检查。"
    if fmt["executed"]:
        native = f'嘉立创 EDA CLI {fmt["version"]}　'
        for file in fmt["files"]:
            count = file["counts"]
            native += (f'{Path(file["file"]).suffix}　{count["error"]} 错误 / {count["warning"]} 警告 / '
                       f'{count["info"]} 提示　')
    files = [("逐脚表", "pin-map.csv"), ("器件表", "parts.csv"), ("针网表", "nets.csv"),
             ("检查详情", "verification.json")]
    if checks.get("manufacturing") and (path / "inspection.html").is_file():
        files.insert(0, ("双面实铜联查", "inspection.html"))
    if (path / "peripheral-review.csv").is_file():
        files.append(("外围变更", "peripheral-review.csv"))
    links = "".join(f'<a href="{f}">{t} ↗</a>' for t, f in files)
    parts = ((p["ref"], p["value"], p["package"], p["role"], p["anchor"], p["x"], p["y"], p["angle"])
             for p in board["parts"])
    nets = ((k, len(v), "　".join(v)) for k, v in board["nets"].items())
    origin = {"esch2": "原理图图页", "eprj3": "工程索引", "json": "参考针脚表", "template": "内置模板"}
    routed = board["routed"] and checks["drc"]
    rendered = template.substitute(
        routing_status="已布线　双面铺地" if routed else "预布局　未布线",
        layout_title="布局" if routed else "预布局",
        verification_note=("已核对原生网表，重开及重铺后均为零飞线、DRC 通过。尚未打样验证。" if routed
                           else "尚未通过编辑器重开、原生网表和 DRC 验收，不能直接投板。"),
        net_note="实铜、飞线及 DRC 结果见检查详情。" if routed else "布铜和走线尚未完成。",
        title=html(target), action="按模板起板" if same else "换封装",
        source=html(source), source_package=chip(source).package, package=plan["package"],
        origin=origin[checks["input"]], size=f'{board["width_mm"]:g} × {board["height_mm"]:g}',
        part_count=stats["parts"], net_count=stats["nets"], assigned=stats["net_assigned"],
        untouched=stats["open"], pads=stats["physical_pads"], summary=html("".join(desc)),
        media=media(images, routed), pins=pin_table(plan), parts=rows(parts), nets=rows(nets), links=links,
        native=html(native), same="same" if same else "different",
    )
    (path / "report.html").write_text(rendered, encoding="utf-8", newline="\n")
