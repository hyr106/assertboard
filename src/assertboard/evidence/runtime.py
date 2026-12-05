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
- **等待屏障**：读 DRC / 网表这类依赖画布计算的接口前，必须
  `openDocument` → `waitForDocumentReady` → `waitForAllDocsConsistent`。
  屏障返回 `ok=false` 且 `timeout=false` 表示**接口不可用**（不是超时），
  此时不得当作通过，也不得当作「已等待」。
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

import hashlib
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field

CLI_NAME = "lceda-pro"
# 单条 CLI 命令的默认超时（秒）。open 首次拉起编辑器较慢，留足余量。
CMD_TIMEOUT_SEC = 180
# invoke 的 --timeout（毫秒），需与 CMD_TIMEOUT_SEC 匹配并略小
INVOKE_TIMEOUT_MS = 170_000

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
  try {
    rec.wait = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
  } catch (e) {
    rec.wait = { __error: err(e) };
  }
  if (rec.ready) {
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
const out = { pcbs: [], warnings: [], pcbCount: pcbs.length };
const err = (e) => String(e && e.message ? e.message : e);
for (const b of pcbs) {
  const rec = { uuid: b.uuid, name: b.name };
  const tabId = await eda.dmt_EditorControl.openDocument(b.uuid);
  rec.tabId = tabId || null;
  rec.ready = tabId ? await eda.dmt_EditorControl.waitForDocumentReady(tabId) : false;
  if (rec.ready) {
    try { rec.drcGate = await eda.pcb_Drc.check(true, false, false); }
    catch (e) { rec.drcGate = { __error: err(e) }; }
    try { rec.drcTree = await eda.pcb_Drc.check(true, false, true); }
    catch (e) { rec.drcTree = { __error: err(e) }; }
    try { rec.checkDetailed = await eda.pcb_Drc.checkDetailed({ includeGroups: true }); }
    catch (e) { rec.checkDetailed = { __error: err(e) }; }
    try { rec.copperLayerCount = await eda.pcb_Layer.getTheNumberOfCopperLayers(); }
    catch (e) { rec.copperLayerCount = { __error: err(e) }; }
    try { rec.stackup = await eda.pcb_Layer.getStackup(); }
    catch (e) { rec.stackup = { __error: err(e) }; }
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


# --------------------------------------------------------------------------
# 结果模型
# --------------------------------------------------------------------------


@dataclass
class RuntimeStep:
    """一次 CLI 调用的留证记录。"""

    name: str
    ok: bool
    detail: str = ""

    def to_dict(self) -> dict:
        return {"name": self.name, "ok": self.ok, "detail": self.detail}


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
    steps: list[RuntimeStep] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "available": self.available,
            "reason": self.reason,
            "source": self.source,
            "cli": self.cli,
            "cli_version": self.cli_version,
            "session_id": self.session_id,
            "project_dir": self.project_dir,
            "project_sha256": self.project_sha256,
            "collected_at": self.collected_at,
            "env": self.env,
            "discovery": self.discovery,
            "sch": self.sch,
            "pcb": self.pcb,
            "library": self.library,
            "steps": [s.to_dict() for s in self.steps],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "RuntimeEvidence":
        return cls(
            available=bool(d.get("available")),
            reason=str(d.get("reason", "")),
            source=str(d.get("source", "")),
            cli=str(d.get("cli", "")),
            cli_version=str(d.get("cli_version", "")),
            session_id=str(d.get("session_id", "")),
            project_dir=str(d.get("project_dir", "")),
            project_sha256=str(d.get("project_sha256", "")),
            collected_at=str(d.get("collected_at", "")),
            env=dict(d.get("env") or {}),
            discovery=dict(d.get("discovery") or {}),
            sch=dict(d.get("sch") or {}),
            pcb=dict(d.get("pcb") or {}),
            library=dict(d.get("library") or {}),
            steps=[RuntimeStep(**s) for s in (d.get("steps") or []) if isinstance(s, dict)],
        )


def unavailable(reason: str, steps: list[RuntimeStep] | None = None) -> RuntimeEvidence:
    return RuntimeEvidence(available=False, reason=reason, source="none", steps=steps or [])


# --------------------------------------------------------------------------
# 工程文件清单哈希（用于判断归档证据是否仍对应当前工程）
# --------------------------------------------------------------------------


def project_manifest_sha256(project_dir: str) -> str:
    """对工程源文件做清单哈希。

    只覆盖编辑器会同步的工程源文件（`.eprj3` / `.esch2` / `.epcb2` / `.epan2` / `.ecfg`），
    不含 `export/` 下的导出产物——导出物变化不影响运行时取证的有效性。
    """
    items: list[str] = []
    for root, _dirs, files in os.walk(project_dir):
        for fn in files:
            if not fn.lower().endswith(_PROJECT_SUFFIXES):
                continue
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, project_dir).replace("\\", "/")
            try:
                with open(full, "rb") as f:
                    digest = hashlib.sha256(f.read()).hexdigest()
            except OSError:
                continue
            items.append(f"{rel}:{digest}")
    items.sort()
    return hashlib.sha256("\n".join(items).encode("utf-8")).hexdigest()


# --------------------------------------------------------------------------
# CLI 调用
# --------------------------------------------------------------------------


def _last_json(stdout: str) -> dict | None:
    """取 stdout 中最后一个完整 JSON 行（CLI 会混入 electron 噪声行）。"""
    for line in reversed((stdout or "").splitlines()):
        line = line.strip()
        if not (line.startswith("{") and line.endswith("}")):
            continue
        try:
            payload = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(payload, dict):
            return payload
    return None


def _run(cmd: list[str], timeout: int = CMD_TIMEOUT_SEC) -> tuple[dict | None, str]:
    """执行一条 CLI 命令，返回 (payload, 错误描述)。payload 为 None 表示未取得可解析结果。"""
    try:
        proc = subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, encoding="utf-8"
        )
    except subprocess.TimeoutExpired:
        return None, f"超时（>{timeout}s）: {' '.join(cmd[:3])}"
    except OSError as exc:
        return None, f"无法执行 CLI: {type(exc).__name__}: {exc}"

    payload = _last_json(proc.stdout)
    if payload is None:
        tail = (proc.stdout or "").strip().splitlines()[-3:]
        return None, "输出不可解析（无 JSON 行）: " + " | ".join(tail)
    return payload, ""


def _invoke(session_id: str, code: str, workdir: str, name: str) -> tuple[dict | None, str]:
    """在会话内执行一段 JS，返回 (value, 错误描述)。"""
    path = os.path.join(workdir, f"probe-{name}.js")
    with open(path, "w", encoding="utf-8") as f:
        f.write(code)
    payload, err = _run(
        [
            cli_path(),
            "invoke",
            "--session",
            session_id,
            "--code-file",
            path,
            "--timeout",
            str(INVOKE_TIMEOUT_MS),
        ]
    )
    if payload is None:
        return None, err
    if not payload.get("ok"):
        e = payload.get("error") or {}
        return None, f"invoke 返回 ok=false: {e.get('code', '')} {e.get('message', '')}".strip()
    value = payload.get("value")
    if not isinstance(value, dict):
        return None, f"invoke 返回值不是对象（{type(value).__name__}）"
    return value, ""


# --------------------------------------------------------------------------
# 采集
# --------------------------------------------------------------------------


def collect(
    project_dir: str,
    lcsc_ids: list[str] | None = None,
    keep_copy: bool = False,
) -> RuntimeEvidence:
    """对工程副本执行一次完整的运行时取证。

    参数：
    - project_dir  含 `.eprj3` 的工程目录（**只读**，内部会先复制副本）
    - lcsc_ids     需要查询库属性的立创编号；None 表示跳过库查询
    - keep_copy    True 时保留临时副本（调试用）

    返回 `RuntimeEvidence`；任何一步失败都返回 `available=False` 并写明原因。
    """
    import datetime

    steps: list[RuntimeStep] = []

    def step(name: str, ok: bool, detail: str = "") -> None:
        steps.append(RuntimeStep(name=name, ok=ok, detail=detail))

    if not cli_available():
        return unavailable(f"{cli_path()} 不在 PATH 中，无法执行运行时取证", steps)

    if not os.path.isdir(project_dir):
        return unavailable(f"工程目录不存在: {project_dir}", steps)

    eprj = sorted(
        fn for fn in os.listdir(project_dir) if fn.lower().endswith(".eprj3")
    )
    if not eprj:
        return unavailable(f"工程目录下没有 .eprj3 文件: {project_dir}", steps)

    manifest = project_manifest_sha256(project_dir)

    tmp_root = tempfile.mkdtemp(prefix="assertboard-runtime-")
    copy_dir = os.path.join(tmp_root, os.path.basename(os.path.abspath(project_dir)))
    session_id = ""
    try:
        shutil.copytree(project_dir, copy_dir)
        step("copy", True, f"已复制工程副本到 {copy_dir}")

        payload, err = _run(
            [cli_path(), "open", "--path", os.path.join(copy_dir, eprj[0]), "--headless", "true"]
        )
        if payload is None:
            step("open", False, err)
            return unavailable(f"打开工程副本失败：{err}", steps)
        if not payload.get("ok"):
            e = payload.get("error") or {}
            msg = f"{e.get('code', '')} {e.get('message', '')}".strip()
            step("open", False, msg)
            return unavailable(f"打开工程副本失败：{msg}", steps)

        value = payload.get("value")
        if isinstance(value, dict):
            session_id = str(value.get("sessionId") or value.get("session") or "")
        elif isinstance(value, str):
            session_id = value
        if not session_id:
            step("open", False, f"未取得 sessionId（value={value!r}）")
            return unavailable("打开工程副本后未取得 sessionId", steps)
        step("open", True, f"sessionId={session_id}")

        ev = RuntimeEvidence(
            available=True,
            source="fresh",
            cli=cli_path(),
            session_id=session_id,
            project_dir=os.path.abspath(project_dir),
            project_sha256=manifest,
            collected_at=datetime.datetime.now().isoformat(timespec="seconds"),
        )
        # 后续 step() 继续往同一个 list 追加，因此必须共享引用
        ev.steps = steps

        env_value, err = _invoke(session_id, PROBE_ENV, tmp_root, "env")
        if env_value is None:
            step("probe_env", False, err)
            return unavailable(f"环境探针失败：{err}", steps)
        ev.env = env_value
        ev.cli_version = str((env_value.get("env") or {}).get("version") or "")

        if not env_value.get("ready"):
            step("probe_env", False, f"工程树始终未就绪（重试 {env_value.get('attempts')} 次）")
            return unavailable(
                f"工程树未就绪：waitForReady 重试 {env_value.get('attempts')} 次仍为 false；"
                "不得在空工程树上继续取证",
                steps,
            )

        pages: list[dict] = []
        for s in env_value.get("schematics") or []:
            if not isinstance(s, dict):
                continue
            for p in s.get("page") or []:
                if isinstance(p, dict) and p.get("uuid"):
                    pages.append(
                        {"uuid": p["uuid"], "name": p.get("name", ""), "schematic": s.get("name", "")}
                    )
        pcbs: list[dict] = [
            {"uuid": b.get("uuid"), "name": b.get("name", "")}
            for b in (env_value.get("pcbs") or [])
            if isinstance(b, dict) and b.get("uuid")
        ]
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
        )

        sch_code = PROBE_SCH.replace("__PAGES__", json.dumps(pages, ensure_ascii=False))
        sch_value, err = _invoke(session_id, sch_code, tmp_root, "sch")
        if sch_value is None:
            step("probe_sch", False, err)
            return unavailable(f"原理图探针失败：{err}", steps)
        ev.sch = sch_value
        step("probe_sch", True, f"图页 {len(sch_value.get('pages') or [])} 张")

        pcb_code = PROBE_PCB.replace("__PCBS__", json.dumps(pcbs, ensure_ascii=False))
        pcb_value, err = _invoke(session_id, pcb_code, tmp_root, "pcb")
        if pcb_value is None:
            step("probe_pcb", False, err)
            return unavailable(f"PCB 探针失败：{err}", steps)
        ev.pcb = pcb_value
        step("probe_pcb", True, f"PCB {len(pcb_value.get('pcbs') or [])} 块")

        if lcsc_ids:
            ids = sorted({str(i).strip() for i in lcsc_ids if str(i).strip()})
            code = PROBE_LIBRARY.replace("__IDS__", json.dumps(ids, ensure_ascii=False))
            lib_value, err = _invoke(session_id, code, tmp_root, "library")
            if lib_value is None:
                # 库查询失败不影响 ERC/DRC 证据：只把 library 留空并记录失败。
                step("probe_library", False, err)
                ev.library = {"systemLib": None, "devices": {}, "errors": {"__probe__": err}}
            else:
                ev.library = lib_value
                step(
                    "probe_library",
                    True,
                    f"查询 {len(ids)} 个编号，命中 {len(lib_value.get('devices') or {})} 个",
                )

        return ev
    finally:
        if session_id:
            payload, err = _run(
                [cli_path(), "session", "close", "--session", session_id, "--destroy"],
                timeout=60,
            )
            if payload is not None and payload.get("ok"):
                steps.append(RuntimeStep("session_close", True, f"sessionId={session_id}"))
            else:
                steps.append(
                    RuntimeStep("session_close", False, err or "session close 未返回 ok=true")
                )
        if keep_copy:
            steps.append(RuntimeStep("cleanup", True, f"保留副本 {tmp_root}"))
        else:
            shutil.rmtree(tmp_root, ignore_errors=True)
            steps.append(RuntimeStep("cleanup", True, "已删除临时副本"))


