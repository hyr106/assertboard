"""生成「差分对等长偏差」最小案例（cases/diff-pair-min）。

背景：`pcb_diff_pair_skew` 需要工程里存在真实焊盘对组（EQLEN_GRP）及编辑器量测
出的最短导线长度，而现有本地盲审案例的 `padPairLengths.groups` 均为空，盲审覆盖
矩阵里一直是 `no_local_case` 缺口。

本脚本从 `cases/dfm-prod-min` 复制完整工程（保留原理图/面板/PCB/导出文件），
只在该 PCB 文档末尾追加一条确定性的焊盘对组记录 `DIFF_SDA_SCL`：
  - 正线焊盘对：J1:2 → U1:5（SDA）
  - 负线焊盘对：J1:3 → U1:6（SCL）
并保留原工程的其余文件与时间戳不变，生成结果用于验证等长偏差判定语义，
不会回写 dfm-prod-min 原案例。运行时证据由 `python -m assertboard runtime cases/diff-pair-min`
通过本机 lceda-pro 采集并归档。
"""

from __future__ import annotations

import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_CASE = ROOT / "cases" / "dfm-prod-min"
DST_CASE = ROOT / "cases" / "diff-pair-min"
CASE_NAME = "diff-pair-min"

GROUP_NAME = "DIFF_SDA_SCL"
GROUP_ID = "DIFF_SDA_SCL0b30e0751dad566b"
PAIRS = [["J1:2", "U1:5"], ["J1:3", "U1:6"]]


def build() -> None:
    if DST_CASE.exists():
        shutil.rmtree(DST_CASE)
    DST_CASE.mkdir(parents=True)

    # 1) 复制完整工程文件（原理图、面板、PCB、导出），不复制案例元数据/运行时证据
    for sub in ("sch", "panel", "pcb"):
        shutil.copytree(SRC_CASE / sub, DST_CASE / sub)
    (DST_CASE / "export").mkdir()
    for src in sorted((SRC_CASE / "export").iterdir()):
        if not src.is_file():
            continue
        dst_name = f"{CASE_NAME}-netlist.net" if src.name == "dfm-prod-min-netlist.net" else src.name
        shutil.copyfile(src, DST_CASE / "export" / dst_name)

    # 2) 在 PCB 文档末尾追加确定性的焊盘对组记录（与编辑器保存的格式一致）
    pcb_path = DST_CASE / "pcb" / "PCB1.epcb2"
    lines = pcb_path.read_text(encoding="utf-8").splitlines()
    record = (
        '{"type":"EQLEN_GRP","ticket":809,"id":"' + GROUP_ID + '"}||'
        + json.dumps(
            {"name": GROUP_NAME, "sort": GROUP_ID, "pads": PAIRS},
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "|"
    )
    lines.append(record)
    pcb_path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 3) 复制工程清单并改名（保持原始 updateTime，避免运行时哈希漂移）
    eprj = json.loads((SRC_CASE / "dfm-prod-min.eprj3").read_text(encoding="utf-8"))
    eprj["name"] = CASE_NAME
    eprj["content"] = "AssertBoard 差分对等长偏差最小案例：SDA/SCL 焊盘对组 DIFF_SDA_SCL"
    (DST_CASE / f"{CASE_NAME}.eprj3").write_text(
        json.dumps(eprj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    build()
    print(f"已生成 {DST_CASE}")