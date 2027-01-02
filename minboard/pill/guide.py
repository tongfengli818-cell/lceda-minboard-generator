"""生成离线引脚查找页。原理图和 PCB 预览只取自可选的官方查看器。"""

from html import escape
from pathlib import Path

from ..chips import C8, chip
from .design import AUTO, CLASSIC, MINI, board_size, headers


def guide(folder: Path, ports, relative: str, stats: dict, images, *, plan=None):
    """引脚表只用通过双向核对的端子数据，板载功能和释放条件不能省略。"""
    # 保留原图，不把重新画的示意图用作工程实图。
    preview = []
    for label, data in images.items():
        title, name = ("原理图", "schematic.png") if label == "原理图" else ("PCB", "pcb.png")
        (folder / name).write_bytes(data)
        preview.append(f'<a href="{name}">查看 {title} 原图</a>')
    port_names = {row["gpio"] for row in ports}
    rows = []
    profile = stats["profile"]
    auto = profile == AUTO
    classic = profile in (CLASSIC, AUTO)
    if auto:
        if (folder / "inspection.html").is_file():
            preview.insert(0, '<a href="inspection.html">正反面与原理图联查</a>')
        from .flex import connector_nets
        cpu = chip(plan["target"])
        table = connector_nets(cpu)
    else:
        cpu = C8
        table = dict(zip(("P1", "P2", "P3", "P4"), headers(profile), strict=True))
    count = len(table["P1"])
    for ref, nets in table.items():
        cells = []
        # 来料编号以方盘为 1，显示顺序始终与顶视图一致。
        pins = list(enumerate(nets, 1))
        if classic and ref in ("P1", "P2"):
            pins.reverse()
        for i, net in pins:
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
    ordering = "均从左到右编号。"
    source = '<a href="https://github.com/WeActStudio/BluePill-Plus/tree/8d9dbd901587487274645c4afd3bf812a54ae351/HDK">WeAct BluePill Plus V1.1</a>'
    boot = "正常运行时 BOOT0 下拉。需要进入系统存储器时保持 PB2 低，按住 BOOT 再按下并松开 RESET，最后松开 BOOT。下载接口以芯片支持的引导方式为准。"
    if classic:
        title = "C8 Classic Type-C R02" if stats.get("revision") == 2 else "C8 Classic Type-C"
        ordering = "SWD 一端为 1 脚，向 USB 方向编号，两排中心距为 15.24 mm。"
        source = '<a href="https://stm32-base.org/boards/STM32F103C8T6-Blue-Pill.html">Blue Pill</a> 和 <a href="https://handsontec.com/dataspecs/module/STM32F103%20module.pdf#page=3">尺寸图</a>'
        notes = (
            "PWR 常亮，PC13 拉低时绿灯亮。PB2 经 10 kΩ 接 BOOT1 跳帽，复位采样时请勿外部驱动。"
            "P4 为三个背面焊点。PC14、PC15 与低速晶体共用，停用 LSE 并卸下 X2、C4、C6 后再作 IO。"
            "X1 用 3225 四脚晶体，X2 用 3215 两脚晶体。按等效寄生 4 pF 估算负载，打样后确认起振与频偏。"
        )
        boot = (
            "JP1 靠上排的一行为 BOOT0，靠复位键的一行为 BOOT1。断电后换跳帽。"
            "正常启动两只都靠 USB，短接 3–5 和 4–6。进入系统存储器时仅将 BOOT0 移向主控，短接 1–3，BOOT1 保持 4–6。"
            "重新上电或复位后采样。Type-C 数据线接 PA11、PA12，不能据此推定支持 USB 引导下载。"
        )
    if auto:
        width, height = plan["board"]["width_mm"], plan["board"]["height_mm"]
        pitch = plan["board"]["row_pitch_mm"]
        title = f"{cpu.name[9:11]} Classic Type-C 可调版"
        ordering = f"SWD 一端为 1 脚，向 USB 方向编号，两排中心距为 {pitch:g} mm。"
        source = "Classic R02，本板的具体针序以本页与板上标识为准"
        state = '专业版初开和重铺后均为零飞线、DRC 零项，可查看<a href="verification.json">本次检查记录</a>。'
    else:
        width, height = board_size(profile)
        state = "生成器只做模板核对与可选格式检查。"
    text = (
        Path(__file__)
        .with_name("guide.html")
        .read_text(encoding="utf-8")
        .replace("@@CPU@@",cpu.name)
        .replace("@@KIND@@","本板" if auto else "固定版本")
        .replace("@@DATASHEET@@",cpu.name[:-2].lower())
        .replace("@@STATE@@",state)
        .replace("@@GPIO@@",str(len(ports)))
        .replace("@@MAIN@@",str(sum(p["port"] in ("P1","P2") for p in ports)))
        .replace("@@COUNT@@",str(count))
        .replace("@@MINWIDTH@@",str(40+count*47.5))
        .replace("@@MAXWIDTH@@",str(1220+max(0,count-20)*43))
        .replace("@@SIZE@@", f"{width:g} × {height:g}")
        .replace("@@SOURCE@@", source)
        .replace("@@BOOT@@", boot)
        .replace("@@ORDER@@", ordering)
        .replace("@@TITLE@@", title)
        .replace("@@MODEL@@", title.upper())
        .replace("@@BRIDGE@@", "" if mini or classic else "，SB1 保持开路")
        .replace("@@FUNCTIONS@@", notes)
        .replace("@@FILE@@", escape(relative))
        .replace("@@PICTURES@@", "".join(preview))
        .replace("@@HEADERS@@", "".join(rows))
        .replace("@@ROWS@@", "".join(detail))
        .replace("@@SEGMENTS@@", str(stats["segments"]))
        .replace("@@VIAS@@", str(stats["vias"]))
    )
    (folder / "index.html").write_text(text, encoding="utf-8", newline="\n")
