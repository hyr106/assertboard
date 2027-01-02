"""AssertBoard 命令行入口。

用法：
    python -m assertboard run cases/breath-led
    python -m assertboard run cases/breath-led --json out.json --md out.md
    python -m assertboard kinds
    python -m assertboard crosscheck cases/breath-led \
        --reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra

零依赖：仅使用 Python 标准库。
"""

from __future__ import annotations

import argparse
import glob
import json
import math
import os
import sys
import tempfile
from pathlib import Path

from . import __version__, harden_stdio_encoding
from .assertion import Verdict
from .engine import render_markdown, run_case
from .evaluators import available_kinds


def _preflight_directory_target(path: str, label: str) -> None:
    """检查目录型输出目标；路径已存在但不是目录时尽早失败。"""
    if not path:
        return
    target = os.path.abspath(path)
    if os.path.exists(target) and not os.path.isdir(target):
        raise OSError(f"{label}路径已存在但不是目录: {path}")
    if os.path.isdir(target):
        try:
            os.listdir(target)
        except OSError as exc:
            raise OSError(f"{label}目录不可读: {path}: {exc}") from exc


def _clean_output_text(text: str) -> str:
    """把孤立代理字符替换为 '?'，确保文本可按 UTF-8 编码写盘。"""
    try:
        text.encode("utf-8")
        return text
    except UnicodeEncodeError:
        return text.encode("utf-8", errors="replace").decode("utf-8")


def _safe_cli_text(value: object) -> str:
    try:
        text = value if isinstance(value, str) else str(value)
    except Exception:
        text = f"<{type(value).__name__}>"
    return _clean_output_text(text)


def _is_finite_real(value: object) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {_safe_cli_text(k)!r}")
        out[k] = v
    return out


def _preflight_output_target(path: str, label: str) -> None:
    """在发起付费模型调用前检查输出路径；不可写时尽早失败。"""
    if not path:
        return
    try:
        target = os.path.abspath(path)
        if os.path.isdir(target):
            raise OSError(f"{label}路径是目录: {path}")
        directory = os.path.dirname(target) or "."
        try:
            os.makedirs(directory, exist_ok=True)
        except OSError as exc:
            raise OSError(f"{label}目录不可创建: {directory}: {exc}") from exc
        if not os.access(directory, os.W_OK):
            raise OSError(f"{label}目录不可写: {directory}")
    except OSError:
        raise
    except (ValueError, TypeError) as exc:
        raise OSError(f"{label}路径无效: {_safe_cli_text(path)} ({_safe_cli_text(exc)})") from exc


def _norm_path_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _is_path_inside(child: str, parent_dir: str) -> bool:
    """判断 child 是否位于 parent_dir 目录内（含等于目录本身）；跨盘符返回 False。"""
    c = os.path.normcase(os.path.abspath(child))
    p = os.path.normcase(os.path.abspath(parent_dir))
    try:
        return os.path.commonpath([c, p]) == p
    except ValueError:
        return False


def _ensure_parent(path: str) -> None:
    """确保输出文件的父目录存在。

    否则 --json .verify/report.json 在目录不存在时会抛出难以理解的堆栈。
    """
    parent = os.path.dirname(os.path.abspath(path))
    if parent:
        os.makedirs(parent, exist_ok=True)


def _write_text_atomic(path: str, text: str) -> None:
    """原子写入文本输出：中断或失败时不破坏同路径的既有文件。"""
    if not isinstance(path, (str, os.PathLike)):
        raise ValueError(f"输出路径类型无效: {type(path).__name__}")
    try:
        path_s = os.fspath(path)
    except TypeError as exc:
        raise ValueError(f"输出路径对象无效: {type(path).__name__}: {_safe_cli_text(exc)}") from exc
    if not isinstance(path_s, str) or not path_s.strip():
        raise ValueError(f"输出路径必须是非空字符串，实际为 {type(path_s).__name__}")
    if not isinstance(text, str):
        raise ValueError(f"输出内容必须是字符串，实际为 {type(text).__name__}")
    _ensure_parent(path_s)
    directory = os.path.dirname(os.path.abspath(path_s)) or "."
    existing_mode = None
    try:
        existing_mode = os.stat(path_s).st_mode & 0o7777
    except OSError:
        pass
    fd, tmp_path = tempfile.mkstemp(
        prefix=f".{os.path.basename(path_s)}.", suffix=".tmp", dir=directory
    )
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        if existing_mode is not None:
            os.chmod(tmp_path, existing_mode)
        os.replace(tmp_path, path_s)
    except BaseException:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


