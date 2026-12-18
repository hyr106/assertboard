"""生成「晶振下方净空区」最小案例（cases/crystal-guard-min）。

背景：`pcb_antenna_and_crystal_guard` 在现有本地盲审案例中没有真实工程事实，
盲审覆盖矩阵里一直是 `no_local_case` 缺口。本脚本从
`cases/dfm-prod-min/pcb/PCB1.epcb2` 复制一份 PCB，在板面左上无走线区域追加
一颗两焊盘晶振占位器件 `Y1`（仅用于验证净空几何语义，不接入电气网络），
用于验证晶振封装外框（含 0.5 mm 外扩边距）下方禁止非 GND 走线穿越。

生成结果仅用于验证晶振净空断言语义，不会回写 dfm-prod-min 原案例。
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_CASE = ROOT / "cases" / "dfm-prod-min"
DST_CASE = ROOT / "cases" / "crystal-guard-min"

SRC_PCB = SRC_CASE / "pcb" / "PCB1.epcb2"
DST_PCB = DST_CASE / "pcb" / "PCB1.epcb2"

CRYSTAL_FP_UUID = "a1b2c3d4e5f6f201"
CRYSTAL_DEV_UUID = "a1b2c3d4e5f6d201"
CRYSTAL_ID = "a1b2c3d4e5f60201"
# 放置于板面左上无走线区：中心 (5.0, 17.0) mm，两焊盘中心距 2.0 mm。
CRYSTAL_X_MIL = round(5.0 / 0.0254, 3)
CRYSTAL_Y_MIL = round(17.0 / 0.0254, 3)
PAD_OFFSET_MIL = round(1.0 / 0.0254, 3)
PAD_W_MIL = round(0.8 / 0.0254, 3)
PAD_H_MIL = round(1.0 / 0.0254, 3)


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
            body["description"] = "AssertBoard 晶振净空最小样例（2 焊盘，1.0mm 焊盘）"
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
        if b.get("docType") == "FOOTPRINT" and b.get("uuid") == "abf9877f66efa704":
            fp_idx = i
        if b.get("docType") == "DEVICE" and b.get("uuid") == "ebd1a81d05127dd0":
            dev_idx = i
    if fp_idx is None or dev_idx is None:
        raise RuntimeError("未找到模板封装或器件文档")

    # 1) 两焊盘晶振占位封装（复用 R0603 模板结构，调整焊盘尺寸与中心距）
    fp_doc = copy.deepcopy(docs[fp_idx])
    fp_new: list[str] = []
    for line in _rewrite_doc(
        fp_doc,
        old_uuid="abf9877f66efa704",
        new_uuid=CRYSTAL_FP_UUID,
        new_title="CRYSTAL_2PAD",
    ):
        head, body = _split_line(line)
        t = head.get("type")
        if t == "PAD":
            pid = head.get("id")
            if pid == "e8":
                body["centerX"] = -PAD_OFFSET_MIL
                body["centerY"] = 0
            elif pid == "e7":
                body["centerX"] = PAD_OFFSET_MIL
                body["centerY"] = 0
            else:
                continue
            body["padAngle"] = 0
            body["layerId"] = 1
            body["hole"] = None
            body["defaultPad"] = {"padType": "RECT", "width": PAD_W_MIL, "height": PAD_H_MIL, "radius": 0}
            body["relativeAngle"] = 0
            body["padOffsetX"] = 0
            body["padOffsetY"] = 0
            body["netName"] = ""
        elif t == "ATTR":
            key = body.get("key")
            if key == "Footprint":
                body["value"] = "CRYSTAL_2PAD"
            elif key == "Designator":
                body["value"] = "Y?"
        fp_new.append(_dump_line(head, body))

    # 2) 晶振占位器件文档
    dev_new = _rewrite_doc(
        copy.deepcopy(docs[dev_idx]),
        old_uuid="ebd1a81d05127dd0",
        new_uuid=CRYSTAL_DEV_UUID,
        new_title="CRYSTAL_2PAD",
    )

    # 3) 在 board 文档末尾追加 Y1 的 COMPONENT/ATTR/PAD_NET（两焊盘均空网络）
    board = copy.deepcopy(docs[-1])
    add_lines: list[str] = []
    comp_body = {
        "partitionId": "",
        "groupId": 0,
        "layerId": 1,
        "x": CRYSTAL_X_MIL,
        "y": CRYSTAL_Y_MIL,
        "angle": 0,
        "attrs": {
            "Name": "CRYSTAL_2PAD",
            "DeviceName": json.dumps(
                {"name": "CRYSTAL_2PAD", "source": "", "uuid": CRYSTAL_DEV_UUID},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        },
        "locked": False,
        "zIndex": -1,
        "specialColor": None,
        "pinSwap": False,
        "pinSwapInfo": {
            f"{CRYSTAL_ID}e7": {"pinClass": "", "differentialPairClass": ""},
            f"{CRYSTAL_ID}e8": {"pinClass": "", "differentialPairClass": ""},
        },
        "footprintPrimitives": True,
    }
    add_lines.append(_dump_line({"type": "COMPONENT", "ticket": 9201, "id": CRYSTAL_ID}, comp_body))
    for j, (key, val) in enumerate(
        [("Footprint", CRYSTAL_FP_UUID), ("Designator", "Y1"), ("Device", CRYSTAL_DEV_UUID)], start=1
    ):
        attr_body = {
            "partitionId": "",
            "groupID": 0,
            "parentId": CRYSTAL_ID,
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
            "zIndex": 30 + j,
            "specialColor": None,
        }
        add_lines.append(
            _dump_line({"type": "ATTR", "ticket": 9210 + j, "id": f"{CRYSTAL_ID}e{j:02d}"}, attr_body)
        )
    for k, (pin_num, pad_id) in enumerate([("1", "e8"), ("2", "e7")], start=1):
        padnet_body = {"partitionId": "", "padNet": "", "padLen": None, "propagationDelay": None, "attrsMap": {}}
        add_lines.append(
            _dump_line(
                {"type": "PAD_NET", "ticket": 9220 + k, "id": json.dumps(["PAD_NET", CRYSTAL_ID, pin_num, pad_id])},
                padnet_body,
            )
        )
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
        shutil.copyfile(exp_src / name, exp_dst / "crystal-guard-min-netlist.net")

    eprj = json.loads((SRC_CASE / "dfm-prod-min.eprj3").read_text(encoding="utf-8"))
    eprj["name"] = "crystal-guard-min"
    eprj["content"] = "AssertBoard 晶振净空最小案例：Y1 两焊盘晶振占位（不接网络）"
    (DST_CASE / "crystal-guard-min.eprj3").write_text(
        json.dumps(eprj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    build()
    print(f"已生成 {DST_CASE}")