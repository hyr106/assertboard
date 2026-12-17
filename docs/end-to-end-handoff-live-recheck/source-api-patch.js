// AssertBoard Source API 修复脚本（须经人工确认后仅在工程副本执行）
const patches = [
  {
    "assertion_id": "RC-2",
    "designator": "R1",
    "field": "Value",
    "from_value": "",
    "to_value": "10k"
  },
  {
    "assertion_id": "RC-3",
    "designator": "C1",
    "field": "Value",
    "from_value": "",
    "to_value": "100nF"
  }
];
const out = {
  ready: false,
  attempts: 0,
  persistBefore: null,
  modified: [],
  verified: [],
  missing: [],
  savedPages: [],
  consistentAfter: null,
  persistAfter: null,
  netlistText: null,
  errors: []
};
const err = (e) => String(e && e.message ? e.message : e);

for (let i = 0; i < 40; i++) {
  out.attempts = i + 1;
  try { out.ready = await eda.dmt_Project.waitForReady(); }
  catch (e) { out.ready = false; out.errors.push("waitForReady: " + err(e)); }
  if (out.ready) break;
  await new Promise((r) => setTimeout(r, 500));
}
if (!out.ready) return out;

const project = await eda.dmt_Project.getCurrentProjectInfo();
if (!project?.uuid) {
  out.errors.push("未取得当前工程 UUID");
  return out;
}
out.persistBefore = await eda.sch_SourceDocument.waitForPersistReady({
  projectId: project.uuid,
  timeoutMs: 60000
});
if (out.persistBefore?.ok !== true) {
  out.errors.push("写回前 waitForPersistReady 未通过");
  return out;
}

const schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
const pages = [];
for (const s of schematics || []) {
  for (const p of (s && s.page) || []) {
    if (p && p.uuid) pages.push({ uuid: p.uuid, name: p.name || "" });
  }
}

const pending = new Map();
for (const item of patches) {
  if (!pending.has(item.designator)) pending.set(item.designator, []);
  pending.get(item.designator).push(item);
}
const doneIds = new Set();

for (const page of pages) {
  const tabId = await eda.dmt_EditorControl.openDocument(page.uuid);
  const docReady = tabId ? await eda.dmt_EditorControl.waitForDocumentReady(tabId) : false;
  if (docReady !== true) {
    out.errors.push("图页未就绪: " + page.name);
    continue;
  }
  const syncBefore = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
  if (syncBefore?.ok !== true || syncBefore.timeout === true) {
    out.errors.push("修改前一致性屏障未通过: " + page.name);
    continue;
  }

  const comps = (await eda.sch_PrimitiveComponent.getAll()) || [];
  let pageTouched = false;
  for (const comp of comps) {
    const des = typeof comp.getState_Designator === "function" ? comp.getState_Designator() : "";
    if (!des || !pending.has(des)) continue;
    const compId = comp.getState_PrimitiveId();
    const curProps = Object.assign({}, comp.getState_OtherProperty() || {});
    const modOpts = { otherProperty: curProps };
    const items = pending.get(des);
    for (const item of items) {
      curProps[item.field] = item.to_value;
      if (item.field === "Supplier Part") {
        modOpts.supplierId = item.to_value;
      }
    }
    await eda.sch_PrimitiveComponent.modify(compId, modOpts);
    const refreshed = await eda.sch_PrimitiveComponent.get(compId);
    const afterProps = (refreshed && typeof refreshed.getState_OtherProperty === "function")
      ? (refreshed.getState_OtherProperty() || {})
      : {};
    pageTouched = true;
    for (const item of items) {
      const actual = String(afterProps[item.field] ?? "");
      out.modified.push({
        assertion_id: item.assertion_id,
        designator: des,
        primitiveId: compId,
        page: page.name,
        field: item.field,
        to_value: item.to_value
      });
      if (actual === item.to_value) {
        out.verified.push(item.assertion_id);
        doneIds.add(item.assertion_id);
      } else {
        out.errors.push(
          `回读不匹配: ${des}.${item.field} 期望 ${item.to_value} 实际 ${actual}`
        );
      }
    }
  }

  if (pageTouched) {
    const saved = await eda.sch_Document.save();
    out.savedPages.push({ page: page.name, uuid: page.uuid, saved: Boolean(saved) });
    if (!saved) out.errors.push("保存图页返回 false: " + page.name);
  }
}

for (const item of patches) {
  if (!doneIds.has(item.assertion_id)) {
    out.missing.push(item.assertion_id);
  }
}

out.consistentAfter = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
out.persistAfter = await eda.sch_SourceDocument.waitForPersistReady({
  projectId: project.uuid,
  timeoutMs: 60000
});

try {
  const f = await eda.sch_ManufactureData.getNetlistFile("assertboard_repaired_netlist", "JLCEDA");
  if (f) {
    const buf = await f.arrayBuffer();
    out.netlistText = new TextDecoder("utf-8").decode(new Uint8Array(buf));
  }
} catch (e) {
  out.errors.push("导出修复后网表失败: " + err(e));
}

return out;
