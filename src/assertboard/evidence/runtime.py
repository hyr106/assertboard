"""运行时取证：通过 `lceda-pro` CLI 在编辑器内执行扩展 API，取回文件解析拿不到的证据。

为什么需要
----------
文件解析（网表 / `.epcb2` / `.esch2`）拿不到四类证据：

1. **ERC / DRC 的官方判定结果**——规则引擎的结论，含违规级别与分组统计；
2. **原理图器件包围盒重叠**——画布几何初筛（`checkComponentOverlaps`）；
3. **物理叠层**——层序、铜厚、介质厚度、材料；
4. **器件库属性**——某个立创编号在系统库里的值 / 封装 / 厂商型号，
   用于判定「改了值或封装却没重新选型」。

硬纪律（违反任一条，运行时取证即不可信）
----------------------------------------
- **绝不打开仓库里的案例工程**：编辑器与文件夹工程双向同步，
  必须先把工程整目录复制到临时目录，再对副本执行 `open`。
- **只读**：只调用查询类 API。不调用任何 Source API 写入，
  不调用 `startAutoRouting`（自动布线会改板）。
- **等待屏障**：工程树就绪后核对 `waitForPersistReady`。打开原理图页后，
  需要文档就绪和 `waitForAllDocsConsistent` 返回 `ok=true`，才读取画布派生数据。
  此一致性接口仅在原理图可用，进入 PCB 前先确认原理图同步，再等 PCB 文档就绪。
- **会话即用即销**：`finally` 里必须 `session close --destroy`。
- **证据缺失不得伪装成通过**：CLI 不可用 / 超时 / 输出不可解析时
  `available=False` 并写明原因，调用方必须降级为 `UNVERIFIABLE`。

归档与新鲜度
------------
现场采集的证据会写入 `runtime/evidence.json`（含 CLI 版本、采集时间、
工程文件清单哈希）。求值时：

- 默认（`archived`）只读归档证据，并**必须**校验工程文件清单哈希与归档一致；
  不一致即降级为 `UNVERIFIABLE`（归档证据已过期，不得用于当前工程）。
  这样同一次验收的结果可复现，也不会在评审环境里临时拉起编辑器。
- `fresh` 强制现场采集（需要 CLI）；`auto` 先用归档、不可用时现场采集；
  `off` 完全不用运行时证据（纯文件解析回归）。

环境变量 `ASSERTBOARD_RUNTIME`：`archived`（默认）/ `auto` / `fresh` / `off`。
工程改动后必须重新执行 `assertboard runtime <case>` 采集，否则相关断言
会如实降级为 `UNVERIFIABLE`，不会伪装成 PASS。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field

CLI_NAME = "lceda-pro"
# 单条 CLI 命令的默认超时（秒）。open 首次拉起编辑器较慢，留足余量。
CMD_TIMEOUT_SEC = 180
# invoke 的 --timeout（毫秒），需与 CMD_TIMEOUT_SEC 匹配并略小
INVOKE_TIMEOUT_MS = 170_000
# 生产数据探针要导出两侧网表、BOM、坐标与 Gerber，294 器件的板子会明显更慢，
# 因此单独给一个更长的预算（实测需要数分钟）。
PRODUCTION_TIMEOUT_MS = 600_000

# 参与「工程文件清单哈希」的后缀：只取编辑器会同步的工程源文件
_PROJECT_SUFFIXES = (".eprj3", ".esch2", ".epcb2", ".epan2", ".ecfg")


def cli_path() -> str:
    """CLI 可执行文件路径；可用环境变量 `ASSERTBOARD_LCEDA_CLI` 覆盖。"""
    return os.environ.get("ASSERTBOARD_LCEDA_CLI", "").strip() or CLI_NAME


def cli_available() -> bool:
    return shutil.which(cli_path()) is not None


DEFAULT_MODE = "archived"


def runtime_mode() -> str:
    mode = os.environ.get("ASSERTBOARD_RUNTIME", DEFAULT_MODE).strip().lower()
    return mode if mode in {"auto", "fresh", "archived", "off"} else DEFAULT_MODE


# --------------------------------------------------------------------------
# 探针脚本（在编辑器内执行，必须只读）
# --------------------------------------------------------------------------

# 环境探针：先等工程树就绪，再读工程结构。
#
# 为什么必须轮询官方屏障：实测 `open` 返回后工程仍在异步载入，
# `dmt_Project.waitForReady()` 前几次会返回 false（约 3–4 秒后才 true）。
# 因此以官方屏障为准做有限次重试（每次间隔 500ms），**不用固定 sleep 代替屏障**；
# 始终不就绪即视为取证失败（不得继续读列表，否则会读到空工程树）。
PROBE_ENV = """
const out = { warnings: [], attempts: 0, ready: false };
const err = (e) => String(e && e.message ? e.message : e);
for (let i = 0; i < 40; i++) {
  out.attempts = i + 1;
  try { out.ready = await eda.dmt_Project.waitForReady(); }
  catch (e) { out.ready = false; out.warnings.push("waitForReady: " + err(e)); }
  if (out.ready) break;
  await new Promise((r) => setTimeout(r, 500));
}
out.env = {
  version: await eda.sys_Environment.getEditorCurrentVersion(),
  isClient: await eda.sys_Environment.isClient(),
  isHalfOfflineMode: await eda.sys_Environment.isHalfOfflineMode()
};
try { out.project = await eda.dmt_Project.getCurrentProjectInfo(); }
catch (e) { out.projectErr = err(e); }
if (!out.ready || !out.project?.uuid) return out;
try {
  out.persist = await eda.sch_SourceDocument.waitForPersistReady({ projectId: out.project.uuid, timeoutMs: 60000 });
} catch (e) { out.persist = { ok: false, __error: err(e) }; }
if (out.persist?.ok !== true) return out;
try { out.schematics = await eda.dmt_Schematic.getAllSchematicsInfo(); }
catch (e) { out.schErr = err(e); }
try { out.pcbs = await eda.dmt_Pcb.getAllPcbsInfo(); }
catch (e) { out.pcbErr = err(e); }
return out;
"""

# ERC 与器件重叠：逐图页执行。两者都只对「当前激活图页」有效，
# 因此必须先 openDocument 激活目标图页，并等画布落稳。
# 图页列表由环境探针发现后注入（__PAGES__），避免重复实现发现逻辑。
PROBE_SCH = """
const pages = __PAGES__;
const out = { pages: [], warnings: [], pageCount: pages.length };
const err = (e) => String(e && e.message ? e.message : e);
for (const p of pages) {
  const rec = { uuid: p.uuid, name: p.name, schematic: p.schematic };
  const tabId = await eda.dmt_EditorControl.openDocument(p.uuid);
  rec.tabId = tabId || null;
  rec.ready = tabId ? await eda.dmt_EditorControl.waitForDocumentReady(tabId) : false;
  if (rec.ready === true) {
    try { rec.wait = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 }); }
    catch (e) { rec.wait = { __error: err(e) }; }
  }
  if (rec.ready === true && rec.wait?.ok === true && rec.wait.timeout !== true) {
    try { rec.ercGate = await eda.sch_Drc.check(true, false, false); }
    catch (e) { rec.ercGate = { __error: err(e) }; }
    try { rec.ercDetail = await eda.sch_Drc.check(true, false, true); }
    catch (e) { rec.ercDetail = { __error: err(e) }; }
    try { rec.overlaps = await eda.sch_Document.checkComponentOverlaps(); }
    catch (e) { rec.overlaps = { __error: err(e) }; }
  }
  out.pages.push(rec);
}
return out;
"""

# PCB DRC / 叠层 / DFM 可用性：逐板执行（板列表由环境探针发现后注入）。
PROBE_PCB = """
const pcbs = __PCBS__;
const schematicSynced = __SCH_SYNCED__;
const out = { pcbs: [], warnings: [], pcbCount: pcbs.length };
const err = (e) => String(e && e.message ? e.message : e);
for (const b of pcbs) {
  const rec = { uuid: b.uuid, name: b.name };
  const tabId = await eda.dmt_EditorControl.openDocument(b.uuid);
  rec.tabId = tabId || null;
  rec.ready = tabId ? await eda.dmt_EditorControl.waitForDocumentReady(tabId) : false;
  if (rec.ready === true) {
    if (schematicSynced) {
      try { rec.drcGate = await eda.pcb_Drc.check(true, false, false); }
      catch (e) { rec.drcGate = { __error: err(e) }; }
      try { rec.drcTree = await eda.pcb_Drc.check(true, false, true); }
      catch (e) { rec.drcTree = { __error: err(e) }; }
      try { rec.checkDetailed = await eda.pcb_Drc.checkDetailed({ includeGroups: true }); }
      catch (e) { rec.checkDetailed = { __error: err(e) }; }
    } else {
      const blocked = { __error: "原理图未通过一致性屏障，未执行 PCB DRC" };
      rec.drcGate = blocked;
      rec.drcTree = blocked;
      rec.checkDetailed = blocked;
    }
    try { rec.copperLayerCount = await eda.pcb_Layer.getTheNumberOfCopperLayers(); }
    catch (e) { rec.copperLayerCount = { __error: err(e) }; }
    try { rec.stackup = await eda.pcb_Layer.getStackup(); }
    catch (e) { rec.stackup = { __error: err(e) }; }
    try {
      const groups = await eda.pcb_Drc.getAllPadPairGroups();
      if (!Array.isArray(groups)) throw new Error("未取得焊盘对组清单");
      rec.padPairLengths = { unit: "mil", groups: [] };
      for (const group of groups) {
        const row = { name: group.name, padPairs: group.padPairs };
        try { row.measurements = await eda.pcb_Drc.getPadPairGroupMinWireLength(group.name); }
        catch (e) { row.error = err(e); }
        rec.padPairLengths.groups.push(row);
      }
    } catch (e) { rec.padPairLengths = { __error: err(e) }; }
    try { rec.dfm = await eda.pcb_Dfm.getDfmAvailability(); }
    catch (e) { rec.dfm = { __error: err(e) }; }
  }
  out.pcbs.push(rec);
}
return out;
"""

# 器件库属性：getByLcscIds 只接受「单个」C 编号字符串，必须逐个查询。
PROBE_LIBRARY = """
const ids = __IDS__;
const out = { systemLib: null, devices: {}, errors: {} };
const err = (e) => String(e && e.message ? e.message : e);
try { out.systemLib = await eda.lib_LibrariesList.getSystemLibraryUuid(); }
catch (e) { out.errors.__systemLib = err(e); }
for (const id of ids) {
  try {
    out.devices[id] = await eda.lib_Device.getByLcscIds(id, out.systemLib || undefined);
  } catch (e) {
    out.errors[id] = err(e);
  }
}
return out;
"""


# 生产数据与网表探针：把「文件解析拿不到、但验收必须看」的数据一次取回。
#
# 为什么需要它：外部工程（不随仓库分发）没有 export/ 下的网表与 BOM，
# 文件解析类断言全部无从下手；而官方清单里的「网表连通 / 器件数 / 立创编号 /
# 导出文件非空 / 板尺寸 / 内层覆铜网络」都只能从编辑器里取。
#
# 纪律：
# - 只读：只用查询与导出类接口（getNetlistFile / getBomFile / getGerberFile /
#   getPickAndPlaceFile / getPcbInfoFile / getAll / getAllNetsName），不写工程；
# - 逐项 try/catch：单项失败只记 errors，不得让整段探针抛错；
# - 只对**第一张就绪的图页 / 第一块就绪的板**取数（网表与 BOM 是整份文档级的，
#   逐页重复取会重复计数），并在证据里写明 usedPage / usedPcb；
# - 原始产物**不落盘、不进仓库**：只回传结构化摘要与文件大小，
#   避免把无 LICENSE 的第三方工程数据复制进本仓库。
PROBE_PRODUCTION = """
const pages = __PAGES__;
const pcbs = __PCBS__;
const detailPrefixes = __DETAIL_PREFIXES__;
const out = {
  warnings: [], errors: {}, files: {}, board: {},
  sch: null, pcb: null, diff: null,
  usedPage: null, usedPcb: null
};
const err = (e) => String(e && e.message ? e.message : e);

