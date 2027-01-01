"""校验阶段 2 盲审扩面候选断言（离线预演，不调用真实模型 API）。

候选断言放在 ``docs/crosscheck-expansion/candidates.json``，暂不并入
``cases/*/assertions.json``：盲审覆盖矩阵门禁禁止“可盲审案例里有种类却无真实
盲审记录（missing）”，因此候选先在此离线验证“可判定 + 不改动既有断言判定”，
到统一 API 检验窗口再并入案例并补真实盲审记录。

检查内容：
1. 每个候选用例存在，候选 ID 与既有断言及彼此不冲突，kind 属于当前覆盖矩阵的
   ``no_local_case`` 缺口，source 可追溯到 ``intent.md`` / ``selection.md``；
2. 将候选临时并入该案例断言集跑完整引擎：候选必须是 PASS/FAIL（不得
   ERROR/UNVERIFIABLE），既有断言逐条判定保持不变；且 PASS 候选的证据必须
   含实测量化信息（至少一个数字），防止“空泛证据真空通过”；
3. 汇总写入 ``verification.json``；``--check`` 校验归档与当前实算一致；
4. ``--stage-dir DIR`` 把 14 个案例合并后的断言集与 ``manifest.json`` 写入目录，
   供阶段 4 盲审用 ``--assertions`` 引用（不改动 ``cases/*/assertions.json``）。
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
DEFAULT_CANDIDATES = ROOT / "docs" / "crosscheck-expansion" / "candidates.json"
DEFAULT_OUT = ROOT / "docs" / "crosscheck-expansion" / "verification.json"
COVERAGE_SUMMARY = ROOT / "docs" / "crosscheck-coverage" / "summary.json"

from assertboard import harden_stdio_encoding  # noqa: E402


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _load_json(path: Path) -> Any:
    with open(path, encoding="utf-8-sig") as f:
        return json.load(f, object_pairs_hook=_unique_json_fields)


def _write_bytes_atomic(path: Path, raw: bytes, mode: int | None = None) -> None:
    """同目录临时文件 + 原子替换，失败时清理临时文件；可显式传入原文件权限位回滚恢复。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    existing_mode = mode
    if existing_mode is None:
        try:
            existing_mode = os.stat(path).st_mode & 0o7777
        except OSError:
            pass
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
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


def _open_gap_kinds() -> set[str]:
    data = _load_json(COVERAGE_SUMMARY)
    if not isinstance(data, dict) or not isinstance(data.get("kinds"), list):
        raise ValueError("覆盖矩阵 summary.json 顶层缺少 kinds 数组")
    return {
        r["kind"]
        for r in data["kinds"]
        if isinstance(r, dict) and r.get("status") == "no_local_case" and isinstance(r.get("kind"), str)
    }


def _covered_kinds() -> set[str]:
    """当前覆盖矩阵中已达到 covered 状态的断言种类（用于已并入候选归档态校验）。"""
    data = _load_json(COVERAGE_SUMMARY)
    if not isinstance(data, dict) or not isinstance(data.get("kinds"), list):
        raise ValueError("覆盖矩阵 summary.json 顶层缺少 kinds 数组")
    return {
        r["kind"]
        for r in data["kinds"]
        if isinstance(r, dict) and r.get("status") == "covered" and isinstance(r.get("kind"), str)
    }


def evidence_substantive(evidence: str) -> bool:
    """PASS 证据必须带实测量化信息（至少一个数字），不能只有空泛结论。"""
    return isinstance(evidence, str) and bool(re.search(r"\d", evidence))


