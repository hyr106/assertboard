# AssertBoard 3 分钟体验任务卡（评委与社区用户通用）

> 无需 API Key、无需安装第三方依赖、无需启动嘉立创 EDA 桌面端，**3 分钟内即可复现核心验收能力**。

## 第 1 步：准备环境（Python ≥ 3.9，二选一）

**方式 A：克隆仓库（推荐体验完整 19 个案例与 HTML 体验包）**

```bash
git clone https://github.com/hyr106/assertboard.git
cd assertboard
```

**方式 B：直接从 GitHub Release 安装零依赖 wheel（无需 PyPI）**

```bash
python -m pip install https://github.com/hyr106/assertboard/releases/download/v0.16.0/assertboard-0.16.0-py3-none-any.whl
assertboard --help
```

## 第 2 步：一键生成 5 份交互式 HTML 报告（约 2 秒）

```bash
python tools/try_demo.py --out tmp/demo
```

用浏览器打开 `tmp/demo/index.html`，即可点开体验：

1. **呼吸灯板（`NO_GO`）**：ERC/DRC 全过仍检出 **9 处真实设计缺陷**，体验红色缺陷定位钉、覆铜/丝印图层开关、严重度筛选、PCB 缩放、CSV 导出与分级修复提案。
2. **电源快照板**：查看 LCSC 供应阶梯价、数据手册 PDF 抽取额定/热参数（附 PDF SHA）与 `ngspice-41` 工作点快照证据卡片。
3. **上游改版前后增量对比（CI 门禁）**：体验 8 项 KPI 筛选、严重度过滤、检索、CSV 导出与打印/PDF 导出，区分「已修复」与「新引入阻断项」。
4. **8 层高速板（`PASS`）**：体验 8 个铜层逐层独立开关、网表搜索高亮与禁布区 Keepout。
5. **官方六层示例 CI 门禁视图（`NO_GO`）**：对 `official-6layer-esp32p4` 生成单报告门禁页，展示阻断断言 ID（如 `P6-04`）、判定/严重度筛选与筛选 CSV 导出。

## 第 3 步：核验诚实边界与异常处理

- **缺证据不伪装成通过**：在任意缺乏外部事实的项上，报告如实标为 `UNVERIFIABLE` 并给出稳定原因码与补齐建议；
- **一键自检全部 19 个案例与静态合规**：

```bash
python tools/check_submission.py
python tools/check_defect_benchmark.py
```

- **增量门禁冒烟（返回 0/1 退出码，产出 SARIF/JUnit/HTML）**：

```bash
PYTHONPATH=src python -m assertboard gate docs/end-to-end-upstream/after.json \
  --since docs/end-to-end-upstream/before.json \
  --html tmp/demo/gate.html
```

## 第 4 步：反馈与共建

欢迎在 [GitHub Issues](https://github.com/hyr106/assertboard/issues) 反馈你的 `.eprj3` 试用结果、误报/漏报案例或新断言建议！
