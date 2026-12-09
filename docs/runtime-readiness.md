# 运行时取证屏障复验

AssertBoard 在读取项目副本前先执行 `lceda-pro doctor`。复制完成后核对工程清单哈希。工程树就绪时查询工程 UUID，再用 `waitForPersistReady` 核对持久化状态。通过后才枚举图页和 PCB。 [嘉立创等待屏障文档](https://prodocs.easyeda.com/cn/api/guide/cli.html)

原理图 ERC 与器件重叠检查等候目标图页和原理图文档一致性。PCB DRC 在原理图一致性通过后执行，因为嘉立创的一致性接口需要原理图编辑器为活动文档。进入 PCB 后再等待 PCB 文档就绪。生产探针在重新打开原理图时再次核对同步状态。失败的探针会在归档中保留原因，验收按实际取得的证据判定。

在本机嘉立创 EDA 4.1.126 复验 RC 交接。正常路径通过各项取证屏障，仍检出原工程中已知的三项违反。两个故障实验均打开真实工程副本，并在测试探针中分别模拟 `PERSIST_TIMEOUT` 和生产探针再次同步时的失败返回。两种故障的门禁均为 `blocked`，没有生成验收报告，也没有读取生产数据，会话均正常关闭。 [逐项验证数据](runtime-readiness-result.json)

复跑期间曾收到客户端的 `SERVER_SHUTTING_DOWN`。对此明确的桥接中断，取证会尝试关闭第一次会话，再用新副本和新会话重试一次。受控复现时，第一次 PCB 探针模拟该错误，第二次完整读取了真实工程，两次会话都已关闭。最终报告仍为 5 条通过、3 条违反。持久化与一致性屏障失败继续返回其原有的拦截状态。

最终整套复跑覆盖本机六个案例、七份现场工程。七份工程的断言结果与 0.3.0 本机基线一致，源工程哈希前后一致。四组注入缺陷全部检出，共 46/46，四组对照无新增误报。全量 720 项测试通过。 [0.3.0 的本机基线](local-verification.md)

```powershell
$env:PYTHONPATH = 'src'
python -m assertboard handoff cases/upstream-rc-filter/project `
  --assertions docs/upstream-agent/acceptance.json --out tmp/rc-readiness-verify
```

`runtime/evidence.json` 中的 `steps` 会列出 `doctor`、`wait_persist`、`wait_schematic` 和 `session_close`。原理图网表因上述屏障无法取得时，`gate.json` 的 `reason` 会记录具体原因。

## 2026-12-09 嘉立创 EDA Pro `4.1.128` 复验

升级本机桌面端至 **`4.1.128.eafc08c8`** 后，复跑以下现场屏障与交接链路全部通过：
- `assertboard doctor` 识别 `bridgeVersion=4.1.128.eafc08c8`、`connected=true`、`versionMatch=true`。
- `cases/upstream-rc-filter/project` 现场 `handoff` 通过全部等待屏障，产出 `gate=rejected`（5 PASS / 3 FAIL）、`report.html`、`repair-proposals.json` 及 7 步原始 JSON。
- `cases/six-layer-hs` 与 `cases/eight-layer-hs` 在 `4.1.128` 下现场刷新 8 步原始 CLI JSON 与 `runtime/evidence.json`，全部 `waitForPersistReady` / `probe_env` / `probe_pcb` / `probe_production` / `probe_library` / `session_close` 一次通过；全仓回归 **902/902 全绿**（874 离线 + 28 格式交叉验证）。