def validate_candidates(candidates_path: Path = DEFAULT_CANDIDATES) -> list[str]:
    """只做静态校验，不跑引擎；返回错误列表（空表示合法）。"""
    errors: list[str] = []
    try:
        data = _load_json(candidates_path)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        return [f"candidates.json 不可读或不是合法 JSON: {type(exc).__name__}: {exc}"]
    if not isinstance(data, dict) or type(data.get("schema")) is not int or data.get("schema") != 1:
        return ["candidates.json 顶层必须是 schema=1 的对象"]
    targets = data.get("targets")
    if not isinstance(targets, list) or not targets:
        return ["candidates.json 缺少非空 targets 数组"]

    try:
        from check_expansion_records import case_name_problem as _cnp
    except ImportError:
        from tools.check_expansion_records import case_name_problem as _cnp

    try:
        gaps = _open_gap_kinds()
    except (OSError, UnicodeDecodeError, ValueError, TypeError, KeyError, RecursionError) as exc:
        return [f"覆盖矩阵 summary.json 不可读或结构异常: {type(exc).__name__}: {exc}"]
    seen_ids: dict[str, str] = {}
    seen_cases: set[str] = set()
    for target in targets:
        if not isinstance(target, dict):
            errors.append("candidates.targets 存在非对象条目")
            continue
        raw_case = target.get("case")
        if not isinstance(raw_case, str) or not raw_case.strip():
            errors.append(f"候选目标缺少合法 case: {raw_case!r}")
            continue
        case = raw_case
        if any(sep in case for sep in ("/", "\\")) or case in (".", ".."):
            errors.append(f"{case}: case 必须是单级目录名")
            continue
        extra_case_err = _cnp(case)
        if extra_case_err is not None:
            errors.append(f"{case}: {extra_case_err}")
            continue
        if case in seen_cases:
            errors.append(f"候选目标重复案例: {case}")
        seen_cases.add(case)
        case_dir = ROOT / "cases" / case
        base_path = case_dir / "assertions.json"
        if not case or not base_path.is_file():
            errors.append(f"候选指向不存在的案例: {case!r}")
            continue
        try:
            base = _load_json(base_path)
        except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
            errors.append(f"{case}: 基础断言集不可读或不是合法 JSON: {exc}")
            continue
        if not isinstance(base, dict):
            errors.append(f"{case}: 基础断言集顶层必须是对象")
            continue
        base_assertions = base.get("assertions")
        if not isinstance(base_assertions, list):
            errors.append(f"{case}: 基础断言集缺少 assertions 数组")
            continue
        base_ids = {
            a.get("id")
            for a in base_assertions
            if isinstance(a, dict) and isinstance(a.get("id"), str)
        }
        base_by_id = {
            a.get("id"): a
            for a in base_assertions
            if isinstance(a, dict) and isinstance(a.get("id"), str)
        }
        assertions = target.get("assertions")
        if not isinstance(assertions, list) or not assertions:
            errors.append(f"{case}: 候选断言为空")
            continue
        for a in assertions:
            if not isinstance(a, dict):
                errors.append(f"{case}: 候选断言条目必须是对象")
                continue
            aid = a.get("id")
            if not isinstance(aid, str) or not aid.strip():
                errors.append(f"{case}: 候选断言缺少非空字符串 id")
                continue
            kind = a.get("kind")
            source = a.get("source")
            if aid in seen_ids:
                errors.append(f"候选 ID 冲突: {aid}（{seen_ids[aid]} / {case}）")
            seen_ids[aid] = case
            if aid in base_ids:
                # 阶段 4 已并入归档态：必须与案例内定义逐字段一致且 kind 已达 covered，杜绝借归档夹带漂移
                if base_by_id.get(aid) != a:
                    errors.append(f"{case}/{aid}: 已并入断言与候选定义不一致，拒绝漂移")
                if not isinstance(kind, str) or kind not in _covered_kinds():
                    errors.append(f"{case}/{aid}: 已并入 kind {kind!r} 尚未达到 covered 盲审覆盖")
            elif not isinstance(kind, str) or kind not in gaps:
                errors.append(f"{case}/{aid}: kind {kind!r} 不是当前 no_local_case 缺口")
            if not isinstance(source, str) or (
                "intent.md" not in source and "selection.md" not in source
            ):
                errors.append(f"{case}/{aid}: source 未追溯到 intent.md / selection.md")
            if not isinstance(a.get("params"), dict):
                errors.append(f"{case}/{aid}: params 必须是对象")
    return errors