async function readText(file) {
  const buf = await file.arrayBuffer();
  const u8 = new Uint8Array(buf);
  if (u8.length >= 2 && u8[0] === 0xff && u8[1] === 0xfe) return new TextDecoder("utf-16le").decode(u8);
  if (u8.length >= 2 && u8[0] === 0xfe && u8[1] === 0xff) return new TextDecoder("utf-16be").decode(u8);
  return new TextDecoder("utf-8").decode(u8);
}

function indexNetlist(text) {
  const d = JSON.parse(text);
  const comps = d.components || {};
  const table = {};
  for (const key of Object.keys(comps)) {
    const c = comps[key] || {};
    const p = c.props || {};
    const des = p["Designator"] || key;
    const pins = {};
    const pim = c.pinInfoMap || {};
    for (const k of Object.keys(pim)) {
      const pi = pim[k] || {};
      pins[String(pi.number || k)] = pi.net || "";
    }
    table[des] = {
      device: p["DeviceName"] || "",
      mpn: p["Manufacturer Part"] || "",
      lcsc: p["Supplier Part"] || "",
      footprint: p["Supplier Footprint"] || "",
      value: p["Value"] || "",
      partClass: p["JLCPCB Part Class"] || "",
      pins: pins
    };
  }
  return table;
}

// 引脚级明细只保留「断言声明需要」的位号前缀：
// 归档证据里不落整份网表（外部工程无 LICENSE，不搬运工程数据），
// 只留 BOM 级属性 + 声明前缀的引脚明细 + 原理图↔PCB 差异摘要。
function stripPins(table, prefixes) {
  const out = {};
  for (const d of Object.keys(table)) {
    const t = table[d];
    const keep = (prefixes || []).some((p) => d.startsWith(p));
    if (keep) {
      out[d] = t;
    } else {
      out[d] = {
        device: t.device, mpn: t.mpn, lcsc: t.lcsc, footprint: t.footprint,
        value: t.value, partClass: t.partClass, pinCount: Object.keys(t.pins || {}).length,
        pinDetail: false
      };
    }
  }
  return out;
}

function summarize(table) {
  const des = Object.keys(table);
  const missingLcsc = des.filter((d) => !table[d].lcsc).sort();
  const lcsc = new Set();
  const nets = new Set();
  const emptyNetPins = {};
  let pins = 0;
  for (const d of des) {
    const t = table[d];
    if (t.lcsc) lcsc.add(t.lcsc);
    const nums = Object.keys(t.pins || {});
    const empties = [];
    for (const n of nums) {
      pins += 1;
      const net = t.pins[n];
      if (net) nets.add(net); else empties.push(n);
    }
    if (empties.length) emptyNetPins[d] = empties.sort();
  }
  return {
    components: des.length,
    pins: pins,
    nets: nets.size,
    missingLcsc: missingLcsc,
    uniqueLcsc: Array.from(lcsc).sort(),
    emptyNetPins: emptyNetPins
  };
}

function diffTables(a, b) {
  const onlyA = Object.keys(a).filter((d) => !(d in b)).sort();
  const onlyB = Object.keys(b).filter((d) => !(d in a)).sort();
  const pinDiffs = [];
  let pinDiffCount = 0;
  for (const d of Object.keys(a)) {
    if (!(d in b)) continue;
    const pa = a[d].pins || {};
    const pb = b[d].pins || {};
    const ka = Object.keys(pa).sort();
    const kb = Object.keys(pb).sort();
    if (ka.join("|") !== kb.join("|")) {
      pinDiffCount += 1;
      if (pinDiffs.length < 60) pinDiffs.push({ designator: d, kind: "pin_set", sch: ka, pcb: kb });
      continue;
    }
    for (const n of ka) {
      if ((pa[n] || "") !== (pb[n] || "")) {
        pinDiffCount += 1;
        if (pinDiffs.length < 60) {
          pinDiffs.push({ designator: d, kind: "net", pin: n, sch: pa[n] || "", pcb: pb[n] || "" });
        }
      }
    }
  }
  return { onlyInSchematic: onlyA, onlyInPcb: onlyB, pinDiffCount: pinDiffCount, pinDiffs: pinDiffs };
}

function parseTsv(text) {
  const lines = text.split(/\\r?\\n/).filter((l) => l.length > 0);
  if (!lines.length) return { header: [], rows: [] };
  const cell = (s) => {
    const t = s.trim();
    if (t.length >= 2 && t[0] === "\\"" && t[t.length - 1] === "\\"") return t.slice(1, -1);
    return t;
  };
  return {
    header: lines[0].split("\\t").map(cell),
    rows: lines.slice(1).map((l) => l.split("\\t").map(cell))
  };
}

