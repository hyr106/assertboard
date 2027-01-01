"""单模型自查基线实验（真实模型调用，支持预算上限与断点续跑）。

基线定义：模型只拿到「设计意图 + 工程数据摘要」，不接触本引擎的断言集与任何判定结果，
自行报出缺陷；再用与注入实验同一批缺陷、同一套签名规则打分。

用法（仓库根目录）：

    PYTHONPATH=src python tools/exp_baseline_single_model.py \
        --case cases/breath-led \
        --signatures docs/baselines/signatures-breath-led.json \
        --model deepseek/deepseek-chat \
        --model zeoapi/gpt-6.2-astra \
        --out docs/baselines/single-model

每个模型独立构成一条「单模型自查」基线；不做多模型汇总，也不参考引擎判定。
原始响应全部落盘到 ``<out>/raw/``，便于人工复核命中判定是否合理。

稳健性：
- 运行期间每完成一个变体原子写 ``<out>/result.partial.json`` 与对应 ``raw/*.json`` 检查点，
  全部槽位成功完成后才写正式 ``result.json`` / ``report.md`` 并清理 ``result.partial.json``，
  半成品绝不污染正式报告；中断或存在失败/预算跳过时返回非零退出码并提示 ``--resume`` 续跑。
- 真实 ``chat`` 通道强制 ``transport_retries=0``，重试只由 ``--retries`` 显式控制并计入
  ``--max-calls`` 预算；欠费与鉴权/模型不存在分别触发该模型后续槽位的配额/请求熔断跳过。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import sys
from typing import Any

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.baseline import (  # noqa: E402
    BaselineError,
    load_signatures,
    render_report,
    rescore_study,
    run_single_model_baseline,
)
from assertboard.cli import _write_text_atomic  # noqa: E402
from assertboard.llm.provider import chat  # noqa: E402


def _paths_overlap(a: str, b: str) -> bool:
    """判断两个路径经 realpath 解析后是否相同或存在包含关系（跨盘安全返回 False）。"""
    try:
        ra = os.path.normcase(os.path.realpath(os.path.abspath(a)))
        rb = os.path.normcase(os.path.realpath(os.path.abspath(b)))
        if ra == rb:
            return True
        common = os.path.commonpath([ra, rb])
        return os.path.normcase(common) in (ra, rb)
    except ValueError:
        return False


def _safe_str(value: Any) -> str:
    try:
        return str(value)
    except Exception:
        return f"<{type(value).__name__}>"


def _safe_stem(text: str) -> str:
    raw_text = _safe_str(text)
    cleaned = re.sub(r"[^0-9A-Za-z_.-]", "_", raw_text).strip(".")
    if len(cleaned) > 64:
        # 长模型名截断并拼摘要，防止 Windows 单段文件名超 255 字符报 WinError 206 拖垮整批实验
        digest = hashlib.sha256(raw_text.encode("utf-8", errors="replace")).hexdigest()[:8]
        cleaned = f"{cleaned[:55]}_{digest}"
    return cleaned or "item"


def _unique_json_fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _load_json_dict(path: str) -> dict[str, Any]:
    try:
        with open(path, encoding="utf-8-sig") as f:
            doc = json.load(f, object_pairs_hook=_unique_json_fields)
    except (OSError, UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise BaselineError(f"归档 JSON 不可读或已损坏: {path}（{type(exc).__name__}）") from exc
    if not isinstance(doc, dict):
        raise BaselineError(f"归档顶层不是 JSON 对象: {path}")
    return doc


def _raw_filename_for(
    reviewer: Any,
    defect_id: Any,
    raw_dir: str,
    claimed: dict[str, tuple[str, str]],
) -> str:
    """为 raw 响应分配不互相覆盖的文件名。

    不同 provider/model 字符串可能被 _safe_stem 净化成同一 stem（如 a/b_c 与 a_b/c），
    在本轮内或磁盘已有其他模型的同名文件时追加稳定摘要后缀，绝不互相覆盖原始证据。
    """
    rev_key = _safe_str(reviewer)
    def_key = _safe_str(defect_id)
    base = f"{_safe_stem(rev_key)}__{_safe_stem(def_key)}.json"
    digest = hashlib.sha256(f"{rev_key}\n{def_key}".encode("utf-8", errors="replace")).hexdigest()[:10]
    stem = base[:-5]
    candidate = base
    for attempt in range(3):
        key = os.path.normcase(candidate)
        owner = claimed.get(key)
        disk_conflict = False
        path = os.path.join(raw_dir, candidate)
        if owner is None and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8-sig") as f:
                    prev = json.load(f, object_pairs_hook=_unique_json_fields)
                if not isinstance(prev, dict) or (
                    isinstance(prev.get("reviewer"), str) and prev["reviewer"] != rev_key
                ):
                    disk_conflict = True
            except (OSError, UnicodeDecodeError, ValueError, RecursionError):
                disk_conflict = True
        if (owner is None or owner == (rev_key, def_key)) and not disk_conflict:
            claimed[key] = (rev_key, def_key)
            return candidate
        candidate = f"{stem}__{digest}.json" if attempt == 0 else f"{stem}_{digest}_{attempt}.json"
    claimed[os.path.normcase(candidate)] = (rev_key, def_key)
    return candidate


def _persist_study(
    study: dict[str, Any],
    *,
    out_dir: str,
    raw_dir: str,
    partial: bool,
) -> None:
    """把 study 落盘（不动内存原对象）：原始响应写 raw/ 并在副本中换成指针。

    partial=True 只更新 ``result.partial.json``（不碰正式 ``result.json``/``report.md``）；
    partial=False 写正式文件并清理 ``result.partial.json``。全部使用原子写且 ``allow_nan=False``。
    """
    os.makedirs(out_dir, exist_ok=True)
    os.makedirs(raw_dir, exist_ok=True)
    detached: dict[str, Any] = dict(study)
    out_variants: list[dict[str, Any]] = []
    claimed_raw: dict[str, tuple[str, str]] = {}
    for rec in study.get("variants", []):
        if not isinstance(rec, dict):
            out_variants.append(rec)
            continue
        rec_copy = dict(rec)
        mrs_out: list[Any] = []
        for mr in rec.get("model_results", []) or []:
            if not isinstance(mr, dict):
                mrs_out.append(mr)
                continue
            mr_copy = dict(mr)
            raw = mr_copy.pop("raw_response", None)
            if isinstance(raw, str):
                fname = _raw_filename_for(
                    mr.get("reviewer", "unknown"), rec.get("defect_id", "unknown"), raw_dir, claimed_raw
                )
                raw_path = os.path.join(raw_dir, fname)
                _write_text_atomic(
                    raw_path,
                    json.dumps(
                        {
                            "reviewer": mr.get("reviewer"),
                            "defect_id": rec.get("defect_id"),
                            "digest_sha256": mr.get("digest_sha256"),
                            "raw_response": raw,
                        },
                        ensure_ascii=False,
                        indent=2,
                        allow_nan=False,
                    )
                    + "\n",
                )
                mr_copy["raw_response_file"] = f"raw/{fname}"
            mrs_out.append(mr_copy)
        if isinstance(rec.get("model_results"), list):
            rec_copy["model_results"] = mrs_out
        out_variants.append(rec_copy)
    detached["variants"] = out_variants

    text = json.dumps(detached, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    if partial:
        _write_text_atomic(os.path.join(out_dir, "result.partial.json"), text)
        return

    # 先渲染报告再写正式文件：渲染失败时不留下「新 result.json + 旧 report.md」的不一致组合
    report_text = render_report(study)
    result_path = os.path.join(out_dir, "result.json")
    _write_text_atomic(result_path, text)
    _write_text_atomic(os.path.join(out_dir, "report.md"), report_text)
    partial_path = os.path.join(out_dir, "result.partial.json")
    if os.path.isfile(partial_path):
        os.remove(partial_path)


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="单模型自查基线实验")
    ap.add_argument("--case", default="cases/breath-led")
    ap.add_argument(
        "--signatures", default="docs/baselines/signatures-breath-led.json"
    )
    ap.add_argument(
        "--model",
        action="append",
        help="provider/model，可重复（不可重复同一模型）；每个模型是一条独立基线",
    )
    ap.add_argument("--out", default="docs/baselines/single-model")
    ap.add_argument("--work", default="tmp/baseline-work")
    ap.add_argument("--keep", action="store_true", help="保留变体目录")
    ap.add_argument("--timeout", type=float, default=180.0)
    ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument(
        "--max-calls",
        type=int,
        default=0,
        help="本轮累计发起的模型调用次数硬上限（含重试；0 表示不限）",
    )
    ap.add_argument(
        "--retries",
        type=int,
        default=0,
        help="瞬态错误（超时/5xx/429）额外重试次数（0~10，默认 0 不重试）；欠费/401/超限不重试",
    )
    ap.add_argument(
        "--retry-delay",
        type=float,
        default=2.0,
        help="瞬态重试基础退避秒数（默认 2.0；429 带 Retry-After 时取较大值）",
    )
    ap.add_argument(
        "--resume",
        action="store_true",
        help="从 <out>/result.partial.json（优先）或 <out>/result.json 恢复摘要未变的已完成槽位",
    )
    ap.add_argument(
        "--allow-partial",
        action="store_true",
        help="允许部分槽位失败/跳过/预算未完成时仍以退出码 0 结束（默认返回 1 提示续跑）",
    )
    ap.add_argument(
        "--rescore",
        action="store_true",
        help="不调用模型：用 <out>/result.json 里已归档的 findings 按当前签名与规则重算",
    )
    return ap.parse_args(argv)


def _run_main(args: argparse.Namespace) -> int:
    if isinstance(args.max_calls, bool) or not isinstance(args.max_calls, int) or args.max_calls < 0:
        raise BaselineError(f"--max-calls 必须 >= 0 且为整数，实际 {_safe_str(args.max_calls)}")
    if isinstance(args.retries, bool) or not isinstance(args.retries, int) or not (0 <= args.retries <= 10):
        raise BaselineError(f"--retries 必须是 0~10 之间的整数，实际 {_safe_str(args.retries)}")
    try:
        delay_val = float("nan") if isinstance(args.retry_delay, bool) else float(args.retry_delay)
        delay_ok = math.isfinite(delay_val) and 0.0 <= delay_val <= 300.0
    except (OverflowError, TypeError, ValueError):
        delay_ok = False
    if not delay_ok:
        raise BaselineError(f"--retry-delay 必须在 0~300 之间且有限，实际 {_safe_str(args.retry_delay)}")
    if not args.case or not os.path.isdir(args.case):
        raise BaselineError(f"--case 目录不存在: {args.case}")
    load_signatures(args.signatures)

    for name, val in (("--out", args.out), ("--work", args.work)):
        if not isinstance(val, str) or not val.strip():
            raise BaselineError(f"{name} 必须是非空路径")
        if _paths_overlap(val, args.case):
            raise BaselineError(f"{name}（{val}）不得与源案例目录（{args.case}）相同或互相包含")
    if _paths_overlap(args.work, args.out):
        raise BaselineError(f"--work（{args.work}）与 --out（{args.out}）不得相同或互相嵌套")

    result_path = os.path.join(args.out, "result.json")
    report_path = os.path.join(args.out, "report.md")
    raw_dir = os.path.join(args.out, "raw")
    partial_path = os.path.join(args.out, "result.partial.json")

    if args.rescore:
        if not os.path.isfile(result_path):
            raise BaselineError(f"--rescore 找不到已归档结果: {result_path}")
        study = _load_json_dict(result_path)
        study = rescore_study(study, load_signatures(args.signatures))
        # rescore 模式下 raw_response 不在 result.json 中（已是 raw_response_file 指针），
        # _persist_study 会原样保留指针且不覆盖已有 raw/*.json。
        _persist_study(study, out_dir=args.out, raw_dir=raw_dir, partial=False)
        print("已按当前签名与规则重算（未调用模型）")
        for name, slot in study["summary"]["per_model"].items():
            print(
                f"  {name}: 检出 {len(slot['detected'])}/{study['summary']['injected_total']}"
                f"，对照组误报 {slot['control_false_positives']}，"
                f"命中已知真实违反 {slot['control_known_real_recall']}"
            )
        print(f"报告: {report_path}")
        return 0

    if not args.model:
        raise BaselineError("必须给至少一个 --model（或使用 --rescore）")

    models: list[tuple[str, str]] = []
    for item in args.model:
        if not isinstance(item, str) or "/" not in item:
            raise BaselineError(f"模型必须写成 provider/model: {item}")
        provider, model = item.split("/", 1)
        p, m = provider.strip(), model.strip()
        if not p or not m:
            raise BaselineError(f"provider 或 model 为空: {item}")
        models.append((p, m))

    resume_from = None
    if args.resume:
        if os.path.isfile(partial_path):
            try:
                resume_from = _load_json_dict(partial_path)
            except BaselineError as partial_exc:
                # 中断写检查点或外部损坏时，若已有完整的 result.json 则回退续跑；否则报清晰原因
                if not os.path.isfile(result_path):
                    raise partial_exc from None
                try:
                    resume_from = _load_json_dict(result_path)
                except BaselineError:
                    raise partial_exc from None
                print(
                    "警告: result.partial.json 损坏，已回退使用正式 result.json 作为续跑基线",
                    file=sys.stderr,
                )
        elif os.path.isfile(result_path):
            resume_from = _load_json_dict(result_path)
        else:
            raise BaselineError(
                f"--resume 找不到可续跑归档（既无 {partial_path} 也无 {result_path}）；"
                "如需全新运行请去掉 --resume"
            )

    def _on_update(current: dict[str, Any]) -> None:
        _persist_study(current, out_dir=args.out, raw_dir=raw_dir, partial=True)

    study = run_single_model_baseline(
        args.case,
        args.signatures,
        models,
        call=chat,
        work_dir=args.work,
        keep=args.keep,
        timeout=args.timeout,
        max_tokens=args.max_tokens,
        max_calls=args.max_calls,
        retries=args.retries,
        retry_delay=args.retry_delay,
        resume_from=resume_from,
        on_update=_on_update,
    )

    print(f"真实模型调用 {study['real_model_calls']} 次（本轮累计发起尝试 {study['call_attempts']} 次）")
    for name, slot in study["summary"]["per_model"].items():
        print(
            f"  {name}: 检出 {len(slot['detected'])}/{study['summary']['injected_total']}"
            f"（{slot['detection_rate']}），漏检 {slot['missed']}，"
            f"未成功评估 {slot['not_evaluated_count']}，跳过 {len(slot['skipped'])}，"
            f"对照组误报 {slot['control_false_positives']}，"
            f"命中已知真实违反 {slot['control_known_real_recall']}，"
            f"失败调用 {len(slot['errors'])}"
        )
    print(f"报告: {report_path}")

    incomplete = bool(study["summary"].get("variant_errors"))
    for slot in study["summary"]["per_model"].values():
        if slot.get("errors") or slot.get("skipped") or slot.get("not_evaluated"):
            incomplete = True
    if incomplete and not args.allow_partial:
        # 未完成批次只写 result.partial.json 检查点，绝不覆盖上一次正式的 result.json / report.md
        _persist_study(study, out_dir=args.out, raw_dir=raw_dir, partial=True)
        print(
            "存在失败、跳过、未成功评估或预算未完成的槽位；已完成进度已保存到 result.partial.json，"
            "可修正后用 --resume 续跑（若确认接受部分结果写入正式报告并退出 0 可加 --allow-partial）",
            file=sys.stderr,
        )
        return 1
    _persist_study(study, out_dir=args.out, raw_dir=raw_dir, partial=False)
    return 0


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    try:
        return _run_main(args)
    except (BaselineError, OSError, UnicodeDecodeError, ValueError, TypeError, KeyError, RecursionError) as exc:
        print(f"错误: {_safe_str(exc)}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
