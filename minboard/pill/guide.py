"""生成离线引脚查找页。原理图和 PCB 预览只取自可选的官方查看器。"""

from html import escape
from pathlib import Path

from .design import MINI, P1, P2, P3, P4


def guide(folder: Path, ports, relative: str, stats: dict, images):
    """引脚表只用通过双向核对的端子数据，板载功能和释放条件不能省略。"""
    # 保留原图，不把重新画的示意图用作工程实图。
    preview = []
    for label, data in images.items():
        title, name = ("原理图", "schematic.png") if label == "原理图" else ("PCB", "pcb.png")
        (folder / name).write_bytes(data)
        preview.append(f'<a href="{name}">查看 {title} 原图</a>')
    port_names = {row["gpio"] for row in ports}
    rows = []
    for ref, nets in (("P1", P1), ("P2", P2), ("P3", P3), ("P4", P4)):
        cells = []
        for i, net in enumerate(nets, 1):
            attr = f'href="#{net}"' if net in port_names else 'class="supply"'
            cells.append(f"<a {attr}><small>{i:02}</small>{net}</a>")
        rows.append(f'<div class="strip"><strong>{ref}</strong>{"".join(cells)}</div>')
    # 无脚本也能点击表格跳转，浏览器文本搜索可查脚号、端口和用途。
    detail = []
    for p in ports:
        net = p["gpio"]
        detail.append(
            f'<tr id="{net}"><td>{net}</td><td>{p["mcu"]}</td>'
            f"<td>{p['port']}.{p['number']}</td><td>{escape(p['note'])}</td></tr>"
        )
    mini = stats["profile"] == MINI
    title = "C8 Mini" if mini else "C8 Plus"
    notes = (
        "两只按键为复位和 BOOT，红灯指示 3V3。PA0、PA4 至 PA7 直接引出。PB2 用作 BOOT1，R6 提供下拉。P4 是背面焊点，无需装料。"
        if mini
        else "KEY 按下为高，PA0 可配置下拉。PB2 驱动蓝灯，同时是 BOOT1。U3、C13 和 R10 默认不装，选装后与 PA4 至 PA7 共用。R2 为预留上拉，SB1 与 P4 都是板上焊盘。"
    )
    text = (
        Path(__file__)
        .with_name("guide.html")
        .read_text(encoding="utf-8")
        .replace("@@TITLE@@", title)
        .replace("@@MODEL@@", title.upper())
        .replace("@@BRIDGE@@", "" if mini else "，SB1 保持开路")
        .replace("@@FUNCTIONS@@", notes)
        .replace("@@FILE@@", escape(relative))
        .replace("@@PICTURES@@", "".join(preview))
        .replace("@@HEADERS@@", "".join(rows))
        .replace("@@ROWS@@", "".join(detail))
        .replace("@@SEGMENTS@@", str(stats["segments"]))
        .replace("@@VIAS@@", str(stats["vias"]))
    )
    (folder / "index.html").write_text(text, encoding="utf-8", newline="\n")
