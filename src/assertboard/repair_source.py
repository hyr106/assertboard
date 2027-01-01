"""经人工确认的 Source API 修复写回门禁与副本回归。

设计纪律（严格对齐 For AI 约束与独立验收定位）：
1. **绝不未经人工确认写回**：缺少 `--confirm-proposal <ID>` 或 `--confirmed-by <确认人>` 时
   立即拒绝，返回退出码 2。
2. **绝不自动写回非机械提案**：只允许 `mechanical` 级提案（单字段确定性替换）；
   任何 `needs_decision` / `needs_design` 提案一律拒绝。
3. **源工程严格只读**：所有写回、格式校验与回归验证均在独立副本目录执行，
   执行前后校验源工程清单哈希不变。
4. **官方 Source API 与等待屏障**：生成的编辑器脚本严格调用官方
   `eda.sch_PrimitiveComponent.modify(...)` → `get(...)` 回读校验 →
   `eda.sch_Document.save()` → `waitForAllDocsConsistent()` →
   `waitForPersistReady()`，不用固定 sleep 替代屏障，每步 CLI 原始 JSON 落盘留证。
5. **回归阻断**：副本上重跑完整断言集，一旦出现新增违反或新增求值错误即判回归未通过
   （退出码 3），不得写回主工程。
6. **不暴露给 MCP**：此模块仅由人工通过 CLI 触发，绝不暴露给宿主 Agent 自动调用。
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from typing import Any, Callable

from .assertion import Report
from .engine import run_case
from .evidence import runtime as rt
from .evidence.format_check import validate_project
from .repair import (
    LEVEL_MECHANICAL,
    Proposal,
    RepairError,
    _netlist_path,
    _refresh_runtime_evidence,
    apply_to_copy,
    build_proposals,
    compare_reports,
)


class ConfirmationGateError(ValueError):
    """人工确认门禁拒绝执行（缺少确认人、缺少提案 ID、或尝试写回非机械提案）。"""


def _rs_text(value: Any) -> str:
    """安全字符串：None 归空串、超大整数/坏 __str__ 不抛错、孤立代理替换为 '?'。"""
    if value is None:
        return ""
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


def validate_confirmed_proposals(
    proposals: list[Proposal],
    confirm_ids: list[str] | None,
    confirmed_by: str | None,
) -> list[Proposal]:
    """校验人工确认凭据与提案级别，返回允许执行的 mechanical 提案列表。"""
    approver = _rs_text(confirmed_by).strip() if isinstance(confirmed_by, str) else ""
    if not approver:
        raise ConfirmationGateError(
            "写回前必须人工确认：请通过 --confirmed-by <确认人> 明确记录确认人"
        )

    if confirm_ids is None:
        confirm_ids = []
    elif isinstance(confirm_ids, str):
        confirm_ids = [confirm_ids]
    elif not isinstance(confirm_ids, (list, tuple)):
        raise ConfirmationGateError(
            "确认提案 ID 参数必须是字符串或字符串列表（不接受 dict/set 等其它类型）"
        )
    wanted: list[str] = []
    for item in confirm_ids:
        if not isinstance(item, str):
            continue
        text = item.strip()
        if text:
            wanted.append(text)
    if not wanted:
        raise ConfirmationGateError(
            "写回前必须人工确认：请通过 --confirm-proposal <断言ID> 显式指定要应用的提案"
        )

    if not isinstance(proposals, (list, tuple)):
        raise ConfirmationGateError("提案列表必须是 Proposal 列表")
    by_id: dict[str, list[Proposal]] = {}
    for p in proposals:
        if not isinstance(p, Proposal):
            raise ConfirmationGateError(f"提案列表含非 Proposal 条目（{type(p).__name__}），拒绝执行")
        by_id.setdefault(_rs_text(p.assertion_id), []).append(p)

    selected: list[Proposal] = []
    seen: set[str] = set()
    for pid in wanted:
        if pid in seen:
            continue
        seen.add(pid)
        matches = by_id.get(pid)
        if not matches:
            raise ConfirmationGateError(
                f"确认的提案 ID 不存在于本次违反提案中：{_rs_text(pid)}"
                f"（可选：{_rs_text(sorted(by_id))}）"
            )
        for p in matches:
            if p.level != LEVEL_MECHANICAL:
                raise ConfirmationGateError(
                    f"提案 {p.assertion_id} 级别为 {p.level}（非 {LEVEL_MECHANICAL}），"
                    "不得经 Source API 自动写回，必须由人工在编辑器中决策/设计"
                )
            if not (
                isinstance(p.designator, str)
                and p.designator.strip()
                and isinstance(p.field_name, str)
                and p.field_name
                and isinstance(p.to_value, str)
                and p.to_value
            ):
                raise ConfirmationGateError(
                    f"提案 {p.assertion_id} 缺少确定的目标器件/字段/目标值（须为非空字符串），拒绝写回"
                )
            if p.designator != p.designator.strip() or any(
                ord(ch) < 32 or ord(ch) == 127 for ch in p.designator
            ):
                raise ConfirmationGateError(
                    f"提案 {p.assertion_id} 的目标器件位号含首尾空白或控制字符，拒绝写回"
                )
            if p.field_name != p.field_name.strip() or any(
                ord(ch) < 32 or ord(ch) == 127 for ch in p.field_name
            ):
                raise ConfirmationGateError(
                    f"提案 {p.assertion_id} 的字段名含首尾空白或控制字符，拒绝写回"
                )
            if p.field_name in ("__proto__", "prototype", "constructor"):
                raise ConfirmationGateError(
                    f"提案 {p.assertion_id} 的字段名为 JavaScript 原型危险键（{p.field_name}），拒绝写回"
                )
            for _field_val in (p.assertion_id, p.designator, p.field_name, p.to_value):
                try:
                    _field_val.encode("utf-8")
                except UnicodeEncodeError as exc:
                    raise ConfirmationGateError(
                        f"提案 {_rs_text(pid)} 的标识/目标字段含孤立代理字符，拒绝写回"
                    ) from exc
            selected.append(p)

    return selected


def build_source_api_patch_script(proposals: list[Proposal]) -> str:
    """生成符合官方 JLCEDA Pro API 规范的原理图属性修复脚本。

    只使用经 `lceda-pro doc api` 核验的官方接口：
    - `eda.dmt_Project.waitForReady`
    - `eda.sch_SourceDocument.waitForPersistReady`
    - `eda.dmt_Schematic.getAllSchematicsInfo`
    - `eda.dmt_EditorControl.openDocument` / `waitForDocumentReady`
    - `eda.sch_Document.waitForAllDocsConsistent`
    - `eda.sch_PrimitiveComponent.getAll` / `modify` / `get`
    - `eda.sch_Document.save`
    - `eda.sch_ManufactureData.getNetlistFile`
    """
    plist = proposals if isinstance(proposals, (list, tuple)) else []
    patches = [
        {
            "assertion_id": _rs_text(getattr(p, "assertion_id", "")),
            "designator": _rs_text(getattr(p, "designator", "")),
            "field": _rs_text(getattr(p, "field_name", "")),
            "from_value": _rs_text(getattr(p, "from_value", "")),
            "to_value": _rs_text(getattr(p, "to_value", "")),
        }
        for p in plist
    ]
    patches_json = json.dumps(patches, ensure_ascii=False, indent=2, default=str)

    return f"""// AssertBoard Source API 修复脚本（须经人工确认后仅在工程副本执行）
