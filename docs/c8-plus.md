# C8 Plus · 已布线的 STM32F103C8T6 核心板

![本项目原生工程在 EasyEDA Viewer 的 PCB 导出图](images/c8-plus-pcb.png)

[放大原理图](images/c8-plus-schematic.png) · [运行命令](../README.md)

本板复现 [WeAct Studio BluePill Plus V1.1 公开图纸](https://github.com/WeActStudio/BluePill-Plus/tree/8d9dbd901587487274645c4afd3bf812a54ae351/HDK) 的主要接口和板框。依据 [ST DS5319](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf) 的 LQFP48 脚表建立电气映射。符号、封装、原理图、布局、铜线和两面丝印独立生成。没有使用厂家工程、标识、私板或客户资料。厂家的公开样板有多个版本，本模板不保证与所有销售批次机械互换。

## 引脚与装配

元件面朝上，USB 朝左。板框为 52.81 × 20.78 mm，两排各 20 针，同排针距 2.54 mm，中心行距按公开外形图取 15.22 mm。P1 和 P2 都从左向右编号，板尾的 P3 从下向上编号。P4 是背面三个直径 1.15 mm、间距 2.54 mm 的独立焊点。

| 端子 | 引出 | 使用条件 |
|---|---|---|
| P1、P2 | 共 32 路 GPIO，另有电源、地、复位和 VB | PC14、PC15 共用低速晶振。PA11、PA12 共用 USB。PA0 接用户键 |
| P3 | PA13、PA14，另有 3V3 和地 | 使用 SWD 时保留这两路，3V3 为同一电源网络 |
| P4.1 | PB2 | 高电平点亮蓝灯。复位采样时兼作 BOOT1 |
| P4.2、P4.3 | PD1、PD0 | 共享 HSE。先切换时钟，再停用外部晶振、移除 X1/C3/C5，并设置 PD01_REMAP |

37 路均有物理接点。释放调试、启动、时钟和 USB 复用需结合固件和装配。请对照 [RM0008](https://www.st.com/resource/en/reference_manual/rm0008-stm32f101xx-stm32f102xx-stm32f103xx-stm32f105xx-and-stm32f107xx-advanced-armbased-32bit-mcus-stmicroelectronics.pdf) 核实复用设置和时钟源。

- Type-C 按 [GCT USB4105](https://gct.co/files/drawings/usb4105.pdf) 的推荐焊盘绘制，两个 CC 分别下拉，两个 SBU 明确空置。VBUS 经 D4 供电，SB1 默认断开。R7 为固定 D+ 上拉，外部供电接 USB 时要核实 VBUS 检测与上拉时序。
- 保留 8 MHz 和 32.768 kHz 晶振、BOOT、RESET、KEY、指示灯、RTC 后备电源及 SWD。增加了背面 P4、模拟电源滤波、去耦与可选 Flash 片选上拉。晶振负载值需随所选晶体、引出支路和 PCB 寄生复核。
- 44 个位置中 38 个默认装配。U3、R10、C13 为选装 SPI1 Flash 组，R2 是可选复位上拉。SB1、P4 只留焊盘。原理图与 PCB 的选装位置都保留真实数值，并用 `Add into BOM = no` 表达默认不装。装 U3 时 PA4 至 PA7 与它共用。封装规格见输出的 parts.csv，实际订料前需核对具体生产厂家的尺寸和极性。
- 背面丝印初始隐藏，可用图层面板查看。详细位号放在装配层。BOM 和焊点均计入工程，未装位置不会因默认不采购而丢失封装。

## 实现与验证边界

`minboard/pill/design.py` 生成有物理脚号的针网和坐标。`c8-plus-copper.json` 保存这个确定板型的独立布线和对应的原生重铺结果。tracks 逐项记录网络、层、宽度和折点，vias 记录网络、中心、孔径和外径，两者均用 mm。filled 保留专业版的 POURED 路径坐标。生成时核对模板完整性与焊盘指纹，板框、封装、位置、针网或安装方向不匹配时拒绝复用。

2026 年 12 月 27 日用嘉立创 EDA 专业版 4.1.140 离线打开同版工程，直接打开与重铺两次检查均为 0 飞线、0 条 PCB DRC 违规。回读到 408 段导线、68 个过孔，其中 34 个接地。原理图检查无报错，44 个器件无重叠。54 个原生电源标识中有 23 个 GND，另有 100 个信号端口。两个原生网表的 203 个编号端点与方案一致，其中 201 个端点有网络，2 个 SBU 为空。另有 2 个非金属化定位孔。以上为固定版本记录。

生成命令本身仅做本地静态核对和可选的 CLI 格式检查。核验生成结果请在专业版打开整套工程，导出原理图和 PCB 网表，逐项检查针脚及默认装配，再分别于初开和重新铺铜后执行飞线与 DRC 检查。可用 `python -m unittest discover` 复跑自动测试。任意尺寸模式仍停在预布局。当前未进行打样、上电、USB 枚举、阻抗、晶振起振和 EMC 实测。

在未编辑的生成目录上运行 `python -m minboard.readback outputs/c8-plus` 可重做板归属、器件通道、网表、物理焊盘、原理图检查及两次 PCB DRC 和飞线核对。复核范围和环境见[目标验收表](acceptance.md)。
