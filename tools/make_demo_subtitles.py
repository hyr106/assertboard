"""演示视频字幕 + 语速校验。

从 `docs/demo-video/script.md` 读分镜时间与旁白稿，生成 `subtitles.srt`，
并检查每个镜头「旁白字数 ÷ 时长」是否在可朗读的范围内（默认 3.5–6.0 字/秒）。
分镜时长撑不住旁白时，脚本会把时间轴改长；本工具负责把这件事量化出来。

用法（仓库根目录）：

    PYTHONPATH=src python tools/make_demo_subtitles.py            # 生成 SRT + 校验表
    PYTHONPATH=src python tools/make_demo_subtitles.py --check    # 只校验，不写文件
    PYTHONPATH=src python tools/make_demo_subtitles.py --suggest  # 打印建议时长
"""

from __future__ import annotations

import argparse
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "docs", "demo-video", "script.md")
OUT_SRT = os.path.join(ROOT, "docs", "demo-video", "subtitles.srt")
OUT_CHECK = os.path.join(ROOT, "docs", "demo-video", "timing-check.md")

MIN_RATE = 3.5
MAX_RATE = 6.0
TARGET_RATE = 5.0
MAX_CUE_CHARS = 22
PAD_SECONDS = 1.0

HARD_END = "。！？"
SOFT_END = "，；：、—"
HEADER_RE = re.compile(r"^\*\*镜头\s*(\d+)（\s*(\d+):(\d+)\s*[–\-—]\s*(\d+):(\d+)\s*）\*\*\s*$")
BOARD_RE = re.compile(r"^\|\s*(\d+)\s*\|\s*(\d+):(\d+)\s*[–\-—]\s*(\d+):(\d+)\s*\|")


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as f:
        return f.read()


def _section(text: str, start: str, end: str) -> str:
    i = text.index(start)
    j = text.index(end, i + len(start))
    return text[i:j]


def parse_board(text: str) -> dict[int, tuple[int, int]]:
    """分镜表里的时间窗（秒）。"""
    out: dict[int, tuple[int, int]] = {}
    for line in _section(text, "## 2. 分镜表", "## 3.").splitlines():
        m = BOARD_RE.match(line.strip())
        if m:
            n = int(m.group(1))
            out[n] = (int(m.group(2)) * 60 + int(m.group(3)), int(m.group(4)) * 60 + int(m.group(5)))
    return out


def parse_narration(text: str) -> list[tuple[int, tuple[int, int], str]]:
    """旁白稿：[(镜头号, (起, 止), 文本)]。"""
    body = _section(text, "## 3. 旁白稿", "## 4.")
    shots: list[tuple[int, tuple[int, int], str]] = []
    cur: tuple[int, tuple[int, int]] | None = None
    buf: list[str] = []
    for raw in body.splitlines():
        line = raw.strip()
        m = HEADER_RE.match(line)
        if m:
            if cur is not None:
                shots.append((cur[0], cur[1], "\n".join(buf).strip()))
            cur = (int(m.group(1)), (int(m.group(2)) * 60 + int(m.group(3)), int(m.group(4)) * 60 + int(m.group(5))))
            buf = []
            continue
        if cur is not None and line:
            buf.append(line)
    if cur is not None:
        shots.append((cur[0], cur[1], "\n".join(buf).strip()))
    return shots


def clean(text: str) -> str:
    text = text.replace("**", "").replace("`", "")
    text = re.sub(r"^>\s*", "", text, flags=re.MULTILINE)
    return text


def count_chars(text: str) -> int:
    return len(re.sub(r"\s+", "", text))


def split_sentences(text: str) -> list[str]:
    out: list[str] = []
    for para in text.splitlines():
        para = para.strip()
        if not para:
            continue
        buf = ""
        for ch in para:
            buf += ch
            if ch in HARD_END:
                out.append(buf)
                buf = ""
        if buf.strip():
            out.append(buf)
    return [s.strip() for s in out if s.strip()]


def split_soft(sentence: str) -> list[str]:
    """把长句按软标点切开，再贪心合并到不超过 MAX_CUE_CHARS。"""
    pieces: list[str] = []
    buf = ""
    for ch in sentence:
        buf += ch
        if ch in SOFT_END:
            pieces.append(buf)
            buf = ""
    if buf:
        pieces.append(buf)
    merged: list[str] = []
    for p in pieces:
        if merged and count_chars(merged[-1]) + count_chars(p) <= MAX_CUE_CHARS:
            merged[-1] += p
        else:
            merged.append(p)
    return merged


def to_cues(text: str) -> list[str]:
    cues: list[str] = []
    for s in split_sentences(text):
        if count_chars(s) <= MAX_CUE_CHARS:
            cues.append(s)
        else:
            cues.extend(split_soft(s))
    return [c.rstrip("，；：、—") for c in cues if c.strip()]