def _cmd_run(args: argparse.Namespace) -> int:
    case_dir = args.case
    if not os.path.isdir(case_dir):
        print(f"错误: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2

    if getattr(args, "fail_only", False) and getattr(args, "summary_only", False):
        print("错误: --fail-only 与 --summary-only 不能同时指定", file=sys.stderr)
        return 2

    run_outputs = (
        ("--json", getattr(args, "json", None)),
        ("--md", getattr(args, "md", None)),
        ("--html", getattr(args, "html", None)),
    )
    seen_run_out: dict[str, str] = {}
    input_assertions_key = _norm_path_key(args.assertions or os.path.join(case_dir, "assertions.json"))
    for out_flag, out_val in run_outputs:
        if not out_val:
            continue
        key = _norm_path_key(out_val)
        if key == input_assertions_key:
            print(f"错误: {out_flag} 不得覆盖输入断言集文件（{out_val}）", file=sys.stderr)
            return 2
        if key in seen_run_out:
            print(
                f"错误: {seen_run_out[key]} 与 {out_flag} 指向同一文件 {out_val}，会互相覆盖，请改用不同路径",
                file=sys.stderr,
            )
            return 2
        seen_run_out[key] = out_flag

    for target, label in (
        (args.json, "JSON 报告"),
        (args.md, "Markdown 报告"),
        (getattr(args, "html", None), "HTML 报告"),
    ):
        if target:
            try:
                _preflight_output_target(target, label)
            except OSError as exc:
                print(f"错误: {exc}", file=sys.stderr)
                return 2
    try:
        report = run_case(case_dir, args.assertions)
    except FileNotFoundError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"错误: 验收执行失败: {type(exc).__name__}: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    s = report.summary

    try:
        if args.json:
            _write_text_atomic(args.json, _clean_output_text(report.to_json()))
            print(f"JSON 报告已写入: {args.json}")

        if args.md:
            _write_text_atomic(args.md, _clean_output_text(render_markdown(report)))
            print(f"Markdown 报告已写入: {args.md}")

        if getattr(args, "html", None):
            from .html_report import render_html

            _write_text_atomic(
                args.html,
                _clean_output_text(
                    render_html(report, case_dir=args.case, assertion_file=args.assertions)
                ),
            )
            print(f"HTML 交互报告已写入: {args.html}")
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"错误: 无法写入输出文件: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    if not args.quiet:
        fail_only = bool(getattr(args, "fail_only", False))
        summary_only = bool(getattr(args, "summary_only", False))
        print(f"案例: {report.case}")
        print(f"生成时间: {report.generated_at}")
        print()
        print(f"断言总数        {s['total']}")
        print(f"通过 PASS       {s['pass']}")
        print(f"违反 FAIL       {s['fail']}")
        print(f"需人工确认      {s['unverifiable']}")
        if s["error"]:
            print(f"求值错误 ERROR  {s['error']}")
        rel = report.release
        dec = report.decidability
        print(f"投板结论        {rel['label']}（{rel['decision']}）— {rel['reason']}")
        print(f"可判定率        {dec['decidable']}/{dec['total']} ({dec['decidable_rate'] * 100:.1f}%)")
        if rel["blocking_ids"]:
            print(f"阻断项          {', '.join(rel['blocking_ids'])}")
        print()

        if not summary_only:
            fails = [r for r in report.results if r.verdict == Verdict.FAIL]
            if fails:
                print("=== 违反项 ===")
                for r in fails:
                    print(f"[FAIL][{r.severity}] {r.assertion_id}  {r.description}")
                    for v in r.violations:
                        print(f"       {v.describe()}")
                    print()

            if not fail_only:
                unver = [r for r in report.results if r.verdict == Verdict.UNVERIFIABLE]
                if unver:
                    print("=== 需人工确认 ===")
                    for r in unver:
                        tag = f" [{r.reason_code}]" if r.reason_code else ""
                        print(f"[UNVERIFIABLE][{r.severity}]{tag} {r.assertion_id}  {r.description}")
                        if r.remediation:
                            print(f"       补齐建议: {r.remediation}")
                    print()

            errors = [r for r in report.results if r.verdict == Verdict.ERROR]
            if errors:
                print("=== 求值错误 ===")
                for r in errors:
                    print(f"[ERROR] {r.assertion_id}  {r.note}")
                print()

    # 退出码：0 = 无违反无错误；1 = 存在违反或错误
    if s["fail"] or s["error"]:
        return 1
    return 0


def _cmd_diff(args: argparse.Namespace) -> int:
    import json

    from .diff import (
        compare_reports,
        diff_to_sarif,
        junit_for_diff,
        load_report,
        render_diff_markdown,
        write_text,
    )

    out_flags = (
        ("--json", args.json),
        ("--md", args.md),
        ("--html", args.html),
        ("--sarif", args.sarif),
        ("--junit", args.junit),
    )
    seen_out: dict[str, str] = {}
    for out_flag, out_val in out_flags:
        if not out_val:
            continue
        key = _norm_path_key(out_val)
        if key in seen_out:
            print(
                f"错误: {seen_out[key]} 与 {out_flag} 指向同一文件 {out_val}，会互相覆盖，请改用不同路径",
                file=sys.stderr,
            )
            return 2
        seen_out[key] = out_flag
        for in_flag, in_val in (("--old", args.old), ("--new", args.new)):
            if in_val and key == _norm_path_key(in_val):
                print(
                    f"错误: {out_flag} 不得覆盖输入报告 {in_flag}（同一文件 {out_val}）",
                    file=sys.stderr,
                )
                return 2

    for target, label in (
        (args.json, "增量 JSON"),
        (args.md, "增量 Markdown"),
        (args.html, "增量 HTML"),
        (args.sarif, "SARIF"),
        (args.junit, "JUnit"),
    ):
        if target:
            try:
                _preflight_output_target(target, label)
            except OSError as exc:
                print(f"错误: {exc}", file=sys.stderr)
                return 2
    try:
        old = load_report(args.old)
        new = load_report(args.new)
        diff = compare_reports(old, new, fail_on=args.fail_on)
    except (OSError, ValueError, TypeError, RecursionError, OverflowError) as exc:
        print(f"错误: 无法读取报告: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    try:
        if args.json:
            write_text(args.json, json.dumps(diff, ensure_ascii=False, indent=2) + "\n")
            print(f"增量 JSON 已写入: {args.json}")
        if args.md:
            write_text(args.md, render_diff_markdown(diff))
            print(f"增量 Markdown 已写入: {args.md}")
        if args.html:
            from .html_report import render_diff_html

            write_text(args.html, render_diff_html(diff))
            print(f"增量 HTML 已写入: {args.html}")
        if args.sarif:
            write_text(args.sarif, json.dumps(diff_to_sarif(diff), ensure_ascii=False, indent=2) + "\n")
            print(f"SARIF 已写入: {args.sarif}")
        if args.junit:
            write_text(args.junit, junit_for_diff(diff, new))
            print(f"JUnit 已写入: {args.junit}")
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"错误: 无法写入输出文件: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    s = diff["summary"]
    g = diff["gate"]
    print(f"版本对比: {diff['old']['case']} ({diff['old']['generated_at']}) → {diff['new']['case']} ({diff['new']['generated_at']})")
    print(
        f"已修复 {s['fixed']} · 新引入 FAIL {s['new_fail']} · 仍存在 {s['persisting']} · "
        f"新变为 UNVERIFIABLE {s['new_unverifiable']} · 可判定化 {s['unverifiable_resolved']} · "
        f"新增断言 {s['added']} · 移除断言 {s['removed']}"
    )
    print(f"门禁({g['policy']}): {'通过' if g['passed'] else '阻断'} — {g['rule']}")
    return 0 if g["passed"] else 1


def _cmd_gate(args: argparse.Namespace) -> int:
    import json

    from .diff import (
        compare_reports,
        diff_to_sarif,
        gate_report,
        junit_for_diff,
        load_report,
        report_to_junit,
        report_to_sarif,
        write_text,
    )

    seen_gate_out: dict[str, str] = {}
    for out_flag, out_val in (
        ("--json", args.json),
        ("--html", args.html),
        ("--sarif", args.sarif),
        ("--junit", args.junit),
    ):
        if not out_val:
            continue
        key = _norm_path_key(out_val)
        if key in seen_gate_out:
            print(
                f"错误: {seen_gate_out[key]} 与 {out_flag} 指向同一文件 {out_val}，会互相覆盖，请改用不同路径",
                file=sys.stderr,
            )
            return 2
        seen_gate_out[key] = out_flag
        for in_flag, in_val in (("报告", args.report), ("--since", args.since)):
            if in_val and key == _norm_path_key(in_val):
                print(
                    f"错误: {out_flag} 不得覆盖输入报告 {in_flag}（同一文件 {out_val}）",
                    file=sys.stderr,
                )
                return 2

    for target, label in (
        (args.json, "门禁 JSON"),
        (args.html, "门禁 HTML"),
        (args.sarif, "SARIF"),
        (args.junit, "JUnit"),
    ):
        if target:
            try:
                _preflight_output_target(target, label)
            except OSError as exc:
                print(f"错误: {exc}", file=sys.stderr)
                return 2
    diff_for_html: dict | None = None
    try:
        new = load_report(args.report)
        if args.since:
            old = load_report(args.since)
            policy = args.fail_on or "new-fail"
            diff = compare_reports(old, new, fail_on=policy)
            diff_for_html = diff
            payload = {
                "schema": 1,
                "case": new.get("case", ""),
                "generated_at": new.get("generated_at", ""),
                "release": diff["new"]["release"],
                "gate": diff["gate"],
                "diff_summary": diff["summary"],
            }
            sarif_obj = diff_to_sarif(diff)
            junit_text = junit_for_diff(diff, new)
        else:
            policy = args.fail_on or "any-fail"
            payload = gate_report(new, fail_on=policy)
            sarif_obj = report_to_sarif(new)
            junit_text = report_to_junit(new, fail_on=policy)
    except (OSError, ValueError, TypeError, RecursionError, OverflowError) as exc:
        print(f"错误: 无法读取报告: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    try:
        if args.json:
            write_text(args.json, json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        if args.html:
            from .html_report import render_gate_html

            write_text(args.html, render_gate_html(payload, report=new, diff=diff_for_html))
        if args.sarif:
            write_text(args.sarif, json.dumps(sarif_obj, ensure_ascii=False, indent=2) + "\n")
        if args.junit:
            write_text(args.junit, junit_text)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"错误: 无法写入输出文件: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    if not args.quiet:
        g = payload["gate"]
        rel = payload.get("release") or {}
        print(f"案例: {payload.get('case', '')}")
        if rel:
            print(f"投板结论: {rel.get('label', '')}（{rel.get('decision', '')}）— {rel.get('reason', '')}")
        print(f"门禁: {'PASS' if g['passed'] else 'BLOCK'} (policy={g['policy']} · {g['rule']})")
    return 0 if payload["gate"]["passed"] else 1


def _cmd_datasheet(args: argparse.Namespace) -> int:
    """离线抽取数据手册 PDF 的文本与关键参数，并可直接生成/合并 datasheet-snapshot.json。"""
    import json

    from .evidence.datasheet import (
        DatasheetError,
        build_datasheet_part_entry,
        extract_pdf_text,
        load_datasheet_snapshot,
        merge_datasheet_snapshot,
        parse_datasheet_fields,
    )

    if args.merge and not args.snapshot:
        print("错误: --merge 需要与 --snapshot 一起指定要合并的既有手册快照路径", file=sys.stderr)
        return 2
    if args.overwrite_fields and not args.merge:
        print("错误: --overwrite-fields 仅在 --merge 合并已有快照时生效", file=sys.stderr)
        return 2
    if args.snapshot and not args.lcsc:
        print("错误: 使用 --snapshot 生成手册快照必须提供 --lcsc（作为快照 parts 的立创编号键）", file=sys.stderr)
        return 2

    try:
        info = extract_pdf_text(args.pdf)
        parsed = parse_datasheet_fields(info["text"], package=args.package)
        snap_payload = None
        skipped: list[str] = []
        if args.snapshot:
            entry, skipped = build_datasheet_part_entry(
                args.pdf,
                parsed,
                lcsc=args.lcsc,
                mpn=args.mpn or "",
                package=args.package,
                include_conflicted=args.include_conflicted,
            )
            base_snap = None
            if args.merge:
                if not os.path.isfile(args.snapshot):
                    raise DatasheetError(f"--merge 指定的既有快照不存在: {args.snapshot}")
                base_snap = load_datasheet_snapshot(args.snapshot)
            elif os.path.exists(args.snapshot):
                raise DatasheetError(
                    f"目标快照已存在: {args.snapshot}；如需合并到该文件请显式加 --merge（拒绝意外覆盖）"
                )
            snap_payload = merge_datasheet_snapshot(
                base_snap, args.lcsc, entry, overwrite_fields=args.overwrite_fields
            )
    except DatasheetError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2

    payload = {
        "pdf": str(args.pdf),
        "pages_estimate": info["pages_estimate"],
        "chars": info["chars"],
        "package": parsed.get("package", ""),
        "available_packages": parsed.get("available_packages", []),
        "fields": parsed["fields"],
        "conflicts": parsed["conflicts"],
        "superseded": parsed.get("superseded", {}),
        "snippets": parsed["snippets"],
    }
    if args.mpn:
        payload["mpn"] = args.mpn
    if args.lcsc:
        payload["lcsc"] = args.lcsc
    if args.text:
        payload["text"] = info["text"]
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"

    # 先预检全部输出目标，再原子写入，避免写到一半因路径问题失败
    try:
        if args.json:
            _preflight_output_target(args.json, "手册抽取结果")
        if args.snapshot and snap_payload is not None:
            _preflight_output_target(args.snapshot, "数据手册快照")
    except OSError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2

    if args.json:
        try:
            _write_text_atomic(args.json, text)
        except OSError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return 2
        print(f"已抽取手册字段 {len(parsed['fields'])} 个 → {args.json}")
    elif not args.snapshot:
        print(text, end="")

    if args.snapshot and snap_payload is not None:
        try:
            _write_text_atomic(args.snapshot, json.dumps(snap_payload, ensure_ascii=False, indent=2) + "\n")
        except OSError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return 2
        code = args.lcsc.strip().upper()
        part_fields = snap_payload["parts"][code]["fields"]
        print(
            f"已生成数据手册快照（{len(snap_payload['parts'])} 个型号；{code} "
            f"本次写入 {len(part_fields)} 个字段"
            + (f"，封装 {args.package}" if args.package else "")
            + f"）→ {args.snapshot}",
            file=sys.stderr,
        )
        if skipped:
            print(
                "注意: 以下字段存在多个冲突取值，默认未写入快照（断言将如实报 UNVERIFIABLE）："
                + ", ".join(f"{k}={parsed['conflicts'][k]}" for k in skipped)
                + "；确认采用首次值可显式加 --include-conflicted",
                file=sys.stderr,
            )
    if not args.package and payload["available_packages"]:
        print(
            "提示: 手册包含多封装/型号专属行（检测到 "
            + ", ".join(payload["available_packages"][:12])
            + "），可指定 --package <封装> 抽取对应封装的额定功率/电压/热阻",
            file=sys.stderr,
        )
    return 0


def _cmd_supply(args: argparse.Namespace) -> int:
    """从 LCSC 商品页 HTML（离线文件或显式 --fetch 联网）生成 supply-snapshot.json。"""
    import json

    from .evidence.supply import SnapshotError
    from .evidence.supply_fetch import (
        build_supply_snapshot,
        fetch_lcsc_html,
        normalize_lcsc_code,
        parse_lcsc_product_html,
    )

    if not args.lcsc and not args.html:
        print("错误: 请至少提供 --lcsc 或 --html", file=sys.stderr)
        return 2
    if args.lcsc and not args.html and not args.fetch:
        print(
            "错误: 仅给 --lcsc 默认不联网；请显式加 --fetch 在线抓取，或用 --html 指定本地保存的商品页 HTML",
            file=sys.stderr,
        )
        return 2

    try:
        items: list[dict] = []
        for path in args.html or []:
            try:
                with open(path, encoding="utf-8", errors="replace") as f:
                    html_text = f.read(16 * 1024 * 1024 + 1)
            except OSError as exc:
                raise SnapshotError(f"无法读取 HTML 文件 {path}: {exc}") from None
            items.append(parse_lcsc_product_html(html_text, source_url=f"file:{os.path.abspath(path)}"))

        seen_codes = {it["lcsc"] for it in items}
        for code in args.lcsc or []:
            norm = normalize_lcsc_code(code)
            if args.fetch:
                page_html = fetch_lcsc_html(norm, timeout=args.timeout)
                items.append(parse_lcsc_product_html(page_html, expected_lcsc=norm))
                seen_codes.add(norm)
            elif norm not in seen_codes:
                raise SnapshotError(f"--lcsc {norm} 未在任何 --html 文件中找到（且未指定 --fetch）")

        merge_path = None
        if args.merge:
            if not args.json or not os.path.isfile(args.json):
                raise SnapshotError("--merge 需要 --json 指向一个已存在的供应快照文件")
            merge_path = args.json

        snapshot = build_supply_snapshot(items, merge_path=merge_path)
    except SnapshotError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2

    text = json.dumps(snapshot, ensure_ascii=False, indent=2) + "\n"
    if args.json:
        try:
            _preflight_output_target(args.json, "供应快照 JSON")
            _write_text_atomic(args.json, text)
        except OSError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return 2
        print(
            f"已生成供应快照（{len(snapshot['parts'])} 个型号，币种 {snapshot['currency']}）→ {args.json}",
            file=sys.stderr,
        )
    else:
        print(text, end="")
    return 0


def _cmd_spice(args: argparse.Namespace) -> int:
    """解析 SPICE 工作点结果（JSON 或 ngspice 文本输出）并输出统一快照 JSON。"""
    import json

    from .evidence.spice import SpiceError, load_operating_point

    try:
        result = load_operating_point(args.file)
    except SpiceError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    payload = {"source": str(args.file), **result}
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    if args.json:
        try:
            _preflight_output_target(args.json, "工作点 JSON")
            _write_text_atomic(args.json, text)
        except OSError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return 2
        print(f"节点 {len(result['nodes'])} 个 / 支路 {len(result['currents'])} 个 → {args.json}")
    else:
        print(text, end="")
    return 0


def _cmd_format_check(args: argparse.Namespace) -> int:
    import json

    from .evidence.format_check import validate_project

    if args.json:
        try:
            _preflight_output_target(str(args.json), "格式校验报告")
        except OSError as exc:
            print(f"错误: {exc}", file=sys.stderr)
            return 2
    try:
        report = validate_project(args.project)
    except (OSError, ValueError, RuntimeError) as exc:
        report = {"status": "unavailable", "reason": str(exc)}
    if args.json:
        try:
            _write_text_atomic(
                str(args.json),
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            )
        except OSError as exc:
            print(f"错误: 无法写入校验报告: {exc}", file=sys.stderr)
            return 2
    print(json.dumps(report, ensure_ascii=True))
    return {"passed": 0, "invalid": 1, "unavailable": 2, "needs_review": 3}[report["status"]]


def _cmd_handoff(args: argparse.Namespace) -> int:
    import json

    from .handoff import run_handoff

    try:
        gate = run_handoff(
            args.project,
            args.assertions,
            args.output,
            since=args.since,
            fail_on=args.fail_on,
        )
    except (OSError, ValueError, RuntimeError) as exc:
        gate = {"status": "blocked", "exit_code": 2, "stage": "output", "reason": str(exc)}
    print(json.dumps(gate, ensure_ascii=True))
    return gate["exit_code"]


def _cmd_watch(args: argparse.Namespace) -> int:
    import json

    from .handoff import watch_handoffs

    if args.idle_timeout is not None and (not _is_finite_real(args.idle_timeout) or args.idle_timeout < 0):
        print("错误: --idle-timeout 必须是非负秒数", file=sys.stderr)
        return 2
    try:
        for gate in watch_handoffs(
            args.inbox,
            args.assertions,
            args.output,
            idle_timeout=args.idle_timeout,
            fail_on=args.fail_on,
        ):
            print(json.dumps(gate, ensure_ascii=True), flush=True)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        return 130
    return 0


def _cmd_kinds(args: argparse.Namespace) -> int:
    import json as _json

    # 惰性导入：llm 包在导入期会做规格自检，正常 `kinds` 列表不应因模型接入环境失败
    from .llm.prompt import describe_kind

    kinds = available_kinds()
    describe = getattr(args, "describe", None)
    as_json = bool(getattr(args, "json", False))
    search = getattr(args, "search", None)
    severity = getattr(args, "severity", None)
    prefix = getattr(args, "prefix", None)

    has_filters = any(x is not None and str(x).strip() != "" for x in (search, severity, prefix))
    if describe and has_filters:
        print(
            "错误: --describe 不能与 --search / --severity / --prefix 同时指定",
            file=sys.stderr,
        )
        return 2

    if describe:
        payload = describe_kind(describe)
        if payload is None:
            print(
                f"错误: 未知的断言类型: {describe}（运行 `python -m assertboard kinds` 查看全部可选类型）",
                file=sys.stderr,
            )
            return 2
        if as_json:
            print(_json.dumps(payload, ensure_ascii=False, indent=2))
            return 0
        print(f"{payload['kind']} — {payload['summary']}")
        print(f"默认严重度: {payload['severity']}（{payload['severity_label']}）")
        packs = payload.get("suggest_templates") or []
        if packs:
            pack_text = "、".join(f"{p['module']}（{p['name']}）" for p in packs)
            print(f"suggest 模板包: {pack_text}")
        else:
            print("suggest 模板包: 无（仅专用断言，暂无通用模板候选）")
        if payload["params"]:
            print("参数:")
            for name, doc in payload["params"].items():
                ptype = payload["param_types"].get(name, "")
                suffix = f"（{ptype}）" if ptype else ""
                print(f"  - {name}{suffix}: {doc}")
        else:
            print("参数: 无")
        print("示例:")
        print("  " + _json.dumps(payload["example"], ensure_ascii=False))
        print("UNVERIFIABLE 原因码与补齐建议:")
        for item in payload.get("unverifiable_reason_codes") or []:
            print(f"  - {item['code']}（{item['label']}）: {item['hint']}")
        return 0

    if has_filters:
        search_q = str(search).strip().lower() if search is not None else ""
        prefix_q = str(prefix).strip().lower() if prefix is not None else ""
        sev_q = str(severity).strip().lower() if severity is not None else ""
        matched: dict[str, dict] = {}
        for k in kinds:
            spec = describe_kind(k)
            if spec is None:
                continue
            if prefix_q and not k.lower().startswith(prefix_q):
                continue
            if sev_q and str(spec.get("severity") or "").lower() != sev_q:
                continue
            if search_q:
                haystack_parts = [k, str(spec.get("summary") or "")]
                for pk, pd in (spec.get("params") or {}).items():
                    haystack_parts.append(str(pk))
                    haystack_parts.append(str(pd))
                if search_q not in " ".join(haystack_parts).lower():
                    continue
            matched[k] = spec
        if as_json:
            filters = {
                k: v
                for k, v in (
                    ("search", str(search).strip() if search is not None and str(search).strip() else None),
                    ("severity", sev_q or None),
                    ("prefix", str(prefix).strip() if prefix is not None and str(prefix).strip() else None),
                )
                if v is not None
            }
            print(
                _json.dumps(
                    {"count": len(matched), "total": len(kinds), "filters": filters, "kinds": matched},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0
        print(f"匹配的断言类型（{len(matched)}/{len(kinds)}）:")
        if not matched:
            print("  （无匹配断言类型）")
            return 0
        for k, spec in matched.items():
            print(f"  {k} [{spec.get('severity', '')}] — {spec.get('summary', '')}")
        return 0

    if as_json:
        specs = {k: describe_kind(k) for k in kinds}
        print(_json.dumps({"count": len(kinds), "kinds": specs}, ensure_ascii=False, indent=2))
        return 0

    print("可用的断言类型:")
    for k in kinds:
        print(f"  {k}")
    return 0


def _cmd_suggest(args: argparse.Namespace) -> int:
    """按案例网表推荐领域断言模板候选（只读，不写回案例）。"""
    import json

    from .engine import build_context
    from .templates import MODULE_NAMES, render_suggest_markdown, suggest_for_context

    case_dir = args.case
    if not os.path.isdir(case_dir):
        print(f"错误: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2
    seen_out: dict[str, str] = {}
    for flag_name, val in (("--json", args.json), ("--md", args.md)):
        if not val:
            continue
        key = _norm_path_key(val)
        if key in seen_out:
            print(
                f"错误: {seen_out[key]} 与 {flag_name} 指向同一文件 {val}，会互相覆盖，请改用不同路径",
                file=sys.stderr,
            )
            return 2
        seen_out[key] = flag_name
        if _is_path_inside(val, case_dir):
            print(
                f"错误: {flag_name} 输出路径不得位于案例目录内（{val}），suggest 保持案例目录只读",
                file=sys.stderr,
            )
            return 2
    for target, label in (
        (args.json, "候选 JSON"),
        (args.md, "候选 Markdown"),
    ):
        if target:
            try:
                _preflight_output_target(target, label)
            except OSError as exc:
                print(f"错误: {exc}", file=sys.stderr)
                return 2
    modules = None
    if args.modules is not None:
        modules = [m.strip() for m in args.modules.split(",") if m.strip()]
        if not modules:
            print(
                f"错误: --modules 不能为空，需形如 --modules i2c,usb_c，收到 {args.modules!r}",
                file=sys.stderr,
            )
            return 2
    try:
        _, _, ctx = build_context(case_dir)
    except Exception as exc:
        print(f"错误: 读取案例失败: {type(exc).__name__}: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    try:
        result = suggest_for_context(ctx, modules=modules, all_packs=args.all)
    except ValueError as exc:
        print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    try:
        if args.json:
            _write_text_atomic(args.json, _clean_output_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n"))
        if args.md:
            _write_text_atomic(args.md, _clean_output_text(render_suggest_markdown(result)))
    except OSError:
        raise
    except (ValueError, TypeError, RecursionError) as exc:
        print(f"错误: 候选结果写入失败: {type(exc).__name__}: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    if args.json:
        print(f"候选 JSON 已写入: {args.json}")
    if args.md:
        print(f"候选 Markdown 已写入: {args.md}")

    if not args.quiet:
        detected = ", ".join(result["detected_modules"]) or "（无）"
        selected = ", ".join(MODULE_NAMES.get(m, m) for m in result["selected_modules"]) or "（无）"
        print(f"案例: {case_dir}")
        print(f"检测到的模块: {detected}")
        print(f"本次展示: {selected}")
        if not result["candidates"]:
            print("未生成候选；可用 --modules i2c 手动指定模块，或 --all 查看全部模板包。")
            return 0
        for c in result["candidates"]:
            flag = "推断" if c["inferred"] else "待填"
            print(f"- [{flag}] {c['id']} {c['kind']}: {c['description']}")
            if c.get("needs_input"):
                print(f"    仍需补充: {'；'.join(c['needs_input'])}")
        print("说明: 候选建议不自动写入断言集；所有 source 均为待补占位，请补齐意图依据后再合并。")
    return 0


def _cmd_doctor(args: argparse.Namespace) -> int:
    import json as _json

    from .doctor import render_doctor_text, run_doctor

    if args.timeout is not None and (not _is_finite_real(args.timeout) or args.timeout <= 0):
        print("错误: --timeout 必须是有限正数", file=sys.stderr)
        return 2
    diag = run_doctor(
        check_eda=not args.no_eda,
        cases_root=args.cases_root,
        timeout=args.timeout,
    )
    if args.json:
        print(_clean_output_text(_json.dumps(diag, ensure_ascii=False, indent=2)))
    else:
        print(_clean_output_text(render_doctor_text(diag)))
    return 0 if diag["ok"] else 1


def _cmd_probe_reviewers(args: argparse.Namespace) -> int:
    import json as _json

    from .crosscheck import CrosscheckError, parse_probe_reviewers, reviewers_from_manifest
    from .llm.preflight import check_reviewer_configs, probe_reviewers, render_probe_text

    manifest_arg = getattr(args, "manifest", None)
    check_config = getattr(args, "check_config", False)
    if manifest_arg and args.reviewer:
        print("错误: --manifest 与 --reviewer 不能同时使用（避免预检复核员口径混淆）", file=sys.stderr)
        return 2
    try:
        if manifest_arg:
            reviewers = reviewers_from_manifest(manifest_arg)
        else:
            reviewers = parse_probe_reviewers(args.reviewer)
    except (CrosscheckError, ValueError, OSError, RecursionError) as exc:
        print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    if args.json:
        # 输入保护（联网预检与 --check-config 均在发请求/写盘前生效）：
        # 防止 --json 覆盖 --manifest 清单或写入 cases/ 案例目录
        if manifest_arg and _norm_path_key(args.json) == _norm_path_key(manifest_arg):
            print(
                f"错误: --json 不得与 --manifest 指向同一文件 {_safe_cli_text(args.json)}（会覆盖预检清单）",
                file=sys.stderr,
            )
            return 2
        path_parts = [p.lower() for p in os.path.abspath(args.json).split(os.sep)[:-1]]
        if "cases" in path_parts:
            print(
                f"错误: --json 预检输出不得写入 cases/ 目录内: {_safe_cli_text(args.json)}",
                file=sys.stderr,
            )
            return 2

    if check_config:
        # 纯离线配置检查：只解析环境变量与 base_url，绝不进入 probe_reviewers / 网络请求
        try:
            cfg_report = check_reviewer_configs(reviewers)
        except (ValueError, TypeError, RecursionError) as exc:
            print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2
        if args.json:
            try:
                _preflight_output_target(args.json, "离线配置检查记录")
                _write_text_atomic(
                    args.json, _clean_output_text(_json.dumps(cfg_report, ensure_ascii=False, indent=2) + "\n")
                )
            except (OSError, ValueError, TypeError, RecursionError) as exc:
                print(f"错误: 离线配置检查记录写入失败: {_safe_cli_text(exc)}", file=sys.stderr)
                return 2
            if not args.quiet:
                print(f"离线配置检查记录已写入: {_safe_cli_text(args.json)}")
        if not args.quiet:
            lines = [
                f"API 离线配置预检：{'READY' if cfg_report['ok'] else 'NOT_READY'} "
                f"({cfg_report['ready']}/{cfg_report['checked']} 配置就绪，未发送任何网络请求)"
            ]
            for item in cfg_report["results"]:
                if item["config_ok"]:
                    key_used = item.get("key_env_used") or ""
                    extra = f", key_from={key_used}" if key_used and key_used != item["key_env"] else ""
                    lines.append(
                        f"  [OK] {item['reviewer']} (env={item['key_env']}{extra}, "
                        f"host={item['base_url_host']}, base_from={item.get('base_url_source', '')})"
                    )
                else:
                    lines.append(f"  [FAIL] {item['reviewer']}: {item['error']}")
            for w in cfg_report.get("warnings") or []:
                lines.append(f"  [WARN] {w}")
            print(_clean_output_text("\n".join(lines)))
        return 0 if cfg_report["ok"] else 1

    if args.json:
        try:
            _preflight_output_target(args.json, "预检记录")
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2

    try:
        report = probe_reviewers(
            reviewers,
            timeout=args.timeout,
            max_tokens=args.max_tokens,
        )
    except (ValueError, TypeError, RecursionError) as exc:
        print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    if args.json:
        try:
            _write_text_atomic(
                args.json, _clean_output_text(_json.dumps(report, ensure_ascii=False, indent=2) + "\n")
            )
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            print(f"错误: 预检记录写入失败: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2
        print(f"预检记录已写入: {_safe_cli_text(args.json)}")
    if not args.quiet:
        print(_clean_output_text(render_probe_text(report)))
    return 0 if report["ok"] else 1


def _find_netlist(case_dir: str) -> str:
    """在案例目录中定位网表文件。

    生成断言时案例可能还没有 assertions.json，因此直接扫描 export 目录。
    """
    import glob

    patterns = [
        os.path.join(case_dir, "export", "*-netlist.net"),
        os.path.join(case_dir, "export", "*.net"),
    ]
    for pat in patterns:
        hits = sorted(h for h in glob.glob(pat) if os.path.isfile(h))
        if hits:
            return hits[0]
    return ""


def _cmd_intent_coverage(args: argparse.Namespace) -> int:
    from .intent_coverage import evaluate_intent_coverage, render_intent_coverage_markdown

    for target, label in (
        (getattr(args, "json", None), "覆盖 JSON"),
        (getattr(args, "md", None), "覆盖 Markdown"),
    ):
        if target:
            try:
                _preflight_output_target(target, label)
            except OSError as exc:
                print(f"错误: {exc}", file=sys.stderr)
                return 2
    try:
        report = evaluate_intent_coverage(args.case, args.assertions)
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    s = report["summary"]
    print(f"案例: {report['case']}")
    print(f"断言集: {report['assertions_file']}")
    print(
        f"意图章节覆盖: {s['covered_sections']}/{s['intent_sections']}"
        f"（{s['section_coverage_rate'] * 100:.1f}%）"
    )
    print(
        f"来源可追溯: {s['traceable_assertions']}/{s['assertion_count']}"
        f"（{s['source_trace_rate'] * 100:.1f}%）"
    )
    if s.get("table_subitems"):
        print(
            f"表格细项命中: {s['covered_subitems']}/{s['table_subitems']}"
            f"（{s['subitem_coverage_rate'] * 100:.1f}%）"
        )
    if s["uncovered_sections"]:
        print("未覆盖章节: " + "；".join(s["uncovered_sections"]))
    if s["unknown_kinds"]:
        print(f"未知 kind: {s['unknown_kinds']}")
    if args.json:
        _write_text_atomic(
            args.json,
            _clean_output_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n"),
        )
    if args.md:
        _write_text_atomic(
            args.md, _clean_output_text(render_intent_coverage_markdown(report))
        )
    return 0


def _cmd_generate(args: argparse.Namespace) -> int:
    # 延迟导入：llm 模块依赖 urllib，但不导入则 run/kinds 无需加载
    try:
        from .llm import GenerationError, generate_assertions
        from .llm.provider import LLMError
    except Exception as exc:
        print(f"错误: 模型接入模块加载失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    case_dir = args.case
    if not os.path.isdir(case_dir):
        print(f"错误: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2

    netlist_path = args.netlist or _find_netlist(case_dir)
    if not netlist_path or not os.path.isfile(netlist_path):
        print(
            f"错误: 在 {case_dir}/export 下找不到网表文件（*-netlist.net）。"
            "请用 --netlist 显式指定。",
            file=sys.stderr,
        )
        return 2

    if args.intent is not None and not isinstance(args.intent, str):
        print("错误: --intent 必须是字符串", file=sys.stderr)
        return 2
    intent = args.intent if isinstance(args.intent, str) else ""
    if not intent.strip() and args.intent_file:
        if not os.path.isfile(args.intent_file):
            print(f"错误: 意图文件不存在或不是普通文件: {args.intent_file}", file=sys.stderr)
            return 2
        try:
            with open(args.intent_file, encoding="utf-8-sig") as f:
                intent = f.read()
        except UnicodeDecodeError as exc:
            print(f"错误: 文件编码错误（需要 UTF-8）: {exc}", file=sys.stderr)
            return 2
        except (OSError, ValueError) as exc:
            print(f"错误: 意图文件不可读: {args.intent_file}: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 2
    if not intent.strip():
        print("错误: 必须提供 --intent 或 --intent-file", file=sys.stderr)
        return 2

    from .evidence import load_netlist

    try:
        nl = load_netlist(netlist_path)
    except Exception as exc:
        print(
            f"错误: 网表不可读: {netlist_path}: {type(exc).__name__}: {exc}",
            file=sys.stderr,
        )
        return 2
    print(f"网表: {netlist_path}")
    print(f"器件 {len(nl.components)} 个 / 网络 {len(nl.net_names())} 个")
    print()

    # 构造工程元信息写入断言集，使其自包含可复跑。
    # 路径统一写成相对仓库根的形式：与手工断言集保持同一约定，
    # 也便于归档到 docs/model-runs/ 后仍能被 `assertboard run` 解析。
    export_dir = os.path.dirname(os.path.abspath(netlist_path))
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))

    def _rel(p: str) -> str:
        try:
            return os.path.relpath(p, repo_root).replace("\\", "/")
        except ValueError:
            return p.replace("\\", "/")

    project_meta = {
        "netlist": _rel(os.path.abspath(netlist_path)),
        "export_dir": _rel(export_dir),
    }
    # Bind local design evidence without giving the model the hand-written assertions.
    # 支持两种案例布局：<case>/{pcb,sch}（多数案例）或 <case>/project/{pcb,sch}（如 upstream-rc-filter）。
    case_root = os.path.abspath(case_dir)
    design_root = case_root
    if not os.path.isdir(os.path.join(case_root, "pcb")) and os.path.isdir(
        os.path.join(case_root, "project", "pcb")
    ):
        design_root = os.path.join(case_root, "project")
    if design_root != case_root:
        project_meta["project_dir"] = _rel(design_root)
    pcb_files = [
        p for p in glob.glob(os.path.join(design_root, "pcb", "*.epcb2")) if os.path.isfile(p)
    ]
    if len(pcb_files) == 1:
        project_meta["pcb"] = _rel(pcb_files[0])
    sch_pages = [
        p for p in glob.glob(os.path.join(design_root, "sch", "*", "*.esch2")) if os.path.isfile(p)
    ]
    sch_dirs = {os.path.dirname(page) for page in sch_pages}
    if len(sch_dirs) == 1:
        project_meta["sch_dir"] = _rel(sch_dirs.pop())

    engineering_evidence = ""
    if args.with_engineering_evidence:
        from .baseline import BaselineError, build_digest

        try:
            standard_netlist = _find_netlist(case_dir)
            if not standard_netlist or os.path.realpath(netlist_path) != os.path.realpath(standard_netlist):
                raise BaselineError("网表必须是案例目录的标准导出，确保 PCB 和生产文件来自同一工程")
            engineering_evidence = build_digest(case_dir, include_track_rule_scope=True)
        except (BaselineError, OSError, ValueError) as exc:
            print(f"错误: 无法生成工程证据摘要: {exc}", file=sys.stderr)
            return 2

    out_path = args.out or os.path.join(case_dir, "assertions.generated.json")
    if os.path.exists(out_path) and not args.force:
        print(
            f"错误: {out_path} 已存在。确认要覆盖请加 --force。",
            file=sys.stderr,
        )
        return 2
    seen_targets: dict[str, str] = {}
    for af_label, af_target in (
        ("断言集输出", out_path),
        ("覆盖率 JSON", getattr(args, "coverage_json", None)),
        ("覆盖率 Markdown", getattr(args, "coverage_md", None)),
        ("模型运行记录", args.record),
    ):
        if af_target is None or af_target == "":
            continue
        if not isinstance(af_target, str) or not af_target.strip():
            print(f"错误: {af_label}路径无效", file=sys.stderr)
            return 2
        af_key = _norm_path_key(af_target)
        if af_key in seen_targets:
            print(
                f"错误: {seen_targets[af_key]} 与 {af_label} 指向同一文件 {af_target}，会互相覆盖，请改用不同路径",
                file=sys.stderr,
            )
            return 2
        seen_targets[af_key] = af_label
    try:
        _preflight_output_target(str(out_path), "断言集")
        if getattr(args, "coverage_json", None):
            _preflight_output_target(args.coverage_json, "覆盖率 JSON")
        if getattr(args, "coverage_md", None):
            _preflight_output_target(args.coverage_md, "覆盖率 Markdown")
        if args.record:
            _preflight_output_target(args.record, "模型运行记录")
    except (OSError, ValueError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2

    try:
        result = generate_assertions(
            intent,
            nl,
            case_name=os.path.basename(os.path.abspath(case_dir)),
            case_dir=case_dir,
            project=project_meta,
            engineering_evidence=engineering_evidence,
            provider=args.provider,
            model=args.model,
            base_url=args.base_url,
            api_key=args.api_key,
            max_retries=args.max_retries,
            timeout=args.timeout,
            max_tokens=args.max_tokens,
            critique=not args.no_critique,
        )
    except (GenerationError, LLMError) as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2

    try:
        _write_text_atomic(
            str(out_path), json.dumps(result.assertions, ensure_ascii=False, indent=2) + "\n"
        )
        print(f"\n断言集已写入: {out_path}")

        cov_json = getattr(args, "coverage_json", None)
        cov_md = getattr(args, "coverage_md", None)
        if cov_json or cov_md:
            from .intent_coverage import evaluate_intent_coverage, render_intent_coverage_markdown

            cov = evaluate_intent_coverage(case_dir, out_path)
            cs = cov["summary"]
            print(
                f"意图覆盖率: 章节 {cs['covered_sections']}/{cs['intent_sections']}"
                f"（{cs['section_coverage_rate'] * 100:.1f}%），来源可追溯 {cs['traceable_assertions']}/{cs['assertion_count']}"
            )
            if cs.get("table_subitems"):
                print(
                    f"意图表格细项命中: {cs['covered_subitems']}/{cs['table_subitems']}"
                    f"（{cs['subitem_coverage_rate'] * 100:.1f}%）"
                )
            if cov_json:
                _write_text_atomic(
                    cov_json, json.dumps(cov, ensure_ascii=False, indent=2) + "\n"
                )
            if cov_md:
                _write_text_atomic(cov_md, render_intent_coverage_markdown(cov))

        if args.record:
            _write_text_atomic(
                args.record,
                _clean_output_text(json.dumps(result.to_record(), ensure_ascii=False, indent=2) + "\n"),
            )
            print(f"模型运行记录已写入: {args.record}")
    except (OSError, UnicodeEncodeError, ValueError, TypeError, RecursionError) as exc:
        print(f"错误: 生成结果写入失败: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2

    if args.verify:
        print("\n=== 用生成的断言集试跑 ===")
        try:
            report = run_case(case_dir, out_path)
            s = report.summary
            print(f"断言 {s['total']} 条：PASS {s['pass']} / FAIL {s['fail']} / "
                  f"UNVERIFIABLE {s['unverifiable']} / ERROR {s['error']}")
        except Exception as exc:
            print(f"试跑失败: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 2

    return 0


def _cmd_inject(args: argparse.Namespace) -> int:
    """缺陷注入对照实验。"""
    import shutil
    import tempfile

    from .inject import defects_for, render_report, run_study

    case_dir = args.case
    if not os.path.isdir(case_dir):
        print(f"错误: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2

    seen_out: dict[str, str] = {}
    for flag_name, val in (("--json", args.json), ("--md", args.md)):
        if not val:
            continue
        key = _norm_path_key(val)
        if key in seen_out:
            print(
                f"错误: {seen_out[key]} 与 {flag_name} 指向同一文件 {val}，会互相覆盖，请改用不同路径",
                file=sys.stderr,
            )
            return 2
        seen_out[key] = flag_name
        if _is_path_inside(val, case_dir):
            print(
                f"错误: {flag_name} 输出路径不得位于案例目录内（{val}），请写到案例目录之外的归档目录",
                file=sys.stderr,
            )
            return 2

    for target, label in ((args.json, "实验结果"), (args.md, "实验报告")):
        if target:
            try:
                _preflight_output_target(target, label)
            except OSError as exc:
                print(f"错误: {exc}", file=sys.stderr)
                return 2

    ids = [s.strip() for s in (args.defects or "").split(",") if s.strip()]
    if args.defects is not None and not ids:
        print(
            "错误: --defects 未指定任何有效缺陷编号，不会静默放大为全部缺陷；如需全部缺陷请省略 --defects",
            file=sys.stderr,
        )
        return 2
    pool = defects_for(case_dir)
    known = {d.id for d in pool}
    unknown = [i for i in ids if i not in known]
    if unknown:
        print(f"错误: 未知的缺陷编号 {unknown}；该案例可选: {sorted(known)}", file=sys.stderr)
        return 2

    work = args.work or tempfile.mkdtemp(prefix="assertboard-inject-")
    try:
        if _is_path_inside(work, case_dir) or _is_path_inside(case_dir, work):
            print(
                f"错误: 工作目录不能与源案例目录重叠（{work} 与 {case_dir}）",
                file=sys.stderr,
            )
            return 2
        os.makedirs(work, exist_ok=True)
        study = run_study(case_dir, work, ids or None)
    except Exception as exc:
        print(f"错误: 注入实验失败: {type(exc).__name__}: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    finally:
        if not args.keep and not args.work:
            shutil.rmtree(work, ignore_errors=True)

    s = study["summary"]
    try:
        if args.json:
            _write_text_atomic(
                args.json, _clean_output_text(json.dumps(study, ensure_ascii=False, indent=2))
            )
        if args.md:
            _write_text_atomic(args.md, _clean_output_text(render_report(study)))
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"错误: 实验结果写入失败: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    if args.json:
        print(f"实验结果已写入: {args.json}")
    if args.md:
        print(f"实验报告已写入: {args.md}")

    if not args.quiet:
        print(f"基线 FAIL: {', '.join(s['baseline_fail_ids'])}")
        print(f"注入 {s['injected']} 种缺陷，检出 {s['detected']} 种，检出率 {s['detection_rate'] * 100:.1f}%")
        if s["missed"]:
            print(f"有预期但未命中: {', '.join(s['missed'])}")
        if s.get("undetected"):
            print(f"完全未检出: {', '.join(s['undetected'])}")
        fa = s.get("false_alarm_in_control")
        if fa is not None:
            print(f"对照组误报: {', '.join(fa) if fa else '无'}")
        print()
        for r in study["results"]:
            print(f"[{r['defect_id']}] {r['name']}")
            print(f"      新 FAIL: {', '.join(r['new_fail_ids']) or '无'}")
            if r["hit"]:
                print(f"      命中: {', '.join(r['hit'])}")
            if r["missed"]:
                print(f"      漏检: {', '.join(r['missed'])}")
            if r["collateral"]:
                print(f"      附带检出: {', '.join(r['collateral'])}")
            if r["error"]:
                print(f"      执行失败: {r['error']}")
    return 0


def _cmd_quality(args: argparse.Namespace) -> int:
    """断言集质量量化：同一批注入缺陷上比较不同断言集的检出能力。"""
    import shutil
    import tempfile

    from .quality import default_sets, render_report, run_quality

    case_dir = args.case
    if not os.path.isdir(case_dir):
        print(f"错误: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2

    seen_out: dict[str, str] = {}
    for flag_name, val in (("--json", args.json), ("--md", args.md)):
        if not val:
            continue
        key = _norm_path_key(val)
        if key in seen_out:
            print(
                f"错误: {seen_out[key]} 与 {flag_name} 指向同一文件 {val}，会互相覆盖，请改用不同路径",
                file=sys.stderr,
            )
            return 2
        seen_out[key] = flag_name
        if _is_path_inside(val, case_dir):
            print(
                f"错误: {flag_name} 输出路径不得位于案例目录内（{val}），请写到案例目录之外的归档目录",
                file=sys.stderr,
            )
            return 2

    for target, label in ((args.json, "量化结果"), (args.md, "量化报告")):
        if target:
            try:
                _preflight_output_target(target, label)
            except OSError as exc:
                print(f"错误: {exc}", file=sys.stderr)
                return 2

    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    sets: dict[str, str] = {}
    if not args.no_default:
        sets.update(default_sets(case_dir, repo_root))
    seen_custom_sets: set[str] = set()
    for item in args.set or []:
        if "=" not in item:
            print(f"错误: --set 需形如 名称=路径，收到 {item!r}", file=sys.stderr)
            return 2
        name, path = item.split("=", 1)
        name = name.strip()
        path = path.strip()
        if not name:
            print(f"错误: --set 的名称不能为空，需形如 名称=路径，收到 {item!r}", file=sys.stderr)
            return 2
        if not path:
            print(f"错误: --set 的路径不能为空，需形如 名称=路径，收到 {item!r}", file=sys.stderr)
            return 2
        if name in seen_custom_sets:
            print(f"错误: --set 名称重复: {name!r}（后一次会静默覆盖前一次）", file=sys.stderr)
            return 2
        seen_custom_sets.add(name)
        if not os.path.isfile(path):
            print(f"错误: 断言集文件不存在: {path}", file=sys.stderr)
            return 2
        sets[name] = path

    if not sets:
        print("错误: 没有可比较的断言集", file=sys.stderr)
        return 2

    work = args.work or tempfile.mkdtemp(prefix="assertboard-quality-")
    try:
        if _is_path_inside(work, case_dir) or _is_path_inside(case_dir, work):
            print(
                f"错误: 工作目录不能与源案例目录重叠（{work} 与 {case_dir}）",
                file=sys.stderr,
            )
            return 2
        os.makedirs(work, exist_ok=True)
        study = run_quality(case_dir, work, sets)
    except Exception as exc:
        print(f"错误: 质量量化失败: {type(exc).__name__}: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    finally:
        if not args.keep and not args.work:
            shutil.rmtree(work, ignore_errors=True)

    try:
        if args.json:
            _write_text_atomic(
                args.json, _clean_output_text(json.dumps(study, ensure_ascii=False, indent=2))
            )
        if args.md:
            _write_text_atomic(args.md, _clean_output_text(render_report(study)))
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"错误: 量化结果写入失败: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    if args.json:
        print(f"量化结果已写入: {args.json}")
    if args.md:
        print(f"量化报告已写入: {args.md}")

    if not args.quiet:
        for r in study["results"]:
            total = len(r["detected"]) + len(r["missed"])
            bl = r.get("by_layer") or {}
            non_pcb_det = sum(len(v["detected"]) for k, v in bl.items() if k != "pcb")
            non_pcb_tot = sum(len(v["detected"]) + len(v["missed"]) for k, v in bl.items() if k != "pcb")
            pcb_det = len(bl.get("pcb", {}).get("detected", []))
            pcb_tot = len(bl.get("pcb", {}).get("detected", [])) + len(bl.get("pcb", {}).get("missed", []))
            print(
                f"{r['name']:16} 断言 {r['assertion_count']:3} | 基线 FAIL {len(r['baseline_fail'])} "
                f"| 检出 {len(r['detected'])}/{total} | 非PCB {non_pcb_det}/{non_pcb_tot} | PCB {pcb_det}/{pcb_tot}"
            )
    return 0


def _strict_bool_flag(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value != 0
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes", "on")
    return False


def study_to_record(study: dict) -> dict:
    """把 ``run_crosscheck`` 的 study 结果转换为 ``--record`` 运行记录字典。

    独立成函数供 ``crosscheck --record`` 与阶段 4 批量执行器共用，避免两处格式漂移。
    """
    record = {
        "mode": study["mode"],
        "blind": _strict_bool_flag(study.get("blind")),
        "prompt_version": study.get("prompt_version", ""),
        "prompt_sha256": study.get("prompt_sha256", ""),
        "digest_sha256": study.get("digest_sha256", ""),
        "assertion_file": study.get("assertion_file", ""),
        "assertions_sha256": study.get("assertions_sha256", ""),
        "reviewed_ids": [it["id"] for it in study["items"]],
        "assertion_specs_sha256": {
            it["id"]: it.get("spec_sha256", "") for it in study["items"]
        },
        "real_model_calls": study["real_model_calls"],
        "reviewers": study["reviewers"],
        "case": study["case"],
        "generated_at": study["generated_at"],
        "scope": study["scope"],
        "summary": study["summary"],
        "calls": [
            {
                "assertion_id": it["id"],
                "reviewer": rv["reviewer"],
                "ok": rv["ok"],
                "verdict": rv.get("verdict", ""),
                # 保留复核理由与置信度原值（存在才写、不强转）：既补齐 record.json 证据链，
                # 也让 review_call_defect_reason 对 reason/confidence 的门禁校验在归档上真正生效。
                **{k: rv[k] for k in ("reason", "confidence") if k in rv},
                "reason_conflict": rv.get("reason_conflict", False),
                "conflict_hint": rv.get("conflict_hint", ""),
                "attempts": rv.get(
                    "attempts", 0 if rv.get("skipped_reason") else 1
                ),
                "reused": rv.get("reused", False),
                "previous_errors": rv.get("previous_errors", []),
                "conflict_initial": rv.get("conflict_initial"),
                "conflict_recheck_error": rv.get("conflict_recheck_error", ""),
                "elapsed_ms": rv.get("elapsed_ms", 0),
                "usage": rv.get("usage", {}),
                "quota_exhausted": rv.get("quota_exhausted", False),
                "conflict_recheck_pending": rv.get("conflict_recheck_pending", False),
                "skipped_reason": rv.get("skipped_reason", ""),
                "error": rv.get("error", ""),
            }
            for it in study["items"]
            for rv in it["reviews"]
        ],
    }
    if study.get("retry_policy"):
        record["retry_policy"] = study["retry_policy"]
    if study.get("conflict_recheck"):
        record["conflict_recheck"] = study["conflict_recheck"]
    if study.get("quota_circuit_breaker"):
        record["quota_circuit_breaker"] = study["quota_circuit_breaker"]
    if study.get("request_circuit_breaker"):
        record["request_circuit_breaker"] = study["request_circuit_breaker"]
    if study.get("call_budget"):
        record["call_budget"] = study["call_budget"]
    if study.get("resume"):
        record["resume"] = study["resume"]
    return record


def _cmd_crosscheck(args: argparse.Namespace) -> int:
    """多模型交叉验证：多个模型独立复核判定，分歧项升级为人工复核。"""
    import json as _json

    try:
        from .crosscheck import (
            CrosscheckError,
            parse_reviewers,
            render_report,
            run_crosscheck,
        )
        from .llm.provider import LLMError
    except Exception as exc:
        print(f"错误: 交叉验证模块加载失败: {type(exc).__name__}: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    case_dir = args.case
    if not os.path.isdir(case_dir):
        print(f"错误: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2

    try:
        reviewers = parse_reviewers(args.reviewer)
    except CrosscheckError as exc:
        print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    fixture = None
    if args.responses:
        if not os.path.isfile(args.responses):
            print(f"错误: 夹具文件不存在: {args.responses}", file=sys.stderr)
            return 2
        try:
            with open(args.responses, encoding="utf-8-sig") as f:
                fixture = _json.load(f, object_pairs_hook=_unique_json_fields)
        except UnicodeDecodeError as exc:
            print(f"错误: 夹具文件不是合法 UTF-8: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2
        except _json.JSONDecodeError as exc:
            print(f"错误: 夹具文件不是合法 JSON: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2
        except (ValueError, RecursionError) as exc:
            # 超长整数字面量会触发 ValueError，深层嵌套会触发 RecursionError；
            # 两者都属于病态 JSON 输入，应按普通文件错误返回 2，而不是抛 traceback。
            print(f"错误: 夹具文件不是合法 JSON（数值或嵌套过深）: {type(exc).__name__}: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2
        except OSError as exc:
            print(f"错误: 夹具文件不可读: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2
        if not isinstance(fixture, dict):
            print("错误: 夹具顶层必须是对象（断言ID → 复核员 → 响应）", file=sys.stderr)
            return 2

    ids = [s.strip() for s in (args.ids or "").split(",") if s.strip()]
    if args.ids is not None and not ids:
        print(
            "错误: --ids 未指定任何有效断言 ID，不会静默放大为按 scope 复核全部断言"
            "（如需复核全部请用 --scope all 并省略 --ids）",
            file=sys.stderr,
        )
        return 2
    if type(args.workers) is not int or args.workers < 0:
        print("错误: --workers 必须是非负整数", file=sys.stderr)
        return 2
    workers = args.workers if args.workers > 0 else min(len(reviewers), 5)

    try:
        if args.json:
            _preflight_output_target(args.json, "交叉验证结果")
        if args.md:
            _preflight_output_target(args.md, "交叉验证报告")
        if args.record:
            _preflight_output_target(args.record, "运行记录")
    except OSError as exc:
        print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    # 输出路径两两互斥检查必须在模型调用之前：防止 --json/--md/--record 互相覆盖白烧调用
    seen_paths: dict[str, str] = {}
    for flag_name, val in (
        ("--json", args.json),
        ("--md", args.md),
        ("--record", args.record),
    ):
        if not val:
            continue
        key = os.path.normcase(os.path.abspath(val))
        if key in seen_paths:
            print(
                f"错误: {seen_paths[key]} 与 {flag_name} 指向同一文件 {val}，会互相覆盖，请改用不同路径",
                file=sys.stderr,
            )
            return 2
        seen_paths[key] = flag_name

    resume_arg = getattr(args, "resume", None)
    if resume_arg:
        rkey = os.path.normcase(os.path.abspath(resume_arg))
        if rkey in seen_paths and seen_paths[rkey] != "--json":
            print(
                f"错误: --resume 不能与 {seen_paths[rkey]} 指向同一文件 {resume_arg}"
                "（仅允许 --resume 与 --json 同路径原地续跑 study JSON）",
                file=sys.stderr,
            )
            return 2

    # 输入保护：输出绝不覆盖断言集/夹具文件，也不写入案例目录（避免破坏断点续跑指纹或污染工程）
    protected_inputs = [("--assertions", args.assertions), ("--responses", args.responses)]
    for out_flag, out_val in (("--json", args.json), ("--md", args.md), ("--record", args.record)):
        if not out_val:
            continue
        for in_flag, in_val in protected_inputs:
            if in_val and _norm_path_key(out_val) == _norm_path_key(in_val):
                print(
                    f"错误: {out_flag} 不得覆盖输入文件 {in_flag}（同一文件 {out_val}）",
                    file=sys.stderr,
                )
                return 2
        if _is_path_inside(out_val, case_dir):
            print(
                f"错误: {out_flag} 输出路径不得位于案例目录内（{out_val}），请写到案例目录之外的归档目录",
                file=sys.stderr,
            )
            return 2

    try:
        study = run_crosscheck(
            case_dir,
            assertion_file=args.assertions,
            reviewers=reviewers,
            scope=args.scope,
            ids=ids if args.ids is not None else None,
            timeout=args.timeout,
            max_tokens=args.max_tokens,
            fixture=fixture,
            blind=args.blind,
            workers=workers,
            retries=args.retries,
            retry_delay=args.retry_delay,
            conflict_recheck=bool(getattr(args, "conflict_recheck", True)),
            max_calls=getattr(args, "max_calls", 0),
            resume_from=getattr(args, "resume", None),
        )
    except CrosscheckError as exc:
        print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    except FileNotFoundError as exc:
        print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    except LLMError as exc:
        print(f"错误: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"错误: 交叉验证执行失败: {type(exc).__name__}: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    try:
        if args.json:
            _write_text_atomic(
                args.json,
                _clean_output_text(_json.dumps(study, ensure_ascii=False, indent=2, allow_nan=False) + "\n"),
            )
            print(f"交叉验证结果已写入: {args.json}")

        if args.md:
            _write_text_atomic(args.md, _clean_output_text(render_report(study)))
            print(f"交叉验证报告已写入: {args.md}")
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"错误: 无法写入交叉验证输出文件: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2

    if args.record:
        try:
            _ensure_parent(args.record)
        except (OSError, ValueError, TypeError) as exc:
            print(f"错误: 无法创建运行记录目录: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2
        try:
            record = study_to_record(study)
            _write_text_atomic(
                args.record,
                _clean_output_text(_json.dumps(record, ensure_ascii=False, indent=2, allow_nan=False) + "\n"),
            )
        except (OSError, ValueError, TypeError, RecursionError) as exc:
            print(f"错误: 无法写入运行记录: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2
        print(f"运行记录已写入: {args.record}")

    s = study["summary"]
    if not args.quiet:
        if study["mode"] == "fixture":
            print("⚠️ 夹具模式：未调用任何模型，输出不得作为模型运行记录。")
            print()
        print(f"案例: {_safe_cli_text(study['case'])}")
        print(f"复核员: {', '.join(_safe_cli_text(r) for r in study['reviewers'])}")
        print(f"复核范围: {_safe_cli_text(study['scope'])}")
        if study.get("blind"):
            print(f"盲审模式: 是（摘要指纹 {study.get('digest_sha256', '?')}）")
        print(
            f"提示词版本: {study.get('prompt_version', '(未记录)')}"
            f"（指纹 {study.get('prompt_sha256', '?')}）"
        )
        rp = study.get("retry_policy")
        if rp:
            if rp.get("mode") == "fixture_ignored":
                print("重试策略: 夹具模式忽略重试设置")
            else:
                print(
                    f"重试策略: 失败/不合法复核员最多重试 {rp.get('retries', 0)} 次"
                    f"（间隔 {rp.get('retry_delay_s', 0):g} 秒）"
                )
        quota = study.get("quota_circuit_breaker")
        if quota and quota.get("triggered"):
            print(
                f"配额熔断: 已跳过 {quota.get('skipped_calls', 0)} 次同复核员后续调用"
                f"（{', '.join(_safe_cli_text(k) for k in (quota.get('reviewers') or {}).keys())}）"
            )
        req_cb = study.get("request_circuit_breaker")
        if req_cb and req_cb.get("triggered"):
            print(
                f"致命请求错误熔断: 已跳过 {req_cb.get('skipped_calls', 0)} 次同复核员后续调用"
                f"（{', '.join(_safe_cli_text(k) for k in (req_cb.get('reviewers') or {}).keys())}）"
            )
        budget_policy = study.get("call_budget")
        if budget_policy and budget_policy.get("mode") == "live":
            print(
                f"模型调用预算: {budget_policy.get('used', 0)}/{budget_policy.get('limit', 0)}"
                f"（预算耗尽跳过 {budget_policy.get('blocked', 0)} 次）"
            )
        resume_info = study.get("resume")
        if resume_info:
            print(
                f"断点续跑: 复用 {resume_info.get('reused', 0)} 条"
                f"（来源 {_safe_cli_text(resume_info.get('source') or '?')}），"
                f"本次新增调用 {resume_info.get('new_model_calls', 0)} 次"
            )
        print()
        print(f"真实模型调用    {study.get('real_model_calls', 0)}")
        print(f"复核条数        {s['reviewed']}")
        print(f"一致            {s['consensus']}")
        print(f"分歧            {s['disputed']}")
        print(f"疑似自相矛盾    {s.get('suspect', 0)}")
        print(f"含矛盾复核条目  {s.get('suspect_flagged', 0)}")
        print(f"不完整          {s['incomplete']}")
        print(f"全部失败        {s['failed']}")
        print(f"跳过            {s['skipped']}")
        print(f"升级人工复核    {s['escalated']}")
        print()
        for it in study["items"]:
            if not it["escalated"]:
                continue
            print(f"[{_safe_cli_text(it['outcome']).upper()}] {_safe_cli_text(it['id'])}  {_safe_cli_text(it['description'])}")
            print(f"       引擎判定 {_safe_cli_text(it['engine_verdict'])}（不因模型结论改变）")
            for rv in it["reviews"]:
                if rv["ok"]:
                    mark = "≠" if rv["verdict"] != it["engine_verdict"] else "="
                    warn = ""
                    if rv.get("attempts", 1) > 1:
                        warn += f"（共尝试 {rv['attempts']} 次后成功）"
                    if rv.get("reason_conflict"):
                        warn += (
                            f" ⚠️理由与结论疑似矛盾（{_safe_cli_text(rv.get('conflict_hint', ''))}）"
                        )
                    print(
                        f"       {_safe_cli_text(rv['reviewer'])}: {_safe_cli_text(rv['verdict'])} {mark} 引擎"
                        f" — {_safe_cli_text(rv['reason'])[:80]}{_clean_output_text(warn)}"
                    )
                else:
                    attempts_txt = (
                        f"（共尝试 {rv['attempts']} 次）" if rv.get("attempts", 1) > 1 else ""
                    )
                    print(
                        f"       {_safe_cli_text(rv['reviewer'])}: 失败{attempts_txt} — {_safe_cli_text(rv['error'])[:80]}"
                    )
            print()

    # 退出码：0 = 全部一致；1 = 存在需人工复核项；2 = 执行失败（上方已返回）
    return 1 if s["escalated"] else 0


def _cmd_repair(args: argparse.Namespace) -> int:
    """修复提案（只读）与回归验证。

    退出码：0 = 无违反项；1 = 有违反项（提案已生成）；2 = 执行失败；
    3 = 回归验证未通过（出现新增违反 / 新增求值错误）。
    """
    import shutil
    import tempfile

    from .repair import (
        LEVEL_MECHANICAL,
        LEVEL_NEEDS_DECISION,
        LEVEL_NEEDS_DESIGN,
        build_proposals,
        render_markdown as render_repair_markdown,
        run_repair_study,
    )

    case_dir = args.case
    if not os.path.isdir(case_dir):
        print(f"错误: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2

    out_flags = [("--json", args.json)]
    if not args.apply_confirmed:
        out_flags.append(("--md", args.md))
    seen_out: dict[str, str] = {}
    for flag_name, val in out_flags:
        if not val:
            continue
        key = os.path.normcase(os.path.abspath(val))
        if key in seen_out:
            print(
                f"错误: {seen_out[key]} 与 {flag_name} 指向同一文件 {val}，会互相覆盖，请改用不同路径",
                file=sys.stderr,
            )
            return 2
        seen_out[key] = flag_name
        if args.assertions and key == _norm_path_key(args.assertions):
            print(
                f"错误: {flag_name} 不得覆盖输入文件 --assertions（同一文件 {val}）",
                file=sys.stderr,
            )
            return 2
        if _is_path_inside(val, case_dir):
            print(
                f"错误: {flag_name} 输出路径不得位于案例目录内（{val}），请写到案例目录之外的归档目录",
                file=sys.stderr,
            )
            return 2

    preflight_targets = [(args.json, "修复结果")]
    if not args.apply_confirmed:
        preflight_targets.append((args.md, "修复报告"))
    for target, label in preflight_targets:
        if target:
            try:
                _preflight_output_target(target, label)
            except OSError as exc:
                print(f"错误: {exc}", file=sys.stderr)
                return 2

    work = ""
    if args.apply_confirmed:
        from .repair_source import ConfirmationGateError, apply_confirmed_via_source_api

        try:
            work = args.work or tempfile.mkdtemp(prefix="assertboard-repair-source-")
            if _is_path_inside(work, case_dir) or _is_path_inside(case_dir, work):
                print(f"错误: 工作目录不能与源案例目录重叠（{work} 与 {case_dir}）", file=sys.stderr)
                return 2
            os.makedirs(work, exist_ok=True)
            res = apply_confirmed_via_source_api(
                case_dir,
                work,
                assertion_file=args.assertions,
                confirm_ids=args.confirm_proposal or [],
                confirmed_by=args.confirmed_by,
                execute_live=args.live_source_api,
            )
        except ConfirmationGateError as exc:
            print(f"人工确认门禁拒绝: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2
        except Exception as exc:
            print(f"错误: 经确认的修复写回失败: {type(exc).__name__}: {_safe_cli_text(exc)}", file=sys.stderr)
            return 2
        finally:
            if work and not args.keep and not args.work:
                shutil.rmtree(work, ignore_errors=True)

        if args.json:
            try:
                _write_text_atomic(
                    args.json, _clean_output_text(json.dumps(res, ensure_ascii=False, indent=2) + "\n")
                )
            except (OSError, ValueError, TypeError, RecursionError) as exc:
                print(f"错误: 修复结果 JSON 写入失败: {_safe_cli_text(exc)}", file=sys.stderr)
                return 2
            print(f"经确认写回与回归结果已写入: {args.json}")
        if not args.quiet:
            print(f"案例: {res['case']}")
            print(f"执行模式: {res['execution_mode']}")
            print(f"确认人: {res['confirmation']['confirmed_by']}")
            print(f"确认提案: {', '.join(res['applied'])}")
            print(f"状态: {res['status']} — {res['reason']}")
            refresh = res.get("runtime_refresh")
            if refresh is not None:
                if refresh.get("refreshed") is True:
                    print(f"运行时证据刷新: 成功（工程 {refresh.get('project_sha256', '')}）")
                else:
                    print(f"运行时证据刷新: 未完成 — {refresh.get('reason', '未知原因')}")
            reg = res.get("regression")
            if reg is not None:
                print(f"已修复: {', '.join(reg['fixed']) or '无'}")
                print(f"仍违反: {', '.join(reg['still_violated']) or '无'}")
                print(f"修复后无法验证: {', '.join(reg.get('unverified_after') or []) or '无'}")
                print(f"修复后结果缺失: {', '.join(reg.get('missing_after') or []) or '无'}")
                print(f"新增违反: {', '.join(reg['new_violation']) or '无'}")
                print(f"新增求值错误: {', '.join(reg['new_error']) or '无'}")
        return int(res["exit_code"])

    try:
        if args.regress:
            work = args.work or tempfile.mkdtemp(prefix="assertboard-repair-")
            if _is_path_inside(work, case_dir) or _is_path_inside(case_dir, work):
                print(f"错误: 工作目录不能与源案例目录重叠（{work} 与 {case_dir}）", file=sys.stderr)
                return 2
            os.makedirs(work, exist_ok=True)
            study = run_repair_study(
                case_dir, work, args.assertions, refresh_runtime=args.refresh_runtime
            )
        else:
            from .engine import run_case

            report = run_case(case_dir, args.assertions)
            proposals = build_proposals(case_dir, args.assertions, report=report)
            study = {
                "case": report.case,
                "proposals": [p.to_dict() for p in proposals],
                "applied": [],
                "regression": None,
            }
    except Exception as exc:
        print(f"错误: 修复提案生成失败: {type(exc).__name__}: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    finally:
        if work and not args.keep and not args.work:
            shutil.rmtree(work, ignore_errors=True)

    try:
        if args.json:
            _write_text_atomic(
                args.json, _clean_output_text(json.dumps(study, ensure_ascii=False, indent=2))
            )
        if args.md:
            _write_text_atomic(args.md, _clean_output_text(render_repair_markdown(study)))
    except (OSError, ValueError, TypeError, RecursionError) as exc:
        print(f"错误: 修复报告写入失败: {_safe_cli_text(exc)}", file=sys.stderr)
        return 2
    if args.json:
        print(f"提案与回归结果已写入: {args.json}")
    if args.md:
        print(f"提案与回归报告已写入: {args.md}")

    props = study["proposals"]
    reg = study.get("regression")

    if not args.quiet:
        print(f"案例: {study['case']}")
        print(f"提案条数        {len(props)}")
        for lvl, label in (
            (LEVEL_MECHANICAL, "可机械执行"),
            (LEVEL_NEEDS_DECISION, "需人工判定"),
            (LEVEL_NEEDS_DESIGN, "需人工设计"),
        ):
            n = sum(1 for p in props if p["level"] == lvl)
            print(f"  {label:<12}{n}")
        print()
        for p in props:
            print(f"[{p['level']}] {p['assertion_id']}  {p['action']}")
            for s in p["side_effects"]:
                print(f"       连带：{s}")
            if p["level"] != LEVEL_MECHANICAL and p.get("reason"):
                print(f"       原因：{p['reason']}")
            if p["level"] != LEVEL_MECHANICAL and p.get("location"):
                print(f"       定位：{p['location']}")
        print()
        if reg is not None:
            print(f"已应用提案      {', '.join(study['applied']) or '无'}")
            print(f"已修复          {', '.join(reg['fixed']) or '无'}")
            print(f"仍违反          {', '.join(reg['still_violated']) or '无'}")
            print(f"修复后无法验证  {', '.join(reg.get('unverified_after') or []) or '无'}")
            print(f"修复后结果缺失  {', '.join(reg.get('missing_after') or []) or '无'}")
            print(f"新增违反        {', '.join(reg['new_violation']) or '无'}")
            print(f"新增求值错误    {', '.join(reg['new_error']) or '无'}")
            print(f"回归结论        {'通过' if reg['passed'] else '未通过（不得单独写回）'}")
            print()

    if reg is not None and not reg["passed"]:
        return 3
    return 1 if props else 0


def _runtime_project_meta(case_dir: str) -> dict:
    """读取断言集中的 project 元信息；不可读或形状错误时告警并返回空字典。"""
    apath = os.path.join(case_dir, "assertions.json")
    if not os.path.isfile(apath):
        return {}
    try:
        with open(apath, encoding="utf-8-sig") as f:
            raw = json.load(f, object_pairs_hook=_unique_json_fields)
        if not isinstance(raw, dict):
            raise ValueError("断言集顶层必须是 JSON 对象")
        project = raw.get("project")
        if project is None:
            return {}
        if not isinstance(project, dict):
            raise ValueError("断言集 project 必须是 JSON 对象")
        return project
    except Exception as exc:
        print(
            f"警告: 断言集不可读，忽略其中的工程元信息（{type(exc).__name__}: {exc}）",
            file=sys.stderr,
        )
        return {}


def _cmd_runtime(args: argparse.Namespace) -> int:
    """采集运行时证据（lceda-pro CLI）并写入归档。

    只取证、不求值、不改工程：证据在工程**副本**上采集，会话用完即销毁。
    """
    from .evidence import load_netlist
    from .evidence import runtime as rt

    case_dir = args.case
    if not os.path.isdir(case_dir):
        print(f"错误: 案例目录不存在: {case_dir}", file=sys.stderr)
        return 2

    out = args.out or os.path.join(case_dir, "runtime", "evidence.json")
    audit_dir = (
        None
        if args.no_step_logs
        else (args.audit_dir or os.path.join(os.path.dirname(os.path.abspath(out)), "steps"))
    )
    try:
        _preflight_output_target(out, "运行时证据")
        if audit_dir:
            _preflight_directory_target(audit_dir, "审计步骤目录")
    except OSError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2

    # 断言集里的工程元信息是 provenance 的第一来源（外部工程 / 上游 commit / 明细前缀），
    # 命令行参数只做覆盖，避免「证据里写的来源」与「案例声明的来源」两处漂移。
    meta_project = _runtime_project_meta(case_dir)

    project_dir = args.project or case_dir
    ids: list[str] = []
    net = args.netlist or _find_netlist(case_dir)
    if net and os.path.isfile(net):
        try:
            nl = load_netlist(net)
            ids = sorted({c.supplier_part for c in nl.components.values() if c.supplier_part})
        except Exception as exc:  # 网表坏了不应让运行时取证整体失败
            print(
                f"警告: 网表不可读，跳过器件库核对（{type(exc).__name__}: {exc}）",
                file=sys.stderr,
            )
    else:
        print("提示: 未找到网表文件，立创编号改由生产探针从网表摘要推导", file=sys.stderr)

    external = _strict_bool_flag(args.external_project) or _strict_bool_flag(
        meta_project.get("external_project")
    )
    upstream_raw = meta_project.get("upstream")
    upstream = dict(upstream_raw) if isinstance(upstream_raw, dict) else {}
    if args.upstream_repo:
        upstream["repo"] = args.upstream_repo
    if args.upstream_commit:
        upstream["commit"] = args.upstream_commit
    if args.upstream_path:
        upstream["path"] = args.upstream_path
    prefixes_raw = meta_project.get("production_detail_prefixes")
    prefixes = [str(p) for p in prefixes_raw] if isinstance(prefixes_raw, list) else []
    for p in args.detail_prefix or []:
        if p not in prefixes:
            prefixes.append(p)

    try:
        ev = rt.collect(
            project_dir,
            # 没有网表（外部工程）时交给生产探针推导立创编号
            lcsc_ids=ids or None,
            external_project=external,
            upstream=upstream,
            detail_prefixes=prefixes,
            audit_dir=audit_dir,
        )
    except Exception as exc:
        print(f"错误: 运行时取证异常: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    for s in ev.steps:
        suffix = f" -> {s.audit_file}" if s.audit_file else ""
        print(f"  [{'OK ' if s.ok else 'FAIL'}] {s.name}: {s.detail}{suffix}")

    if not ev.available:
        print(f"运行时取证失败：{ev.reason}", file=sys.stderr)
        return 1

    try:
        rt.save_archived(ev, out)
    except OSError as exc:
        print(f"错误: 无法写入运行时证据: {exc}", file=sys.stderr)
        return 2
    if audit_dir and os.path.isdir(audit_dir):
        print(f"已落盘每步 CLI 原始 JSON: {audit_dir}")
    devices = ev.library.get("devices") or {}
    prod = ev.production or {}
    sch_sum = ((prod.get("sch") or {}).get("summary") or {})
    pcb_sum = ((prod.get("pcb") or {}).get("summary") or {})
    diff = prod.get("diff") or {}
    queried = ids or sorted(sch_sum.get("uniqueLcsc") or [])
    print(f"已写入归档证据: {out}")
    print(
        f"  CLI {ev.cli_version} | 工程清单哈希 {ev.project_sha256[:16]} | 采集于 {ev.collected_at}"
    )
    print(
        f"  图页 {len(ev.discovery.get('pages') or [])} | "
        f"PCB {len(ev.discovery.get('pcbs') or [])} | "
        f"库命中 {len(devices)}/{len(queried)}"
    )
    if prod:
        print(
            f"  生产数据：原理图器件 {sch_sum.get('components')} / PCB 器件 {pcb_sum.get('components')} | "
            f"仅 PCB {len(diff.get('onlyInPcb') or [])} 个 | "
            f"引脚级差异 {diff.get('pinDiffCount')} 条 | "
            f"导出 {sorted((prod.get('files') or {}).keys())}"
        )
    if ev.external_project:
        up = ev.upstream or {}
        print(
            "  外部工程：工程文件不随本仓库分发；来源 "
            f"{up.get('repo', '?')}@{up.get('commit', '?')}/{up.get('path', '?')}；"
            f"逐文件哈希 {len(ev.project_files or {})} 个"
        )
    if prefixes:
        print(f"  引脚明细前缀（仅这些位号保留引脚级明细）：{prefixes}")
    return 0


def main(argv: list[str] | None = None) -> int:
    harden_stdio_encoding()
    parser = argparse.ArgumentParser(
        prog="assertboard",
        description="AssertBoard — 断言式板级验收 Agent",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    p_run = sub.add_parser("run", help="对一个案例执行验收")
    p_run.add_argument("case", help="案例目录路径，如 cases/breath-led")
    p_run.add_argument("--assertions", help="断言集文件路径（默认 <case>/assertions.json）")
    p_run.add_argument("--json", help="输出 JSON 报告到指定路径")
    p_run.add_argument("--md", help="输出 Markdown 报告到指定路径")
    p_run.add_argument("--html", help="输出零依赖单文件交互式 HTML 可视化报告（含 2D PCB 缺陷定位）")
    p_run.add_argument("--fail-only", action="store_true", help="终端只打印汇总与 FAIL/ERROR 明细，省略 UNVERIFIABLE 列表（不影响报告文件与退出码）")
    p_run.add_argument("--summary-only", action="store_true", help="终端只打印汇总、投板结论与可判定率（不影响报告文件与退出码）")
    p_run.add_argument("--quiet", action="store_true", help="不打印控制台摘要")
    p_run.set_defaults(func=_cmd_run)

    p_diff = sub.add_parser("diff", help="对比前后两份验收报告：已修复 / 新引入 / 仍存在 / 新 UNVERIFIABLE")
    p_diff.add_argument("old", help="旧版报告 JSON（assertboard run --json 产物）")
    p_diff.add_argument("new", help="新版报告 JSON")
    p_diff.add_argument(
        "--fail-on",
        choices=["new-fail", "new-fail-or-unverifiable", "any-fail"],
        default="new-fail",
        help="门禁阻断策略（默认 new-fail：仅新引入 FAIL/ERROR 阻断）",
    )
    p_diff.add_argument("--json", help="输出增量 JSON 路径")
    p_diff.add_argument("--md", help="输出增量 Markdown 路径")
    p_diff.add_argument("--html", help="输出零依赖单文件交互式增量对比 HTML 报告路径")
    p_diff.add_argument("--sarif", help="输出 SARIF 2.1.0 路径")
    p_diff.add_argument("--junit", help="输出 JUnit XML 路径")
    p_diff.set_defaults(func=_cmd_diff)

    p_gate = sub.add_parser("gate", help="CI 门禁：按报告或 --since 增量结论返回退出码，支持 SARIF/JUnit")
    p_gate.add_argument("report", help="待门禁的报告 JSON")
    p_gate.add_argument("--since", help="基线报告 JSON；提供后只阻断新增问题")
    p_gate.add_argument(
        "--fail-on",
        choices=["new-fail", "new-fail-or-unverifiable", "any-fail"],
        default=None,
        help="阻断策略（无 --since 默认 any-fail；有 --since 默认 new-fail）",
    )
    p_gate.add_argument("--json", help="输出门禁结论 JSON 路径")
    p_gate.add_argument("--html", help="输出零依赖单文件交互式门禁 HTML 报告路径")
    p_gate.add_argument("--sarif", help="输出 SARIF 2.1.0 路径")
    p_gate.add_argument("--junit", help="输出 JUnit XML 路径")
    p_gate.add_argument("--quiet", action="store_true", help="不打印控制台摘要")
    p_gate.set_defaults(func=_cmd_gate)

    p_ds = sub.add_parser("datasheet", help="离线抽取数据手册 PDF 的文本与关键参数，可直接生成 datasheet-snapshot.json")
    p_ds.add_argument("pdf", help="数据手册 PDF 路径")
    p_ds.add_argument("--mpn", help="可选：器件型号（写入输出，便于归档）")
    p_ds.add_argument("--lcsc", help="立创编号（--snapshot 模式必填，作为快照 parts 键）")
    p_ds.add_argument("--package", help="可选：封装（如 0603 / SOT-223），开启封装专属矩阵行/热阻/注记功耗抽取")
    p_ds.add_argument("--text", action="store_true", help="在输出 JSON 中附带完整抽取文本")
    p_ds.add_argument("--json", help="把抽取报告原子写入该 JSON 文件（缺省打印到标准输出）")
    p_ds.add_argument("--snapshot", help="直接生成可供断言读取的 datasheet-snapshot.json 路径（须配合 --lcsc）")
    p_ds.add_argument("--merge", action="store_true", help="合并进 --snapshot 指定的已存在快照（保留其他型号与未冲突字段）")
    p_ds.add_argument("--overwrite-fields", action="store_true", help="仅配合 --merge：允许覆盖同名的不同数值字段")
    p_ds.add_argument("--include-conflicted", action="store_true", help="写入快照时包含存在多值冲突的字段（默认排除）")
    p_ds.set_defaults(func=_cmd_datasheet)

    p_su = sub.add_parser("supply", help="从 LCSC 商品页 HTML 生成 supply-snapshot.json（默认离线，--fetch 显式联网）")
    p_su.add_argument("--lcsc", action="append", help="立创编号（如 C25804），可重复多次；仅给编号时需显式加 --fetch")
    p_su.add_argument("--html", action="append", help="本地保存的 LCSC 商品页 HTML 路径，可重复多次（离线解析）")
    p_su.add_argument("--fetch", action="store_true", help="显式允许联网抓取 --lcsc 对应的 LCSC 商品页（超时受 --timeout 控制）")
    p_su.add_argument("--timeout", type=float, default=20.0, help="联网抓取超时秒数（默认 20，须为正数）")
    p_su.add_argument("--merge", action="store_true", help="与 --json 指定的已有快照合并，保留未在本次列表中的型号")
    p_su.add_argument("--json", help="把生成的供应快照原子写入该 JSON 文件（缺省打印到标准输出）")
    p_su.set_defaults(func=_cmd_supply)

    p_sp = sub.add_parser("spice", help="解析 SPICE 工作点结果（JSON 或 ngspice 文本输出）为统一快照 JSON")
    p_sp.add_argument("file", help="工作点结果文件（.json 快照或 ngspice 批处理输出文本）")
    p_sp.add_argument("--json", help="把归一化工作点 JSON 原子写入该文件（缺省打印到标准输出）")
    p_sp.set_defaults(func=_cmd_spice)

    p_format = sub.add_parser("format-check", help="用嘉立创官方校验器预检 .eprj3 的源文件")
    p_format.add_argument("project", type=Path, help=".eprj3 文件或含单个 .eprj3 的工程目录")
    p_format.add_argument("--json", type=Path, help="将逐文件诊断原子写入该 JSON 文件（可覆盖旧报告）")
    p_format.set_defaults(func=_cmd_format_check)

    p_handoff = sub.add_parser("handoff", help="无人值守地接收 .eprj3、采集现场证据并生成验收门禁")
    p_handoff.add_argument("project", type=Path, help=".eprj3 文件或含单个 .eprj3 的工程目录")
    p_handoff.add_argument("--assertions", type=Path, required=True, help="独立验收断言集 JSON")
    p_handoff.add_argument("--out", dest="output", type=Path, required=True, help="独立且尚不存在的输出目录")
    p_handoff.add_argument("--since", type=Path, help="上一版 report.json；省略时自动查找同级作业中同断言集的上一版")
    p_handoff.add_argument("--fail-on", choices=["new-fail", "new-fail-or-unverifiable", "any-fail"],
                           default="new-fail", help="增量门禁策略（默认 new-fail）")
    p_handoff.set_defaults(func=_cmd_handoff)

    p_watch = sub.add_parser("watch", help="持续验收已发布的工程版本")
    p_watch.add_argument("inbox", type=Path, help="包含各工程版本目录的收件目录")
    p_watch.add_argument("--assertions", type=Path, required=True, help="由验收方预设的断言集 JSON")
    p_watch.add_argument("--out", dest="output", type=Path, required=True, help="作业输出根目录")
    p_watch.add_argument("--idle-timeout", type=float, help="空闲自动退出秒数，0 表示只扫描一次")
    p_watch.add_argument("--fail-on", choices=["new-fail", "new-fail-or-unverifiable", "any-fail"],
                         default="new-fail", help="增量门禁策略（默认 new-fail）")
    p_watch.set_defaults(func=_cmd_watch)

    p_sug = sub.add_parser("suggest", help="按案例网表推荐领域断言模板候选（只读，不自动写入断言集）")
    p_sug.add_argument("case", help="案例目录路径，如 cases/i2c-pullup-min")
    p_sug.add_argument(
        "--modules",
        help="指定模块（逗号分隔）：mcu_min,i2c,usb_c,power,charger,can_rs485；默认按网表自动检测",
    )
    p_sug.add_argument("--all", action="store_true", help="列出全部 6 个模板包（未推断项为待填占位）")
    p_sug.add_argument("--json", help="输出候选 JSON 到指定路径")
    p_sug.add_argument("--md", help="输出候选 Markdown 到指定路径")
    p_sug.add_argument("--quiet", action="store_true", help="不打印控制台摘要")
    p_sug.set_defaults(func=_cmd_suggest)

    p_kinds = sub.add_parser("kinds", help="列出可用的断言类型；--describe 查看单类规格（参数说明与示例）")
    p_kinds.add_argument("--json", action="store_true", help="输出机器可读 JSON（全部规格或配合 --describe 的单类规格）")
    p_kinds.add_argument("--describe", metavar="KIND", help="查看某一类断言的规格：摘要、参数说明、参数类型与示例")
    p_kinds.add_argument("--search", metavar="TEXT", help="按名称、摘要或参数说明关键词不区分大小写筛选断言类型")
    p_kinds.add_argument("--severity", choices=("blocker", "major", "minor", "info"), help="按默认严重度筛选断言类型")
    p_kinds.add_argument("--prefix", metavar="PREFIX", help="按断言类型名前缀筛选，如 pcb_ / runtime_")
    p_kinds.set_defaults(func=_cmd_kinds)

    p_doc = sub.add_parser(
        "doctor",
        help="一键自检环境就绪度（Python/断言引擎/lceda-pro CLI/模型厂商配置/本地案例健康度）",
    )
    p_doc.add_argument("--json", action="store_true", help="输出机器可读 JSON 诊断")
    p_doc.add_argument("--no-eda", action="store_true", help="跳过本机 lceda-pro CLI 探测（离线快速模式）")
    p_doc.add_argument("--cases-root", help="指定案例根目录（默认仓库 cases/）")
    p_doc.add_argument("--timeout", type=float, default=15.0, help="CLI 探测超时秒数（默认 15）")
    p_doc.set_defaults(func=_cmd_doctor)

    p_probe = sub.add_parser(
        "probe-reviewers",
        help="复核员 API 预检：逐个发 1 条极小请求，确认模型可用性、延迟与余额/配额状态（不重试）",
    )
    p_probe.add_argument(
        "--reviewer",
        action="append",
        metavar="厂商/模型",
        help="待预检的复核员，可重复；至少 1 个，如 --reviewer deepseek/deepseek-chat",
    )
    p_probe.add_argument(
        "--manifest",
        metavar="PATH",
        help="直接读取 manifest.json 中的 reviewers 列表作为待预检复核员（与 --reviewer 二选一）",
    )
    p_probe.add_argument(
        "--check-config",
        action="store_true",
        help="纯离线检查 API Key 环境变量、base_url、模型名能否本地解析（不发任何网络请求）",
    )
    p_probe.add_argument("--timeout", type=float, default=30.0, help="单家请求超时秒数（默认 30）")
    p_probe.add_argument("--max-tokens", type=int, default=256, help="单次预检最大输出 token（默认 256）")
    p_probe.add_argument("--json", metavar="PATH", help="将预检结果写入 JSON 文件（便于留证）")
    p_probe.add_argument("--quiet", action="store_true", help="不打印文本摘要（配合 --json 使用）")
    p_probe.set_defaults(func=_cmd_probe_reviewers)

    p_rt = sub.add_parser(
        "runtime",
        help="采集运行时证据（lceda-pro CLI：ERC/DRC/器件重叠/叠层/器件库/生产数据）并写入归档",
    )
    p_rt.add_argument("case", help="案例目录路径，如 cases/breath-led")
    p_rt.add_argument("--project", help="工程目录（含 .eprj3），默认同案例目录")
    p_rt.add_argument("--netlist", help="网表路径（取立创编号做库核对），默认自动扫描")
    p_rt.add_argument("--out", help="归档输出路径（默认 <case>/runtime/evidence.json）")
    p_rt.add_argument(
        "--audit-dir",
        help="每步 CLI 返回原始 JSON 的落盘目录（默认与 --out 同级的 steps/ 目录）",
    )
    p_rt.add_argument(
        "--no-step-logs",
        action="store_true",
        help="禁用每步 CLI 原始 JSON 落盘",
    )
    p_rt.add_argument(
        "--external-project",
        action="store_true",
        help="工程不随本仓库分发（无 LICENSE）：归档里只记录来源与逐文件哈希，不搬运工程数据",
    )
    p_rt.add_argument("--upstream-repo", help="外部工程来源仓库，如 https://github.com/...")
    p_rt.add_argument("--upstream-commit", help="外部工程固定 commit")
    p_rt.add_argument("--upstream-path", help="外部工程在来源仓库里的路径")
    p_rt.add_argument(
        "--detail-prefix",
        action="append",
        help="需要保留引脚级明细的位号前缀（可重复），如 LED",
    )
    p_rt.set_defaults(func=_cmd_runtime)

    p_ic = sub.add_parser("intent-coverage", help="评测设计意图章节 → 断言的覆盖率与来源可追溯率")
    p_ic.add_argument("case", help="案例目录路径（需含 intent.md）")
    p_ic.add_argument("--assertions", help="断言集路径（默认 <case>/assertions.json）")
    p_ic.add_argument("--json", help="把评测结果写入该路径（JSON）")
    p_ic.add_argument("--md", help="把评测报告写入该路径（Markdown）")
    p_ic.set_defaults(func=_cmd_intent_coverage)

    p_gen = sub.add_parser("generate", help="用模型把设计意图转成断言集")
    p_gen.add_argument("case", help="案例目录路径，如 cases/breath-led")
    p_gen.add_argument("--intent", help="设计意图（自然语言）")
    p_gen.add_argument("--intent-file", help="从文件读取设计意图")
    p_gen.add_argument("--netlist", help="网表路径（默认自动扫描 <case>/export/*-netlist.net）")
    p_gen.add_argument(
        "--with-engineering-evidence", action="store_true",
        help="向模型提供同一案例的 PCB、BOM、贴片坐标与生产文件事实摘要",
    )
    p_gen.add_argument(
        "--no-critique", action="store_true",
        help="关闭初版通过后的静态盲区覆盖自审与自动补漏轮",
    )
    p_gen.add_argument("--out", help="输出断言集路径（默认 <case>/assertions.generated.json）")
    p_gen.add_argument("--record", help="把模型运行记录写入该路径（JSON）")
    p_gen.add_argument("--coverage-json", help="生成后输出 意图→断言覆盖率 评测 JSON")
    p_gen.add_argument("--coverage-md", help="生成后输出 意图→断言覆盖率 评测 Markdown")
    p_gen.add_argument(
        "--provider",
        help="厂商: deepseek / dashscope / zhipu / moonshot / openai / zeoapi / minimax / gemini",
    )
    p_gen.add_argument("--model", help="模型名（默认用厂商预置）")
    p_gen.add_argument("--base-url", help="覆盖 API 端点")
    p_gen.add_argument("--api-key", help="API key（建议改用环境变量，避免留在命令历史里）")
    p_gen.add_argument("--max-retries", type=int, default=3, help="校验失败后的最大重试次数（默认 3）")
    p_gen.add_argument("--timeout", type=float, default=120.0, help="单次调用超时秒数（默认 120）")
    p_gen.add_argument(
        "--max-tokens",
        type=int,
        default=16384,
        help="单次生成的最大 token（默认 16384；推理模型的 reasoning_tokens 计入该预算）",
    )
    p_gen.add_argument("--force", action="store_true", help="覆盖已存在的输出文件")
    p_gen.add_argument("--verify", action="store_true", help="生成后立即用引擎试跑")
    p_gen.set_defaults(func=_cmd_generate)

    p_inj = sub.add_parser("inject", help="缺陷注入对照实验（案例 2）")
    p_inj.add_argument("case", help="源案例目录路径，如 cases/breath-led")
    p_inj.add_argument("--defects", help="逗号分隔的缺陷编号（默认全部，含对照组 D00）")
    p_inj.add_argument("--work", help="变体工作目录（默认用临时目录，结束后清理）")
    p_inj.add_argument("--keep", action="store_true", help="保留临时变体目录")
    p_inj.add_argument("--json", help="把实验结果写入该路径（JSON）")
    p_inj.add_argument("--md", help="把实验报告写入该路径（Markdown）")
    p_inj.add_argument("--quiet", action="store_true", help="不打印控制台摘要")
    p_inj.set_defaults(func=_cmd_inject)

    p_q = sub.add_parser("quality", help="断言集质量量化（同一批注入缺陷上比较检出能力）")
    p_q.add_argument("case", help="源案例目录路径，如 cases/breath-led")
    p_q.add_argument("--set", action="append", help="追加比较集，形如 名称=断言集路径（可重复）")
    p_q.add_argument("--no-default", action="store_true", help="不使用默认集合（手写 + 已归档模型断言集）")
    p_q.add_argument("--work", help="变体工作目录（默认用临时目录，结束后清理）")
    p_q.add_argument("--keep", action="store_true", help="保留临时变体目录")
    p_q.add_argument("--json", help="把量化结果写入该路径（JSON）")
    p_q.add_argument("--md", help="把量化报告写入该路径（Markdown）")
    p_q.add_argument("--quiet", action="store_true", help="不打印控制台摘要")
    p_q.set_defaults(func=_cmd_quality)

    p_cc = sub.add_parser(
        "crosscheck", help="多模型交叉验证：多个模型独立复核判定，分歧项升级为人工复核"
    )
    p_cc.add_argument("case", help="案例目录路径，如 cases/breath-led")
    p_cc.add_argument("--assertions", help="断言集文件路径（默认 <case>/assertions.json）")
    p_cc.add_argument(
        "--reviewer",
        action="append",
        help="复核员，形如 厂商/模型（可重复，至少 2 个；单模型属自查）",
    )
    p_cc.add_argument(
        "--scope",
        choices=["non-pass", "all"],
        default="non-pass",
        help="复核范围：non-pass（默认，只复核非 PASS 项）/ all",
    )
    p_cc.add_argument("--ids", help="只复核指定断言 ID（逗号分隔）")
    p_cc.add_argument(
        "--responses",
        help="离线夹具 JSON（断言ID → 复核员 → 响应）；提供后不调用模型，报告标记 mode=fixture",
    )
    p_cc.add_argument("--json", help="把交叉验证结果写入该路径（JSON）")
    p_cc.add_argument("--md", help="把交叉验证报告写入该路径（Markdown）")
    p_cc.add_argument("--record", help="把模型调用记录写入该路径（JSON）")
    p_cc.add_argument("--timeout", type=float, default=120.0, help="单次调用超时秒数（默认 120）")
    p_cc.add_argument("--max-tokens", type=int, default=2048, help="单次复核的最大 token（默认 2048）")
    p_cc.add_argument(
        "--blind",
        action="store_true",
        help="盲审模式：不向复核员展示引擎判定、违反清单或引擎证据，仅提供断言规格与原始工程数据摘要",
    )
    p_cc.add_argument(
        "--workers",
        type=int,
        default=0,
        help="并发复核线程数（0=自动按复核员数并发，上限 5；1=顺序执行）",
    )
    p_cc.add_argument(
        "--retries",
        type=int,
        default=0,
        help="单个复核员调用失败或响应不合法时的最大重试次数（默认 0；总尝试=1+retries）",
    )
    p_cc.add_argument(
        "--retry-delay",
        type=float,
        default=2.0,
        help="重试间隔秒数（默认 2.0；仅在 --retries > 0 时生效）",
    )
    p_cc.add_argument(
        "--conflict-recheck",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="复核员理由与结论疑似矛盾时自动澄清复核 1 次（默认开启；--no-conflict-recheck 关闭）",
    )
    p_cc.add_argument(
        "--max-calls",
        type=int,
        default=0,
        help="整批真实模型调用硬上限（默认 0=不限）；用尽后剩余调用位跳过不发请求，用于控制 API 预算",
    )
    p_cc.add_argument(
        "--resume",
        help="从上次 --json 结果断点续跑：复用同案例/同提示词/同摘要下已成功的复核，仅补跑缺失或失败调用位",
    )
    p_cc.add_argument("--quiet", action="store_true", help="不打印控制台摘要")
    p_cc.set_defaults(func=_cmd_crosscheck)

    p_rep = sub.add_parser(
        "repair",
        help="生成修复提案（只读，不写回工程）并可选做回归验证",
    )
    p_rep.add_argument("case", help="案例目录路径，如 cases/breath-led")
    p_rep.add_argument("--assertions", help="断言集文件路径（默认 <case>/assertions.json）")
    p_rep.add_argument(
        "--regress",
        action="store_true",
        help="把可机械执行的提案应用到案例副本并重跑同一断言集，逐条对比修复前后",
    )
    p_rep.add_argument("--work", help="副本工作目录（默认用临时目录，结束后清理）")
    p_rep.add_argument("--keep", action="store_true", help="保留临时副本目录")
    p_rep.add_argument(
        "--refresh-runtime",
        action="store_true",
        help=(
            "回归前在副本上重新采集运行时证据（需 lceda-pro CLI）。"
            "补丁改了工程文件后源案例的归档证据即失效，不重新采集时运行时断言"
            "会降级为 UNVERIFIABLE，并被如实计入「修复后无法验证」而非「已修复」"
        ),
    )
    p_rep.add_argument(
        "--apply-confirmed",
        action="store_true",
        help="经人工确认后生成官方 Source API 补丁并在副本执行回归（绝不修改源工程，须同时提供 --confirm-proposal 与 --confirmed-by）",
    )
    p_rep.add_argument(
        "--confirm-proposal",
        action="append",
        help="人工明确确认要应用的 mechanical 提案断言 ID（可重复）",
    )
    p_rep.add_argument(
        "--confirmed-by",
        help="人工确认人标识（与 --apply-confirmed 搭配必填）",
    )
    p_rep.add_argument(
        "--live-source-api",
        action="store_true",
        help="与 --apply-confirmed 搭配：通过 lceda-pro CLI 在工程副本上实际执行 Source API 写回与格式校验",
    )
    p_rep.add_argument("--json", help="把提案与回归结果写入该路径（JSON）")
    p_rep.add_argument("--md", help="把提案与回归报告写入该路径（Markdown）")
    p_rep.add_argument("--quiet", action="store_true", help="不打印控制台摘要")
    p_rep.set_defaults(func=_cmd_repair)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except UnicodeDecodeError as exc:
        print(f"错误: 文件编码错误（需要 UTF-8）: {exc}", file=sys.stderr)
        return 2
    except OSError as exc:
        print(f"错误: 文件操作失败: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
