#!/usr/bin/env python3
"""GitHub Action 的本地执行核心：一次调用完成「验收 → 门禁 → Job Summary → PR 评论 → 步骤输出」。

由仓库根目录的 ``action.yml`` 复合步骤调用，也可以在本地直接运行（无第三方依赖）：

    python tools/github_action.py --case-dir cases/crystal-guard-min \
        --report tmp/action/report.json --summary --summary-file tmp/action/summary.md

为何不直接把 ``run`` 和 ``gate`` 写成两条 shell 步骤
----------------------------------------------------
``assertboard run`` 在存在 FAIL/ERROR 时按设计返回退出码 1，但 CI 里是否阻断必须交给
``gate`` 判定：增量模式下（``--baseline-report``）存量 FAIL 可以继续存在，只阻断新引入的问题。
因此本脚本先捕获 ``run`` 的退出码（只要求产出报告），再以 ``gate`` 的退出码作为最终结果。

产出与约定
----------
* ``--report``：验收报告 JSON（必需）；
* ``--md`` / ``--html``：可选 Markdown / HTML 报告；
* ``--gate-json``：门禁结论 JSON（缺省为 ``<report>.gate.json``）；
* ``--sarif`` / ``--junit``：可选 SARIF 2.1.0 / JUnit XML；
* ``--summary``：把 Markdown 报告追加到 ``GITHUB_STEP_SUMMARY``（未设置时退回 ``--summary-file``）；
* ``--pr-comment auto|true|false``：在 ``pull_request`` 事件下把精简门禁结论写成 sticky PR 评论
  （凭 ``GITHUB_TOKEN`` 调 REST API；失败只告警，不改变门禁结果与退出码）；
* ``GITHUB_OUTPUT``（或 ``--github-output``）：追加 ``report`` / ``gate_json`` /
  ``release_decision`` / ``gate_exit_code`` / ``pr_comment`` 五个步骤输出。

返回码：``gate`` 的 0/1（放行/阻断）；参数或输入错误返回 2。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import urllib.error
import urllib.request
from typing import Optional, Sequence

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(ROOT, "src")
if SRC not in sys.path:
    sys.path.insert(0, SRC)

FAIL_ON_CHOICES = ("new-fail", "new-fail-or-unverifiable", "any-fail")
PR_COMMENT_CHOICES = ("auto", "true", "false")
PR_COMMENT_MARKER = "<!-- assertboard-gate:sticky -->"
_PR_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
_PR_URL_RE = re.compile(r"^https?://[^\s)]+$")


def _call_cli(argv: Sequence[str]) -> int:
    """在同一进程内调用 assertboard CLI，返回其退出码（不触发 sys.exit）。"""
    from assertboard.cli import main as cli_main

    try:
        rc = cli_main(list(argv))
    except SystemExit as exc:  # argparse 参数错误等
        code = exc.code
        return int(code) if isinstance(code, int) else 2
    return int(rc or 0)


def _append_text(path: str, text: str) -> None:
    os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write(text)


def _unique_json_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    out: dict[str, object] = {}
    for k, v in pairs:
        if k in out:
            raise ValueError(f"JSON 存在重复字段: {k!r}")
        out[k] = v
    return out


def _load_json(path: str) -> Optional[dict]:
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_unique_json_fields)
        return data if isinstance(data, dict) else None
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None


def _release_decision(report_path: str, gate_path: str) -> str:
    gate = _load_json(gate_path) or {}
    rel = gate.get("release")
    if isinstance(rel, dict) and isinstance(rel.get("decision"), str):
        return rel["decision"]
    report = _load_json(report_path) or {}
    rel = report.get("release")
    if isinstance(rel, dict) and isinstance(rel.get("decision"), str):
        return rel["decision"]
    return ""


def _cleanup_tmp(md: str, tmp_dir: str) -> None:
    try:
        if md and os.path.isfile(md):
            os.remove(md)
        os.rmdir(tmp_dir)
    except OSError:
        pass


def _write_github_outputs(path: str, values: dict) -> None:
    lines = []
    for key, val in values.items():
        text = "" if val is None else str(val)
        # GITHUB_OUTPUT 单行格式不接受裸换行；路径/枚举值正常不会出现。
        text = text.replace("\r", " ").replace("\n", " ")
        lines.append("%s=%s\n" % (key, text))
    _append_text(path, "".join(lines))


def _inline(value: object, limit: int = 80) -> str:
    """把任意值压成安全的单行 Markdown inline 文本（去反引号/换行并限长）。"""
    text = "" if value is None else str(value)
    text = text.replace("`", "'").replace("\r", " ").replace("\n", " ")
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) > limit:
        text = text[: max(0, limit - 1)].rstrip() + "…"
    return text


def _id_list(ids: object, limit: int = 20) -> str:
    if not isinstance(ids, list):
        return ""
    clean = ["`%s`" % _inline(x, 40) for x in ids if isinstance(x, str) and x.strip()]
    if not clean:
        return ""
    shown = "、".join(clean[:limit])
    if len(clean) > limit:
        shown += " 等 %d 项" % len(clean)
    return shown


def _safe_count(value: object) -> int:
    if isinstance(value, bool):
        return 0
    return value if isinstance(value, int) else 0


def build_pr_comment(report: dict, gate: dict, run_url: str = "") -> str:
    """生成 sticky PR 评论正文（纯函数，便于离线测试）。

    ``report`` 为 ``assertboard run --json`` 报告，``gate`` 为 ``assertboard gate --json`` 结论；
    两者都是读取自磁盘的 JSON 对象，所有外部字符串都经 :func:`_inline` 清洗后再写入 Markdown。
    """
    gate_obj = gate.get("gate") if isinstance(gate.get("gate"), dict) else {}
    rel = gate.get("release") if isinstance(gate.get("release"), dict) else {}
    if not rel and isinstance(report.get("release"), dict):
        rel = report["release"]
    passed = gate_obj.get("passed") is True
    case = _inline(gate.get("case") or report.get("case") or "", 60)
    decision = _inline(rel.get("decision") or "", 20)
    label = _inline(rel.get("label") or "", 30)
    policy = _inline(gate_obj.get("policy") or "", 40)
    rule = _inline(gate_obj.get("rule") or "", 60)

    lines = [PR_COMMENT_MARKER, "## AssertBoard 门禁：%s" % ("✅ 通过" if passed else "⛔ 阻断"), ""]
    lines.append("| 项 | 结果 |")
    lines.append("|---|---|")
    if case:
        lines.append("| 案例 | `%s` |" % case)
    lines.append(
        "| 门禁 | **%s**（policy=`%s`：%s） |"
        % ("PASS" if passed else "BLOCK", policy or "-", rule or "-")
    )
    if decision:
        reason = _inline(rel.get("reason") or "", 120)
        lines.append(
            "| 投板结论 | **%s**（`%s`）%s |"
            % (label or decision, decision, (" — " + reason) if reason else "")
        )
    summ = report.get("summary") if isinstance(report.get("summary"), dict) else {}
    if summ:
        lines.append(
            "| 断言汇总 | %d 条 · %d PASS / %d FAIL / %d UNVERIFIABLE / %d ERROR |"
            % (
                _safe_count(summ.get("total")),
                _safe_count(summ.get("pass")),
                _safe_count(summ.get("fail")),
                _safe_count(summ.get("unverifiable")),
                _safe_count(summ.get("error")),
            )
        )
    diff = gate.get("diff_summary") if isinstance(gate.get("diff_summary"), dict) else None
    if diff:
        lines.append(
            "| 基线增量 | 新增 FAIL %s · 新增 UNVERIFIABLE %s · 已修复 %s |"
            % (diff.get("new_fail", 0), diff.get("new_unverifiable", 0), diff.get("fixed", 0))
        )
    lines.append("")
    if not passed:
        fail_ids = _id_list(gate.get("fail_ids"))
        if fail_ids:
            lines.append("**阻断项（FAIL）**：%s" % fail_ids)
            lines.append("")
        unv_ids = _id_list(gate.get("unverifiable_ids"))
        if unv_ids:
            lines.append("**需人工确认（UNVERIFIABLE）**：%s" % unv_ids)
            lines.append("")

    footer = "由 AssertBoard 自动生成并原地更新（sticky comment）。"
    if run_url and _PR_URL_RE.match(run_url):
        footer += " 完整报告、SARIF 与 JUnit 见 [本次运行](%s)。" % run_url
    lines.append("<sub>%s</sub>" % footer)
    return "\n".join(lines) + "\n"


def _pr_request(method: str, url: str, token: str, payload: Optional[dict] = None, timeout: int = 30):
    """调用 GitHub REST API；错误信息只含状态码与响应片段，绝不输出 token。"""
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Authorization": "Bearer " + token,
            "Accept": "application/vnd.github+json",
            "Content-Type": "application/json",
            "User-Agent": "assertboard-action",
            "X-GitHub-Api-Version": "2022-11-28",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            if not raw.strip():
                return None
            try:
                return json.loads(raw, object_pairs_hook=_unique_json_fields)
            except (ValueError, RecursionError) as exc:
                raise RuntimeError(
                    "GitHub API %s 响应 JSON 无效: %s" % (method, _inline(str(exc), 160))
                ) from None
    except urllib.error.HTTPError as exc:
        snippet = ""
        try:
            snippet = exc.read().decode("utf-8", errors="replace")[:200]
        except Exception:
            snippet = ""
        raise RuntimeError(
            "GitHub API %s 返回 HTTP %s: %s" % (method, exc.code, _inline(snippet, 160))
        ) from None
    except urllib.error.URLError as exc:
        raise RuntimeError("GitHub API %s 网络错误: %s" % (method, _inline(exc.reason, 160))) from None


def upsert_pr_comment(api_url: str, repo: str, number: int, token: str, body: str) -> str:
    """按 sticky 标记创建或更新 PR 评论，返回 ``created`` / ``updated``。

    局限：只扫描前 100 条 issue comments（GitHub 单页上限）；超过时可能新建第二条。
    """
    base = api_url.rstrip("/")
    comments = _pr_request(
        "GET", "%s/repos/%s/issues/%d/comments?per_page=100" % (base, repo, number), token
    )
    if comments is None:
        comments = []
    if not isinstance(comments, list):
        raise RuntimeError("GitHub API 返回了非数组的评论列表")
    for item in comments:
        if (
            isinstance(item, dict)
            and isinstance(item.get("body"), str)
            and PR_COMMENT_MARKER in item["body"]
            and isinstance(item.get("id"), int)
            and not isinstance(item.get("id"), bool)
        ):
            _pr_request(
                "PATCH",
                "%s/repos/%s/issues/comments/%d" % (base, repo, item["id"]),
                token,
                {"body": body},
            )
            return "updated"
    _pr_request(
        "POST", "%s/repos/%s/issues/%d/comments" % (base, repo, number), token, {"body": body}
    )
    return "created"


def _maybe_post_pr_comment(args: argparse.Namespace, report_path: str, gate_json: str) -> str:
    """按 --pr-comment 策略尝试写 sticky PR 评论；任何失败只告警，不改变门禁结论。"""
    mode = getattr(args, "pr_comment", "auto")
    if mode == "false":
        return "skipped"
    event = os.environ.get("GITHUB_EVENT_NAME", "")
    if mode == "auto" and event not in ("pull_request", "pull_request_target"):
        return "skipped"

    event_path = os.environ.get("GITHUB_EVENT_PATH", "")
    payload = _load_json(event_path) if event_path else None
    pr = payload.get("pull_request") if isinstance(payload, dict) and isinstance(payload.get("pull_request"), dict) else {}
    number = pr.get("number")
    if isinstance(number, bool) or not isinstance(number, int) or number <= 0:
        print("提示: 当前事件没有 pull_request 编号，跳过 PR 评论", file=sys.stderr)
        return "skipped"

    token = os.environ.get("GITHUB_TOKEN", "") or os.environ.get("GH_TOKEN", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    if not token or not _PR_REPO_RE.match(repo):
        print("提示: 缺少 GITHUB_TOKEN 或 GITHUB_REPOSITORY，跳过 PR 评论", file=sys.stderr)
        return "skipped"

    gate_obj = _load_json(gate_json) or {}
    if not isinstance(gate_obj.get("gate"), dict):
        print("提示: 门禁结论不可用，跳过 PR 评论", file=sys.stderr)
        return "skipped"

    run_url = ""
    server = os.environ.get("GITHUB_SERVER_URL", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    if server and run_id:
        candidate = "%s/%s/actions/runs/%s" % (server.rstrip("/"), repo, run_id)
        if _PR_URL_RE.match(candidate):
            run_url = candidate

    report_obj = _load_json(report_path) or {}
    api_url = os.environ.get("GITHUB_API_URL", "https://api.github.com")
    try:
        body = build_pr_comment(report_obj, gate_obj, run_url)
        action = upsert_pr_comment(api_url, repo, number, token, body)
    except Exception as exc:  # 评论失败绝不影响门禁结论与退出码
        print("警告: PR 评论写入失败（不影响门禁结果）: %s" % _inline(exc, 200), file=sys.stderr)
        return "failed"
    print("PR 评论已%s: #%d" % ("更新" if action == "updated" else "创建", number))
    return action


def run_action(args: argparse.Namespace) -> int:
    case_dir = args.case_dir
    if not os.path.isdir(case_dir):
        print("错误: 案例目录不存在: %s" % case_dir, file=sys.stderr)
        return 2

    report = args.report
    gate_json = args.gate_json or (os.path.splitext(report)[0] + ".gate.json")

    # 需要写 Job Summary 但未指定 Markdown 输出时，用临时文件承接 run 的 --md。
    tmp_dir = None
    md = args.md
    if not md and args.summary:
        tmp_dir = tempfile.mkdtemp(prefix="assertboard-action-")
        md = os.path.join(tmp_dir, "report.md")

    run_argv = ["run", case_dir, "--quiet", "--json", report]
    if args.assertions:
        run_argv += ["--assertions", args.assertions]
    if md:
        run_argv += ["--md", md]
    if args.html:
        run_argv += ["--html", args.html]

    rc_run = _call_cli(run_argv)
    # run 的退出码 1 只表示报告里有 FAIL/ERROR；只要报告产出成功就继续交给 gate 判定。
    if not os.path.isfile(report):
        print(
            "错误: 验收未产出报告（run 退出码 %d），无法执行门禁" % rc_run,
            file=sys.stderr,
        )
        if tmp_dir:
            _cleanup_tmp(md, tmp_dir)
        return 2
    if rc_run == 2:
        if tmp_dir:
            _cleanup_tmp(md, tmp_dir)
        return 2

    gate_argv = ["gate", report, "--quiet", "--json", gate_json]
    if args.baseline:
        gate_argv += ["--since", args.baseline]
    if args.fail_on:
        gate_argv += ["--fail-on", args.fail_on]
    if args.gate_html:
        gate_argv += ["--html", args.gate_html]
    if args.sarif:
        gate_argv += ["--sarif", args.sarif]
    if args.junit:
        gate_argv += ["--junit", args.junit]

    rc_gate = _call_cli(gate_argv)

    decision = _release_decision(report, gate_json)
    pr_status = _maybe_post_pr_comment(args, report, gate_json)

    outputs = {
        "report": os.path.abspath(report),
        "gate_json": os.path.abspath(gate_json),
        "gate_html": os.path.abspath(args.gate_html) if args.gate_html else "",
        "release_decision": decision,
        "gate_exit_code": rc_gate,
        "pr_comment": pr_status,
    }
    github_output = args.github_output or os.environ.get("GITHUB_OUTPUT", "")
    if github_output:
        _write_github_outputs(github_output, outputs)

    if args.summary:
        summary_targets = []
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            summary_targets.append(os.environ["GITHUB_STEP_SUMMARY"])
        if args.summary_file:
            summary_targets.append(args.summary_file)
        if md and os.path.isfile(md):
            try:
                with open(md, "r", encoding="utf-8") as f:
                    body = f.read()
                block = body if body.endswith("\n") else body + "\n"
                for target in summary_targets:
                    _append_text(target, block)
            except OSError as exc:
                print("警告: 写入 Job Summary 失败: %s" % exc, file=sys.stderr)
        else:
            print("警告: 未找到 Markdown 报告，跳过 Job Summary", file=sys.stderr)

    if tmp_dir:
        _cleanup_tmp(md, tmp_dir)

    verdict = "PASS" if rc_gate == 0 else ("BLOCK" if rc_gate == 1 else "ERROR")
    print(
        "AssertBoard Action: gate=%s（exit=%d）· release=%s · report=%s"
        % (verdict, rc_gate, decision or "UNKNOWN", report)
    )
    return rc_gate


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="AssertBoard GitHub Action 执行核心：验收 + 门禁 + Job Summary + 步骤输出"
    )
    p.add_argument("--case-dir", required=True, help="案例目录（含 assertions.json 等）")
    p.add_argument("--assertions", default="", help="可选断言集 JSON；缺省使用案例目录内 assertions.json")
    p.add_argument("--report", required=True, help="验收报告 JSON 输出路径")
    p.add_argument("--md", default="", help="可选 Markdown 报告输出路径")
    p.add_argument("--html", default="", help="可选 HTML 报告输出路径")
    p.add_argument("--baseline", default="", help="基线报告 JSON；提供后走 gate --since 增量门禁")
    p.add_argument("--fail-on", default="", choices=FAIL_ON_CHOICES, help="门禁阻断策略")
    p.add_argument("--sarif", default="", help="可选 SARIF 2.1.0 输出路径")
    p.add_argument("--junit", default="", help="可选 JUnit XML 输出路径")
    p.add_argument("--gate-json", default="", help="门禁结论 JSON 输出路径（缺省 <report>.gate.json）")
    p.add_argument("--gate-html", default="", help="可选门禁/增量对比 HTML 报告输出路径")
    p.add_argument("--summary", action="store_true", help="把 Markdown 报告追加到 GITHUB_STEP_SUMMARY")
    p.add_argument("--summary-file", default="", help="本地/测试用：额外追加摘要的目标文件")
    p.add_argument("--github-output", default="", help="步骤输出文件（缺省读取环境变量 GITHUB_OUTPUT）")
    p.add_argument(
        "--pr-comment",
        default="auto",
        choices=PR_COMMENT_CHOICES,
        help="PR 评论策略：auto=仅 pull_request 事件尝试；true=尽力尝试；false=关闭（失败只告警）",
    )
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return run_action(args)


if __name__ == "__main__":
    sys.exit(main())