# --------------------------------------------------------------------------
# 归档读写
# --------------------------------------------------------------------------


def save_archived(ev: RuntimeEvidence, path: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(ev.to_dict(), f, ensure_ascii=False, indent=2)


def load_archived(path: str, project_dir: str) -> RuntimeEvidence:
    """读归档证据并校验它仍对应当前工程。

    工程文件清单哈希与归档不一致时返回 `available=False`：
    归档证据已过期，**不得**用于当前工程的判定。
    """
    if not os.path.exists(path):
        return unavailable(f"没有归档证据：{path}")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        return unavailable(f"归档证据不可读：{type(exc).__name__}: {exc}")

    ev = RuntimeEvidence.from_dict(data)
    if not ev.available:
        return unavailable(f"归档证据本身标记为不可用：{ev.reason}")

    current = project_manifest_sha256(project_dir)
    if ev.project_sha256 != current:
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
) -> RuntimeEvidence:
    """按 `ASSERTBOARD_RUNTIME` 模式取得运行时证据。

    - `off`       一律不可用（用于纯文件解析回归）
    - `fresh`     必须现场采集；CLI 不可用即不可用
    - `archived`  默认。只读归档（校验工程哈希），不发起 CLI 调用
    - `auto`      先读归档，不可用时现场采集
    """
    mode = runtime_mode()

    if mode == "off":
        return unavailable("ASSERTBOARD_RUNTIME=off：本次不执行运行时取证")

    if mode == "fresh":
        return collect(project_dir, lcsc_ids=lcsc_ids)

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
        return collect(project_dir, lcsc_ids=lcsc_ids)
    if archived is not None:
        return archived
    return unavailable("没有可用的运行时证据：归档不可用且 CLI 不可用")
