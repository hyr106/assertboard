# 工程加固记录（2026-12-10）

本轮不改判定口径、不改任何案例断言集，只做「让现有能力更可靠、更好排障」的加固。
所有改动均以 8 个案例的逐条判定快照做前后对比，**判定零漂移**。

## 一、修掉两处「重名定义静默覆盖」

### 1. `llm/prompt.py`：意图路由表与两个函数被整段复制

`_INTENT_KIND_ROUTES`（120 类意图路由表）与 `recommend_kinds_for_intent` /
`format_recommended_kinds_hint` 在文件末尾被**原样复制了第二份**（73 行，逐字一致）。
Python 以后一份定义为准，前一份永远不执行；两份当时一致，但任何一次只改一份的调整
都会被静默丢弃——这正是「改完提示词却没生效」的典型成因。

处理：删除第二份，保留唯一一份。行为不变。

### 2. `inject.py`：10 个缺陷构造器重名，靠导入顺序侥幸正确

`_e01`–`_e06` 在文件前部是**案例 3（i2c-pullup-min）**的注入函数，
`_e01`–`_e10` 在文件后部又是**八层板（eight-layer-hs）**的注入函数。
`I2C_DEFECTS` 在导入时就把当时的函数对象存进列表，所以今天的行为是对的——

- `I2C_DEFECTS` 拿到的是前一份；
- `EIGHT_LAYER_DEFECTS` 拿到的是后一份。

但这是**依赖语句顺序的隐式正确**：任何重排、延迟绑定（例如把注入函数包进 lambda）、
或按名字二次查找，都会让八层板的缺陷注入跑到 i2c 案例上。同时
`_verify_netlist_prop` 也被定义两次，前一份（走 `load_netlist` 属性访问器）
自始至终是被覆盖的死代码。

处理：

- 八层板的 10 个构造器重命名为 `_el01`–`_el10`，并同步 `EIGHT_LAYER_DEFECTS`；
- 删除被覆盖的 `_verify_netlist_prop` 前一份（保留现行生效的原始 JSON 实现）；
- 新增回归测试：`tests/test_module_hygiene.py::TestNoDuplicateTopLevelDefinitions`，
  扫描 `src/assertboard/**/*.py`，禁止同一模块出现重名顶层函数/类/赋值。

## 二、修掉 3 处循环闭包捕获（ruff B023）

| 位置 | 问题 | 处理 |
|---|---|---|
| `evaluators_extended.py` 丝印/天线隔离区 | `_seg_hits_box` 闭包读循环变量 `x0/x1/y0/y1` | 改为默认参数显式绑定 |
| `evaluators_extended.py` 残桩长度 | `_is_terminated` 闭包读 `pads` / `vias` | 改为仅关键字默认参数绑定 |
| `evidence/reference_plane.py` 参考平面缺口 | `dfs` 读循环内的 `max_depth` | 改为 `depth_limit` 入参 |

三处当前都在同一次循环迭代内调用，所以**今天没有错**；改动只是消除「以后有人把调用
挪出循环就会踩」的隐式依赖。全量回归与判定快照均无变化。

## 三、PCB 取证失败不再只有「无法解析」

此前 `Context.pcb()` 吞掉解析异常，PCB 类断言统一返回
`PCB 文件无法解析: <路径>`，用户无法区分「路径写错」「文件被截断」「编码不对」。
现在：

- `Context.pcb_error` 保存原始异常（类型 + 消息）；
- `_need_pcb` 在原因后追加 `（<异常>）`，文件不存在时单独标注 `（文件不存在）`；
- 新增 `tests/test_module_hygiene.py` 两组测试：损坏 JSON 必带 `JSONDecodeError`，
  缺失文件必带「文件不存在」。

判定仍是 `UNVERIFIABLE`（不改变「不臆造 PASS」的原则），只是排障信息更完整。

## 四、静态检查门禁与清理

- 清理 14 处未使用导入、5 处无占位 `f""`、2 处未使用循环变量；
- `pyproject.toml` 新增 `[tool.ruff]`：`target-version = "py39"`，只启用
  `E9`（语法/未定义名）、`F`（pyflakes）、`B`（bugbear）三类真问题规则，
  不启用行宽等格式规则，避免为一万行既有代码制造大面积无意义 diff；
- CI 新增 `ruff check src tests mcp tools` 步骤，防止上述问题回潮。

## 五、验证

| 项 | 结果 |
|---|---|
| 全量单测 | **908 passed / 3 skipped**（跳过项均为 `lceda-pro` 不在 PATH 的格式交叉验证） |
| 8 个案例逐条判定快照（改动前 vs 改动后） | **0 处差异**（breath-led 53、i2c-pullup-min 35、ldo-3v3-min 53、prompt-badge-4layer 21、six-layer-hs 24、eight-layer-hs 25、upstream-rc-filter 8、i2c-address-shared 1） |
| `ruff check src tests mcp tools` | All checks passed |
| 新增测试 | 7 项（重名定义守卫 1 + PCB 诊断 3 + 提交清单 3） |
| 追加（2026-12-10 晚） | 修复 CI 工作流 YAML 解析失败（步骤名含未加引号冒号 → GitHub 报 `No jobs were run`），并把「工作流可解析」加入 `tools/check_submission.py` 与 CI；新增 3 项 YAML 回归测试，全量 921 passed |
| 追加（CI 首跑后） | Python 3.10 上 `tools/check_submission.py` 的 `import tomllib` 失败（tomllib 3.11 才进标准库），导致 3.10 作业在回归测试步骤失败；已改为 tomllib → 保守回退解析双路径，并新增 2 项回归测试；全量 923 passed，自检 30/30 |

## 六、本轮没有做什么

- **没有新增断言类型**，也没有改动任何 `assertions.json`——避免把「加固」混成「改口径」。
- **没有改变 PASS/FAIL/UNVERIFIABLE 的判定语义**；`pcb_*` 证据缺失仍是 `UNVERIFIABLE`。
- 铺铜 `POURED.pourFill` 几何（含 ARC、洞、孤岛）已在 `reference_plane.point_in_pour_island`
  与 `connectivity` 中实现，但默认仍保守降级；是否默认启用属口径决策，未动。
- PASS 项证据粒度、人工核对基线、API key 轮换等既有待办维持原状。
