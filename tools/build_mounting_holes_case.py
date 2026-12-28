"""生成「独立 M3 安装孔」最小案例（cases/mounting-holes-m3）。

背景：v0.6.0 新增的 `pcb_mounting_holes_present` 在 dfm-prod-min 中只能借用
J1 的 1.05mm 通孔作为权宜样例，仓库里没有带独立 H1/H2 M3 安装孔的 PCB。
本脚本从 `cases/dfm-prod-min/pcb/PCB1.epcb2` 复制一份 PCB，并追加：
- 一个 M3 安装孔封装文档（单焊盘、孔径 3.2mm、焊盘 6.0mm、非金属化）；
- 一个机械件 Device 文档；
- 两个机械件实例 H1 / H2（不接入任何电气网络，PAD_NET 为空网络）。

生成结果仅用于验证安装孔断言语义，不会回写 dfm-prod-min 原案例。
"""

from __future__ import annotations

import copy
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC_CASE = ROOT / "cases" / "dfm-prod-min"
DST_CASE = ROOT / "cases" / "mounting-holes-m3"

SRC_PCB = SRC_CASE / "pcb" / "PCB1.epcb2"
DST_PCB = DST_CASE / "pcb" / "PCB1.epcb2"

M3_FP_UUID = "a1b2c3d4e5f6f001"
M3_DEV_UUID = "a1b2c3d4e5f6d001"
# 板框范围 0..1181 x 0..787 mil（29.997 x 19.990 mm）。H1/H2 取中心对称位置并避开既有走线/焊盘：
# 孔心距板边约 4.06 mm（>=3.0 mm 且 6mm 焊盘铜边距板边 >1mm），非 GND 走线边缘距孔心 >5.5mm（2.5mm 螺帽净空外）。
HOLES = [
    ("H1", "a1b2c3d4e5f60001", 160.0, 625.0),
    ("H2", "a1b2c3d4e5f60002", 1021.0, 625.0),
]

M3_HOLE_MIL = round(3.2 / 0.0254, 3)  # 125.984 mil = 3.2mm
M3_PAD_MIL = round(6.0 / 0.0254, 3)  # 236.22 mil = 6.0mm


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
            body["description"] = "AssertBoard 安装孔断言最小样例（M3 clearance 3.2mm）"
        out.append(_dump_line(head, body))
    return out


def build() -> None:
    lines = SRC_PCB.read_text(encoding="utf-8").splitlines()
    docs = _read_docs(lines)
    if len(docs) < 3:
        raise RuntimeError("源 PCB 文档结构不符合预期")

    # 找到源连接器封装文档（包含 PAD e22..e25）和第一个 DEVICE 文档作模板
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

    # 1) 生成 M3 安装孔封装文档：只保留一个空网络安装孔 PAD（e22）
    fp_doc = copy.deepcopy(docs[fp_idx])
    fp_new: list[str] = []
    for line in _rewrite_doc(
        fp_doc,
        old_uuid="4e4faee3192b0b4f",
        new_uuid=M3_FP_UUID,
        new_title="M3_MOUNTING_HOLE",
    ):
        head, body = _split_line(line)
        t = head.get("type")
        if t == "PAD":
            if head.get("id") != "e22":
                continue
            body["centerX"] = 0
            body["centerY"] = 0
            body["padAngle"] = 0
            body["hole"] = {"holeType": "ROUND", "width": M3_HOLE_MIL, "height": M3_HOLE_MIL}
            body["defaultPad"] = {"padType": "ELLIPSE", "width": M3_PAD_MIL, "height": M3_PAD_MIL}
            body["plated"] = False
            body["netName"] = ""
            body["padOffsetX"] = 0
            body["padOffsetY"] = 0
        elif t == "ATTR":
            key = body.get("key")
            if key == "Footprint":
                body["value"] = "M3_MOUNTING_HOLE"
            elif key == "Designator":
                body["value"] = "H?"
        fp_new.append(_dump_line(head, body))

    # 2) 生成 Device 文档
    dev_new = _rewrite_doc(
        copy.deepcopy(docs[dev_idx]),
        old_uuid="ebd1a81d05127dd0",
        new_uuid=M3_DEV_UUID,
        new_title="M3_MOUNTING_HOLE",
    )

    # 3) 在 board 文档末尾追加 H1/H2 的 COMPONENT/ATTR/PAD_NET
    board = copy.deepcopy(docs[-1])
    add_lines: list[str] = []
    for idx, (des, cid, x, y) in enumerate(HOLES, start=1):
        comp_body = {
            "partitionId": "",
            "groupId": 0,
            "layerId": 1,
            "x": x,
            "y": y,
            "angle": 0,
            "attrs": {
                "Name": "M3_MOUNTING_HOLE",
                "DeviceName": json.dumps(
                    {"name": "M3_MOUNTING_HOLE", "source": "", "uuid": M3_DEV_UUID},
                    ensure_ascii=False,
                    separators=(",", ":"),
                ),
            },
            "locked": False,
            "zIndex": -1,
            "specialColor": None,
            "pinSwap": False,
            "pinSwapInfo": {f"{cid}e14": {"pinClass": "", "differentialPairClass": ""}},
            "footprintPrimitives": True,
        }
        add_lines.append(_dump_line({"type": "COMPONENT", "ticket": 9000 + idx, "id": cid}, comp_body))
        for j, (key, val) in enumerate(
            [("Footprint", M3_FP_UUID), ("Designator", des), ("Device", M3_DEV_UUID)], start=1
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
                "zIndex": 10 + idx,
                "specialColor": None,
            }
            add_lines.append(
                _dump_line({"type": "ATTR", "ticket": 9010 + idx * 10 + j, "id": f"{cid}e{j:02d}"}, attr_body)
            )
        padnet_body = {"partitionId": "", "padNet": "", "padLen": None, "propagationDelay": None, "attrsMap": {}}
        add_lines.append(
            _dump_line(
                {"type": "PAD_NET", "ticket": 9030 + idx, "id": json.dumps(["PAD_NET", cid, "1", "e22"])},
                padnet_body,
            )
        )
    board.extend(add_lines)

    # 重新拼接文档：原文档（去掉原 board）+ 新封装 + 新器件 + 修改后 board
    new_docs = docs[:-1] + [fp_new, dev_new, board]
    out_lines = [line for doc in new_docs for line in doc]

    DST_CASE.mkdir(parents=True, exist_ok=True)
    (DST_CASE / "pcb").mkdir(parents=True, exist_ok=True)
    DST_PCB.write_text("\n".join(out_lines) + "\n", encoding="utf-8")

    # 复制最小导出（断言不依赖导出，但 build_context 需要网表与导出目录存在）
    exp_src = SRC_CASE / "export"
    exp_dst = DST_CASE / "export"
    exp_dst.mkdir(parents=True, exist_ok=True)
    for name in ("dfm-prod-min-netlist.net",):
        shutil.copyfile(exp_src / name, exp_dst / "mounting-holes-m3-netlist.net")

    # 工程清单：基于 dfm-prod-min.eprj3 修改名称与说明
    eprj = json.loads((SRC_CASE / "dfm-prod-min.eprj3").read_text(encoding="utf-8"))
    eprj["name"] = "mounting-holes-m3"
    eprj["content"] = "AssertBoard 安装孔断言最小案例：独立 H1/H2 M3 安装孔（3.2mm）"
    (DST_CASE / "mounting-holes-m3.eprj3").write_text(
        json.dumps(eprj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    build()
    print(f"已生成 {DST_CASE}")