# MinBoard 1.0 使用手册

从源码根目录运行。工作台与命令行用相同的生成器和原生检查。工作台提供几个常用选项，自带图纸、脚表和外围规则的迁移可用命令行指定输入。

## 首次运行

本版完整流程在 Windows 上验证，使用 Python 3.12.14、PowerShell 7.7、Shapely 2.2.0、NumPy 2.5.5 和嘉立创 EDA 专业版 4.1.148.7025a4ca。需要 PowerShell 7.2 以上和可调用的 [嘉立创 EDA 专业版 CLI](https://prodocs.lceda.cn/cn/api/guide/cli.html)。先打开客户端，确认 `lceda-pro --help` 可用。源码包不含客户端。无需配置模型账号。

```powershell
pwsh -NoProfile -File .\Setup-MinBoard.ps1
.\.venv\Scripts\python.exe -m minboard doctor
pwsh -NoProfile -File .\Start-MinBoard.ps1
```

- 首次安装只创建当前目录的 `.venv`。优先用 uv 和 Python 3.12，也可指定 `-Python "解释器完整路径"`，通过 venv 和 pip 安装。首次获取依赖可能需要联网。有 uv 与缓存时可以给安装脚本加 `-Offline`。
- 已安装时直接双击 `Start-MinBoard.cmd`。指定了 CLI 路径时，请对两个 PowerShell 脚本都加 `-Eda "程序完整路径"`。用现有环境可跳过安装，启动时传 `-Python`。不要用另一次解压剩下的虚拟环境覆盖新目录。
- 工作台只在本机随机端口运行。保留终端，用本次启动打印的网址打开。关闭网页后仍可在同一地址查看进度，完成后点“退出工作台”。默认保存在 `outputs/MinBoard`。每次生成独立目录，下载 ZIP 后完整解压，保留所有同目录文件。
- 启动页的两面图是默认尺寸样例。改尺寸后请点击“生成并检查”，等状态变为“工程已通过检查”，从本次结果打开联查页。修改参数但尚未运行时，界面会标明上一次结果。
- 只看演示无需安装。可以直接打开 [演示页](index.html)。生成新工程需要本机环境。

## 从用途选入口

| 需要 | 入口 | 默认输出 |
|---|---|---|
| 带 Type-C、晶体、启动跳帽和双排针的完整板 | 工作台“全引脚 Classic 双排针板”或 `--profile classic-auto` | 按尺寸布线、双面铺地、原生检查、制造层和联查页 |
| 外部 3.3 V、内部时钟的小板 | 工作台“基础核心板”或 CLI 默认 `core` | 工作台布线并核对。CLI 默认只给预布局，加 `--route --inspect` 完整检查 |
| 从 R8 派生 C8 | 工作台“封装迁移”或 `--reference` | 工作台跑内置例子。CLI 可从支持的单页原理图、工程索引或参考 JSON 开始 |
| 现有的固定 C8 模板 | `c8-classic`、`c8-mini`、`c8-plus` | 仅限各自原始板框。修改后需在专业版重铺、重新检查 |

### 1. 按尺寸生成双排针板

```powershell
pwsh -File .\New-Classic.ps1 C8 60x27.94 -Out outputs/my-c8
pwsh -File .\New-Classic.ps1 R8 80x35.56 -Out outputs/my-r8
```

C8 板长 53.34～73.66 mm，板高 22.86～33.02 mm。R8 板长 73.66～93.98 mm，板高 30.48～40.64 mm。输入最多三位小数。孔距 2.54 mm，排距依高度分档。范围内也要经过求解、重铺和实铜验证。两种封装的排针分配不同，参考 [接口与几何说明](classic-auto.md)。

### 2. 按需改变电源、下载口和 GPIO

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m minboard --chip STM32F103C8T6 --size 32.75x42.22 --config examples/c8-interfaces.json --route --inspect --progress -o outputs/interfaces
```

[接口 JSON 示例](../examples/c8-interfaces.json)把电源移到左侧，J1.1 为 GND，SWD 放在底边并换成四针。右边 J3 依次引出 TX、RX、SCL、SDA。命令行输入用 UTF-8，长度用 mm。通过 `schema=1` 和 `target` 核对版本与完整型号。

| 字段 | 含义 |
|---|---|
| `power.order` | `vcc-gnd` 或 `gnd-vcc`。改变外部 3.3 V 和地的针序，不能用来切换供电电压 |
| `swd.mode` | `swd5` 带复位，`swd4` 不在下载口引出复位 |
| `gpio.signals` | 按顺序填写功能脚和网名，例如 `[["PA2","TX"],["PA3","RX"]]`。空数组可取消 J3，此时去掉它的位置字段 |
| 各组的 `edge` | `top`、`bottom`、`left`、`right` 之一 |
| 各组的 `offset_mm` | 以板边中点为零，按排针中心定位。横边向右为正，竖边向上为正。仍须通过板边净距和器件间距检查 |

这里生成的是连接和端口引出。诸如 I²C 外部上拉、外设供电、固件复用和接口电平仍要按应用确认。

### 3. 从真实图页迁移到 48 脚

```powershell
$py = ".\.venv\Scripts\python.exe"
& $py -m minboard --chip STM32F103R8T6 --size 30x40 -o outputs/ref-r8
$sheet = "outputs/ref-r8/MinBoard-STM32F103R8T6/sch/Main/MCU.esch2"
& $py -m minboard --chip STM32F103C8T6 --size 25x40 --reference $sheet --target-pins examples/pins-c8.csv --peripheral-rules examples/c8-peripheral-rules.json --route --inspect -o outputs/new-c8
& $py -m minboard.audit outputs/new-c8
```

第一条生成参考工程，第二条只读原理图，并在新目录重新生成。`--reference` 也可以传入符合模板的 `.eprj3` 或 [JSON](../examples/r8-uart.json)。有参考图时必须保留原有引出信号及顺序。只支持本工具定义的单页标准参考电路及其符号、封装和位号，不能导入任意客户图纸或 PDF。

- [目标脚表](../examples/pins-c8.csv)使用 `chip,pad,signal` 三列。按实际脚号核对目标封装的完整清单，行序不影响结果。内置 C8、R8 与 [ST DS5319](https://www.st.com/resource/en/datasheet/stm32f103c8.pdf#page=28) 对照。仅导入脚表无法增加未知芯片。
- [外围规则](../examples/c8-peripheral-rules.json)只允许调整模板已有的非极性阻容。每项包含位号、预期原值、新值和原因。新板少一对数字电源脚时删除 C4，保留 VDD_3 的 C5。示例把 C5 从 4.7 µF 改到 10 µF，仅用于演示。请查 `peripheral-review.csv` 并复核耐压、偏压、物料尺寸和浪涌。
- 查 `pin-map.csv`，SWDIO 由 46 迁到 34，SWCLK 由 49 迁到 37。额外要求 PC0 时会返回 `SIGNAL_UNAVAILABLE`，因为 C8 同号 8 脚是 VSSA。

## 布线与检查边界

`--route` 让核心板布线并执行原生验证。标准针网与默认尺寸可采用已核对的模板路径。`--adaptive` 可强制搜索，其余非默认几何和针网自动按实际焊盘尝试。动态核心板最大边长 110 mm，面积上限 4100 mm²。空间不足或找不到通过检查的解会中止。`--inspect` 同时启用制造层检查和双面联查，动态板会自动启用。Classic 可调版自带这两步。

`--search` 只用于可调 Classic，`first` 保留首个合格方案，`balanced` 为默认，`thorough` 扩大比较范围并可能多次重铺。扩大搜索不能保证一定更好。详见 [计算方法及 12 组对照](benchmark.md)。

| 要核对的内容 | 查看文件 |
|---|---|
| 板面、丝印、地层、网络或单个焊盘 | `inspection.html`，点击端点可放大。背面按实物翻面显示 |
| 脚号迁移或排针复用 | 核心板用 `report.html`，Classic 用 `index.html` |
| 网表、物料和位置 | `nets.csv`、`parts.csv`、`pin-map.csv`、`plan.json` |
| 原生规则与重铺 | `verification.json`，查 `readback.pcb`、`after_repour` 和 `rules` |
| 求解取舍和制造数据 | `routing-review.json`、`manufacturing-check.json` 和 `gerber.zip` |

原生 CLI 的单文件检查可能报告 `REF_UNVERIFIABLE`，因为跨文件引用需要整个工程。随后用独立离线会话重开工程核对归属、实际连接与规则。已布线流程要求初开和重铺后均为零飞线、PCB DRC 零项。实铜检查进一步用导出的 Gerber 与钻孔做几何连通复核。CLI 版本或规则不同请保留差异并核查，勿关闭规则以绕过验证。

可选的 [EasyEDA Viewer](https://github.com/easyeda/easyeda-viewer/tree/v0.7.17) 可以输出工程 PNG。需自行准备可信的本地 `scripts/export.mjs` 及其依赖，启动脚本加 `-Viewer` 或生成命令加 `--viewer-export`。未配置时仍可用原生客户端和制造层联查。

## 脚本与 Agent 调用

生成命令向标准输出写一行 JSON。用 `--progress` 将阶段信息写到标准错误。先检查退出码和 `ok`，再查 `stage`、`routed` 和验收文件。`placement` 仅表示预布局。设计冲突返回 2，可用 `error.code` 和字段定位，不要让调用方静默删除不支持的信号。文件系统错误返回 3。新任务使用新输出目录。`python -m minboard rules list` 提供单独的 [几何规则接口](board-rules.md)。

本工具在本机执行。开发与操作示例由 OpenAI Codex 辅助，运行时无需在线模型。未对其他厂商宣称兼容性实测。请在专业版另存手改工程，任何修改后重铺并复查。软件核验不包含实物装配、上电、晶振、USB 信号质量或批量制造验证。