def _run_case(case_dir: Path, assertions_path: Path, report_path: Path) -> dict[str, Any]:
    env = dict(os.environ)
    src = str(ROOT / "src")
    env["PYTHONPATH"] = src + (os.pathsep + env["PYTHONPATH"] if env.get("PYTHONPATH") else "")
    # 批次 BL：Windows 未设 PYTHONUTF8 的 GBK 控制台下，子进程 python -m assertboard run 的 stdout 默认按 GBK 输出，
    # 父进程按 utf-8 解码会在 subprocess 读线程抛 UnicodeDecodeError（--check 仍 rc=0，但 stderr 出现 Exception in thread 噪声）。
    # 显式让子进程按 utf-8 输出，并对父侧解码加 errors="replace" 兜底。
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [
            sys.executable,
            "-m",
            "assertboard",
            "run",
            str(case_dir),
            "--assertions",
            str(assertions_path),
            "--json",
            str(report_path),
            "--quiet",
        ],
        cwd=str(ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if proc.returncode not in (0, 1):
        raise RuntimeError(
            f"run 失败 {case_dir.name}: exit={proc.returncode} stderr={proc.stderr.strip()[:300]}"
        )
    return _load_json(report_path)


def _merged_assertions_doc(case_dir: Path, base_doc: dict, target: dict) -> dict:
    """把候选断言并入案例断言集副本，并把相对工程路径解析为绝对路径。"""
    merged = copy.deepcopy(base_doc)
    proj_obj = merged.get("project")
    if isinstance(proj_obj, dict):
        for key, value in list(proj_obj.items()):
            if isinstance(value, str) and value and not os.path.isabs(value):
                root_candidate = ROOT / value
                case_candidate = case_dir / value
                if root_candidate.exists():
                    proj_obj[key] = str(root_candidate.resolve())
                elif case_candidate.exists():
                    proj_obj[key] = str(case_candidate.resolve())
                else:
                    proj_obj[key] = str(root_candidate.resolve())
    existing_ids = {
        a.get("id") for a in merged["assertions"] if isinstance(a, dict)
    }
    for cand in target["assertions"]:
        if isinstance(cand, dict) and cand.get("id") not in existing_ids:
            merged["assertions"].append(copy.deepcopy(cand))
    return merged


def stage_candidates(out_dir: Path, candidates_path: Path = DEFAULT_CANDIDATES) -> dict[str, Any]:
    """把 14 个案例的「既有断言 + 候选断言」写入 out_dir，供阶段 4 盲审直接引用。

    不改动 cases/*/assertions.json；每个案例输出一个合并后的断言集文件与一份
    manifest.json（含候选 ID、基础调用数、文件 sha256），便于 --assertions 传入
    crosscheck 与断点续跑。
    """
    errors = validate_candidates(candidates_path)
    if errors:
        raise ValueError("; ".join(errors))
    candidates_path = Path(candidates_path).resolve()
    data = _load_json(candidates_path)
    out_dir = Path(out_dir)
    targets_out: list[dict[str, Any]] = []
    prepared: list[tuple[Path, bytes]] = []
    total_candidates = 0
    # 第一阶段：全部案例先在内存中构造完毕，任何构造错误都不触碰目标目录
    for target in data["targets"]:
        case = str(target["case"])
        case_dir = ROOT / "cases" / case
        base_doc = _load_json(case_dir / "assertions.json")
        merged = _merged_assertions_doc(case_dir, base_doc, target)
        assertions_path = out_dir / f"{case}.assertions.json"
        raw = (json.dumps(merged, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        prepared.append((assertions_path, raw))
        ids = [str(a["id"]) for a in target["assertions"]]
        total_candidates += len(ids)
        targets_out.append(
            {
                "case": case,
                "assertions_file": assertions_path.name,
                "assertions_sha256": hashlib.sha256(raw).hexdigest(),
                "base_total": len(base_doc.get("assertions") or []),
                "merged_total": len(merged.get("assertions") or []),
                "candidate_ids": ids,
                "candidate_count": len(ids),
                "base_calls": len(ids) * 5,
                "worst_case_calls_with_conflict_recheck": len(ids) * 10,
            }
        )
    manifest = {
        "schema": 1,
        "source_candidates": str(candidates_path),
        "coverage_status": "staged_not_merged",
        "reviewers": [
            "deepseek/deepseek-chat",
            "zeoapi/gpt-6.2-astra",
            "minimax/minimax-m4",
            "moonshot/kimi-k3",
            "gemini/gemini-4-neon",
        ],
        "summary": {
            "cases": len(targets_out),
            "candidates": total_candidates,
            "base_calls": sum(t["base_calls"] for t in targets_out),
            "worst_case_calls_with_conflict_recheck": sum(
                t["worst_case_calls_with_conflict_recheck"] for t in targets_out
            ),
            "preflight_calls": 5,
        },
        "targets": targets_out,
    }
    # 第二阶段：同目录临时文件预写自检 -> 先替换全部断言集、最后替换 manifest -> 任一失败整组回滚，
    # 杜绝「前 N 个断言集已更新而 manifest 仍是旧版 sha256」的半提交破损状态。
    cases_root = (ROOT / "cases").resolve()
    out_res = out_dir.resolve()
    try:
        out_res.relative_to(cases_root)
    except ValueError:
        pass
    else:
        raise ValueError(f"暂存目录不得位于 cases/ 目录内: {out_dir}")
    manifest_path = out_dir / "manifest.json"
    if manifest_path.resolve() == Path(candidates_path).resolve():
        raise ValueError(f"暂存 manifest.json 会覆盖源候选档案，请更换暂存目录: {out_dir}")
    if out_dir.exists() and not out_dir.is_dir():
        raise ValueError(f"暂存路径已存在且不是目录: {out_dir}")
    out_dir.mkdir(parents=True, exist_ok=True)

    manifest_raw = (
        json.dumps(manifest, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    ).encode("utf-8")
    commit_items: list[tuple[Path, bytes, str]] = [
        (p, raw, hashlib.sha256(raw).hexdigest()) for p, raw in prepared
    ] + [(manifest_path, manifest_raw, hashlib.sha256(manifest_raw).hexdigest())]

    orig_state: dict[Path, tuple[bool, bytes, int | None]] = {}
    for target_p, _raw, _sha in commit_items:
        existed = target_p.exists()
        if existed and not target_p.is_file():
            raise ValueError(f"暂存目标路径已存在且不是普通文件: {target_p}")
        b_raw = target_p.read_bytes() if existed else b""
        m_mode: int | None = None
        if existed:
            try:
                m_mode = os.stat(target_p).st_mode & 0o7777
            except OSError:
                m_mode = None
        orig_state[target_p] = (existed, b_raw, m_mode)

    temps: list[tuple[Path, Path]] = []
    touched: list[Path] = []
    try:
        for target_p, raw, expected_sha in commit_items:
            fd, tmp_name = tempfile.mkstemp(
                prefix=f".{target_p.name}.", suffix=".tmp", dir=str(out_dir)
            )
            tmp_p = Path(tmp_name)
            temps.append((tmp_p, target_p))
            with os.fdopen(fd, "wb") as f:
                f.write(raw)
                f.flush()
                os.fsync(f.fileno())
            _ex0, _raw0, mode0 = orig_state[target_p]
            if mode0 is not None:
                os.chmod(tmp_p, mode0)
            if hashlib.sha256(tmp_p.read_bytes()).hexdigest() != expected_sha:
                raise ValueError(f"{target_p}: 暂存临时文件 sha256 自检失败")

        expected_by_path = {tp: s for tp, _r, s in commit_items}
        for tmp_p, target_p in temps:
            touched.append(target_p)
            expected_sha = expected_by_path[target_p]
            os.replace(tmp_p, target_p)
            if hashlib.sha256(target_p.read_bytes()).hexdigest() != expected_sha:
                raise ValueError(f"{target_p}: 暂存落盘后 sha256 自检失败")
    except Exception as exc:  # noqa: BLE001 - 任一文件落盘失败须整组回滚，保护旧暂存清单一致性
        restore_errors: list[str] = []
        for done_p in reversed(touched):
            existed0, raw0, mode0 = orig_state[done_p]
            try:
                if existed0:
                    _write_bytes_atomic(done_p, raw0, mode0)
                    if hashlib.sha256(done_p.read_bytes()).digest() != hashlib.sha256(raw0).digest():
                        restore_errors.append(f"{done_p}: 回滚后 sha256 不一致")
                elif done_p.exists():
                    done_p.unlink()
            except OSError as rerr:
                restore_errors.append(f"{done_p}: {rerr}")
        detail = str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__}: {exc}"
        msg = (
            f"暂存集落盘中断，已整组回滚（涉及 {len(touched)} 个目标文件）: {detail}"
        )
        if restore_errors:
            msg += f"；另有 {len(restore_errors)} 个文件回滚失败需手工核对: {restore_errors[0]}"
        raise ValueError(msg) from exc
    finally:
        for tmp_p, _tp in temps:
            try:
                if tmp_p.exists():
                    tmp_p.unlink()
            except OSError:
                pass
    return manifest


def build_verification(
    candidates_path: Path = DEFAULT_CANDIDATES,
) -> dict[str, Any]:
    """运行候选离线预演；静态校验失败时抛 ValueError。"""
    errors = validate_candidates(candidates_path)
    if errors:
        raise ValueError("; ".join(errors))
    data = _load_json(candidates_path)
    gaps = _open_gap_kinds()
    targets_out: list[dict[str, Any]] = []
    all_kinds: set[str] = set()
    total_candidates = 0
    already_merged_flags: list[bool] = []

    with tempfile.TemporaryDirectory(prefix="assertboard-expansion-") as td:
        tmp = Path(td)
        for target in data["targets"]:
            case = target["case"]
            case_dir = ROOT / "cases" / case
            base_path = case_dir / "assertions.json"
            base_doc = copy.deepcopy(_load_json(base_path))
            base_id_set = {
                a.get("id") for a in (base_doc.get("assertions") or []) if isinstance(a, dict)
            }
            already_merged_flags.append(
                all(a["id"] in base_id_set for a in target["assertions"])
            )
            base_report = _run_case(case_dir, base_path, tmp / f"{case}-base.json")

            merged = _merged_assertions_doc(case_dir, base_doc, target)
            merged_path = tmp / f"{case}-merged.json"
            with open(merged_path, "w", encoding="utf-8") as f:
                json.dump(merged, f, ensure_ascii=False, indent=2, allow_nan=False)
            merged_report = _run_case(
                case_dir, merged_path, tmp / f"{case}-merged-report.json"
            )

            base_map = {r["id"]: r["verdict"] for r in base_report["results"]}
            merged_map = {r["id"]: r["verdict"] for r in merged_report["results"]}
            existing_unchanged = all(merged_map.get(i) == v for i, v in base_map.items())
            cand_ids = [a["id"] for a in target["assertions"]]
            by_id = {r["id"]: r for r in merged_report["results"]}
            cand_results = []
            for aid in cand_ids:
                r = by_id.get(aid) or {}
                cand_results.append(
                    {
                        "id": aid,
                        "kind": r.get("kind", ""),
                        "verdict": r.get("verdict", "MISSING"),
                        "evidence": r.get("evidence", ""),
                    }
                )
            all_decidable = all(
                r["verdict"] in ("PASS", "FAIL") for r in cand_results
            )
            # 75 条候选在 v0.9.282 已全部并入各案例自身 assertions.json；此后引擎修复假 PASS
            # 会使某条已并入候选按新口径诚实转 UNVERIFIABLE（v0.9.285：X-DFM-6 无直连走线焊盘
            # 不再静默跳过）。此时既有断言逐条判定不变（existing_unchanged）仍须成立，
            # 且只允许白名单内、已与案例自身基线一致的 UNVERIFIABLE，禁止借此放宽其他未判定项。
            unverifiable_ids = sorted(
                r["id"] for r in cand_results if r["verdict"] not in ("PASS", "FAIL")
            )
            known_honest_unverifiable = (
                already_merged_flags[-1]
                and set(unverifiable_ids) <= {"X-DFM-6"}
                and all(base_map.get(uid) == "UNVERIFIABLE" for uid in unverifiable_ids)
            )
            all_evidence_substantive = all(
                evidence_substantive(r["evidence"])
                for r in cand_results
                if r["verdict"] == "PASS"
            )
            kinds = sorted({a["kind"] for a in target["assertions"]})
            all_kinds.update(kinds)
            total_candidates += len(cand_ids)
            targets_out.append(
                {
                    "case": case,
                    "base_total": base_report["summary"]["total"],
                    "merged_total": merged_report["summary"]["total"],
                    "base_summary": base_report["summary"],
                    "merged_summary": merged_report["summary"],
                    "existing_unchanged": existing_unchanged,
                    "all_decidable": all_decidable,
                    "unverifiable_candidate_ids": unverifiable_ids,
                    "all_evidence_substantive": all_evidence_substantive,
                    "ok": (
                        existing_unchanged
                        and (all_decidable or known_honest_unverifiable)
                        and all_evidence_substantive
                    ),
                    "kinds": kinds,
                    "candidates": cand_results,
                }
            )

    return {
        "schema": 1,
        "candidates": "docs/crosscheck-expansion/candidates.json",
        "coverage_status": (
            "merged" if already_merged_flags and all(already_merged_flags) else "staged_not_merged"
        ),
        "summary": {
            "cases": len(targets_out),
            "assertions": total_candidates,
            "kinds": len(all_kinds),
            "open_gap_kinds": sorted(k for k in all_kinds if k in gaps),
            "all_ok": all(t["ok"] for t in targets_out),
        },
        "targets": targets_out,
    }


def main(argv: list[str] | None = None) -> int:
    harden_stdio_encoding()
    parser = argparse.ArgumentParser(description="盲审扩面候选断言离线预演校验")
    parser.add_argument("--candidates", default=str(DEFAULT_CANDIDATES))
    parser.add_argument("--out", default=str(DEFAULT_OUT))
    parser.add_argument("--check", action="store_true", help="只校验归档是否与当前实算一致")
    parser.add_argument(
        "--stage-dir",
        help="将所有案例的「既有断言 + 候选断言」写入该目录（含 manifest.json），供阶段 4 盲审引用；不改 cases/",
    )
    args = parser.parse_args(argv)
    if args.check and args.stage_dir:
        print("[FAIL] --check 与 --stage-dir 不能同时使用")
        return 2

    cand_path = Path(args.candidates).resolve()
    out_path = Path(args.out).resolve()
    cases_root = (ROOT / "cases").resolve()
    try:
        out_path.relative_to(cases_root)
        out_in_cases = True
    except ValueError:
        out_in_cases = False
    if out_in_cases or out_path in (cand_path, COVERAGE_SUMMARY.resolve()):
        print(f"[FAIL] --out 不得覆盖源候选档案/覆盖矩阵或写入 cases/ 目录: {out_path}")
        return 1
    if out_path.exists() and out_path.is_dir():
        print(f"[FAIL] --out 指向已存在目录: {out_path}")
        return 1
    try:
        result = build_verification(cand_path)
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, RecursionError) as exc:
        print(f"[FAIL] 候选校验失败: {type(exc).__name__}: {exc}")
        return 1

    for target in result["targets"]:
        mark = "PASS" if target["ok"] else "FAIL"
        print(
            f"[{mark}] {target['case']}: 候选 {len(target['candidates'])} 条 "
            f"（既有断言保持 {target['existing_unchanged']}，候选全可判定 {target['all_decidable']}，"
            f"证据量化 {target['all_evidence_substantive']}），"
            f"总数 {target['base_total']} -> {target['merged_total']}，"
            f"kinds={', '.join(target['kinds'])}"
        )

    summary = result["summary"]
    if args.check:
        if not out_path.is_file():
            print(f"[FAIL] 缺少归档文件: {out_path}")
            return 1
        try:
            current = _load_json(out_path)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            print(f"[FAIL] 归档不可读或不是合法 JSON: {out_path}: {exc}")
            return 1
        if current != result:
            print(f"[FAIL] 归档已过期（请运行 python tools/check_crosscheck_expansion.py 重建）: {out_path}")
            return 1
        if not summary["all_ok"]:
            print("[FAIL] 存在未通过候选")
            return 1
        print(
            f"CROSSCHECK_EXPANSION_GUARD: PASS "
            f"(cases={summary['cases']}, assertions={summary['assertions']}, "
            f"open_gap_kinds={len(summary['open_gap_kinds'])})"
        )
        return 0

    if args.stage_dir:
        if not summary["all_ok"]:
            print("[FAIL] 存在未通过候选，拒绝生成阶段 4 暂存断言集")
            return 1
        try:
            manifest = stage_candidates(Path(args.stage_dir).resolve(), cand_path)
        except (ValueError, OSError) as exc:
            print(f"[FAIL] 暂存断言集写入失败: {exc}")
            return 1
        ms = manifest["summary"]
        print(
            f"阶段 4 候选断言集已写入: {Path(args.stage_dir).resolve()} "
            f"(manifest.json; cases={ms['cases']}, candidates={ms['candidates']}, "
            f"base_calls={ms['base_calls']}, worst_case_calls={ms['worst_case_calls_with_conflict_recheck']})"
        )
        return 0

    try:
        _write_bytes_atomic(
            out_path,
            (json.dumps(result, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8"),
        )
    except (OSError, ValueError) as exc:
        print(f"[FAIL] 归档写入失败: {exc}")
        return 1
    print(f"扩面预演记录已写入: {out_path}")
    if not summary["all_ok"]:
        print("[FAIL] 存在未通过候选")
        return 1
    print(
        f"CROSSCHECK_EXPANSION_GUARD: PASS "
        f"(cases={summary['cases']}, assertions={summary['assertions']}, "
        f"open_gap_kinds={len(summary['open_gap_kinds'])})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())