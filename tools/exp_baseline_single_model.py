"""单模型自查基线实验（真实模型调用）。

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
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "src"))

from assertboard.baseline import (  # noqa: E402
    load_signatures,
    render_report,
    rescore_study,
    run_single_model_baseline,
)
from assertboard.llm.provider import chat  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="单模型自查基线实验")
    ap.add_argument("--case", default="cases/breath-led")
    ap.add_argument(
        "--signatures", default="docs/baselines/signatures-breath-led.json"
    )
    ap.add_argument(
        "--model",
        action="append",
        help="provider/model，可重复；每个模型是一条独立基线",
    )
    ap.add_argument("--out", default="docs/baselines/single-model")
    ap.add_argument("--work", default="tmp/baseline-work")
    ap.add_argument("--keep", action="store_true", help="保留变体目录")
    ap.add_argument("--timeout", type=float, default=180.0)
    ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument(
        "--rescore",
        action="store_true",
        help="不调用模型：用 <out>/result.json 里已归档的 findings 按当前签名与规则重算",
    )
    args = ap.parse_args()

    os.makedirs(args.out, exist_ok=True)
    result_path = os.path.join(args.out, "result.json")
    report_path = os.path.join(args.out, "report.md")

    if args.rescore:
        with open(result_path, encoding="utf-8") as f:
            study = json.load(f)
        study = rescore_study(study, load_signatures(args.signatures))
        with open(result_path, "w", encoding="utf-8") as f:
            json.dump(study, f, ensure_ascii=False, indent=2)
        with open(report_path, "w", encoding="utf-8") as f:
            f.write(render_report(study))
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
        print("必须给至少一个 --model（或使用 --rescore）", file=sys.stderr)
        return 2

    models: list[tuple[str, str]] = []
    for item in args.model:
        if "/" not in item:
            print(f"模型必须写成 provider/model: {item}", file=sys.stderr)
            return 2
        provider, model = item.split("/", 1)
        models.append((provider.strip(), model.strip()))

    raw_dir = os.path.join(args.out, "raw")
    os.makedirs(raw_dir, exist_ok=True)

    study = run_single_model_baseline(
        args.case,
        args.signatures,
        models,
        call=chat,
        work_dir=args.work,
        keep=args.keep,
        timeout=args.timeout,
        max_tokens=args.max_tokens,
    )

    # 原始响应单独落盘：result.json 里只留指针，避免报告被长文本淹没
    for rec in study["variants"]:
        for mr in rec.get("model_results", []):
            raw = mr.pop("raw_response", None)
            if raw is None:
                continue
            safe = mr["reviewer"].replace("/", "_")
            fname = f"{safe}__{rec['defect_id']}.json"
            with open(os.path.join(raw_dir, fname), "w", encoding="utf-8") as f:
                json.dump(
                    {
                        "reviewer": mr["reviewer"],
                        "defect_id": rec["defect_id"],
                        "digest_sha256": mr.get("digest_sha256"),
                        "raw_response": raw,
                    },
                    f,
                    ensure_ascii=False,
                    indent=2,
                )
            mr["raw_response_file"] = f"raw/{fname}"

    with open(result_path, "w", encoding="utf-8") as f:
        json.dump(study, f, ensure_ascii=False, indent=2)
    with open(report_path, "w", encoding="utf-8") as f:
        f.write(render_report(study))

    print(f"真实模型调用 {study['real_model_calls']} 次")
    for name, slot in study["summary"]["per_model"].items():
        print(
            f"  {name}: 检出 {len(slot['detected'])}/{study['summary']['injected_total']}"
            f"（{slot['detection_rate']}），漏检 {slot['missed']}，"
            f"对照组误报 {slot['control_false_positives']}，"
            f"命中已知真实违反 {slot['control_known_real_recall']}，"
            f"失败调用 {len(slot['errors'])}"
        )
    print(f"报告: {os.path.join(args.out, 'report.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