const patches = {patches_json};
const out = {{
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
}};
const err = (e) => String(e && e.message ? e.message : e);

for (let i = 0; i < 40; i++) {{
  out.attempts = i + 1;
  try {{ out.ready = await eda.dmt_Project.waitForReady(); }}
  catch (e) {{ out.ready = false; out.errors.push("waitForReady: " + err(e)); }}
  if (out.ready) break;
  await new Promise((r) => setTimeout(r, 500));
}}
if (!out.ready) return out;

const project = await eda.dmt_Project.getCurrentProjectInfo();
if (!project?.uuid) {{
  out.errors.push("未取得当前工程 UUID");
  return out;
}}
out.persistBefore = await eda.sch_SourceDocument.waitForPersistReady({{
  projectId: project.uuid,
  timeoutMs: 60000
}});
if (out.persistBefore?.ok !== true) {{
  out.errors.push("写回前 waitForPersistReady 未通过");
  return out;
}}

const schematics = await eda.dmt_Schematic.getAllSchematicsInfo();
const pages = [];
for (const s of schematics || []) {{
  for (const p of (s && s.page) || []) {{
    if (p && p.uuid) pages.push({{ uuid: p.uuid, name: p.name || "" }});
  }}
}}

const pending = new Map();
for (const item of patches) {{
  if (!pending.has(item.designator)) pending.set(item.designator, []);
  pending.get(item.designator).push(item);
}}
const doneIds = new Set();
const doneRefs = new Set();