function tsvStats(parsed) {
  const header = parsed.header;
  const rows = parsed.rows;
  const res = { header: header, dataRows: rows.length };
  const qi = header.indexOf("Quantity");
  if (qi >= 0) {
    let sum = 0;
    for (const r of rows) {
      const v = (r[qi] || "").trim();
      if (/^\\d+$/.test(v)) sum += parseInt(v, 10);
    }
    res.quantitySum = sum;
  }
  const si = header.indexOf("Supplier Part");
  const di = header.indexOf("Designator");
  if (si >= 0) {
    const miss = [];
    for (const r of rows) {
      if (!((r[si] || "").trim())) miss.push(di >= 0 ? (r[di] || "") : "");
    }
    res.rowsMissingLcsc = miss;
  }
  return res;
}

// ---------- 原理图侧：网表 + BOM ----------
let schTable = null;
let schematicReady = pages.length === 0;
for (let si = 0; si < pages.length; si++) {
  const p = pages[si];
  const hasMorePages = si + 1 < pages.length;
  const tabId = await eda.dmt_EditorControl.openDocument(p.uuid);
  const ready = tabId ? await eda.dmt_EditorControl.waitForDocumentReady(tabId) : false;
  if (ready !== true) { out.errors["sch_page_" + p.uuid] = "openDocument / waitForDocumentReady 未通过"; continue; }
  try {
    const wait = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 120000 });
    if (wait?.ok !== true || wait.timeout === true) {
      out.errors["sch_wait_" + p.uuid] = "一致性屏障未通过：" + JSON.stringify(wait);
      continue;
    }
  } catch (e) { out.errors["sch_wait_" + p.uuid] = err(e); continue; }
  schematicReady = true;
  try {
    const f = await eda.sch_ManufactureData.getNetlistFile("assertboard_sch_netlist", "JLCEDA");
    if (!f) { out.errors.schNetlist = "getNetlistFile 返回 undefined"; }
    else {
      const t = await readText(f);
      const cand = indexNetlist(t);
      if (hasMorePages && Object.keys(cand).length === 0) {
        continue;
      }
      schTable = cand;
      out.files.schNetlist = { name: f.name, size: f.size };
    }
  } catch (e) { out.errors.schNetlist = err(e); }
  out.usedPage = { uuid: p.uuid, name: p.name };
  try {
    const f = await eda.sch_ManufactureData.getBomFile("assertboard_sch_bom", "csv");
    if (!f) { out.errors.schBom = "getBomFile 返回 undefined"; }
    else {
      out.files.schBom = Object.assign({ name: f.name, size: f.size }, tsvStats(parseTsv(await readText(f))));
    }
  } catch (e) { out.errors.schBom = err(e); }
  break;
}

// ---------- PCB 侧：网表 + 板信息 + 导出文件 + 覆铜 / 图层 / 网络 ----------
let pcbTable = null;
if (!schematicReady) {
  out.errors.__probe__ = "原理图文档未同步，未读取生产数据";
  return out;
}
for (let pi = 0; pi < pcbs.length; pi++) {
  const b = pcbs[pi];
  const hasMorePcbs = pi + 1 < pcbs.length;
  const tabId = await eda.dmt_EditorControl.openDocument(b.uuid);
  const ready = tabId ? await eda.dmt_EditorControl.waitForDocumentReady(tabId) : false;
  if (ready !== true) { out.errors["pcb_" + b.uuid] = "openDocument / waitForDocumentReady 未通过"; continue; }
  try {
    const f = await eda.pcb_ManufactureData.getNetlistFile("assertboard_pcb_netlist", "JLCEDA");
    if (!f) { out.errors.pcbNetlist = "getNetlistFile 返回 undefined"; }
    else {
      const cand = indexNetlist(await readText(f));
      if (hasMorePcbs && Object.keys(cand).length === 0) {
        continue;
      }
      pcbTable = cand;
      out.files.pcbNetlist = { name: f.name, size: f.size };
    }
  } catch (e) { out.errors.pcbNetlist = err(e); }
  out.usedPcb = { uuid: b.uuid, name: b.name };
  try {
    const f = await eda.pcb_ManufactureData.getPcbInfoFile("assertboard_pcbinfo");
    if (!f) { out.errors.pcbInfo = "getPcbInfoFile 返回 undefined"; }
    else {
      out.board.pcbInfoText = await readText(f);
      out.files.pcbInfo = { name: f.name, size: f.size };
    }
  } catch (e) { out.errors.pcbInfo = err(e); }
  try {
    const f = await eda.pcb_ManufactureData.getGerberFile("assertboard_gerber");
    out.files.gerber = f ? { name: f.name, size: f.size } : null;
    if (!f) out.errors.gerber = "getGerberFile 返回 undefined";
  } catch (e) { out.errors.gerber = err(e); }
  try {
    const f = await eda.pcb_ManufactureData.getPickAndPlaceFile("assertboard_pnp", "csv", "mm");
    if (!f) { out.errors.pnp = "getPickAndPlaceFile 返回 undefined"; }
    else { out.files.pnp = Object.assign({ name: f.name, size: f.size }, tsvStats(parseTsv(await readText(f)))); }
  } catch (e) { out.errors.pnp = err(e); }
  try {
    const f = await eda.pcb_ManufactureData.getBomFile("assertboard_pcb_bom", "csv");
    if (!f) { out.errors.pcbBom = "getBomFile 返回 undefined"; }
    else { out.files.pcbBom = Object.assign({ name: f.name, size: f.size }, tsvStats(parseTsv(await readText(f)))); }
  } catch (e) { out.errors.pcbBom = err(e); }
  try {
    const pours = await eda.pcb_PrimitivePour.getAll();
    out.board.pours = (pours || []).map((p) => ({
      layer: p.layer, net: p.net || "", pourName: p.pourName || "", fill: p.pourFillMethod || ""
    }));
  } catch (e) { out.errors.pours = err(e); }
  try {
    const layers = await eda.pcb_Layer.getAllLayers();
    out.board.layers = (layers || []).map((l) => ({ id: l.id, name: l.name, type: l.type }));
  } catch (e) { out.errors.layers = err(e); }
  try { out.board.netNames = await eda.pcb_Net.getAllNetsName(); }
  catch (e) { out.errors.netNames = err(e); }
  try {
    const all = await eda.pcb_PrimitiveComponent.getAll();
    const arr = all || [];
    out.board.pcbComponentPrimitives = arr.length;
    const extra = {};
    for (const c of arr) {
      const des = c.designator || "";
      if (des && schTable && !(des in schTable)) {
        const op = c.otherProperty || {};
        extra[des] = {
          layer: c.layer,
          footprint: ((c.footprint || {}).name) || "",
          componentName: (((c.component || {}).uuid) || {}).name || "",
          pads: (c.pads || []).length,
          lcsc: op["Supplier Part"] || ""
        };
      }
    }
    out.board.pcbOnlyComponents = extra;
  } catch (e) { out.errors.pcbComponents = err(e); }
  break;
}

