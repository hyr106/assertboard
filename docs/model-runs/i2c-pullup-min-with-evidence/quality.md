# 断言集质量量化报告

> 同一批 6 种注入缺陷，用于比较不同断言集的检出能力。

## 汇总

| 断言集 | 断言数 | 基线 FAIL | 命中已知位号或网络 | 其余基线 FAIL | 注入检出 | 检出率 |
|---|---|---|---|---|---|---|
| handwritten | 35 | 0 | 0 | 0 | 6 / 6 | 100.0% |
| deepseek-with-evidence | 36 | 0 | 0 | 0 | 4 / 6 | 66.7% |
| zeoapi-with-evidence | 25 | 0 | 0 | 0 | 5 / 6 | 83.3% |

## 分层检出率（区分「口径差异」与「能力差异」）

| 断言集 | 非 PCB 层（网表/BOM/坐标/Gerber） | PCB 层 |
|---|---|---|
| handwritten | 3 / 3 | 3 / 3 |
| deepseek-with-evidence | 2 / 3 | 2 / 3 |
| zeoapi-with-evidence | 2 / 3 | 3 / 3 |

## 逐缺陷检出情况

| 缺陷 | handwritten | deepseek-with-evidence | zeoapi-with-evidence |
|---|---|---|---|
| E01 | C1-1, C1-2, C1-7a, C2-2 | G-13, G-24, G-7 | G-5 |
| E02 | C1-1, C1-6, C2-2 | G-11, G-24 | G-11, G-21 |
| E03 | C1-8c | — | — |
| E04 | C2-3 | — | G-22 |
| E05 | C2-2 | G-24 | G-21 |
| E06 | C2-9 | G-22 | G-18 |

## 关键发现

- 没有所有断言集共同漏检的缺陷。
- **非 PCB 层检出能力**：最高 handwritten（3/3），最低 deepseek-with-evidence（2/3）。

## 口径说明

- 基线含原始工程的真实缺陷。R5、R6、R7 和 N2_TH 的命中用于初筛，误报率需另行复核。
- 检出按基线之外的新 FAIL 计数。逐缺陷表给出断言编号，可据此复核新 FAIL 是否确由注入引起。