for (const page of pages) {{
  const tabId = await eda.dmt_EditorControl.openDocument(page.uuid);
  const docReady = tabId ? await eda.dmt_EditorControl.waitForDocumentReady(tabId) : false;
  if (docReady !== true) {{
    out.errors.push("图页未就绪: " + page.name);
    continue;
  }}
  const syncBefore = await eda.sch_Document.waitForAllDocsConsistent({{ timeoutMs: 60000 }});
  if (syncBefore?.ok !== true || syncBefore.timeout === true) {{
    out.errors.push("修改前一致性屏障未通过: " + page.name);
    continue;
  }}

  const comps = (await eda.sch_PrimitiveComponent.getAll()) || [];
  let pageTouched = false;
  for (const comp of comps) {{
    const des = typeof comp.getState_Designator === "function" ? comp.getState_Designator() : "";
    if (!des || !pending.has(des)) continue;
    const compId = comp.getState_PrimitiveId();
    const curProps = Object.assign({{}}, comp.getState_OtherProperty() || {{}});
    const modOpts = {{ otherProperty: curProps }};
    const items = pending.get(des);
    for (const item of items) {{
      curProps[item.field] = item.to_value;
      if (item.field === "Supplier Part") {{
        modOpts.supplierId = item.to_value;
      }}
    }}
    await eda.sch_PrimitiveComponent.modify(compId, modOpts);
    const refreshed = await eda.sch_PrimitiveComponent.get(compId);
    const afterProps = (refreshed && typeof refreshed.getState_OtherProperty === "function")
      ? (refreshed.getState_OtherProperty() || {{}})
      : {{}};
    pageTouched = true;
    for (const item of items) {{
      const actual = String(afterProps[item.field] ?? "");
      out.modified.push({{
        assertion_id: item.assertion_id,
        designator: des,
        primitiveId: compId,
        page: page.name,
        field: item.field,
        to_value: item.to_value
      }});
      if (actual === item.to_value) {{
        out.verified.push(item.assertion_id);
        doneIds.add(item.assertion_id);
        doneRefs.add(item);
      }} else {{
        out.errors.push(
          `回读不匹配: ${{des}}.${{item.field}} 期望 ${{item.to_value}} 实际 ${{actual}}`
        );
      }}
    }}
  }}

  if (pageTouched) {{
    const saved = await eda.sch_Document.save();
    out.savedPages.push({{ page: page.name, uuid: page.uuid, saved: Boolean(saved) }});
    if (!saved) out.errors.push("保存图页返回 false: " + page.name);
  }}
}}

for (const item of patches) {{
  if (!doneRefs.has(item) && !out.missing.includes(item.assertion_id)) {{
    out.missing.push(item.assertion_id);
  }}
}}

