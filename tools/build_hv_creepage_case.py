"""生成「高压安规爬电净距」最小案例（cases/hv-creepage-min）。

背景：`pcb_creepage_hv_clearance` 在现有本地盲审案例中没有可核对的真实高压铜图元，
盲审覆盖矩阵里一直是 `no_local_case` 缺口。本脚本从
`cases/dfm-prod-min/pcb/PCB1.epcb2` 复制一份 PCB，在板面右上空区追加一颗
0603 两焊盘几何占位器件 `U2`（两焊盘均接 `HV_DC` 网络），用于验证
高压网络与其余低压网络铜图元之间的最小安规铜边净距判定语义。

生成结果仅用于验证高压净距断言语义，不会回写 dfm-prod-min 原案例。
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_CASE = ROOT / "cases" / "dfm-prod-min"
DST_CASE = ROOT / "cases" / "hv-creepage-min"

SRC_PCB = SRC_CASE / "pcb" / "PCB1.epcb2"
DST_PCB = DST_CASE / "pcb" / "PCB1.epcb2"

# 复用 R1 的 0603 封装与器件文档，复制为新 UUID。
SRC_FP_UUID = "abf9877f66efa704"
SRC_DEV_UUID = "2219070733f212ff"
HV_FP_UUID = "b2c3d4e5f6a70102"
HV_DEV_UUID = "b2c3d4e5f6a70202"
HV_ID = "b2c3d4e5f6a70302"
HV_X_MIL = round(27.0 / 0.0254, 3)
HV_Y_MIL = round(17.0 / 0.0254, 3)
HV_PAD_IDS = ["e7", "e8"]
HV_PAD_NUMS = {"e7": "1", "e8": "2"}
HV_NET = "HV_DC"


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


def _rewrite_doc(doc: list[str], *, new_uuid: str, new_title: str) -> list[str]:
    out: list[str] = []
    for line in doc:
        head, body = _split_line(line)
        if head.get("type") == "DOCHEAD":
            body["uuid"] = new_uuid
            body["updateTime"] = 1797520000000
        elif head.get("type") == "META":
            body["title"] = new_title
            body["description"] = "AssertBoard 高压安规爬电净距最小样例（几何占位）"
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
        if b.get("docType") == "FOOTPRINT" and b.get("uuid") == SRC_FP_UUID:
            fp_idx = i
        if b.get("docType") == "DEVICE" and b.get("uuid") == SRC_DEV_UUID:
            dev_idx = i
    if fp_idx is None or dev_idx is None:
        raise RuntimeError("未找到 0603 模板封装或器件文档")

    # 1) 复制 0603 封装文档为新 UUID
    fp_new = _rewrite_doc(
        copy.deepcopy(docs[fp_idx]),
        new_uuid=HV_FP_UUID,
        new_title="R0603_HV_FIXTURE",
    )
    fixed_fp: list[str] = []
    for line in fp_new:
        head, body = _split_line(line)
        if head.get("type") == "ATTR" and body.get("key") == "Footprint":
            body["value"] = "R0603_HV_FIXTURE"
        fixed_fp.append(_dump_line(head, body))
    fp_new = fixed_fp

    # 2) 复制器件文档为新 UUID
    dev_new = _rewrite_doc(
        copy.deepcopy(docs[dev_idx]),
        new_uuid=HV_DEV_UUID,
        new_title="R0603_HV_FIXTURE",
    )

    # 3) 在 board 文档末尾追加 U2 的 COMPONENT/ATTR/PAD_NET（两焊盘均接 HV_DC）
    board = copy.deepcopy(docs[-1])
    add_lines: list[str] = []
    comp_body = {
        "partitionId": "",
        "groupId": 0,
        "layerId": 1,
        "x": HV_X_MIL,
        "y": HV_Y_MIL,
        "angle": 0,
        "attrs": {
            "Name": "R0603_HV_FIXTURE",
            "DeviceName": json.dumps(
                {"name": "R0603_HV_FIXTURE", "source": "", "uuid": HV_DEV_UUID},
                ensure_ascii=False,
                separators=(",", ":"),
            ),
        },
        "locked": False,
        "zIndex": -1,
        "specialColor": None,
        "pinSwap": False,
        "pinSwapInfo": {
            f"{HV_ID}{pid}": {"pinClass": "", "differentialPairClass": ""}
            for pid in HV_PAD_IDS
        },
        "footprintPrimitives": True,
    }
    add_lines.append(_dump_line({"type": "COMPONENT", "ticket": 9401, "id": HV_ID}, comp_body))
    for j, (key, val) in enumerate(
        [("Footprint", HV_FP_UUID), ("Designator", "U2"), ("Device", HV_DEV_UUID)], start=1
    ):
        attr_body = {
            "partitionId": "",
            "groupID": 0,
            "parentId": HV_ID,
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
            _dump_line({"type": "ATTR", "ticket": 9410 + j, "id": f"{HV_ID}e{j:02d}"}, attr_body)
        )
    for k, pid in enumerate(HV_PAD_IDS, start=1):
        padnet_body = {"partitionId": "", "padNet": HV_NET, "padLen": None, "propagationDelay": None, "attrsMap": {}}
        add_lines.append(
            _dump_line(
                {"type": "PAD_NET", "ticket": 9420 + k, "id": json.dumps(["PAD_NET", HV_ID, HV_PAD_NUMS[pid], pid])},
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
        shutil.copyfile(exp_src / name, exp_dst / "hv-creepage-min-netlist.net")

    eprj = json.loads((SRC_CASE / "dfm-prod-min.eprj3").read_text(encoding="utf-8"))
    eprj["name"] = "hv-creepage-min"
    eprj["content"] = "AssertBoard 高压安规爬电净距最小案例：U2 两焊盘占位接 HV_DC 网络"
    (DST_CASE / "hv-creepage-min.eprj3").write_text(
        json.dumps(eprj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    build()
    print(f"已生成 {DST_CASE}")