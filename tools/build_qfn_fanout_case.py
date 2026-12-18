"""生成「QFN 扇出过孔间距」最小案例（cases/qfn-fanout-min）。

背景：`pcb_bga_escape_via_pitch` 在现有本地盲审案例中没有真实工程事实，
盲审覆盖矩阵里一直是 `no_local_case` 缺口。本脚本从
`cases/dfm-prod-min/pcb/PCB1.epcb2` 复制一份 PCB，在板面右侧空区追加一颗
8 焊盘 QFN 占位器件 `U2`（几何占位，不接入电气网络）与两个扇出过孔，
用于验证扇出过孔最小中心距、最大孔径与最大外径的几何判定语义。

生成结果仅用于验证扇出过孔断言语义，不会回写 dfm-prod-min 原案例。
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_CASE = ROOT / "cases" / "dfm-prod-min"
DST_CASE = ROOT / "cases" / "qfn-fanout-min"

SRC_PCB = SRC_CASE / "pcb" / "PCB1.epcb2"
DST_PCB = DST_CASE / "pcb" / "PCB1.epcb2"

QFN_FP_UUID = "a1b2c3d4e5f6f301"
QFN_DEV_UUID = "a1b2c3d4e5f6d301"
QFN_ID = "a1b2c3d4e5f60301"
QFN_X_MIL = round(26.0 / 0.0254, 3)
QFN_Y_MIL = round(15.0 / 0.0254, 3)
# 两个扇出过孔：中心距 1.3 mm，孔径 0.3048 mm，外径 0.6096 mm。
VIA_POS_MM = [(25.5, 15.0), (26.8, 15.0)]
VIA_HOLE_MIL = 12.0
VIA_DIA_MIL = 24.0
QFN_PAD_IDS = ["e23", "e24", "e25", "e26", "e27", "e28", "e29", "e30"]
QFN_PAD_NUMS = {"e23": "5", "e24": "6", "e25": "7", "e26": "8", "e27": "4", "e28": "3", "e29": "2", "e30": "1"}


def _split_line(line: str) -> tuple[dict, dict]:
    head_s, sep, body_s = line.rstrip("\r\n").partition("||")
    if not sep:
        raise ValueError(f"记录缺少 || 分隔: {line[:60]!r}")
    body_s = body_s.rstrip("|").strip()
    return json.loads(head_s), (json.loads(body_s) if body_s else {})


def _dump_line(head: dict, body: dict) -> str:
    return (
        json.dumps(head, ensure_ascii=False, separators=(",", ":"))
        + "||"
        + json.dumps(body, ensure_ascii=False, separators=(",", ":"))
        + "|"
    )


def _read_docs(lines: list[str]) -> list[list[str]]:
    docs: list[list[str]] = []
    cur: list[str] = []
    for line in lines:
        if not line.strip():
            continue
        head, _ = _split_line(line)
        if head.get("type") == "DOCHEAD" and cur:
            docs.append(cur)
            cur = []
        cur.append(line)
    if cur:
        docs.append(cur)
    return docs


def _rewrite_doc(doc: list[str], *, old_uuid: str, new_uuid: str, new_title: str) -> list[str]:
    out: list[str] = []
    for line in doc:
        head, body = _split_line(line)
        if head.get("type") == "DOCHEAD":
            body["uuid"] = new_uuid
            body["updateTime"] = 1797520000000
        elif head.get("type") == "META":
            body["title"] = new_title
            body["description"] = "AssertBoard QFN 扇出过孔间距最小样例（几何占位）"
        out.append(_dump_line(head, body))
    return out


def build() -> None:
    lines = SRC_PCB.read_text(encoding="utf-8").splitlines()
    docs = _read_docs(lines)
    if len(docs) < 3:
        raise RuntimeError("源 PCB 文档结构不符合预期")

    fp_idx = None
    dev_idx = None
    for i, doc in enumerate(docs):
        h, b = _split_line(doc[0])
        if h.get("type") != "DOCHEAD":
            continue
        if b.get("docType") == "FOOTPRINT" and b.get("uuid") == "e2edae96303c04ee":
            fp_idx = i
        if b.get("docType") == "DEVICE" and b.get("uuid") == "1902c41ce5b17f48":
            dev_idx = i
    if fp_idx is None or dev_idx is None:
        raise RuntimeError("未找到模板封装或器件文档")

    # 1) QFN 8 焊盘占位封装（复用 SOIC-8 模板几何并重命名）
    fp_new = _rewrite_doc(
        copy.deepcopy(docs[fp_idx]),
        old_uuid="e2edae96303c04ee",
        new_uuid=QFN_FP_UUID,
        new_title="QFN-8_FANOUT_FIXTURE",
    )
    fixed_fp: list[str] = []
    for line in fp_new:
        head, body = _split_line(line)
        if head.get("type") == "ATTR" and body.get("key") == "Footprint":
            body["value"] = "QFN-8_FANOUT_FIXTURE"
        fixed_fp.append(_dump_line(head, body))
    fp_new = fixed_fp

    # 2) 占位器件文档
    dev_new = _rewrite_doc(
        copy.deepcopy(docs[dev_idx]),
        old_uuid="1902c41ce5b17f48",
        new_uuid=QFN_DEV_UUID,
        new_title="QFN-8_FANOUT_FIXTURE",
    )

    # 3) 在 board 文档末尾追加 U2 的 COMPONENT/ATTR/PAD_NET 与两个扇出过孔
    board = copy.deepcopy(docs[-1])
    add_lines: list[str] = []
    comp_body = {
        "partitionId": "",
        "groupId": 0,
        "layerId": 1,
        "x": QFN_X_MIL,
        "y": QFN_Y_MIL,
        "angle": 0,
        "attrs": {
            "Name": "QFN-8_FANOUT_FIXTURE",
            "DeviceName": json.dumps(
                {"name": "QFN-8_FANOUT_FIXTURE", "source": "", "uuid": QFN_DEV_UUID},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        },
        "locked": False,
        "zIndex": -1,
        "specialColor": None,
        "pinSwap": False,
        "pinSwapInfo": {f"{QFN_ID}{pid}": {"pinClass": "", "differentialPairClass": ""} for pid in QFN_PAD_IDS},
        "footprintPrimitives": True,
    }
    add_lines.append(_dump_line({"type": "COMPONENT", "ticket": 9301, "id": QFN_ID}, comp_body))
    for j, (key, val) in enumerate(
        [("Footprint", QFN_FP_UUID), ("Designator", "U2"), ("Device", QFN_DEV_UUID)], start=1
    ):
        attr_body = {
            "partitionId": "",
            "groupID": 0,
            "parentId": QFN_ID,
            "layerId": 3,
            "x": None,
            "y": None,
            "key": key,
            "value": val,
            "keyVisible": False,
            "valueVisible": False,
            "fontFamily": "default",
            "fontSize": 45,
            "strokeWidth": 6,
            "bold": 0,
            "italic": 0,
            "origin": "LEFT_BOTTOM",
            "angle": 0,
            "reverse": False,
            "expansion": 0,
            "mirror": False,
            "locked": False,
            "zIndex": 40 + j,
            "specialColor": None,
        }
        add_lines.append(
            _dump_line({"type": "ATTR", "ticket": 9310 + j, "id": f"{QFN_ID}e{j:02d}"}, attr_body)
        )
    for k, pid in enumerate(QFN_PAD_IDS, start=1):
        padnet_body = {"partitionId": "", "padNet": "", "padLen": None, "propagationDelay": None, "attrsMap": {}}
        add_lines.append(
            _dump_line(
                {"type": "PAD_NET", "ticket": 9320 + k, "id": json.dumps(["PAD_NET", QFN_ID, QFN_PAD_NUMS[pid], pid])},
                padnet_body,
            )
        )
    for k, (vx_mm, vy_mm) in enumerate(VIA_POS_MM, start=1):
        via_body = {
            "partitionId": "",
            "groupId": 0,
            "netName": "",
            "ruleName": "",
            "centerX": round(vx_mm / 0.0254, 3),
            "centerY": round(vy_mm / 0.0254, 3),
            "holeDiameter": VIA_HOLE_MIL,
            "viaDiameter": VIA_DIA_MIL,
            "viaType": "NORMAL",
            "topSolderExpansion": None,
            "bottomSolderExpansion": None,
            "locked": False,
            "unusedInnerLayers": [],
            "propagationDelay": 0,
        }
        add_lines.append(_dump_line({"type": "VIA", "ticket": 9330 + k, "id": f"a1b2c3d4e5f6030{k}"}, via_body))
    board.extend(add_lines)

    new_docs = docs[:-1] + [fp_new, dev_new, board]
    out_lines = [line for doc in new_docs for line in doc]

    DST_CASE.mkdir(parents=True, exist_ok=True)
    (DST_CASE / "pcb").mkdir(parents=True, exist_ok=True)
    DST_PCB.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    exp_src = SRC_CASE / "export"
    exp_dst = DST_CASE / "export"
    exp_dst.mkdir(parents=True, exist_ok=True)
    for name in ("dfm-prod-min-netlist.net",):
        shutil.copyfile(exp_src / name, exp_dst / "qfn-fanout-min-netlist.net")

    eprj = json.loads((SRC_CASE / "dfm-prod-min.eprj3").read_text(encoding="utf-8"))
    eprj["name"] = "qfn-fanout-min"
    eprj["content"] = "AssertBoard QFN 扇出过孔最小案例：U2 8 焊盘占位 + 2 个扇出过孔"
    (DST_CASE / "qfn-fanout-min.eprj3").write_text(
        json.dumps(eprj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    build()
    print(f"已生成 {DST_CASE}")