out.consistentAfter = await eda.sch_Document.waitForAllDocsConsistent({{ timeoutMs: 60000 }});
out.persistAfter = await eda.sch_SourceDocument.waitForPersistReady({{
  projectId: project.uuid,
  timeoutMs: 60000
}});

try {{
  const f = await eda.sch_ManufactureData.getNetlistFile("assertboard_repaired_netlist", "JLCEDA");
  if (f) {{
    const buf = await f.arrayBuffer();
    out.netlistText = new TextDecoder("utf-8").decode(new Uint8Array(buf));
  }}
}} catch (e) {{
  out.errors.push("导出修复后网表失败: " + err(e));
}}

return out;
"""


def _case_fingerprint(case_dir: str) -> str:
    """对案例目录所有文件计算整体哈希，用于证明源案例严格只读。"""
    h = hashlib.sha256()
    for root, _dirs, files in os.walk(case_dir):
        _dirs.sort()
        for fn in sorted(files):
            full = os.path.join(root, fn)
            rel = os.path.relpath(full, case_dir).replace("\\", "/")
            h.update(rel.encode("utf-8", errors="surrogatepass"))
            with open(full, "rb") as f:
                while True:
                    chunk = f.read(1024 * 1024)
                    if not chunk:
                        break
                    h.update(chunk)
    return h.hexdigest()


def _find_eprj(case_dir: Path) -> Path | None:
    hits = sorted(p for p in case_dir.iterdir() if p.is_file() and p.suffix.lower() == ".eprj3")
    if hits:
        return hits[0]
    sub = case_dir / "project"
    if sub.is_dir():
        hits = sorted(p for p in sub.iterdir() if p.is_file() and p.suffix.lower() == ".eprj3")
        if hits:
            return hits[0]
    return None


def _execute_live_source_patch(
    copy_dir: Path,
    script_path: Path,
    steps_dir: Path,
    runner: Callable[..., tuple[dict | None, str]],
) -> tuple[bool, str, dict[str, Any]]:
    """通过 lceda-pro CLI 在副本上执行 Source API 脚本，每步原始 JSON 落盘留证。"""
    try:
        eprj = _find_eprj(copy_dir)
    except OSError as exc:
        return False, f"副本目录不可读，无法定位 .eprj3：{copy_dir}: {exc}", {}
    if eprj is None:
        return False, f"副本目录缺少 .eprj3 工程文件：{copy_dir}", {}

    audit = rt._AuditWriter(str(steps_dir), attempt=1)
    cli = rt.cli_path()

    def run_step(step_name: str, cmd: list[str], timeout: int = rt.CMD_TIMEOUT_SEC) -> tuple[dict | None, str]:
        t0 = time.monotonic()
        payload, err = runner(cmd, timeout=timeout)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        audit.record(step_name, cmd, payload, err, elapsed_ms)
        return payload, err

    doctor, err = run_step("doctor", [cli, "doctor"], timeout=45)
    doctor_payload = doctor if isinstance(doctor, dict) else {}
    if doctor_payload.get("ok") is not True:
        return False, f"doctor 失败：{err or doctor_payload.get('error')}", {}

    opened, err = run_step(
        "open",
        [cli, "open", "--path", str(eprj), "--headless", "true"],
    )
    opened_payload = opened if isinstance(opened, dict) else {}
    if opened_payload.get("ok") is not True:
        return False, f"open 副本失败：{err or opened_payload.get('error')}", {}

    val = opened_payload.get("value")
    raw_sid = (val.get("sessionId") or val.get("session")) if isinstance(val, dict) else val
    session_id = raw_sid.strip() if isinstance(raw_sid, str) else ""
    if not session_id:
        return False, "open 未返回 sessionId", {}

    invoke_value: dict[str, Any] = {}
    ok = False
    reason = ""
    try:
        invoked, err = run_step(
            "invoke_source_patch",
            [
                cli,
                "invoke",
                "--session",
                session_id,
                "--code-file",
                str(script_path),
                "--timeout",
                str(rt.INVOKE_TIMEOUT_MS),
            ],
            timeout=int(rt.INVOKE_TIMEOUT_MS / 1000) + 30,
        )
        if not isinstance(invoked, dict):
            reason = "invoke 返回值不是对象"
        elif invoked.get("ok") is not True:
            reason = f"invoke 执行失败：{err or invoked.get('error')}"
        elif not isinstance(invoked.get("value"), dict):
            reason = "invoke 返回值不是对象"
        else:
            invoke_value = invoked["value"]
            raw_errs = invoke_value.get("errors")
            errs = (
                raw_errs
                if isinstance(raw_errs, list)
                else ([raw_errs] if raw_errs else [])
            )
            raw_missing = invoke_value.get("missing")
            missing = (
                raw_missing
                if isinstance(raw_missing, list)
                else ([raw_missing] if raw_missing else [])
            )
            consistent = invoke_value.get("consistentAfter")
            persist = invoke_value.get("persistAfter")
            consistent_ok = isinstance(consistent, dict) and consistent.get("ok") is True
            persist_ok = isinstance(persist, dict) and persist.get("ok") is True
            if not invoke_value.get("ready"):
                reason = "waitForReady 未就绪，未执行写回"
            elif errs:
                reason = "Source API 写回报错：" + "；".join(_rs_text(x) for x in errs[:20])
            elif missing:
                reason = (
                    "部分确认提案未能在原理图中定位并回读确认："
                    + "、".join(_rs_text(x) for x in missing[:20])
                    + (f" …（共 {len(missing)} 项）" if len(missing) > 20 else "")
                )
            elif not consistent_ok or not persist_ok:
                reason = "写回后等待屏障未通过（waitForAllDocsConsistent / waitForPersistReady）"
            else:
                ok = True
                netlist_text = invoke_value.get("netlistText")
                if not (isinstance(netlist_text, str) and netlist_text.strip()):
                    ok = False
                    reason = "Source API 写回完成但未导出有效修复后网表（netlistText 为空），拒绝基于旧网表做回归"
                else:
                    try:
                        copy_root = Path(copy_dir).resolve()
                        nl_path = Path(_netlist_path(str(copy_dir))).resolve()
                        if not nl_path.is_relative_to(copy_root):
                            ok = False
                            reason = f"修复后网表路径逃逸副本目录，拒绝写入: {nl_path}"
                        else:
                            _write_text_atomic(nl_path, netlist_text)
                    except (RuntimeError, OSError, ValueError, TypeError) as exc:
                        ok = False
                        reason = f"修复后网表写入副本失败: {type(exc).__name__}: {_rs_text(exc)}"
    finally:
        closed, cerr = run_step(
            "session_close",
            [cli, "session", "close", "--session", session_id, "--destroy"],
            timeout=60,
        )
        closed_payload = closed if isinstance(closed, dict) else {}
        if closed_payload.get("ok") is not True:
            ok = False
            close_msg = f"session close 失败：{cerr or closed_payload.get('error')}"
            reason = f"{reason}；{close_msg}" if reason else close_msg

    return ok, _rs_text(reason), invoke_value


def _write_text_atomic(path: Path, text: str) -> None:
    """原子写入修复脚本/确认审计等留证文件，失败不破坏既有文件。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_mode = None
    try:
        existing_mode = os.stat(path).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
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


