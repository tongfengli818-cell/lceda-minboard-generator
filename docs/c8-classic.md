# C8 Classic Type-C R02

这是一个按 [Blue Pill 端子表](https://stm32-base.org/boards/STM32F103C8T6-Blue-Pill.html) 和 [Handson 第 3 页上方机械图](https://handsontec.com/dataspecs/module/STM32F103%20module.pdf#page=3) 独立设计的 STM32F103C8T6 样例。采用 Type-C、两只小型无源贴片晶体、背面阻容和补充焊点。板框 53.34 × 22.86 mm，排针间距 2.54 mm，排距 15.24 mm。不同供应商的底座、排针偏移和接口开口还需要按实物复核。

## R02 画图调整

板框、排针、调试口、USB 座、复位键和晶体位置保持不变。两版针表与装配用料一致。R02 将原理图分为四列，缩短复位支路，统一电源和地的接点，分别对齐两组晶体与两组负载电容。背面 FB1、C14、C10 排成一行，磁珠输出就近接两颗滤波电容，C1 与 C9 同列。BOOT0、BOOT1 的丝印与排针的 B0、B1 分开标示。

| 几何对照 | R01 | R02 |
| --- | ---: | ---: |
| 走线段数 | 290 | 278 |
| 过孔总数 | 61 | 61 |
| PA2 从 P1 到 U1 的折点 | 4 | 2 |
| PA2 中心线长度 | 11.06 mm | 9.81 mm |

PA0、PA1、PA2 在排针内侧同层引出，PA3 保留背面外绕。PA3 与 PA4、PA8 与 PA9 分别同排换层。上述几何量不代表实测信号质量。

## 正反面

两张图的几何来自这一版嘉立创生成的板框、钻孔、丝印和阻焊文件。蓝色表示板面，金色表示开窗。未展示贴装后的器件高度。

![正面开窗与丝印](images/c8-classic-top.png)

![背面开窗与丝印](images/c8-classic-bottom.png)

| 从元件面看，USB 在左 | 用法 |
| --- | --- |
| 上排 P1 和下排 P2 | 从右端方盘起编号。P1.19 和 P1.20 都是地。P2.3 为 +5V |
| P3 | 自下而上依次为 3V3、SWDIO、SWCLK、GND。3V3 接目标板电源 |
| P4 | 背面补出 PB2、PD1、PD0，按顶视投影从左到右。沿竖轴翻板后从左往右为 D0、D1、B2 |
| JP1 | BOOT0 在上，BOOT1 在下。两只跳帽默认靠 USB，短接 3–5、4–6。进入系统存储器只将 BOOT0 移到 1–3，重新上电或复位 |
| D1、D2 | PC13 灌电流点亮 D1，D2 接 3V3 作电源指示。正常装配只用一个 RESET 按键 |

两排共 32 路 GPIO，SWD 有 2 路，背面另有 3 路。37 路表示能物理接触。PC14/15、PD0/1、PA11/12 与 PA13/14 分别复用低速晶体、主晶体、USB 和 SWD。PB2 经 R6 连接 BOOT1，复位采样时保持正确电平。需复用 PD0/1 时，把系统切换至内部时钟后停用 HSE，断电拆除 X1、C3、C5，再设置 PD01_REMAP。详见 [RM0008](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 和生成的引脚表。

## 原理图与布局

![专业版工程的原理图查看器导出](images/c8-classic-schematic.png)

![专业版工程的 PCB 查看器导出](images/c8-classic-pcb.png)

- [GCT USB4105](https://gct.co/files/drawings/usb4105.pdf) 口的 CC1、CC2 分别经 5.1 kΩ 下拉，正反两组 D−、D+ 进入 PA11、PA12，D+ 用 1.5 kΩ 上拉至 3V3。D4 保留供电隔离。选择外部供电时要核对 VBUS 检测和固定上拉时序。未提供 USB 引导下载保证。参见 [ST AN4879](https://www.st.com/resource/en/application_note/an4879-usb-hardware-design-guidelines-for-stm32-microcontrollers-stmicroelectronics.pdf)。
- [ME6211C33M5G-N](https://datasheet.lcsc.com/datasheet/pdf/d15331d096a848ac81a26b001a32d4e3.pdf) 在背面。输入与 CE 相连，4 脚 NC。SWD 和两侧 3V3 针脚均接稳压输出。避免外部电源相互反灌。
- X1 采用 [YSX321SL 推荐焊区](https://file.idcicp.net/mall/yangxin/3/20250508/YXC-YSX321SL-680225.pdf)，选 8 MHz、CL 12 pF。四脚 3225，单盘 1.40 × 1.20 mm，1、3 振荡，2、4 接地。核实实际订购型号及负载规格。
- X2 采用 [FC-135R 推荐焊区](https://download.epsondevice.com/td/pdf/brief/FC-135_en.pdf)，选 32.768 kHz、CL 7 pF。两脚 3215，单盘 1.0 × 1.8 mm。封装自带顶层禁止布线、填充、过孔与覆铜的区域，重铺后中间 1.5 × 1.8 mm 留空。
- 按 [DS5319 第 52 至 54 页](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=52)，两侧负载相等时每侧初估为 2 × (CL − 等效寄生)。这里先按 4 pF 假设选 C3/C5 各 16 pF、C4/C6 各 6 pF。排针、接点和板上走线均影响寄生，实际要验证起振裕量和频偏。

## 复现与验收

```powershell
python -m minboard --profile c8-classic --chip STM32F103C8T6 --size 53.34x22.86 -o outputs/c8-classic
python -m minboard.audit outputs/c8-classic
python -m unittest tests.test_classic tests.test_classic_r02
```

生成器从针网、封装、位置和已复核的固定布线模板生成可编辑工程。改变板框或器件后，原有实铜不再有效。生成器内的静态检查与可选 CLI 格式校验只覆盖文件。以下结果来自单独打开本次生成物执行的嘉立创 EDA 专业版 4.1.140 离线检查。

| 检查 | 本版结果 |
| --- | --- |
| 原理图 | 37 个器件，0 处器件重叠，原理图检查返回空列表。保留 40 个电源及地符号，隐藏 256 段导线的重复网络文字 |
| 网表、焊盘 | 185 个编号脚逐脚一致。182 个接网，J1 两只 SBU 与 U2.4 标 NC。两只 USB 定位孔另计 |
| 双层板 | 51 个网络，278 段走线，61 个过孔，其中地孔 34。首次打开、重铺及再打开后均为 0 飞线、0 项 DRC 违规 |
| 实铜及走线 | 两条 USB 主线投影在同一片底层地铜范围内。四条晶体主线和 PB12 至 PB15 均在顶层直达。晶体负载电容和引出支路用到底层 |
| 制板图层 | 50 个 1 mm 排针孔、4 个屏蔽脚镀铜槽、2 个 0.65 mm 定位孔。双面丝印未压阻焊开窗。背面三个补充焊点均开窗且不印锡膏 |

工程内的 `sch/Main/Main.ecfg` 记录原理图所属板，需随工程保留。R02 在 PCB 中按单页物理器件的创建顺序写入 Channel ID。实测从原理图和 PCB 查询均归属同一个 Board1，37 个通道号一致。Classic 从 R02 开始使用此配置，存档的 R01 仍按旧版格式校验。编辑器重新保存过的文件应重新核对，静态校验只识别未改动的生成物。

单独的 `sys_Tool.netlistComparison` 按文档 ID 对比时，在本机离线会话中将 PCB 一侧的端点返回为空，列出 51 项差异。用客户端原生命令从空板导入电路作为对照，也出现同样现象。此接口的比较结果未通过。上表的逐脚核对使用原理图与 PCB 各自导出的 JLCEDA 网表、实际焊盘信息和关联工程的 DRC。

本版未打样。未验证实物配合、USB 枚举、叠层阻抗、晶体起振、热性能或 EMC。改图后需重新执行原生检查。

在未编辑的生成目录上运行 `python -m minboard.readback outputs/c8-classic` 可重做板归属、器件通道、网表、物理焊盘、原理图检查及两次 PCB DRC 和飞线核对。复核范围和环境见[目标验收表](acceptance.md)。