def _ts(sec: float) -> str:
    ms = int(round(sec * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def build(shots, board):
    rows = []
    cues = []
    for n, (start, end), text in shots:
        text = clean(text)
        chars = count_chars(text)
        dur = end - start
        rate = chars / dur if dur else 0.0
        suggest = int(-(-chars // TARGET_RATE)) + int(PAD_SECONDS)
        rows.append(
            {
                "shot": n,
                "start": start,
                "end": end,
                "dur": dur,
                "chars": chars,
                "rate": rate,
                "suggest": suggest,
                "board": board.get(n),
            }
        )
        shot_cues = to_cues(text)
        total = sum(count_chars(c) for c in shot_cues) or 1
        t = float(start)
        for c in shot_cues:
            d = dur * count_chars(c) / total
            cues.append((t, t + d, c))
            t += d
    return rows, cues


def write_srt(cues) -> None:
    lines = []
    for i, (a, b, text) in enumerate(cues, start=1):
        lines.append(str(i))
        lines.append(f"{_ts(a)} --> {_ts(b)}")
        lines.append(text)
        lines.append("")
    with open(OUT_SRT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))


def write_check(rows, cues) -> None:
    out = ["# 分镜时长 vs 旁白字数（自动生成）", ""]
    out.append(
        f"> 由 `tools/make_demo_subtitles.py` 生成。判定区间 {MIN_RATE}–{MAX_RATE} 字/秒，"
        f"建议时长按 {TARGET_RATE} 字/秒 + {int(PAD_SECONDS)}s 停顿估算。"
    )
    out.append("")
    out.append("| 镜头 | 时间窗 | 时长(s) | 旁白字数 | 实际语速(字/秒) | 建议时长(s) | 判定 |")
    out.append("|---|---|---|---|---|---|---|")
    for r in rows:
        verdict = "OK" if MIN_RATE <= r["rate"] <= MAX_RATE else ("**过快**" if r["rate"] > MAX_RATE else "偏慢")
        out.append(
            f"| {r['shot']} | {_ts(r['start'])[3:8]}–{_ts(r['end'])[3:8]} | {r['dur']} | "
            f"{r['chars']} | {r['rate']:.1f} | {r['suggest']} | {verdict} |"
        )
    total_chars = sum(r["chars"] for r in rows)
    total_dur = rows[-1]["end"] - rows[0]["start"] if rows else 0
    out.append("")
    out.append(f"合计：{total_chars} 字 / {total_dur}s = {total_chars / total_dur:.1f} 字/秒，字幕 {len(cues)} 条。")
    out.append("")
    out.append("## 需要改时间轴的镜头")
    out.append("")
    bad = [r for r in rows if r["rate"] > MAX_RATE]
    if not bad:
        out.append("无。")
    else:
        for r in bad:
            over = r["suggest"] - r["dur"]
            out.append(
                f"- 镜头 {r['shot']}：{r['dur']}s 装 {r['chars']} 字（{r['rate']:.1f} 字/秒），"
                f"建议至少 {r['suggest']}s（+{over}s）。"
            )
    with open(OUT_CHECK, "w", encoding="utf-8") as f:
        f.write("\n".join(out) + "\n")


def main() -> int:
    ap = argparse.ArgumentParser(description="生成演示视频字幕并校验语速")
    ap.add_argument("--check", action="store_true", help="只校验，不写文件")
    ap.add_argument("--suggest", action="store_true", help="打印建议时长")
    args = ap.parse_args()

    text = _read(SCRIPT)
    board = parse_board(text)
    shots = parse_narration(text)
    if not shots:
        print("未解析到旁白稿，检查 script.md 第 3 节格式。")
        return 2

    rows, cues = build(shots, board)

    print("镜头  时长  字数  语速   建议  判定")
    for r in rows:
        verdict = "OK" if MIN_RATE <= r["rate"] <= MAX_RATE else ("过快" if r["rate"] > MAX_RATE else "偏慢")
        print(
            f"{r['shot']:>3}  {r['dur']:>4}s  {r['chars']:>4}  {r['rate']:>4.1f}  {r['suggest']:>4}s  {verdict}"
        )
    total_chars = sum(r["chars"] for r in rows)
    total_dur = rows[-1]["end"] - rows[0]["start"]
    print(f"合计 {total_chars} 字 / {total_dur}s = {total_chars / total_dur:.1f} 字/秒，字幕 {len(cues)} 条")

    mismatched = [r["shot"] for r in rows if r["board"] and r["board"] != (r["start"], r["end"])]
    if mismatched:
        print(f"注意：这些镜头的分镜表时间与旁白标题时间不一致：{mismatched}")

    if args.suggest:
        print("\n建议时间轴（按 5 字/秒 + 1s 停顿）：")
        t = 0
        for r in rows:
            print(f"  镜头 {r['shot']}: {_ts(t)[3:8]}–{_ts(t + r['suggest'])[3:8]}（{r['suggest']}s）")
            t += r["suggest"]
        print(f"  全片约 {t}s（{t // 60} 分 {t % 60} 秒）")

    if args.check:
        return 0

    write_srt(cues)
    write_check(rows, cues)
    print(f"\n已写出: {os.path.relpath(OUT_SRT, ROOT)}")
    print(f"已写出: {os.path.relpath(OUT_CHECK, ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