def _coerce_path(value: object, label: str) -> str:
    if not isinstance(value, (str, os.PathLike)):
        raise ValueError(f"{label}必须是非空字符串或路径对象，实际为 {type(value).__name__}")
    try:
        raw = os.fspath(value)
    except TypeError as exc:
        raise ValueError(f"{label}对象无效: {type(value).__name__}: {_rs_text(exc)}") from exc
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{label}必须是非空字符串，实际为 {type(raw).__name__}")
    return raw


def apply_confirmed_via_source_api(
    case_dir: str,
    work_dir: str,
    *,
    assertion_file: str | None = None,
    confirm_ids: list[str] | None,
    confirmed_by: str | None,
    execute_live: bool = False,
    runner: Callable[..., tuple[dict | None, str]] | None = None,
    format_validator: Callable[[Path], dict[str, Any]] | None = None,
    case_runner: Callable[[str, str | None], Report] = run_case,
    runtime_refresher: Callable[[str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """人工确认门禁 + Source API 脚本生成/副本写回 + 格式校验 + 全量回归。"""
    case_s = _coerce_path(case_dir, "案例目录路径")
    work_s = _coerce_path(work_dir, "修复工作目录路径")
    case_abs = Path(case_s).resolve()
    work_abs = Path(work_s).resolve()
    if (
        work_abs == case_abs
        or work_abs.is_relative_to(case_abs)
        or case_abs.is_relative_to(work_abs)
    ):
        raise ValueError(
            "修复工作目录不能与源案例目录重叠（相同、位于源案例内或包含源案例）: "
            f"case={_rs_text(case_s)}, work={_rs_text(work_s)}"
        )
    if not case_abs.is_dir():
        raise ValueError(f"源案例目录不存在或不是目录: {_rs_text(case_s)}")
    source_digest_before = _case_fingerprint(str(case_abs))

    before = case_runner(case_s, assertion_file)
    proposals = build_proposals(case_s, assertion_file, report=before)
    selected = validate_confirmed_proposals(proposals, confirm_ids, confirmed_by)

    work = Path(work_s)
    work.mkdir(parents=True, exist_ok=True)
    script = build_source_api_patch_script(selected)
    script_path = work / "source-api-patch.js"
    _write_text_atomic(script_path, script)

    confirmation = {
        "confirmed_by": _rs_text(confirmed_by).strip(),
        "confirmed_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "confirmed_proposals": [p.assertion_id for p in selected],
        "source_sha256_before": source_digest_before,
        "script_sha256": hashlib.sha256(script.encode("utf-8")).hexdigest(),
    }
    audit_path = work / "confirmation-audit.json"
    _write_text_atomic(
        audit_path, json.dumps(confirmation, ensure_ascii=False, indent=2, default=str) + "\n"
    )

    copy_dir = work / "source-repair-copy"
    steps_dir = work / "steps"
    format_result: dict[str, Any] | None = None
    runtime_refresh: dict[str, Any] | None = None
    live_detail: dict[str, Any] = {}
    execution_mode = "live_source_api" if execute_live else "script_and_copy_regression"

    if execute_live:
        from .inject import Defect, make_variant

        # 不在 make_variant 之前自行清理：由它按标记确认是否本工具生成的旧副本，
        # 避免 work 目录里已有同名用户目录时被无条件删除。
        make_variant(
            case_dir,
            str(copy_dir),
            Defect(
                id="COPY_FOR_LIVE_SOURCE",
                name="准备 Source API 副本",
                layer="project",
                description="复制案例并重写副本 assertions.json 路径指向副本自身",
                apply=lambda _d: None,
                expected=[],
            ),
        )
        ok, reason, live_detail = _execute_live_source_patch(
            copy_dir,
            script_path,
            steps_dir,
            runner or rt._run,
        )
        if not ok:
            source_digest_after = _case_fingerprint(case_dir)
            return {
                "case": before.case,
                "status": "blocked",
                "exit_code": 2,
                "reason": reason,
                "execution_mode": execution_mode,
                "confirmation": confirmation,
                "applied": [p.assertion_id for p in selected],
                "script_path": str(script_path),
                "confirmation_audit_path": str(audit_path),
                "steps_dir": str(steps_dir) if steps_dir.is_dir() else "",
                "live_result": live_detail,
                "format_validation": None,
                "regression": None,
                "runtime_refresh": None,
                "source_immutable": source_digest_after == source_digest_before,
            }

        try:
            eprj = _find_eprj(copy_dir)
        except OSError as exc:
            source_digest_after = _case_fingerprint(case_dir)
            return {
                "case": before.case,
                "status": "blocked",
                "exit_code": 2,
                "reason": f"写回后无法读取副本工程目录: {exc}",
                "execution_mode": execution_mode,
                "confirmation": confirmation,
                "applied": [p.assertion_id for p in selected],
                "script_path": str(script_path),
                "confirmation_audit_path": str(audit_path),
                "steps_dir": str(steps_dir) if steps_dir.is_dir() else "",
                "live_result": live_detail,
                "format_validation": None,
                "regression": None,
                "runtime_refresh": None,
                "source_immutable": source_digest_after == source_digest_before,
            }
        if eprj is not None:
            validator = format_validator or validate_project
            format_result = validator(eprj.parent)
            if not isinstance(format_result, dict):
                format_result = {"status": "error", "reason": f"格式校验返回非对象（{type(format_result).__name__}）"}
            if format_result.get("status") != "passed":
                source_digest_after = _case_fingerprint(case_dir)
                return {
                    "case": before.case,
                    "status": "blocked",
                    "exit_code": 2,
                    "reason": f"写回后官方格式校验未通过：{_rs_text(format_result.get('reason', format_result.get('status')))}",
                    "execution_mode": execution_mode,
                    "confirmation": confirmation,
                    "applied": [p.assertion_id for p in selected],
                    "script_path": str(script_path),
                    "confirmation_audit_path": str(audit_path),
                    "steps_dir": str(steps_dir) if steps_dir.is_dir() else "",
                    "live_result": live_detail,
                    "format_validation": format_result,
                    "regression": None,
                    "runtime_refresh": None,
                    "source_immutable": source_digest_after == source_digest_before,
                }
        # Source API 写回只改工程文件；副本若继承旧运行时证据，必须在使用前重新采集，
        # 否则运行时断言会因证据与工程指纹不一致而降级为 UNVERIFIABLE。
        refresher = runtime_refresher or _refresh_runtime_evidence
        runtime_refresh = refresher(str(copy_dir))
    else:
        apply_to_copy(case_dir, str(copy_dir), selected)

    # 回归重跑：保留与源案例相同的外部断言集（如有）
    copy_assertion_file = None
    if assertion_file is not None:
        try:
            rel = Path(assertion_file).resolve().relative_to(Path(case_dir).resolve())
        except ValueError:
            copy_assertion_file = str(Path(assertion_file).resolve())
        else:
            copy_assertion_file = str(Path(copy_dir) / rel)

    after = case_runner(str(copy_dir), copy_assertion_file)
    regression = compare_reports(before, after)
    source_digest_after = _case_fingerprint(case_dir)
    if source_digest_after != source_digest_before:
        raise RepairError("严重安全异常：源案例目录在修复回归过程中发生变化")

    status = "passed" if regression["passed"] else "regression_failed"
    exit_code = 0 if regression["passed"] else 3
    return {
        "case": before.case,
        "status": status,
        "exit_code": exit_code,
        "reason": "副本回归通过（无新增违反与求值错误）"
        if regression["passed"]
        else "副本回归未通过（出现新增违反或新增求值错误），禁止写回主工程",
        "execution_mode": execution_mode,
        "confirmation": confirmation,
        "applied": [p.assertion_id for p in selected],
        "script_path": str(script_path),
        "confirmation_audit_path": str(audit_path),
        "steps_dir": str(steps_dir) if steps_dir.is_dir() else "",
        "live_result": live_detail,
        "format_validation": format_result,
        "runtime_refresh": runtime_refresh,
        "regression": regression,
        "source_immutable": True,
    }
