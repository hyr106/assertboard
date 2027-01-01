#!/usr/bin/env python3
"""生成并校验阶段 4「49 类补满 5 厂商 + 16 厂商同版本×同样例兼容性」离线执行计划。

零外部依赖、零真实 API 调用：
  python tools/plan_stage4_compat.py          # 写入 docs/stage4-compat-plan.md
  python tools/plan_stage4_compat.py --check  # 校验现行文档是否与仓库事实一致
  python tools/plan_stage4_compat.py --json P # 原子写入 JSON 计划
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
SRC = REPO / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from assertboard.llm.provider import PROVIDERS  # noqa: E402

HISTORICALLY_VERIFIED = ("deepseek", "gemini", "minimax", "moonshot", "zeoapi")
STANDARD_COMPAT_CASE = "i2c-pullup-min"
OUT_MD = REPO / "docs" / "stage4-compat-plan.md"


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".stage4-plan-", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp_name, str(path))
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


def _load_case_assertions(root: Path, case_name: str) -> list[dict[str, Any]]:
    data = json.loads(
        (root / "cases" / case_name / "assertions.json").read_text(encoding="utf-8-sig"),
        object_pairs_hook=_unique_json_fields,
    )
    return [a for a in data.get("assertions", []) if isinstance(a, dict) and a.get("id") and a.get("kind")]


def _pick_case_and_id(
    root: Path,
    kind: str,
    local_cases: list[str],
    blind_cases: set[str],
    cache: dict[str, list[dict[str, Any]]],
) -> tuple[str, str] | None:
    preferred = [c for c in local_cases if c in blind_cases]
    for case in preferred:
        if case not in cache:
            cache[case] = _load_case_assertions(root, case)
        for a in cache[case]:
            if a.get("kind") == kind:
                return case, str(a["id"])
    return None


def build_stage4_compat_plan(root: str | Path = REPO) -> dict[str, Any]:
    root_p = Path(root)
    cov_path = root_p / "docs" / "crosscheck-coverage" / "summary.json"
    cov = json.loads(
        cov_path.read_text(encoding="utf-8-sig"),
        object_pairs_hook=_unique_json_fields,
    )
    blind_cases = set((cov.get("blind_capable_cases") or {}).keys())

    sub5 = [k for k in (cov.get("kinds") or []) if int(k.get("vendor_count", 0)) < 5]
    sub5.sort(key=lambda x: str(x.get("kind", "")))

    cache: dict[str, list[dict[str, Any]]] = {}
    reviewer_by_vendor = {
        "deepseek": "deepseek/deepseek-chat",
        "gemini": "gemini/gemini-4-neon",
        "minimax": "minimax/minimax-m4",
        "moonshot": "moonshot/kimi-k3",
        "zeoapi": "zeoapi/gpt-6.2-astra",
    }

    # 按 (case, missing_vendors_tuple) 分组，最小化重复调用
    case_vendor_ids: dict[tuple[str, str], dict[str, Any]] = {}
    unmapped: list[str] = []
    missing_vendor_counts: dict[str, int] = {}
    for entry in sub5:
        kind = str(entry.get("kind", ""))
        have = {str(r).split("/", 1)[0] for r in (entry.get("reviewers") or [])}
        missing = sorted(set(HISTORICALLY_VERIFIED) - have)
        picked = _pick_case_and_id(root_p, kind, list(entry.get("local_cases") or []), blind_cases, cache)
        if picked is None:
            unmapped.append(kind)
            continue
        case, aid = picked
        for v in missing:
            missing_vendor_counts[v] = missing_vendor_counts.get(v, 0) + 1
            slot = case_vendor_ids.setdefault(
                (case, v),
                {"case": case, "vendor": v, "reviewer": reviewer_by_vendor[v], "ids": [], "kinds": []},
            )
            if aid not in slot["ids"]:
                slot["ids"].append(aid)
            if kind not in slot["kinds"]:
                slot["kinds"].append(kind)

    topup_batches: list[dict[str, Any]] = []
    total_base = 0
    for (case, vendor) in sorted(case_vendor_ids):
        slot = case_vendor_ids[(case, vendor)]
        ids = sorted(slot["ids"])
        base = len(ids)
        worst = base * 2
        total_base += base
        topup_batches.append({
            "case": case,
            "vendor": vendor,
            "reviewer": slot["reviewer"],
            "assertion_ids": ids,
            "kinds": sorted(slot["kinds"]),
            "base_calls": base,
            "worst_case_calls": worst,
        })

    # 16 厂商同版本 × 同样例兼容性计划（对齐专家评审兼容性加分规则）
    std_assertions = _load_case_assertions(root_p, STANDARD_COMPAT_CASE)
    std_ids = [str(a["id"]) for a in std_assertions[:5]]
    providers_table: list[dict[str, Any]] = []
    for name in sorted(PROVIDERS):
        spec = PROVIDERS[name]
        providers_table.append({
            "provider": name,
            "default_model": spec.default_model,
            "key_env": spec.key_env or "（无需 Key）",
            "requires_api_key": bool(spec.requires_api_key),
            "already_verified": name in HISTORICALLY_VERIFIED,
            "priority": "0（本地免费）" if not spec.requires_api_key else (
                "1（已验证 5 家）" if name in HISTORICALLY_VERIFIED else "2（扩展加分）"
            ),
            "sample_case": STANDARD_COMPAT_CASE,
            "sample_ids": std_ids,
            "archive_path": f"docs/crosscheck-runs/compat-2027-02/{name}.record.json",
        })

    return {
        "schema": 1,
        "total_kinds": int(cov.get("total_kinds", 0)),
        "covered_5_vendor": int(cov.get("total_kinds", 0)) - len(sub5),
        "sub5_kinds": len(sub5),
        "unmapped_kinds": unmapped,
        "missing_vendor_counts": dict(sorted(missing_vendor_counts.items())),
        "topup_base_calls": total_base,
        "topup_worst_case_calls": total_base * 2,
        "topup_batches": topup_batches,
        "standard_sample": {
            "case": STANDARD_COMPAT_CASE,
            "assertion_ids": std_ids,
            "digest_chars": int((cov.get("blind_capable_cases") or {}).get(STANDARD_COMPAT_CASE, 0)),
        },
        "registered_providers_count": len(providers_table),
        "providers": providers_table,
    }


def render_stage4_compat_markdown(plan: dict[str, Any]) -> str:
    miss_str = "、".join(f"`{k}` 缺 {v} 类" for k, v in plan["missing_vendor_counts"].items())
    lines = [
        "# 阶段 4 离线准备清单：49 类补满 5 厂商 + 16 厂商同版本兼容性验证",
        "",
        "> 本文件由 `python tools/plan_stage4_compat.py` 确定性生成（`--check` 防漂移），**不含任何真实 API 调用**。",
        "> 执行窗口：**2027-02-01 ～ 2027-02-05**（此前不调用任何真实模型 API）。",
        "",
        "## 一、5 厂商盲审覆盖补齐总览",
        "",
        f"- 现行断言总数：**{plan['total_kinds']} 类**（已 5 厂商覆盖：**{plan['covered_5_vendor']} 类**，待补齐：**{plan['sub5_kinds']} 类**，未映射：**{len(plan['unmapped_kinds'])} 类**）",
        f"- 缺失厂商分布：{miss_str}",
        f"- 最小化补齐预算：基础调用 **{plan['topup_base_calls']} 次**，含矛盾复核最坏上限 **{plan['topup_worst_case_calls']} 次**",
        "",
        "### 分案例 × 缺失厂商补齐批次",
        "",
        "| 案例 | 缺失复核员 | 补齐断言数 | 涉及 kind 数 | 基础调用 | 最坏调用（×2） | `--ids` |",
        "|---|---|---:|---:|---:|---:|---|",
    ]
    for b in plan["topup_batches"]:
        ids_s = ",".join(b["assertion_ids"])
        lines.append(
            f"| `{b['case']}` | `{b['reviewer']}` | {len(b['assertion_ids'])} | {len(b['kinds'])} | "
            f"{b['base_calls']} | {b['worst_case_calls']} | `{ids_s}` |"
        )

    ss = plan["standard_sample"]
    sample_ids_s = ",".join(ss["assertion_ids"])
    lines += [
        "",
        "## 二、同版本 × 同样例多厂商兼容性加分计划（对齐专家评审规则）",
        "",
        "官方专家评审明确：「**使用同一作品版本和同一组测试样例验证不同厂商，只统计实测通过的厂商，同一家厂商只计一次；鼓励挑战兼容十余家。**」",
        "",
        f"- 固定标准样例：`cases/{ss['case']}`（盲审摘要约 `{ss['digest_chars']}` 字符，轻量快速）",
        f"- 固定断言子集：`{sample_ids_s}`（{len(ss['assertion_ids'])} 条）",
        f"- 已注册厂商总数：**{plan['registered_providers_count']} 家**（含本地免 Key `ollama`）",
        "",
        "| 厂商 | 默认模型 | 环境变量 | 需 Key | 优先级 | 归档路径模板 |",
        "|---|---|---|---|---|---|",
    ]
    for p in plan["providers"]:
        req = "是" if p["requires_api_key"] else "否（本地）"
        lines.append(
            f"| `{p['provider']}` | `{p['default_model']}` | `{p['key_env']}` | {req} | {p['priority']} | `{p['archive_path']}` |"
        )

    lines += [
        "",
        "### 阶段 4 统一执行命令模板（2027-02-01 后执行）",
        "",
        "```bash",
        "# 1. 先做 1 次预检（确认余额与连通性，不重试）",
        "python -m assertboard probe-reviewers --reviewer ollama/qwen2.5:7b --timeout 60 --json .verify/probe-ollama.json",
        "",
        "# 2. 同一作品版本 × 同一组样例（建议每次搭配 1 个已验证对照复核员，保持交叉验证 ≥2 家）",
        f"python -m assertboard crosscheck cases/{ss['case']} \\",
        f"  --ids {sample_ids_s} \\",
        "  --reviewer deepseek/deepseek-chat \\",
        "  --reviewer <目标厂商>/<模型名> \\",
        "  --blind --retries 0 --max-calls 20 \\",
        "  --json .verify/compat/<目标厂商>.json \\",
        "  --record docs/crosscheck-runs/compat-2027-02/<目标厂商>.record.json",
        "```",
        "",
        "### 一键计划预览 / 核验脚本（零 API 调用）",
        "",
        "```bash",
        "python tools/run_stage4_compat.py --mode topup --dry-run",
        "python tools/run_stage4_compat.py --mode compat --providers ollama,deepseek --dry-run",
        "python tools/run_stage4_compat.py --mode verify-compat --records-dir docs/crosscheck-runs/compat-2027-02",
        "```",
        "",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成/校验阶段 4 离线补齐与 16 厂商兼容性计划")
    parser.add_argument("--check", action="store_true", help="只读校验 docs/stage4-compat-plan.md 是否最新")
    parser.add_argument("--json", dest="json_out", help="可选：把 JSON 计划原子写入指定路径")
    args = parser.parse_args(argv)

    plan = build_stage4_compat_plan(REPO)
    md = render_stage4_compat_markdown(plan)

    if args.json_out:
        out_p = Path(args.json_out)
        if out_p.exists() and out_p.is_dir():
            print(f"错误: --json 目标是目录: {out_p}", file=sys.stderr)
            return 2
        _write_text_atomic(out_p, json.dumps(plan, ensure_ascii=False, indent=2) + "\n")

    if args.check:
        if not OUT_MD.is_file():
            print("STAGE4_COMPAT_PLAN: FAIL — 缺少 docs/stage4-compat-plan.md")
            return 1
        existing = OUT_MD.read_text(encoding="utf-8")
        if existing != md:
            print("STAGE4_COMPAT_PLAN: FAIL — docs/stage4-compat-plan.md 与仓库事实不一致，请重跑 python tools/plan_stage4_compat.py")
            return 1
        print(
            f"STAGE4_COMPAT_PLAN: PASS (sub5={plan['sub5_kinds']}, unmapped={len(plan['unmapped_kinds'])}, "
            f"providers={plan['registered_providers_count']}, base_calls={plan['topup_base_calls']})"
        )
        return 0

    _write_text_atomic(OUT_MD, md)
    print(
        f"已写入 {OUT_MD}: sub5={plan['sub5_kinds']}, batches={len(plan['topup_batches'])}, "
        f"base_calls={plan['topup_base_calls']}, worst={plan['topup_worst_case_calls']}, "
        f"providers={plan['registered_providers_count']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
