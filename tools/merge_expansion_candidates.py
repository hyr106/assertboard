"""在阶段 4 盲审记录全部通过后，把暂存候选安全并入 ``cases/*/assertions.json``。

默认先调用 ``check_expansion_records.verify_records`` 做完整性/预检门禁：
记录不完整、非盲审、哈希/规格指纹不一致或预检未 ready 时一律拒绝合并。
支持 ``--dry-run`` 只打印计划；重复执行幂等（已并入且内容一致则跳过），
同 ID 但内容不一致时拒绝覆盖。只改断言集，不改基线/文档/候选档案。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tools"))

import check_expansion_records as records_guard  # noqa: E402
from assertboard import harden_stdio_encoding  # noqa: E402


def _safe_str(value: Any) -> str:
    """安全转字符串并剔除孤立 UTF-16 代理字符（不抛异常）。"""
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = "<unprintable>"
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        text = text.encode("utf-8", errors="replace").decode("utf-8")
    return text


def _write_json_atomic(path: Path, payload: Any) -> None:
    """阶段 4 报告原子写入，失败时保留旧报告并清理临时文件。"""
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
            json.dump(payload, f, ensure_ascii=False, indent=2, allow_nan=False)
            f.write("\n")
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


def _read_json_for_merge(path: Path, label: str) -> Any:
    """合并阶段读取 JSON：把 IO/编码/超大整数/深层嵌套异常统一包装为 ValueError。"""
    try:
        return _load_json(path)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise ValueError(
            f"{_safe_str(label)} 不可读或不是合法 JSON: {_safe_str(path)}: "
            f"{type(exc).__name__}: {_safe_str(exc)}"
        ) from exc


def _write_bytes_atomic(path: Path, data: bytes, mode: int | None = None) -> None:
    """把原始字节原子写回目标文件（用于落盘中断回滚），并恢复原权限位。"""
    fd, tmp_name = tempfile.mkstemp(
        prefix=f".{path.name}.", suffix=".rollback.tmp", dir=str(path.parent)
    )
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        if mode is not None:
            os.chmod(tmp_name, mode)
        os.replace(tmp_name, path)
    except BaseException:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


def _guard_report_output(
    json_path: str | None,
    *,
    manifest_path: Path,
    preflight_path: Path | None,
    records_dir: Path,
    root: Path,
    cases: list[str],
    extra_protected: list[tuple[str, Path]] | None = None,
) -> None:
    """合并前校验 ``--json`` 报告路径，避免合并成功后报告覆盖刚写好的断言集/清单/记录/输入档案。"""
    if json_path is None:
        return
    if not isinstance(json_path, (str, os.PathLike)) or not str(json_path).strip():
        raise ValueError(f"--json 合并报告路径必须是非空路径字符串或路径对象: {type(json_path).__name__}")
    target = Path(json_path).resolve()
    if target.is_dir():
        raise ValueError(f"--json 合并报告路径是目录: {json_path}")
    protected_exact: list[tuple[str, Path]] = [("--manifest", manifest_path.resolve())]
    if preflight_path is not None:
        protected_exact.append(("--preflight", preflight_path.resolve()))
    records_res = records_dir.resolve()
    for c in cases:
        protected_exact.append((f"记录文件 {c}.record.json", records_res / f"{c}.record.json"))
    for label, p in protected_exact + list(extra_protected or []):
        if target == p.resolve():
            raise ValueError(f"--json 不得与 {label} 指向同一文件: {target}（会覆盖合并输入或输出）")
    cases_root = (root / "cases").resolve()
    try:
        target.relative_to(cases_root)
    except ValueError:
        pass
    else:
        raise ValueError(
            f"--json 合并报告不得写入 cases/ 目录内（{target}），请写到 cases/ 之外的归档路径"
        )


def merge_candidates(
    manifest_path: Path,
    records_dir: Path,
    *,
    preflight_path: Path | None = None,
    root: Path = ROOT,
    dry_run: bool = False,
    verify_digest: bool = False,
    min_reviewers: int | None = None,
) -> dict[str, Any]:
    """校验记录后合并候选；返回合并报告。记录不完整/冲突时抛 ValueError。"""
    for pname, pval in (
        ("manifest_path", manifest_path),
        ("records_dir", records_dir),
        ("root", root),
    ):
        if not isinstance(pval, (str, os.PathLike)) or not str(pval).strip():
            raise ValueError(f"{pname} 必须是非空路径字符串或路径对象，实际类型 {type(pval).__name__}")
    if preflight_path is not None and (
        not isinstance(preflight_path, (str, os.PathLike)) or not str(preflight_path).strip()
    ):
        raise ValueError(f"preflight_path 必须是非空路径或 None，实际类型 {type(preflight_path).__name__}")
    if not isinstance(dry_run, bool):
        raise ValueError(f"dry_run 必须是布尔值，实际 {dry_run!r}")
    if not isinstance(verify_digest, bool):
        raise ValueError(f"verify_digest 必须是布尔值，实际 {verify_digest!r}")
    manifest_path = Path(manifest_path)
    records_dir = Path(records_dir)
    root = Path(root)
    preflight_path = Path(preflight_path) if preflight_path is not None else None

    report, errors = records_guard.verify_records(
        manifest_path,
        records_dir,
        preflight_path,
        verify_digest=verify_digest,
        repo_root=root,
        **({"min_reviewers": min_reviewers} if min_reviewers is not None else {}),
    )
    if errors:
        raise ValueError(
            f"记录校验未通过（{len(errors)} 项），拒绝合并：{errors[0]}"
        )
    manifest = _read_json_for_merge(manifest_path, "manifest")
    if not isinstance(manifest, dict) or not isinstance(manifest.get("targets"), list):
        raise ValueError("manifest 顶层必须是含 targets 数组的 JSON 对象")
    stage_dir = manifest_path.parent
    targets_out: list[dict[str, Any]] = []
    pending_writes: list[tuple[Path, str, list[str], str, str]] = []
    orig_contents: dict[Path, bytes] = {}
    orig_modes: dict[Path, int | None] = {}
    total_add = total_skip = 0

    # 第一阶段：校验并规划全部案例，任何冲突都在写盘前拒绝（避免部分并入）
    for target in manifest.get("targets") or []:
        if not isinstance(target, dict):
            raise ValueError("manifest.targets 存在非对象条目")
        raw_case = target.get("case")
        raw_af = target.get("assertions_file")
        raw_cids = target.get("candidate_ids")
        if not isinstance(raw_case, str) or not raw_case.strip():
            raise ValueError("manifest.targets 的 case 必须是非空字符串")
        if not isinstance(raw_af, str) or not raw_af.strip():
            raise ValueError(f"{raw_case}: assertions_file 必须是非空字符串")
        if not isinstance(raw_cids, list) or not all(
            isinstance(i, str) and i.strip() for i in raw_cids
        ):
            raise ValueError(f"{raw_case}: candidate_ids 必须是非空字符串数组")
        case = raw_case
        candidate_ids = list(raw_cids)
        staged_doc = _read_json_for_merge(
            stage_dir / raw_af, f"{case}: staged 断言集"
        )
        if not isinstance(staged_doc, dict):
            raise ValueError(f"{case}: staged 断言集顶层必须是 JSON 对象")
        staged_assertions = staged_doc.get("assertions")
        if not isinstance(staged_assertions, list):
            raise ValueError(f"{case}: staged 断言集缺少 assertions 数组")
        seen_staged_ids: set[str] = set()
        for pos, entry in enumerate(staged_assertions):
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"].strip():
                raise ValueError(f"{case}: staged 断言集[{pos}] 必须是含非空字符串 id 的对象")
            eid = entry["id"]
            if eid in seen_staged_ids:
                raise ValueError(f"{case}: staged 断言集存在重复断言 ID: {eid}")
            seen_staged_ids.add(eid)
        by_id = {str(a["id"]): a for a in staged_assertions}
        out_path = root / "cases" / case / "assertions.json"
        if not out_path.is_file():
            raise ValueError(f"{case}: 案例断言集不存在: {out_path}")
        out_doc = _read_json_for_merge(out_path, f"{case}: 案例断言集")
        if not isinstance(out_doc, dict):
            raise ValueError(f"{case}: 案例断言集顶层必须是 JSON 对象")
        assertions = out_doc.get("assertions")
        if not isinstance(assertions, list):
            raise ValueError(f"{case}: 断言集缺少 assertions 数组")
        seen_base_ids: set[str] = set()
        for pos, entry in enumerate(assertions):
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str) or not entry["id"].strip():
                raise ValueError(f"{case}: 当前断言集 assertions[{pos}] 必须是含非空字符串 id 的对象")
            eid = entry["id"]
            if eid in seen_base_ids:
                raise ValueError(f"{case}: 当前断言集存在重复断言 ID: {eid}")
            seen_base_ids.add(eid)
        existing = {str(a["id"]): a for a in assertions}
        # 基础断言漂移守卫：staged 合并集去掉候选后必须与当前案例断言集完全一致
        candidate_set = set(candidate_ids)
        staged_base = [
            a
            for a in staged_assertions
            if isinstance(a, dict) and str(a.get("id", "")) not in candidate_set
        ]
        current_base = [
            a
            for a in assertions
            if isinstance(a, dict) and str(a.get("id", "")) not in candidate_set
        ]
        if current_base != staged_base:
            raise ValueError(
                f"{case}: 基础断言集与 staged 合并集不一致（staged 生成后案例被修改？），"
                "请重新运行 check_crosscheck_expansion.py --stage-dir 生成暂存集"
            )
        additions: list[dict[str, Any]] = []
        skipped: list[str] = []
        seen_cids: set[str] = set()
        for cid in candidate_ids:
            if cid in seen_cids:
                raise ValueError(f"{case}: candidate_ids 存在重复 ID: {_safe_str(cid)}")
            seen_cids.add(cid)
            cand = by_id.get(cid)
            if cand is None:
                raise ValueError(f"{case}: staged 断言集缺少候选 {cid}")
            if cid in existing:
                if existing[cid] == cand:
                    skipped.append(cid)
                    continue
                raise ValueError(f"{case}: 候选 {cid} 已存在但内容不同，拒绝覆盖")
            additions.append(cand)

        raw_before = out_path.read_bytes()
        before_sha = hashlib.sha256(raw_before).hexdigest()
        orig_contents[out_path] = raw_before
        try:
            orig_modes[out_path] = os.stat(out_path).st_mode & 0o7777
        except OSError:
            orig_modes[out_path] = None
        after_sha = before_sha
        if additions:
            out_doc["assertions"] = assertions + additions
            try:
                text = json.dumps(out_doc, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
                text.encode("utf-8")
            except (TypeError, ValueError, RecursionError) as exc:
                raise ValueError(
                    f"{case}: 合并结果无法序列化为严格 JSON: {_safe_str(exc)}"
                ) from exc
            after_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
            if not dry_run:
                pending_writes.append(
                    (
                        out_path,
                        text,
                        [str(a["id"]) for a in out_doc["assertions"]],
                        before_sha,
                        after_sha,
                    )
                )
        total_add += len(additions)
        total_skip += len(skipped)
        targets_out.append(
            {
                "case": case,
                "would_add": [str(a["id"]) for a in additions],
                "skipped_existing": skipped,
                "added": 0 if dry_run else len(additions),
                "assertions_file": str(out_path),
                "sha256_before": before_sha,
                "sha256_after": after_sha,
            }
        )

    # 第二阶段：全部案例校验/序列化通过后才落盘（临时文件先过引擎加载与哈希自检，再原子替换）
    if pending_writes:
        from assertboard.engine import load_assertions

        temps: list[tuple[Path, Path, str, str]] = []
        try:
            for out_path, text, expected_ids, _before_sha, expected_sha in pending_writes:
                # 每次运行使用唯一临时文件名，避免并发执行或同名残留文件互相覆盖
                fd, tmp_name = tempfile.mkstemp(
                    prefix=f".{out_path.name}.", suffix=".merge.tmp", dir=str(out_path.parent)
                )
                tmp = Path(tmp_name)
                # 先登记再写入：后续哈希/引擎/落盘任一环节失败都能在 finally 清理
                temps.append((tmp, out_path, expected_sha, expected_ids))
                with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
                    f.flush()
                    os.fsync(f.fileno())
                # mkstemp 默认权限为 0600：替换前恢复原文件权限（避免 Linux 下 0644 变 0600）
                orig_mode = orig_modes.get(out_path)
                if orig_mode is not None:
                    os.chmod(tmp, orig_mode)
                actual_tmp_sha = hashlib.sha256(tmp.read_bytes()).hexdigest()
                if actual_tmp_sha != expected_sha:
                    raise ValueError(
                        f"{out_path}: 临时文件 sha256 与预期不一致"
                        f"（实算={actual_tmp_sha} 预期={expected_sha}）"
                    )
                try:
                    _meta, parsed = load_assertions(str(tmp))
                except Exception as exc:  # noqa: BLE001 - 给出可读的合并失败原因
                    raise ValueError(
                        f"{out_path}: 合并结果无法通过引擎加载: {type(exc).__name__}: {_safe_str(exc)}"
                    ) from exc
                if [a.id for a in parsed] != expected_ids:
                    raise ValueError(f"{out_path}: 合并结果加载后的断言 ID 序列不一致")
            replaced: list[Path] = []
            try:
                for tmp, out_path, expected_sha, _expected_ids in temps:
                    orig_bytes = orig_contents.get(out_path, b"")
                    if hashlib.sha256(out_path.read_bytes()).hexdigest() != hashlib.sha256(orig_bytes).hexdigest():
                        raise ValueError(f"{out_path}: 落盘前检测到断言集已被外部修改，拒绝覆盖")
                    # 先登记再替换：即便 os.replace 成功后自检抛错也能一并回滚
                    replaced.append(out_path)
                    os.replace(tmp, out_path)
                    if hashlib.sha256(out_path.read_bytes()).hexdigest() != expected_sha:
                        raise ValueError(f"{out_path}: 落盘后 sha256 自检失败")
            except Exception as exc:  # noqa: BLE001 - 任一案例落盘失败须回滚全部已替换案例
                restore_errors: list[str] = []
                for done in reversed(replaced):
                    orig_bytes = orig_contents.get(done, b"")
                    try:
                        _write_bytes_atomic(done, orig_bytes, orig_modes.get(done))
                        if hashlib.sha256(done.read_bytes()).digest() != hashlib.sha256(orig_bytes).digest():
                            restore_errors.append(f"{done}: 回滚后 sha256 校验不一致")
                    except OSError as rerr:
                        restore_errors.append(f"{done}: {rerr}")
                detail = str(exc) if isinstance(exc, ValueError) else f"{type(exc).__name__}: {exc}"
                msg = f"合并落盘中断，已回滚 {len(replaced) - len(restore_errors)} 个已替换文件: {detail}"
                if restore_errors:
                    msg += f"；另有 {len(restore_errors)} 个文件回滚失败需手工核对: {restore_errors[0]}"
                raise ValueError(msg) from exc
        finally:
            for tmp, _out_path, _sha, _ids in temps:
                try:
                    if tmp.exists():
                        tmp.unlink()
                except OSError:
                    # 临时文件清理失败不掩盖主异常，也不把已成功的合并变成报错
                    pass

    merge_report = {
        "schema": 1,
        "dry_run": bool(dry_run),
        "manifest": str(manifest_path),
        "records_dir": str(records_dir),
        "summary": {
            "cases": len(targets_out),
            "total_candidates": total_add + total_skip,
            "added": 0 if dry_run else total_add,
            "would_add": total_add,
            "skipped_existing": total_skip,
        },
        "targets": targets_out,
    }
    if min_reviewers is not None:
        merge_report["review_quorum"] = {
            "min_reviewers": min_reviewers,
            "strict_all_complete": report.get("summary", {}).get("all_complete"),
            "quorum_satisfied": report.get("summary", {}).get("quorum_satisfied"),
        }
    return merge_report


def main(argv: list[str] | None = None) -> int:
    harden_stdio_encoding()
    parser = argparse.ArgumentParser(description="阶段 4 记录通过后并入暂存候选断言")
    parser.add_argument(
        "--manifest",
        default=".verify/crosscheck-stage/manifest.json",
        help="--stage-dir 生成的 manifest.json 路径",
    )
    parser.add_argument("--records-dir", required=True, help="5 厂商盲审记录目录")
    parser.add_argument("--preflight", help="可选：probe-reviewers 预检 JSON")
    parser.add_argument("--root", default=str(ROOT), help="仓库根目录（测试可指定临时目录）")
    parser.add_argument("--dry-run", action="store_true", help="只校验并打印计划，不写文件")
    parser.add_argument(
        "--verify-digest",
        action="store_true",
        help="并入前按当前 cases/<case> 工程重算盲审摘要指纹并与记录比对",
    )
    parser.add_argument("--json", help="把合并报告写入该路径")
    parser.add_argument(
        "--min-reviewers",
        type=int,
        default=None,
        help="可选：每条候选至少需要的有效复核员人数（>=3，透传给记录审计器；缺省要求全员通过）",
    )
    args = parser.parse_args(argv)

    try:
        manifest_pre = _load_json(Path(args.manifest).resolve())
        raw_targets_pre = manifest_pre.get("targets") if isinstance(manifest_pre, dict) else []
        if not isinstance(raw_targets_pre, list):
            raw_targets_pre = []
        pre_cases = [
            str(t.get("case", "")) for t in (raw_targets_pre or []) if isinstance(t, dict)
        ]
        manifest_abs = Path(args.manifest).resolve()
        extra_protected: list[tuple[str, Path]] = []
        for t in raw_targets_pre or []:
            if isinstance(t, dict) and isinstance(t.get("assertions_file"), str):
                rel_a = t["assertions_file"]
                ap = Path(rel_a)
                if not ap.is_absolute():
                    ap = manifest_abs.parent / ap
                extra_protected.append((f"staged 断言集 {rel_a}", ap.resolve()))
        src_pre = manifest_pre.get("source_candidates") if isinstance(manifest_pre, dict) else None
        if isinstance(src_pre, str) and src_pre.strip():
            sp = Path(src_pre)
            if not sp.is_absolute():
                sp = manifest_abs.parent / sp
            extra_protected.append(("source_candidates 候选档案", sp.resolve()))
        _guard_report_output(
            args.json,
            manifest_path=manifest_abs,
            preflight_path=Path(args.preflight).resolve() if args.preflight else None,
            records_dir=Path(args.records_dir).resolve(),
            root=Path(args.root).resolve(),
            cases=pre_cases,
            extra_protected=extra_protected,
        )
    except (ValueError, OSError, TypeError, KeyError, RecursionError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1

    try:
        mc_kw: dict = {}
        if args.min_reviewers is not None:
            mc_kw["min_reviewers"] = args.min_reviewers
        report = merge_candidates(
            Path(args.manifest).resolve(),
            Path(args.records_dir).resolve(),
            preflight_path=Path(args.preflight).resolve() if args.preflight else None,
            root=Path(args.root).resolve(),
            dry_run=args.dry_run,
            verify_digest=args.verify_digest,
            **mc_kw,
        )
    except (ValueError, OSError, TypeError, KeyError, RecursionError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 1

    if args.json:
        try:
            _write_json_atomic(Path(args.json), report)
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            done_state = "dry-run 已完成" if report["dry_run"] else "合并已完成"
            print(f"错误: {done_state}，但合并报告写入失败: {exc}", file=sys.stderr)
            return 1
    for t in report["targets"]:
        mode = "DRY_RUN" if report["dry_run"] else "MERGED"
        print(
            f"[{mode}] {t['case']}: 待并入 {len(t['would_add'])} 条，"
            f"已存在跳过 {len(t['skipped_existing'])} 条"
        )
    s = report["summary"]
    verb = "将并入" if report["dry_run"] else "已并入"
    print(
        f"MERGE_EXPANSION: {verb} {s['would_add']} 条候选 / {s['cases']} 个案例"
        f"（已存在跳过 {s['skipped_existing']}，候选合计 {s['total_candidates']}）"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())