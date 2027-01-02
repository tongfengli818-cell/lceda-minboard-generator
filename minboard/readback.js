// 由 python -m minboard.readback 在单独的无头离线副本中调用。
// Python 只注入工程名称、内部 ID、器件数和是否已布线，不把用户文字当作代码执行。
const expected = __MINBOARD_INPUT__;
const editor = eda.dmt_EditorControl;
// 无头进程已存活时，当前工程仍可能是启动页。等到名称匹配后才读板和图页。
let project;
for (let attempt = 0; attempt < 50; attempt++) {
  project = await eda.dmt_Project.getCurrentProjectInfo();
  if (project?.friendlyName === expected.name) break;
  await new Promise(resolve => setTimeout(resolve, 300));
}
if (project?.friendlyName !== expected.name) throw Error("工程名称不一致");
await eda.dmt_Project.waitForReady();

async function openDocument(id) {
  const tab = await editor.openDocument(id);
  if (tab !== id + "@" + project.uuid) throw Error("文档与工程不符");
  await editor.activateDocument(tab);
  if (!await editor.waitForDocumentReady(tab, 15000)) throw Error("文档加载超时");
  return (await eda.dmt_Board.getCurrentBoardInfo())?.uuid;
}

const boards = await eda.dmt_Board.getAllBoardsInfo();
const fromSheet = await openDocument(expected.sheet);
const ready = await eda.sch_Document.waitForAllDocsConsistent();
if (!ready?.ok) throw Error("图页尚未同步");

// 首次打开时库加载有时晚于图页。只轮询数量，不存储无关的器件扩展属性。
let schematic;
for (let attempt = 0; attempt < 20; attempt++) {
  schematic = JSON.parse(await eda.sch_Netlist.getNetlist("JLCEDA")).components;
  if (Object.keys(schematic || {}).length === expected.parts) break;
  await new Promise(resolve => setTimeout(resolve, 300));
}
const schIssues = await eda.sch_Drc.check(true, false, true);
const overlap = await eda.sch_Document.checkComponentOverlaps();
const fromPcb = await openDocument(expected.pcb);
const pcb = JSON.parse(await eda.pcb_Net.getNetlist("JLCEDA")).components;

// 直接回读实际焊盘，避免原理图与 PCB 报告相同却漏查物理连接。
const refs = (await eda.pcb_PrimitiveComponent.getAll()).map(c => ({
  id: c.getState_PrimitiveId(), ref: c.getState_Designator()
}));
const pads = (await eda.pcb_PrimitivePad.getAll()).map(p => ({
  id: p.getState_PrimitiveId(), number: p.getState_PadNumber(), net: p.getState_Net(),
  x: p.getState_X(), y: p.getState_Y(), layer: p.getState_Layer()
}));

function collect(components) {
  return Object.values(components).map(c => ({
    ref: c.props.Designator, channel: c.props["Channel ID"],
    name: c.props.Name, value: c.props.Value, fit: c.props["Add into BOM"],
    device: c.props.Device, footprint: c.props.Footprint, unique: c.props["Unique ID"],
    pins: Object.entries(c.pinInfoMap).map(([n, pin]) => [n, pin.net])
  }));
}

async function measure() {
  const drc = await eda.pcb_Drc.checkDetailed();
  const rats = await eda.pcb_Document.getRatlines({limit: 500});
  return {
    state: drc.state, count: drc.totalCount,
    violations: drc.violations.map(v => v.errorType), rats: rats.total
  };
}

// 可调 Classic 额外留取生效配置及逐网、网络对和区域规则。只调用读取接口，不导入或设置规则。
async function rules() {
  if (!expected.captureRules) return null;
  const api = eda.pcb_Drc;
  const configuration = await api.getCurrentRuleConfiguration();
  const nets = await api.getNetRules();
  const pairs = await api.getNetByNetRules();
  const regions = await api.getRegionRules();
  if (!configuration?.config || !Array.isArray(nets) || !pairs || !Array.isArray(regions))
    throw Error("无法取得当前规则及逐网设置");
  return {configuration,nets,pairs,regions};
}
const initialRules = await rules();
const before = await measure();
let after = null;
if (expected.routed) {
  // 仅操作临时副本。常规回读不保存，生成时单独留取原生铺铜结果。
  await eda.pcb_PrimitivePour.rebuildAllCopperRegions();
  after = await measure();
  if (expected.buildCopper) {
    if (after.state === "passed" && !after.count && !after.rats) {
      after.saved = await eda.pcb_Document.save();
    } else {
      const drc = await eda.pcb_Drc.checkDetailed();
      after.first = drc.violations[0]?.position;
      // 飞线两端都可能是整片地铜的代表点。将坐标交给布局求解器，不能只凭第一条推定根因。
      if (expected.traceOpens) {
        after.endpoints = drc.violations.filter(v => v.errorType === "No Connection")
            .slice(0, 64).map(v => v.position && {x:v.position.x, y:v.position.y});
      }
    }
  }
}
// 只在生成器自己的重开副本中导出刚重铺的制造数据，图纸和生产文件都不上传。
let artwork;
if (expected.captureArtwork && after?.state === "passed" && !after.count && !after.rats) {
  const file = await eda.pcb_ManufactureData.getGerberFile("CLASSIC", false, "mm");
  if (!file) throw Error("无法生成制造数据");
  const bytes = new Uint8Array(await file.arrayBuffer());
  if (bytes.length > 8 * 1024 * 1024) throw Error("制造文件超出支持范围");
  artwork = "";
  // 除末块外每块字节数必须为三的倍数，分块拼接 Base64 时才不会插入中间填充位。
  for (let start = 0; start < bytes.length; start += 24576)
    artwork += btoa(String.fromCharCode(...bytes.subarray(start, start + 24576)));
}
return {
  artwork, fromSheet, fromPcb, initialRules, finalRules: await rules(),
  boards: boards.map(b => [b.uuid, b.schematic?.uuid, b.pcb?.uuid, b.schematic?.page?.map(p => p.uuid)]),
  sch: collect(schematic), pcb: collect(pcb), refs, pads,
  schIssues: schIssues.map(p => p.rule),
  checked: overlap.checkedCount, overlaps: overlap.overlaps.length,
  skipped: overlap.uncheckedComponents.length, before, after
};