if (schTable) {
  out.sch = {
    summary: summarize(schTable),
    table: stripPins(schTable, detailPrefixes),
    detailPrefixes: detailPrefixes || []
  };
}
if (pcbTable) out.pcb = { summary: summarize(pcbTable) };
if (schTable && pcbTable) out.diff = diffTables(schTable, pcbTable);
return out;
"""


# --------------------------------------------------------------------------
# 结果模型
# --------------------------------------------------------------------------


def _clean_str(value: object) -> str:
    """安全转字符串并剔除孤立代理字符，保证归档 JSON 可 UTF-8 编码。"""
    try:
        text = value if isinstance(value, str) else str(value if value is not None else "")
    except Exception:
        text = ""
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


@dataclass
class RuntimeStep:
    """一次 CLI 调用的留证记录。"""

    name: str
    ok: bool
    detail: str = ""
    audit_file: str = ""

    def to_dict(self) -> dict:
        data = {"name": _clean_str(self.name), "ok": self.ok, "detail": _clean_str(self.detail)}
        if self.audit_file:
            data["audit_file"] = _clean_str(self.audit_file)
        return data


@dataclass
class RuntimeEvidence:
    """一次运行时取证的全部结果。

    `available=False` 时，除 `reason` 与 `steps` 外的字段都不可用，
    调用方**必须**降级为 UNVERIFIABLE，不得当作通过。
    """

    available: bool
    reason: str = ""
    source: str = ""  # fresh / archived / none
    cli: str = ""
    cli_version: str = ""
    session_id: str = ""
    project_dir: str = ""
    project_sha256: str = ""
    collected_at: str = ""
    env: dict = field(default_factory=dict)
    discovery: dict = field(default_factory=dict)  # {ready, attempts, pages, pcbs}
    sch: dict = field(default_factory=dict)  # {pages: [...]}
    pcb: dict = field(default_factory=dict)  # {pcbs: [...]}
    library: dict = field(default_factory=dict)  # {systemLib, devices, errors}
    # 生产数据与网表摘要（PROBE_PRODUCTION）：{sch, pcb, diff, files, board, errors}
    production: dict = field(default_factory=dict)
    # 外部工程：工程文件不随本仓库分发（无 LICENSE），只归档报告与哈希。
    external_project: bool = False
    upstream: dict = field(default_factory=dict)  # {repo, commit, path}
    project_files: dict = field(default_factory=dict)  # {相对路径: sha256}
    note: str = ""
    steps: list[RuntimeStep] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "reason": self.reason,
            "note": self.note,
            "source": self.source,
            "cli": self.cli,
            "cli_version": self.cli_version,
            "session_id": self.session_id,
            "project_dir": self.project_dir,
            "project_sha256": self.project_sha256,
            "project_files": self.project_files,
            "external_project": self.external_project,
            "upstream": self.upstream,
            "collected_at": self.collected_at,
            "env": self.env,
            "discovery": self.discovery,
            "sch": self.sch,
            "pcb": self.pcb,
            "library": self.library,
            "production": self.production,
            "steps": (
                [s.to_dict() for s in self.steps if isinstance(s, RuntimeStep)]
                if isinstance(self.steps, list)
                else []
            ),
        }

    def provenance(self) -> dict:
        """面向报告/门禁的运行时证据来源摘要（不含完整工程数据）。"""
        raw_steps = self.steps if isinstance(self.steps, list) else []
        steps = [s.to_dict() if isinstance(s, RuntimeStep) else {"name": "", "ok": False} for s in raw_steps]
        return {
            "available": self.available,
            "source": self.source or "none",
            "reason": self.reason,
            "note": self.note,
            "cli": self.cli,
            "cli_version": self.cli_version,
            "session_id": self.session_id,
            "project_dir": self.project_dir,
            "project_sha256": self.project_sha256,
            "collected_at": self.collected_at,
            "external_project": self.external_project,
            "upstream": dict(self.upstream) if isinstance(self.upstream, dict) else {},
            "project_files_sha256": dict(self.project_files) if isinstance(self.project_files, dict) else {},
            "steps_total": len(steps),
            "steps_failed": [s.get("name", "") for s in steps if s.get("ok") is not True],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "RuntimeEvidence":
        if not isinstance(d, dict):
            raise ValueError("RuntimeEvidence 顶层必须是对象")

        def _dict_field(key: str) -> dict:
            val = d.get(key)
            if val is None:
                return {}
            if not isinstance(val, dict):
                raise ValueError(f"{key} 必须是 JSON 对象，实际为 {type(val).__name__}")
            return dict(val)

        project_files = _dict_field("project_files")
        if not all(isinstance(k, str) and isinstance(v, str) for k, v in project_files.items()):
            raise ValueError("project_files 的键和哈希值都必须是字符串")

        raw_steps = d.get("steps")
        if raw_steps is None:
            raw_steps = []
        if not isinstance(raw_steps, list):
            raise ValueError("steps 必须是数组")
        steps: list[RuntimeStep] = []
        for item in raw_steps:
            if not isinstance(item, dict) or "name" not in item or "ok" not in item:
                raise ValueError("steps 条目必须是含 name 与 ok 的对象")
            if not isinstance(item["name"], str) or not isinstance(item["ok"], bool):
                raise ValueError("steps 条目的 name 必须是字符串、ok 必须是布尔值")
            for str_key in ("detail", "audit_file"):
                if str_key in item and item[str_key] is not None and not isinstance(item[str_key], str):
                    raise ValueError(f"steps.{str_key} 必须是字符串")
            steps.append(
                RuntimeStep(
                    name=item["name"],
                    ok=item["ok"],
                    detail=item.get("detail") or "",
                    audit_file=item.get("audit_file") or "",
                )
            )

        for str_key in (
            "reason",
            "note",
            "source",
            "cli",
            "cli_version",
            "session_id",
            "project_dir",
            "project_sha256",
            "collected_at",
        ):
            if str_key in d and d[str_key] is not None and not isinstance(d[str_key], str):
                raise ValueError(f"{str_key} 必须是字符串")

        return cls(
            available=d.get("available") is True,
            reason=d.get("reason") or "",
            note=d.get("note") or "",
            source=d.get("source") or "",
            cli=d.get("cli") or "",
            cli_version=d.get("cli_version") or "",
            session_id=d.get("session_id") or "",
            project_dir=d.get("project_dir") or "",
            project_sha256=d.get("project_sha256") or "",
            project_files=project_files,
            external_project=d.get("external_project") is True,
            upstream=_dict_field("upstream"),
            collected_at=d.get("collected_at") or "",
            env=_dict_field("env"),
            discovery=_dict_field("discovery"),
            sch=_dict_field("sch"),
            pcb=_dict_field("pcb"),
            library=_dict_field("library"),
            production=_dict_field("production"),
            steps=steps,
        )


def unavailable(reason: str, steps: list[RuntimeStep] | None = None) -> RuntimeEvidence:
    clean_steps = [s for s in steps if isinstance(s, RuntimeStep)] if isinstance(steps, list) else []
    return RuntimeEvidence(available=False, reason=_clean_str(reason), source="none", steps=clean_steps)


# --------------------------------------------------------------------------
# 工程文件清单哈希（用于判断归档证据是否仍对应当前工程）
# --------------------------------------------------------------------------


def _walk_project_files(project_dir: str):
    if not os.path.isdir(project_dir):
        raise FileNotFoundError(f"工程目录不存在或不是目录: {project_dir}")

    def _on_walk_error(exc: OSError) -> None:
        raise OSError(f"工程子目录不可遍历: {getattr(exc, 'filename', '') or project_dir}: {exc}") from exc

    for root, _dirs, files in os.walk(project_dir, onerror=_on_walk_error):
        for fn in files:
            if fn.lower().endswith(_PROJECT_SUFFIXES):
                yield os.path.join(root, fn)


def project_files_sha256(project_dir: str) -> dict[str, str]:
    """逐个工程源文件的 sha256（按相对路径排序）。

    外部工程（不随仓库分发）靠它做可复现核对：评审方按 `upstream.commit` 拉取工程后，
    可以逐文件比对，确认自己手上的工程与归档证据取证时是同一份。

    与 `project_manifest_sha256` 的关系：后者是这些条目的整体哈希，
    **算法保持不变**（已归档证据里的哈希不能因为重构而失效）。

    任何工程源文件或子目录读取失败都会直接抛出 OSError，绝不静默跳过
    （静默跳过会让清单漏文件，进而破坏采集前后与归档核对的一致性）。
    """
    out: dict[str, str] = {}
    for full in _walk_project_files(project_dir):
        rel = os.path.relpath(full, project_dir).replace("\\", "/")
        try:
            with open(full, "rb") as f:
                out[rel] = hashlib.sha256(f.read()).hexdigest()
        except OSError as exc:
            raise OSError(f"读取工程源文件失败 {rel}: {exc}") from exc
    return dict(sorted(out.items()))


def project_manifest_sha256(project_dir: str) -> str:
    """对工程源文件做清单哈希。

    只覆盖编辑器会同步的工程源文件（`.eprj3` / `.esch2` / `.epcb2` / `.epan2` / `.ecfg`），
    不含 `export/` 下的导出产物——导出物变化不影响运行时取证的有效性。
    对可读工程文件的哈希算法保持不变；读取失败抛出 OSError 而非跳过。
    """
    items: list[str] = []
    for full in _walk_project_files(project_dir):
        rel = os.path.relpath(full, project_dir).replace("\\", "/")
        try:
            with open(full, "rb") as f:
                digest = hashlib.sha256(f.read()).hexdigest()
        except OSError as exc:
            raise OSError(f"读取工程源文件失败 {rel}: {exc}") from exc
        items.append(f"{rel}:{digest}")
    items.sort()
    return hashlib.sha256("\n".join(items).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# CLI 调用
# --------------------------------------------------------------------------


def _write_text_atomic(path: str, text: str) -> None:
    """原子写入运行时留证/归档文件：失败时保留旧文件并清理临时文件。"""
    directory = os.path.dirname(os.path.abspath(path)) or "."
    os.makedirs(directory, exist_ok=True)
    existing_mode = None
    try:
        existing_mode = os.stat(path).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(prefix=f".{os.path.basename(path)}.", suffix=".tmp", dir=directory)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp_name, existing_mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _last_json(stdout: str | bytes | None) -> dict | None:
    """取 stdout 中最后一个完整 JSON 行（CLI 会混入 electron 噪声行或行首 BOM）。"""
    if isinstance(stdout, (bytes, bytearray)):
        stdout = bytes(stdout).decode("utf-8", errors="replace")
    elif not isinstance(stdout, str):
        return None
    for line in reversed(stdout.splitlines()):
        line = line.strip().lstrip("\ufeff").strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            payload = json.loads(line, object_pairs_hook=_unique_json_fields)
        except _DuplicateJsonKeyError:
            return None
        except (ValueError, RecursionError):
            continue
        if isinstance(payload, dict):
            return payload
    return None


def _run(cmd: list[str], timeout: float = CMD_TIMEOUT_SEC) -> tuple[dict | None, str]:
    """执行一条 CLI 命令，返回 (payload, 错误描述)。payload 为 None 表示未取得可解析结果。"""
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
        return None, f"非法 timeout 参数（须为有限正数秒）: {timeout!r}"
    if isinstance(timeout, int) and timeout.bit_length() > 1024:
        return None, "非法 timeout 参数（须为有限正数秒）: <overflow>"
    try:
        finite_timeout = math.isfinite(timeout)
    except OverflowError:
        finite_timeout = False
    if not finite_timeout or timeout <= 0:
        return None, f"非法 timeout 参数（须为有限正数秒）: {timeout!r}"
    label = " ".join(str(x) for x in cmd[:3])
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            encoding="utf-8",
            errors="replace",
        )
    except subprocess.TimeoutExpired as exc:
        msg = f"超时（>{timeout}s）: {label}"
        tail_raw = exc.stdout if exc.stdout is not None else exc.output
        if isinstance(tail_raw, bytes):
            tail_raw = tail_raw.decode("utf-8", errors="replace")
        if isinstance(tail_raw, str) and tail_raw.strip():
            tail = " ".join(tail_raw.split())[-200:]
            msg += f"；超时前输出末尾: {tail}"
        return None, msg
    except (OSError, UnicodeError) as exc:
        return None, f"无法执行 CLI: {type(exc).__name__}: {exc}"

    payload = _last_json(proc.stdout)
    if payload is None:
        out_raw = proc.stdout
        if isinstance(out_raw, (bytes, bytearray)):
            out_raw = bytes(out_raw).decode("utf-8", errors="replace")
        elif not isinstance(out_raw, str):
            out_raw = ""
        tail = out_raw.strip().splitlines()[-3:]
        return None, "输出不可解析（无 JSON 行）: " + " | ".join(tail)
    return payload, ""


_LAST_INVOKE_RAW: dict | None = None


class _AuditWriter:
    """将每一步 CLI 返回的原始 JSON 落盘留证（遵循 For AI 硬性约束）。"""

    def __init__(self, audit_dir: str | None, attempt: int = 1) -> None:
        self.audit_dir = audit_dir or ""
        self.attempt = attempt
        self._seq = 0

    def record(
        self,
        step_name: str,
        command: list[str],
        payload: dict | None,
        error: str = "",
        duration_ms: int = 0,
    ) -> str:
        if not self.audit_dir:
            return ""
        os.makedirs(self.audit_dir, exist_ok=True)
        self._seq += 1
        slug = re.sub(r"[^a-zA-Z0-9_-]+", "_", step_name).strip("_") or "step"
        prefix = f"attempt{self.attempt}-" if self.attempt > 1 else ""
        filename = f"{prefix}{self._seq:02d}-{slug}.json"
        record = {
            "seq": self._seq,
            "attempt": self.attempt,
            "step": step_name,
            "command": list(command),
            "ok": payload.get("ok") is True if isinstance(payload, dict) else False,
            "error": error,
            "duration_ms": duration_ms,
            "recorded_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "payload": payload,
        }
        full_path = os.path.join(self.audit_dir, filename)
        _write_text_atomic(full_path, json.dumps(record, ensure_ascii=False, indent=2) + "\n")
        return filename


def _invoke(
    session_id: str,
    code: str,
    workdir: str,
    name: str,
    timeout_ms: int = INVOKE_TIMEOUT_MS,
) -> tuple[dict | None, str]:
    """在会话内执行一段 JS，返回 (value, 错误描述)。

    `timeout_ms` 是交给 CLI 的 `--timeout`；外层 subprocess 超时再多留 30 秒，
    让 CLI 有机会自己返回 REQUEST_TIMEOUT（而不是被我们先杀掉，导致无法判断执行状态）。
    """
    global _LAST_INVOKE_RAW
    _LAST_INVOKE_RAW = None
    path = os.path.join(workdir, f"probe-{name}.js")
    _write_text_atomic(path, code)
    payload, err = _run(
        [
            cli_path(),
            "invoke",
            "--session",
            session_id,
            "--code-file",
            path,
            "--timeout",
            str(timeout_ms),
        ],
        timeout=int(timeout_ms / 1000) + 30,
    )
    _LAST_INVOKE_RAW = payload
    if payload is None:
        return None, err
    if payload.get("ok") is not True:
        raw_err = payload.get("error")
        if isinstance(raw_err, dict):
            code = _clean_str(raw_err.get("code", "")).strip()
            message = _clean_str(raw_err.get("message", "")).strip()
        else:
            code = ""
            message = _clean_str(raw_err).strip()
        detail = " ".join(part for part in (code, message) if part)
        return None, f"invoke 返回 ok=false: {detail}".rstrip(": ")
    value = payload.get("value")
    if not isinstance(value, dict):
        return None, f"invoke 返回值不是对象（{type(value).__name__}）"
    return value, ""


def _schematics_synced(pages: list[dict], evidence: dict) -> bool:
    """与运行时断言 `_sch_pages` 保持同一口径：ready/ok/timeout 必须是布尔 True/False。

    `pages` 容器不是列表时一律视为未同步（False），不能把畸形容器当空列表放行。
    """
    if not isinstance(evidence, dict):
        return False
    raw_pages = evidence.get("pages")
    if not isinstance(raw_pages, list):
        return False
    synced = set()
    for page in raw_pages:
        if not isinstance(page, dict):
            continue
        wait = page.get("wait")
        if (page.get("ready") is True and isinstance(wait, dict) and wait.get("ok") is True
                and wait.get("timeout") is False and "__error" not in wait):
            synced.add(page.get("uuid"))
    return all(page["uuid"] in synced for page in pages)


# --------------------------------------------------------------------------
# 采集
# --------------------------------------------------------------------------


def collect(
    project_dir: str,
    lcsc_ids: list[str] | None = None,
    keep_copy: bool = False,
    external_project: bool = False,
    upstream: dict | None = None,
    with_production: bool = True,
    detail_prefixes: list[str] | None = None,
    audit_dir: str | None = None,
) -> RuntimeEvidence:
    """Capture evidence, retrying once on an explicit bridge shutdown."""
    options = dict(lcsc_ids=lcsc_ids, keep_copy=keep_copy, external_project=external_project,
                   upstream=upstream, with_production=with_production, detail_prefixes=detail_prefixes,
                   audit_dir=audit_dir)
    first = _collect_once(project_dir, attempt=1, **options)
    if first.available or "SERVER_SHUTTING_DOWN" not in first.reason:
        return first

    retry = _collect_once(project_dir, attempt=2, **options)
    retry.steps = [*first.steps, RuntimeStep("retry_runtime", retry.available,
                                            "桥接服务退出后使用新的工程副本和会话重试一次"), *retry.steps]
    return retry


def _collect_once(
    project_dir: str,
    lcsc_ids: list[str] | None,
    keep_copy: bool,
    external_project: bool,
    upstream: dict | None,
    with_production: bool,
    detail_prefixes: list[str] | None,
    audit_dir: str | None = None,
    attempt: int = 1,
) -> RuntimeEvidence:
    """对工程副本执行一次完整的运行时取证。

    参数：
    - project_dir  含 `.eprj3` 的工程目录（**只读**，内部会先复制副本）
    - lcsc_ids     需要查询库属性的立创编号；None 表示从网表摘要里自动推导
    - keep_copy    True 时保留临时副本（调试用）
    - external_project  工程不随本仓库分发（无 LICENSE），归档里记录来源与逐文件哈希
    - upstream     外部工程来源 {repo, commit, path}
    - with_production  是否执行「生产数据与网表」探针
    - detail_prefixes  需要保留引脚级明细的位号前缀（如 ["LED"]）；
                       其余器件只留 BOM 级属性，避免把整份网表落进归档
    - audit_dir    每步 CLI 返回的原始 JSON 落盘目录（None 则不落盘）
    - attempt      第几次采集尝试（重试时为 2，避免覆盖首次留证文件）

    项目级屏障或会话失败返回 `available=False`，单通道失败保留其余证据与失败原因。
    """
    global _LAST_INVOKE_RAW
    steps: list[RuntimeStep] = []
    audit = _AuditWriter(audit_dir, attempt=attempt)

    def step(name: str, ok: bool, detail: str = "", audit_file: str = "") -> None:
        steps.append(RuntimeStep(name=name, ok=ok, detail=detail, audit_file=audit_file))

    def run_audited(step_name: str, cmd: list[str], timeout: int = CMD_TIMEOUT_SEC) -> tuple[dict | None, str, str]:
        t0 = time.monotonic()
        payload, err = _run(cmd, timeout=timeout)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        af = audit.record(step_name, cmd, payload, err, elapsed_ms)
        return payload, err, af

    def invoke_audited(
        step_name: str,
        session_id: str,
        code: str,
        workdir: str,
        name: str,
        timeout_ms: int = INVOKE_TIMEOUT_MS,
    ) -> tuple[dict | None, str, str]:
        global _LAST_INVOKE_RAW
        _LAST_INVOKE_RAW = None
        t0 = time.monotonic()
        if timeout_ms == INVOKE_TIMEOUT_MS:
            value, err = _invoke(session_id, code, workdir, name)
        else:
            value, err = _invoke(session_id, code, workdir, name, timeout_ms=timeout_ms)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        raw_payload = _LAST_INVOKE_RAW
        if raw_payload is None:
            raw_payload = (
                {"ok": True, "value": value}
                if value is not None
                else {"ok": False, "error": {"message": err}}
            )
        cmd = [cli_path(), "invoke", "--session", session_id, "--probe", name, "--timeout", str(timeout_ms)]
        af = audit.record(step_name, cmd, raw_payload, err, elapsed_ms)
        return value, err, af

    if not cli_available():
        return unavailable(f"{cli_path()} 不在 PATH 中，无法执行运行时取证", steps)

    if not os.path.isdir(project_dir):
        return unavailable(f"工程目录不存在: {project_dir}", steps)

    try:
        eprj = sorted(
            fn
            for fn in os.listdir(project_dir)
            if fn.lower().endswith(".eprj3")
            and os.path.isfile(os.path.join(project_dir, fn))
        )
    except OSError as exc:
        return unavailable(f"工程目录不可读: {project_dir}: {exc}", steps)
    if not eprj:
        return unavailable(f"工程目录下没有 .eprj3 文件: {project_dir}", steps)

    doctor, err, doctor_af = run_audited("doctor", [cli_path(), "doctor"], timeout=45)
    if doctor is None or doctor.get("ok") is not True:
        reason = err or str((doctor or {}).get("error") or "doctor 未返回 ok=true")
        step("doctor", False, reason, doctor_af)
        return unavailable(f"CLI 诊断失败：{reason}", steps)
    endpoint = doctor.get("value")
    if not isinstance(endpoint, dict):
        reason = "doctor 未返回端点状态对象"
        step("doctor", False, reason, doctor_af)
        return unavailable(reason, steps)
    if endpoint.get("connected") is True and endpoint.get("versionMatch") is False:
        reason = "已连接的编辑器与 CLI 版本不匹配"
        step("doctor", False, reason, doctor_af)
        return unavailable(reason, steps)
    step("doctor", True, f"connected={endpoint.get('connected')} / versionMatch={endpoint.get('versionMatch')}", doctor_af)

    try:
        manifest = project_manifest_sha256(project_dir)
    except OSError as exc:
        return unavailable(f"工程清单哈希计算失败（有源文件不可读）：{type(exc).__name__}: {exc}", steps)

    tmp_root = tempfile.mkdtemp(prefix="assertboard-runtime-")
    copy_dir = os.path.join(tmp_root, os.path.basename(os.path.abspath(project_dir)))
    session_id = ""
    ev = None
    try:
        try:
            shutil.copytree(project_dir, copy_dir)
        except (OSError, shutil.Error) as exc:
            step("copy", False, f"复制工程副本失败: {type(exc).__name__}: {exc}")
            return unavailable(f"复制工程副本失败：{type(exc).__name__}: {exc}", steps)
        try:
            copy_manifest = project_manifest_sha256(copy_dir)
        except OSError as exc:
            step("copy", False, f"副本清单哈希计算失败: {type(exc).__name__}: {exc}")
            return unavailable(f"副本清单哈希计算失败：{type(exc).__name__}: {exc}", steps)
        if copy_manifest != manifest:
            step("copy", False, "复制后哈希与输入工程不一致")
            return unavailable("复制时工程发生变化，请在保存稳定后重新取证", steps)
        step("copy", True, f"已复制工程副本到 {copy_dir}")

        payload, err, open_af = run_audited(
            "open",
            [cli_path(), "open", "--path", os.path.join(copy_dir, eprj[0]), "--headless", "true"],
        )
        if payload is None:
            step("open", False, err, open_af)
            return unavailable(f"打开工程副本失败：{err}", steps)
        if payload.get("ok") is not True:
            raw_open_err = payload.get("error")
            e = (
                raw_open_err
                if isinstance(raw_open_err, dict)
                else ({"message": _clean_str(raw_open_err)} if raw_open_err else {})
            )
            msg = f"{_clean_str(e.get('code', ''))} {_clean_str(e.get('message', ''))}".strip() or "open 未返回 ok=true"
            step("open", False, msg, open_af)
            return unavailable(f"打开工程副本失败：{msg}", steps)

        value = payload.get("value")
        if isinstance(value, dict):
            session_id = _clean_str(value.get("sessionId") or value.get("session") or "")
        elif isinstance(value, str):
            session_id = value
        if not session_id:
            step("open", False, f"未取得 sessionId（value={value!r}）", open_af)
            return unavailable("打开工程副本后未取得 sessionId", steps)
        step("open", True, f"sessionId={session_id}", open_af)

        try:
            project_files = project_files_sha256(project_dir)
        except OSError as exc:
            step("project_files_sha256", False, f"{type(exc).__name__}: {exc}")
            return unavailable(f"工程逐文件哈希计算失败（有源文件不可读）：{type(exc).__name__}: {exc}", steps)

        ev = RuntimeEvidence(
            available=True,
            source="fresh",
            cli=cli_path(),
            session_id=session_id,
            project_dir=os.path.abspath(project_dir),
            project_sha256=manifest,
            project_files=project_files,
            external_project=bool(external_project),
            upstream=dict(upstream) if isinstance(upstream, dict) else {},
            collected_at=datetime.datetime.now().isoformat(timespec="seconds"),
        )
        # 后续 step() 继续往同一个 list 追加，因此必须共享引用
        ev.steps = steps

        env_value, err, env_af = invoke_audited("probe_env", session_id, PROBE_ENV, tmp_root, "env")
        if env_value is None:
            step("probe_env", False, err, env_af)
            return unavailable(f"环境探针失败：{err}", steps)
        ev.env = env_value
        env_meta = env_value.get("env")
        ev.cli_version = _clean_str(env_meta.get("version") or "") if isinstance(env_meta, dict) else ""

        if env_value.get("ready") is not True:
            step("probe_env", False, f"工程树始终未就绪（重试 {env_value.get('attempts')} 次）", env_af)
            return unavailable(
                f"工程树未就绪：waitForReady 重试 {env_value.get('attempts')} 次仍为 false；"
                "不得在空工程树上继续取证",
                steps,
            )

        persist = env_value.get("persist")
        if not isinstance(persist, dict) or persist.get("ok") is not True:
            reason = f"waitForPersistReady 未确认工程已持久化：{json.dumps(persist, ensure_ascii=False)}"
            step("wait_persist", False, reason, env_af)
            ev.available = False
            ev.reason = reason
            return ev
        step("wait_persist", True, "waitForPersistReady 返回 ok=true", env_af)
        if env_value.get("schErr") or env_value.get("pcbErr"):
            reason = f"无法取得完整工程文档列表：{env_value.get('schErr') or env_value.get('pcbErr')}"
            step("probe_env", False, reason, env_af)
            ev.available = False
            ev.reason = reason
            return ev

        raw_schematics = env_value.get("schematics")
        raw_pcbs = env_value.get("pcbs")
        discovery_problem = ""
        if raw_schematics is not None and not isinstance(raw_schematics, list):
            discovery_problem = "工程图页列表格式异常（schematics 不是数组）"
        elif raw_pcbs is not None and not isinstance(raw_pcbs, list):
            discovery_problem = "工程 PCB 列表格式异常（pcbs 不是数组）"

        pages: list[dict] = []
        pcbs: list[dict] = []
        if not discovery_problem:
            for s in raw_schematics or []:
                if not isinstance(s, dict):
                    discovery_problem = "工程图页列表包含非对象条目，无法确认完整图页范围"
                    break
                s_pages = s.get("page")
                if s_pages is not None and not isinstance(s_pages, list):
                    discovery_problem = "原理图页明细 page 字段不是数组"
                    break
                page_bad = any(not isinstance(p, dict) for p in (s_pages or []))
                if page_bad:
                    discovery_problem = "原理图页明细包含非对象条目，无法确认完整图页范围"
                    break
                for p in s_pages or []:
                    if p.get("uuid"):
                        pages.append(
                            {"uuid": p["uuid"], "name": p.get("name", ""), "schematic": s.get("name", "")}
                        )
        if not discovery_problem:
            for b in raw_pcbs or []:
                if not isinstance(b, dict):
                    discovery_problem = "PCB 列表包含非对象条目，无法确认完整 PCB 范围"
                    break
                if b.get("uuid"):
                    pcbs.append({"uuid": b.get("uuid"), "name": b.get("name", "")})
        if discovery_problem:
            step("probe_env", False, discovery_problem, env_af)
            ev.available = False
            ev.reason = discovery_problem
            return ev
        ev.discovery = {
            "ready": True,
            "attempts": env_value.get("attempts"),
            "pages": pages,
            "pcbs": pcbs,
        }
        step(
            "probe_env",
            True,
            f"编辑器 {ev.cli_version}，工程树就绪（第 {env_value.get('attempts')} 次屏障），"
            f"图页 {len(pages)} / PCB {len(pcbs)}",
            env_af,
        )

        sch_code = PROBE_SCH.replace("__PAGES__", json.dumps(pages, ensure_ascii=False))
        sch_value, err, sch_af = invoke_audited("probe_sch", session_id, sch_code, tmp_root, "sch")
        if sch_value is None:
            step("probe_sch", False, err, sch_af)
            return unavailable(f"原理图探针失败：{err}", steps)
        ev.sch = sch_value
        sch_pages_list = sch_value.get("pages") if isinstance(sch_value.get("pages"), list) else []
        step("probe_sch", True, f"图页 {len(sch_pages_list)} 张", sch_af)
        sch_synced = _schematics_synced(pages, sch_value)
        if pages or not isinstance(sch_value.get("pages"), list):
            wait_detail = (
                "原理图一致性屏障已通过"
                if sch_synced
                else ("原理图探针 pages 字段缺失或不是数组" if not isinstance(sch_value.get("pages"), list)
                      else "至少一个原理图页未完成一致性等待")
            )
            step("wait_schematic", sch_synced, wait_detail, sch_af)

        pcb_code = (PROBE_PCB.replace("__PCBS__", json.dumps(pcbs, ensure_ascii=False))
                    .replace("__SCH_SYNCED__", json.dumps(sch_synced)))
        pcb_value, err, pcb_af = invoke_audited("probe_pcb", session_id, pcb_code, tmp_root, "pcb")
        if pcb_value is None:
            step("probe_pcb", False, err, pcb_af)
            return unavailable(f"PCB 探针失败：{err}", steps)
        ev.pcb = pcb_value
        pcb_list = pcb_value.get("pcbs") if isinstance(pcb_value.get("pcbs"), list) else []
        step("probe_pcb", isinstance(pcb_value.get("pcbs"), list), f"PCB {len(pcb_list)} 块", pcb_af)

        if with_production and not sch_synced:
            reason = "原理图文档未通过一致性屏障，未读取生产数据"
            step("probe_production", False, reason)
            ev.production = {"errors": {"__probe__": reason}}
        elif with_production:
            prefixes = [detail_prefixes] if isinstance(detail_prefixes, str) else list(detail_prefixes or [])
            prod_code = (
                PROBE_PRODUCTION.replace("__PAGES__", json.dumps(pages, ensure_ascii=False))
                .replace("__PCBS__", json.dumps(pcbs, ensure_ascii=False))
                .replace(
                    "__DETAIL_PREFIXES__",
                    json.dumps([str(x) for x in prefixes], ensure_ascii=False),
                )
            )
            prod_value, err, prod_af = invoke_audited(
                "probe_production",
                session_id,
                prod_code,
                tmp_root,
                "production",
                timeout_ms=PRODUCTION_TIMEOUT_MS,
            )
            if prod_value is None:
                # 生产数据探针失败不影响已取到的 ERC/DRC/叠层证据：只记失败。
                step("probe_production", False, err, prod_af)
                ev.production = {"errors": {"__probe__": err}}
            elif prod_value.get("errors") is not None and not isinstance(prod_value.get("errors"), dict):
                reason = f"生产探针 errors 字段格式异常（{type(prod_value.get('errors')).__name__}）"
                ev.production = {"errors": {"__probe__": reason}}
                step("probe_production", False, reason, prod_af)
            elif (prod_value.get("errors") or {}).get("__probe__"):
                ev.production = prod_value
                step("probe_production", False, str(prod_value["errors"]["__probe__"]), prod_af)
            else:
                ev.production = prod_value
                malformed_sections = [
                    k for k in ("sch", "pcb", "diff", "files", "board")
                    if prod_value.get(k) is not None and not isinstance(prod_value.get(k), dict)
                ]
                sch_node = prod_value.get("sch") if isinstance(prod_value.get("sch"), dict) else {}
                pcb_node = prod_value.get("pcb") if isinstance(prod_value.get("pcb"), dict) else {}
                for label, node in (("sch", sch_node), ("pcb", pcb_node)):
                    if node.get("summary") is not None and not isinstance(node.get("summary"), dict):
                        malformed_sections.append(f"{label}.summary")
                sch_sum = sch_node.get("summary") if isinstance(sch_node.get("summary"), dict) else {}
                pcb_sum = pcb_node.get("summary") if isinstance(pcb_node.get("summary"), dict) else {}
                diff = prod_value.get("diff") if isinstance(prod_value.get("diff"), dict) else {}
                only_pcb = diff.get("onlyInPcb") if isinstance(diff.get("onlyInPcb"), list) else []
                files_map = prod_value.get("files") if isinstance(prod_value.get("files"), dict) else {}
                detail = (
                    f"原理图器件 {sch_sum.get('components')} / PCB 器件 {pcb_sum.get('components')}；"
                    f"仅 PCB {len(only_pcb)} 个；"
                    f"引脚级差异 {diff.get('pinDiffCount')} 条；"
                    f"导出文件 {sorted(str(k) for k in files_map.keys())}"
                )
                if malformed_sections:
                    detail += f"；结构异常子项：{', '.join(malformed_sections)}"
                step("probe_production", not malformed_sections, detail, prod_af)

        ids = lcsc_ids
        if isinstance(ids, str):
            ids = [ids]
        if ids is None:
            # 未显式给编号时，从网表摘要里推导（外部工程没有 export/ 网表文件）
            prod_dict = ev.production if isinstance(ev.production, dict) else {}
            prod_sch = prod_dict.get("sch") if isinstance(prod_dict.get("sch"), dict) else {}
            prod_sch_sum = prod_sch.get("summary") if isinstance(prod_sch.get("summary"), dict) else {}
            raw_unique = prod_sch_sum.get("uniqueLcsc")
            ids = list(raw_unique) if isinstance(raw_unique, list) else []

        if ids:
            ids = sorted({str(i).strip() for i in ids if isinstance(i, str) and i.strip()}) or []
        if ids:
            code = PROBE_LIBRARY.replace("__IDS__", json.dumps(ids, ensure_ascii=False))
            lib_value, err, lib_af = invoke_audited("probe_library", session_id, code, tmp_root, "library")
            if lib_value is None:
                # 库查询失败不影响 ERC/DRC 证据：只把 library 留空并记录失败。
                step("probe_library", False, err, lib_af)
                ev.library = {"systemLib": None, "devices": {}, "errors": {"__probe__": err}}
            else:
                lib_devs = lib_value.get("devices")
                lib_errs = lib_value.get("errors")
                if (lib_devs is not None and not isinstance(lib_devs, dict)) or (
                    lib_errs is not None and not isinstance(lib_errs, dict)
                ):
                    reason = "器件库探针返回的 devices/errors 容器格式异常"
                    step("probe_library", False, reason, lib_af)
                    ev.library = {"systemLib": lib_value.get("systemLib"), "devices": {}, "errors": {"__probe__": reason}}
                else:
                    ev.library = lib_value
                    step(
                        "probe_library",
                        True,
                        f"查询 {len(ids)} 个编号，命中 {len(lib_devs) if isinstance(lib_devs, dict) else 0} 个",
                        lib_af,
                    )

        return ev
    finally:
        if session_id:
            payload, err, close_af = run_audited(
                "session_close",
                [cli_path(), "session", "close", "--session", session_id, "--destroy"],
                timeout=60,
            )
            if isinstance(payload, dict) and payload.get("ok") is True:
                steps.append(RuntimeStep("session_close", True, f"sessionId={session_id}", close_af))
            else:
                close_err = payload.get("error") if isinstance(payload, dict) else None
                reason = err or str(close_err or "session close 未返回 ok=true")
                step("session_close", False, reason, close_af)
                if ev is not None and ev.available:
                    ev.available = False
                    ev.reason = reason
        if keep_copy:
            steps.append(RuntimeStep("cleanup", True, f"保留副本 {tmp_root}"))
        else:
            shutil.rmtree(tmp_root, ignore_errors=True)
            steps.append(RuntimeStep("cleanup", True, "已删除临时副本"))


# --------------------------------------------------------------------------
# 归档读写
# --------------------------------------------------------------------------


def save_archived(ev: RuntimeEvidence, path: str) -> None:
    _write_text_atomic(path, json.dumps(ev.to_dict(), ensure_ascii=False, indent=2))


class _DuplicateJsonKeyError(ValueError):
    """JSON 对象中存在重复键（在 _last_json 中立即失败而非回退到前序行）。"""


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """拒绝归档证据 JSON 中的重复键，避免 {"available":false,"available":true} 覆盖失败状态。"""
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise _DuplicateJsonKeyError(f"JSON 存在重复字段: {key!r}")
        result[key] = value
    return result


def load_archived(path: str, project_dir: str) -> RuntimeEvidence:
    """读归档证据并校验它仍对应当前工程。

    工程文件清单哈希与归档不一致时返回 `available=False`：
    归档证据已过期，**不得**用于当前工程的判定。
    """
    if not isinstance(path, (str, os.PathLike)):
        return unavailable(f"归档证据路径无效：实际为 {type(path).__name__}")
    try:
        path_s = os.fspath(path)
    except TypeError as exc:
        return unavailable(f"归档证据路径对象无效：{exc}")
    if not isinstance(path_s, str) or not path_s.strip():
        return unavailable("归档证据路径必须是非空字符串")
    if not os.path.isfile(path_s):
        return unavailable(f"没有归档证据：{path_s}")
    try:
        with open(path_s, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        return unavailable(f"归档证据不可读：{type(exc).__name__}: {exc}")

    if not isinstance(data, dict):
        return unavailable("归档证据不可读：顶层必须是 JSON 对象")
    try:
        ev = RuntimeEvidence.from_dict(data)
    except (AttributeError, TypeError, ValueError, RecursionError) as exc:
        return unavailable(f"归档证据不可读：{type(exc).__name__}: {exc}")
    if not ev.available:
        return unavailable(f"归档证据本身标记为不可用：{ev.reason}")

    has_local_project = False
    proj_s = ""
    if project_dir is not None:
        if not isinstance(project_dir, (str, os.PathLike)):
            return unavailable(f"工程目录路径无效：实际为 {type(project_dir).__name__}")
        try:
            proj_raw = os.fspath(project_dir)
        except TypeError as exc:
            return unavailable(f"工程目录路径对象无效：{exc}")
        if not isinstance(proj_raw, str):
            return unavailable("工程目录路径必须是字符串")
        proj_s = proj_raw
    if proj_s and os.path.isdir(proj_s):
        try:
            has_local_project = any(
                fn.lower().endswith(".eprj3") and os.path.isfile(os.path.join(proj_s, fn))
                for fn in os.listdir(proj_s)
            )
        except OSError as exc:
            return unavailable(
                f"归档证据不可读：无法读取工程目录: {type(exc).__name__}: {exc}"
            )
    sha_hex = ev.project_sha256.strip().lower() if isinstance(ev.project_sha256, str) else ""
    valid_sha = (
        len(sha_hex) == 64 and all(c in "0123456789abcdef" for c in sha_hex)
        and sha_hex != hashlib.sha256(b"").hexdigest()
    )
    if not valid_sha:
        return unavailable("归档证据的 project_sha256 缺失或不是有效的工程清单哈希（64 位十六进制且非空清单）")

    if ev.external_project and not has_local_project:
        # 外部工程（无 LICENSE，不随仓库分发）：本地没有工程文件时无从校验哈希。
        # 这时归档证据仍然是「取证当时那份工程」的记录，可用于判定，
        # 但必须在 note 里写明「未校验工程一致性」并给出复现方式。
        ev.source = "archived"
        up = ev.upstream if isinstance(ev.upstream, dict) else {}
        where = f"{up.get('repo', '')}@{up.get('commit', '')}/{up.get('path', '')}".strip("@/")
        ev.note = (
            "外部工程：工程文件不随本仓库分发，本地未取到工程，"
            "因此跳过工程文件清单哈希核对；"
            f"复现取证请按 {where or 'upstream 记录'} 拉取工程后逐文件比对 project_files"
        )
        return ev

    if not has_local_project:
        return unavailable(
            "非外部工程归档在本地目录找不到 .eprj3 工程文件，拒绝免哈希核对放行"
        )

    try:
        current = project_manifest_sha256(proj_s)
    except OSError as exc:
        return unavailable(f"无法读取工程目录并计算清单哈希: {type(exc).__name__}: {exc}")
    if sha_hex != current.lower():
        return unavailable(
            "归档证据与当前工程不一致（工程文件清单哈希已变），"
            f"归档 {ev.project_sha256[:12]} / 当前 {current[:12]}；"
            "不得用过期证据判定，请重新采集"
        )
    ev.source = "archived"
    return ev


def obtain(
    project_dir: str,
    lcsc_ids: list[str] | None = None,
    archive_path: str = "",
    external_project: bool = False,
    upstream: dict | None = None,
    with_production: bool = True,
    detail_prefixes: list[str] | None = None,
) -> RuntimeEvidence:
    """按 `ASSERTBOARD_RUNTIME` 模式取得运行时证据。

    - `off`       一律不可用（用于纯文件解析回归）
    - `fresh`     必须现场采集；CLI 不可用即不可用
    - `archived`  默认。只读归档（校验工程哈希），不发起 CLI 调用
    - `auto`      先读归档，不可用时现场采集

    `external_project` / `upstream` / `with_production` / `detail_prefixes`
    只在需要现场采集时生效。
    """
    mode = runtime_mode()

    if mode == "off":
        return unavailable("ASSERTBOARD_RUNTIME=off：本次不执行运行时取证")

    if mode == "fresh":
        return collect(
            project_dir,
            lcsc_ids=lcsc_ids,
            external_project=external_project,
            upstream=upstream,
            with_production=with_production,
            detail_prefixes=detail_prefixes,
        )

    archived = load_archived(archive_path, project_dir) if archive_path else None
    if archived is not None and archived.available:
        return archived

    if mode == "archived":
        if archived is not None:
            # 原因已写在 reason 里：缺失 / 不可读 / 与当前工程哈希不一致
            return archived
        return unavailable(
            "没有归档运行时证据：请先执行 `assertboard runtime <case>` 采集，"
            "或设 ASSERTBOARD_RUNTIME=fresh 现场采集"
        )

    # auto：归档不可用时现场采集
    if cli_available():
        return collect(
            project_dir,
            lcsc_ids=lcsc_ids,
            external_project=external_project,
            upstream=upstream,
            with_production=with_production,
            detail_prefixes=detail_prefixes,
        )
    if archived is not None:
        return archived
    return unavailable("没有可用的运行时证据：归档不可用且 CLI 不可用")
