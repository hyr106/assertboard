# 盲审覆盖补齐 sweep（v7，3 家复核员）

> 目的：为 v0.7.2 覆盖矩阵中「有可盲审案例但缺真实盲审记录」的 26 个断言 kind 补真实调用。
> 工具：`tools/build_crosscheck_coverage.py`；驱动脚本为一次性临时脚本（未入库），底层命令即 `python -m assertboard crosscheck <case> --blind --ids ... --reviewer deepseek/deepseek-chat --reviewer zeoapi/gpt-6.2-astra --reviewer minimax/minimax-m4 --workers 3 --timeout 300 --max-tokens 8192 --retries 2 --retry-delay 3`。
> 盲审提示词 `crosscheck-blind-prompt/2`；摘要含 4.12/4.13 几何实测。

## 覆盖案例与结果

| 案例 | 复核断言数 | 真实调用 | 一致 | 分歧升级 | 不完整/失败 |
|---|---:|---:|---:|---:|---:|
| `i2c-address-shared` | 1 | 3 | 0 | 1（`I2C-ADDR`） | 0 / 0 |
| `six-layer-hs` | 13 | 39 | 10 | 3（`SL-19`、`SL-23`、`SL-24`） | 0 / 0 |
| `eight-layer-hs` | 17 | 53 | 12 | 5（`EL-11`、`EL-18`、`EL-20`、`EL-23`、`EL-24`） | 0 / 0 |
| `upstream-rc-filter` | 5 | 15 | 3 | 2（`RC-6`、`RC-8`） | 0 / 0 |
| **合计** | **36** | **110** | **25** | **11** | **0 / 0** |

- 11 条分歧全部按规则**升级人工复核，引擎判定零翻转**。典型原因：
  - 叠层/参考平面介质厚度（`SL-24`、`EL-24`、`EL-20`、`EL-19` 等）摘要有意只含离线可用几何，无运行时物理叠层，3 家均如实 `UNVERIFIABLE`；
  - `RC-8`（PCB 客户端详细 DRC）摘要有意不冒充 DRC 报告，3 家均 `UNVERIFIABLE`；引擎运行时证据为真实 `FAIL`（存量 DRC 违反）；
  - `I2C-ADDR`：deepseek 认为 `U2.1` 接 VCC 与 `U1` 地址不同判 FAIL，另 2 家 PASS；`EL-18`：3 家均 FAIL 而引擎 PASS，均需人工复核。
- 覆盖台账重建后：`covered=75`、`partial=0`、`missing=0`、`no_local_case=65`；`python tools/build_crosscheck_coverage.py --check` 输出 `CROSSCHECK_COVERAGE_GUARD: PASS`。详见 [`docs/crosscheck-coverage/README.md`](../../crosscheck-coverage/README.md)。
- 记录文件：`gap-<case>.{json,md,record.json}`；`run-summary.json` 为驱动脚本输出清单。