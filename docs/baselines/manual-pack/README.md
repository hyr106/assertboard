# 人工核对盲评包 · 评审须知

## 你拿到了什么

- `intent.md`：设计意图（**所有编号共用同一份**）
- `V01/` … `V14/`：每份一个待审的工程数据摘要 `digest.md` + 一张空白表单 `findings.json`

摘要只含工程事实（网表、器件属性、封装、坐标、铜、生产文件），**不含任何判定结论**。
你不知道每份材料里被改动了什么，也不知道哪一份是原版——这是有意的。

## 你要做什么

逐份判断：**这份工程数据是否满足 `intent.md` 里的设计意图**，把发现的问题写进该编号的 `findings.json`。

```json
{
  "findings": [
    {
      "designator": "R8",
      "issue": "PROG 脚的下拉电阻阻值与意图要求的 2kΩ 不符",
      "evidence": "摘要 1.1 显示 R8 Value=1kΩ"
    }
  ]
}
```

- `issue` 必填，用一句话说清问题；`designator` 填相关位号（没有就留空）；`evidence` 填你依据摘要的哪一条。
- 确实没发现问题，请写 `{"findings": [], "reviewed": true}`（并可附 `reviewer`）——空白模板同样是 `{"findings": []}`，必须用 `"reviewed": true` 或非空 `reviewer` 明确声明「这份我看过了，没问题」；否则打分时会按未填写处理，不会误算成 0 分结果。
- 表单可以额外写 `reviewer`、`minutes`（你花了多少分钟）；这些字段不参与打分，但会原样保留在记录里。

## 几条纪律

1. **不要打开本包以外的任何文件**（尤其是 `manual-pack-key.json`），那会破坏盲评。
2. 不要修改 `digest.md` 与 `intent.md`，只写 `findings.json`。
3. 每份独立判断，写完就过，不要回头改前面的结论。
4. 摘要第 6 节列出的「未提供的数据」（ERC/DRC 报告、数据手册内容、覆铜实际几何、图页坐标）
   **不得据此认为其不存在**——没给数据不等于没问题，也不等于有问题。
5. 拿不准的可以写进 `issue`，不必勉强下结论；但不要为了凑数编问题。

## 填完之后

把整个目录交回实验方，由实验方运行：

```
PYTHONPATH=src python tools/manual_baseline_pack.py score \
    --pack docs/baselines/manual-pack \
    --signatures docs/baselines/signatures-breath-led.json \
    --out docs/baselines/manual-pack-result.json
```

只要还有空白表单，评分器会**拒绝出分**（空白表单与「没发现问题」在文件里长得一样）。
