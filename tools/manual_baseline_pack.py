"""人工核对基线：生成盲评包 / 给填好的盲评包打分。

盲评：评审员拿到的是中性编号（V01…）与数据摘要，**不知道**该变体注入了什么缺陷，
也不知道哪个是对照组；``key.json`` 由实验方保管，不得给评审员。

用法（仓库根目录）：

    # 1. 生成盲评包
    PYTHONPATH=src python tools/manual_baseline_pack.py prepare \
        --case cases/breath-led \
        --signatures docs/baselines/signatures-breath-led.json \
        --out docs/baselines/manual-pack

    # 2. 评审员逐个填写 <out>/V??/findings.json 后打分
    #    （空白表单会被当成「没发现问题」，所以未填完时 score 直接拒绝出分）
    PYTHONPATH=src python tools/manual_baseline_pack.py score \
        --pack docs/baselines/manual-pack \
        --signatures docs/baselines/signatures-breath-led.json \
        --out docs/baselines/manual-pack-result.json
"""

from __future__ import annotations

import argparse
import json
import os
import sys

_TOOLS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(_TOOLS_DIR, "..", "src"))
sys.path.insert(0, _TOOLS_DIR)

from assertboard.baseline import prepare_manual_pack, score_manual_pack  # noqa: E402
from _atomic_io import write_text_atomic  # noqa: E402


def main() -> int:
    ap = argparse.ArgumentParser(description="人工核对基线：盲评包")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("prepare", help="生成盲评包")
    p.add_argument("--case", default="cases/breath-led")
    p.add_argument("--signatures", default="docs/baselines/signatures-breath-led.json")
    p.add_argument("--out", default="docs/baselines/manual-pack")
    p.add_argument("--work", default="tmp/manual-work")
    p.add_argument("--seed", type=int, default=20261205)

    s = sub.add_parser("score", help="给填好的盲评包打分")
    s.add_argument("--pack", default="docs/baselines/manual-pack")
    s.add_argument("--signatures", default="docs/baselines/signatures-breath-led.json")
    s.add_argument("--out", default="docs/baselines/manual-pack-result.json")
    s.add_argument(
        "--allow-incomplete",
        action="store_true",
        help="仍有空白表单时也照常出分（仅用于调试；正式结果不得使用）",
    )

    args = ap.parse_args()

    if args.cmd == "prepare":
        info = prepare_manual_pack(
            args.case, args.signatures, args.out, work_dir=args.work, seed=args.seed
        )
        print(f"盲评包已生成: {info['out_dir']}")
        print(f"编号: {', '.join(info['labels'])}")
        print(f"设计意图（随包发出）: {info['intent_path']}")
        print(f"评审须知（随包发出）: {info['guide_path']}")
        print(f"key 必须由实验方保管，不得交给评审员: {info['key_path']}")
        if info["errors"]:
            print(f"警告：{len(info['errors'])} 个变体生成失败")
        return 0

    result = score_manual_pack(args.pack, args.signatures)

    if result["incomplete"] and not args.allow_incomplete:
        print(
            f"未出分：{len(result['unfilled_labels'])}/{result['forms_total']} 份表单仍是空白"
            f"（{', '.join(result['unfilled_labels'])}）。"
        )
        print("空白表单会被当成「没发现问题」，因此不允许生成结果文件。")
        print("请评审员填完后再跑；调试可加 --allow-incomplete。")
        return 2

    write_text_atomic(args.out, json.dumps(result, ensure_ascii=False, indent=2))
    slot = result["summary"]["per_model"].get("manual", {})
    print(
        f"检出 {len(slot.get('detected', []))}/{result['summary']['injected_total']}"
        f"，漏检 {slot.get('missed')}，对照组误报 {slot.get('control_false_positives')}"
    )
    print(f"结果: {args.out}")
    if result["incomplete"]:
        print("警告：本次结果含空白表单（--allow-incomplete），不得作为正式基线。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
