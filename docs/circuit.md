# 参考电路与适用条件

## 输入的含义

本版本识别 [r8-uart.json](../examples/r8-uart.json) 这样的结构化参考，也可从符合模板的原生单页图恢复这张连接表。它表示经过人工核对的 MCU 针脚表与指定外围模板。对外接口按 `connections` 中用户 IO 的先后顺序引出到 J3，末脚为地。不能把未知外围的现有工程直接套进这个模板。

| 字段 | 约束 |
|---|---|
| `profile` | 固定为 `3v3-hsi-swd-v1`，下表说明其接线假设 |
| `chip` | 完整参考型号 STM32F103R8T6 或 STM32F103C8T6 |
| `connections` | 每行依次为物理脚号、管脚名、网络名。例如 `[46, "PA13", "SWDIO"]` |
| `unused` | 有意悬空的全部物理脚号，需与已接清单互斥、合计覆盖所有脚 |

本模板的核心网络名固定。自定义引出可使用以大写字母起头的 1～20 位大写字母、数字和下划线，名称不能重复。PA13、PA14、PB2 已占用。振荡器、JTAG 其余引脚、PC13～PC15 未开放作普通输出。示例 PA9/PA10 所用的 UART_TX/RX 为 MCU 视角的网络名，仍需固件配置。工具不从网络名猜复用功能，不自动重映射外设。

## 固定的工程选择

| 位置 | 本模板采用 | 依据和仍需确认的条件 |
|---|---|---|
| 电源 | 外部已稳压 3.3 V，VDD、VDDA、VBAT 同源，VSS、VSSA 共地 | 无独立电池、无外部基准、无板载稳压。不可直接接入 5 V |
| VDD | 每对 VDD / VSS 旁放 100 nF，VDD_3 另放 4.7 µF | [DS5319 Rev 20 图 14](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=36) 明确指定大电容的供电脚。换封装后逐对重算 |
| VDDA | 10 nF 和 1 µF，回到 VSSA | 通用应用笔记 AN2586 §2 的高频电容示例为 100 nF，此处对这两个具体型号采用 DS5319 图 14 的 10 nF。仍要结合实际 ADC 性能与电源噪声复核 |
| VBAT、NRST | 各自 100 nF 对地 | [ST AN2586 Rev 8，供电和复位章节](https://www.st.com/resource/en/application_note/an2586-getting-started-with-stm32f10xxx-hardware-development-stmicroelectronics.pdf#page=8) |
| 启动 | BOOT0 与 PB2 / BOOT1 分别经 10 kΩ 下拉 | 选主 Flash。BOOT0 为低时 BOOT1 不参与选择，10 kΩ 为本模板选值，见 AN2586 表 2、图 10 |
| 时钟与调试 | 内部 HSI，SWDIO、SWCLK、NRST 引出 | 留空外部振荡器。未承诺 USB、外部晶体时钟精度或完整 JTAG |
| 封装 | LQFP48、LQFP64，按顶视图逆时针编号 | [DS5319 表 5](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=28) 与图 52、56。区分 OSC_IN/OUT 与软件重映射后的 PD0/PD1 |

这些约束只适用于两个明确的订货号与本参考模板。电容耐压、直流偏压后的有效电容、具体物料、连接器防呆、信号完整性和上电验证需要在实际工程中复核。

## 读 PCB 预布局

- 左下角为原点，顶视图。U1 左上角倒角指示 1 脚方向。J1 和 J3 的 1 脚在左，J2 的 1 脚在上，均为方盘。
- J1 接外部稳压 3.3 V 和地。J2 按 3V3（目标电压参考）、DIO、GND、CLK、RST 排列，为本模板自定义五针顺序。接调试器前需核实针序，避免多路电源同时驱动。
- J3 默认按 TX、RX、GND 排列。自定义引出名过长或短名有歧义时不打印整组缩写，以 `nets.csv` 为准。
- 所有模板排针为 2.54 mm 间距，预设 1.0 mm 孔、1.7 mm 焊盘。0603 阻容预设 0.9 × 1.0 mm 焊盘，中心距 1.6 mm。这些是工程假设，尚未选定实际制造商料号。
- 位号只能在有空间时打印，未能摆放的位号记录在 `verification.json` 的 `static.hidden_designators`。原始 25 × 40 mm C8 样例中的 C6 仍保有位号、型号和全部焊盘，仅丝印隐藏。字体包络为估计值，制板前还需核对原生字体和实际丝印净距。
