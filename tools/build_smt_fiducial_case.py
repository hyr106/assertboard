"""生成「SMT 光学定位 Mark 点」最小案例（cases/smt-fiducial-min）。

背景：`pcb_fiducial_markers_present` 在现有本地盲审案例中没有真实工程事实，
盲审覆盖矩阵里一直是 `no_local_case` 缺口。本脚本从
`cases/dfm-prod-min/pcb/PCB1.epcb2` 复制一份 PCB，仅追加三颗 SMT 光学定位
Mark 器件 `FID1`/`FID2`/`FID3` 及其单焊盘封装记录，用于验证 Mark 点数量、
非共线性、距板边净距与最小间距的语义。

生成结果仅用于验证 Mark 点断言语义，不会回写 dfm-prod-min 原案例。
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_CASE = ROOT / "cases" / "dfm-prod-min"
DST_CASE = ROOT / "cases" / "smt-fiducial-min"

SRC_PCB = SRC_CASE / "pcb" / "PCB1.epcb2"
DST_PCB = DST_CASE / "pcb" / "PCB1.epcb2"

FID_FP_UUID = "a1b2c3d4e5f6f101"
FID_DEV_UUID = "a1b2c3d4e5f6d101"
# 板框 30 x 20 mm；三颗 Mark 点距板边 3.5 mm，两两间距 >= 12 mm 且非共线。
FIDUCIALS = [
    ("FID1", "a1b2c3d4e5f60101", 137.795, 137.795),
    ("FID2", "a1b2c3d4e5f60102", 1043.307, 137.795),
    ("FID3", "a1b2c3d4e5f60103", 590.551, 649.606),
]

FID_PAD_MIL = round(1.0 / 0.0254, 3)  # 1.0 mm 圆形铜盘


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
            body["description"] = "AssertBoard SMT 光学定位 Mark 点最小样例（1.0mm 圆盘）"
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
        if b.get("docType") == "FOOTPRINT" and b.get("uuid") == "4e4faee3192b0b4f":
            fp_idx = i
        if b.get("docType") == "DEVICE" and dev_idx is None:
            dev_idx = i
    if fp_idx is None or dev_idx is None:
        raise RuntimeError("未找到模板封装或器件文档")

    # 1) 单焊盘 SMT Mark 点封装文档（只保留 e22，圆形表贴铜盘，无钻孔）
    fp_doc = copy.deepcopy(docs[fp_idx])
    fp_new: list[str] = []
    for line in _rewrite_doc(
        fp_doc,
        old_uuid="4e4faee3192b0b4f",
        new_uuid=FID_FP_UUID,
        new_title="FIDUCIAL_1MM",
    ):
        head, body = _split_line(line)
        t = head.get("type")
        if t == "PAD":
            if head.get("id") != "e22":
                continue
            body["centerX"] = 0
            body["centerY"] = 0
            body["padAngle"] = 0
            body["layerId"] = 1
            body["hole"] = None
            body["defaultPad"] = {"padType": "ELLIPSE", "width": FID_PAD_MIL, "height": FID_PAD_MIL}
            body["plated"] = False
            body["netName"] = ""
            body["padOffsetX"] = 0
            body["padOffsetY"] = 0
        elif t == "ATTR":
            key = body.get("key")
            if key == "Footprint":
                body["value"] = "FIDUCIAL_1MM"
            elif key == "Designator":
                body["value"] = "FID?"
        fp_new.append(_dump_line(head, body))

    # 2) Mark 点器件文档
    dev_new = _rewrite_doc(
        copy.deepcopy(docs[dev_idx]),
        old_uuid="ebd1a81d05127dd0",
        new_uuid=FID_DEV_UUID,
        new_title="FIDUCIAL_1MM",
    )

    # 3) 在 board 文档末尾追加 FID1/FID2/FID3 的 COMPONENT/ATTR/PAD_NET
    board = copy.deepcopy(docs[-1])
    add_lines: list[str] = []
    for idx, (des, cid, x, y) in enumerate(FIDUCIALS, start=1):
        comp_body = {
            "partitionId": "",
            "groupId": 0,
            "layerId": 1,
            "x": x,
            "y": y,
            "angle": 0,
            "attrs": {
                "Name": "FIDUCIAL_1MM",
                "DeviceName": json.dumps(
                    {"name": "FIDUCIAL_1MM", "source": "", "uuid": FID_DEV_UUID},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
            "locked": False,
            "zIndex": -1,
            "specialColor": None,
            "pinSwap": False,
            "pinSwapInfo": {f"{cid}e22": {"pinClass": "", "differentialPairClass": ""}},
            "footprintPrimitives": True,
        }
        add_lines.append(_dump_line({"type": "COMPONENT", "ticket": 9100 + idx, "id": cid}, comp_body))
        for j, (key, val) in enumerate(
            [("Footprint", FID_FP_UUID), ("Designator", des), ("Device", FID_DEV_UUID)], start=1
        ):
            attr_body = {
                "partitionId": "",
                "groupID": 0,
                "parentId": cid,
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
                "zIndex": 20 + idx,
                "specialColor": None,
            }
            add_lines.append(
                _dump_line({"type": "ATTR", "ticket": 9110 + idx * 10 + j, "id": f"{cid}e{j:02d}"}, attr_body)
            )
        padnet_body = {"partitionId": "", "padNet": "", "padLen": None, "propagationDelay": None, "attrsMap": {}}
        add_lines.append(
            _dump_line(
                {"type": "PAD_NET", "ticket": 9130 + idx, "id": json.dumps(["PAD_NET", cid, "1", "e22"])},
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
        shutil.copyfile(exp_src / name, exp_dst / "smt-fiducial-min-netlist.net")

    eprj = json.loads((SRC_CASE / "dfm-prod-min.eprj3").read_text(encoding="utf-8"))
    eprj["name"] = "smt-fiducial-min"
    eprj["content"] = "AssertBoard SMT 光学定位 Mark 点最小案例：FID1/FID2/FID3（1.0mm 圆盘）"
    (DST_CASE / "smt-fiducial-min.eprj3").write_text(
        json.dumps(eprj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    build()
    print(f"已生成 {DST_CASE}")