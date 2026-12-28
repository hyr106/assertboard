# v0.9.283 运行时事实摘要增强与安装孔修复后盲审复测（4 厂商，2026-12-28）

## 背景与复测范围

第七轮阶段 4 扩面（`expansion-2026-12-27/`）中，75 条并入候选在引擎端全部判 PASS，但模型端存在：
- 全票误判 FAIL：`X-MH-1`（5/5 FAIL）、`X-UP-6`（5/5 FAIL）；
- 全票无法核实 UNVERIFIABLE：DRC 门禁/分组、立创库覆盖、`pcb_format_crosscheck`、ERC、叠层、BOM 数量等 8 条。

事后核查确认两个根因（均不是模型「无理取闹」）：
1. **盲审摘要漏渲染运行时归档事实**：`manufacture_files_nonempty`、`bom_quantity_matches_components`、`pcb_stackup_thickness`、`pcb_drc_gate`、`lcsc_coverage` 等断言的引擎证据来自 `runtime/evidence.json` 与 `runtime/format-validation.json`，而旧摘要只扫本地 `export/` 目录，误写「本工程未导出 BOM/Gerber」并在第 6 节固定列出「未提供 ERC / DRC 检查报告」。
2. **`pcb_mounting_hole_clearance` 板外假 PASS 漏洞 + `mounting-holes-m3` 坐标错误**：H2 被构建脚本写在 `(3600, 200)` mil（91.44 mm，远在 29.997 mm 板宽之外）；评估器只算孔心到板边线段距离，点在板外越远距离越大，导致板外孔被判 PASS。v0.9.283 已补 `_point_in_polygon` 板内判定（板外净距记负）并把 H1/H2 移到板内对称干净坐标 `(160,625)` / `(1021,625)` mil。

本目录归档在**上述修复完成后**，仅针对第七轮中「4 家作答厂商未全票判 PASS」的 **24 条候选**（24 × 4 = 96 槽位）用相同 4 家厂商重跑的真实盲审（`mode=live, blind=True`）。`zeoapi/gpt-6.2-astra` 因第七轮预扣余额耗尽未纳入本次复测（不做注定 403 的无效调用），其历史槽位仍完整保留在 `expansion-2026-12-27/` 原归档中。

## 改善前后对比（同样 4 家厂商，同样 24 条候选，前后均 96/96 槽位 `ok=true`）

| 指标 | 复测前（第七轮记录中的同 4 家） | 复测后（本目录新摘要） |
|---|---|---|
| 成功作答槽位 | 96 / 96（另有 zeoapi 槽位见原档） | 96 / 96 |
| 模型判 PASS 次数 | 29 | **76** |
| 模型判 UNVERIFIABLE 次数 | 55 | **16**（下降 71%） |
| 模型判 FAIL 次数 | 12 | **4**（下降 67%） |
| 4/4 全票 PASS 的候选数 | 0 | **10** |

机器可读对比明细见 `recheck-comparison.json`，4 厂商预检（4/4 通过）见 `preflight.json`。

典型变化：
- 转 4/4 全票 PASS（10 条）：`X-BREATH-3`、`X-BREATH-4`、`X-BREATH-5`、`X-DFM-16`、`X-UP-2`、`X-UP-3`、`X-UP-4`、`X-UP-5`、`X-UP-6`、`X-LED-1`。
- `X-MH-1` 从 4×FAIL（含原 zeoapi 共 5×FAIL）变为 3 PASS + 1 UNVERIFIABLE（0 FAIL）。保留的 1 条 UNV 理由明确：摘要第 6 节如实写明「未提供覆铜裁剪后的实际铜皮几何」，而候选描述提到「非 GND 铜皮」——属于复核员对证据边界的合理指出，保留升级人工复核，不改写模型结论。

## 可复算校验

本目录 8 份 `<case>.record.json` 直接对应仓库内 `cases/<case>/assertions.json`（`assertions_sha256` 为该文件全 sha256，`digest_sha256` 为当前 `build_blind_digest` 的 sha256 前 16 位），不依赖 `.verify/` 本机暂存目录，clone 仓库后即可重算：

```bash
PYTHONPATH=src python - <<'PY'
import glob, hashlib, json
from assertboard.crosscheck import build_blind_digest

for path in sorted(glob.glob("docs/crosscheck-runs/blind-rt-digest-4vendor-2026-12-28/*.record.json")):
    r = json.load(open(path, encoding="utf-8"))
    case = r["case"]
    meta = json.load(open(f"cases/{case}/assertions.json", encoding="utf-8"))
    digest = build_blind_digest(f"cases/{case}", meta.get("project"))
    fp = hashlib.sha256(digest.encode("utf-8")).hexdigest()[:16]
    a_sha = hashlib.sha256(open(f"cases/{case}/assertions.json", "rb").read()).hexdigest()
    assert r["mode"] == "live" and r["blind"] is True
    assert fp == r["digest_sha256"], (case, "digest mismatch")
    assert a_sha == r["assertions_sha256"], (case, "assertions sha256 mismatch")
    print(f"{case}: OK ({fp})")
PY
```

> 注：`expansion-2026-12-27/` 是摘要增强前的历史盲审归档，其 `digest_sha256` 记录的是运行当时的摘要版本；用增强后的代码对其重跑 `--verify-digest` 会出现预期内的摘要指纹差异（槽位、记录内断言哈希与判定计数审计仍有效）。对历史归档做记录一致性审计时不加 `--verify-digest`，对本目录及之后的新归档可加摘要重算。
