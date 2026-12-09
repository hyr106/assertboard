# 演示视频录制清单（AssertBoard）

> 配套脚本：[`script.md`](script.md)。**演示视频已于 2026-12-09 发布**：[哔哩哔哩](https://b23.tv/Tw1zx9h) · [抖音](https://v.douyin.com/PdJ-gCZ0Vi8/) · [快手](https://v.kuaishou.com/JRw92dbJ) · [小红书](https://xhslink.com/o/4kiLwN3z235)。以下清单与三处仓库回改均已同步完成。

## 1. 录制前环境检查

- [ ] 仓库已 clone 到本地，`git status` 干净（避免录到未提交改动）
- [ ] Python ≥ 3.9，**不装任何第三方依赖**（`python --version`）
- [ ] 已按脚本第 5 节复核所有数字（尤其案例 1 的 8 条 FAIL 与案例 4 的 49/0/4）
- [ ] 嘉立创 EDA 专业版可打开 `cases/breath-led` 与 `cases/ldo-3v3-min`（**只读浏览，全程不保存**）
- [ ] 终端字号 ≥ 18px、窗口宽度能完整显示一行违反项（避免换行遮挡关键信息）
- [ ] 系统缩放 100%、分辨率 1920×1080、关闭通知与自动锁屏
- [ ] 关闭终端历史中的敏感信息；**确认屏幕上不会出现任何 API key**（`keys.env` 在仓库外，不要打开）
- [ ] 已跑 `PYTHONPATH=src python tools/prepare_demo_materials.py`，7 条命令的退出码全部与脚本一致
- [ ] 已跑 `PYTHONPATH=src python tools/make_demo_subtitles.py`，`timing-check.md` 里没有「过快」的镜头

## 2. 逐段命令（可直接复制）

```bash
# 镜头 2：案例 1
PYTHONPATH=src python -m assertboard kinds
PYTHONPATH=src python -m assertboard run cases/breath-led

# 镜头 4：案例 4
PYTHONPATH=src python -m assertboard run cases/ldo-3v3-min

# 镜头 6：缺陷注入（建议直接展示已归档结果，避免现场重跑耗时）
PYTHONPATH=src python -m assertboard inject cases/breath-led

# 镜头 8：修复提案与回归验证
PYTHONPATH=src python -m assertboard repair cases/breath-led
PYTHONPATH=src python -m assertboard repair cases/breath-led --regress

# 镜头 8/9：测试与复现
PYTHONPATH=src python -m unittest discover -s tests -q
```

Windows PowerShell 把 `PYTHONPATH=src python` 换成 `$env:PYTHONPATH="src"; python`。

> 若现场重跑 `inject`，注意它会重新生成结果文件；录制后请确认 `git status` 中这些文件没有意外差异，否则以仓库已提交版本为准。

> 以上命令的**实跑输出**已归档在 `materials/`（`tools/prepare_demo_materials.py` 生成）。
> 录制前先跑一遍该脚本：它会核对每条命令的退出码是否与脚本一致，不一致就直接报错——
> 这能在开录前发现「仓库改了但脚本没改」的情况。

## 3. 画面与录制参数

| 项 | 建议 |
|---|---|
| 画幅 | 横屏 16:9，1920×1080，30fps |
| 格式 | MP4（H.264 + AAC），评审期间可正常播放 |
| 时长 | **约 8 分 34 秒**（旁白 2479 字；逐镜头语速见 `timing-check.md`；压到 6 分钟的删减方案见 `script.md` 第 8 节） |
| 录屏范围 | 终端 + EDA 窗口；避免录到无关桌面与聊天窗口 |
| 关键操作标注 | 圈注 / 箭头 / 字幕均可（脚本已标出需要高亮的行） |
| 加速 | 命令等待时间可裁剪，但**不要加速到看不清输出** |

## 4. 配音与字幕

- 旁白稿见 `script.md` 第 3 节，可直接念
- 真人配音或 AI 配音均可；**若用 AI 配音 / AI 字幕，在发布简介中标注**
- 字幕**已生成**：`subtitles.srt`（159 条，覆盖全部旁白，评审静音也能看懂）；
  改了旁白就重跑 `PYTHONPATH=src python tools/make_demo_subtitles.py`，它会同时重算语速表
- 涉及数字时字幕与旁白必须一致（51 / 37 / 8 / 6、53 / 49 / 0 / 4、26/26、25/26、13/13、交叉验证 56 次、29 类、543 项、修复 3 机械 + 5 需设计、回归后 40 / 5 / 6、基线 10/13 与 12/13、基线调用 28 次）

## 5. 红线（不要踩）

- ❌ 不得把 `UNVERIFIABLE` 说成「通过」或「没问题」——它是独立的「需人工确认」判定
- ❌ 不得声称案例 4 是第三方画板 Agent 的产出（是本 Agent 自产自验）
- ❌ 不得展示 `--responses` 夹具模式的报告当模型运行记录（带 `mode=fixture` / `real_model_calls=0`）
- ❌ 不得为了好看补断言、不得隐藏未实现项（D02 已因补齐**设计方确认的意图依据**而检出，不是靠无依据的断言）
- ❌ 不得出现任何 API key、账号密码、内部路径中的敏感信息
- ❌ 不得在 EDA 客户端里保存 / 修改工程文件（引擎只读，演示也只读）
- ❌ 不得声称「自动修复」或演示写回工程：`repair` 只出提案与回归验证，写回由人完成
- ❌ 不得把基线说成引擎能力、也不得把「人工核对基线」说成已完成（盲评表单 0 份已填）
- ❌ 不得把「VCC 无供电来源」说成已修复：它是**已确认的真实缺陷**（`B1-26`，设计方已确认意图依据），
  但**板子未修**——引擎只读，修法只在修复提案里
- ❌ 不得声称交叉验证「一次跑通」：v3 跑了三次，前两次（检测器误报、预算截断）已如实归档

## 6. 发布简介模板（必须含统一话题）

```
AssertBoard —— AI 画板之后、投板之前的独立验收层。
把设计意图写成断言，用工程文件里的真实数据逐条判定：PASS / FAIL / 需人工确认。

仓库（64 类断言、6 个可运行案例含官方四层板与上游交接、798 项全量测试、4 组 46/46 缺陷注入、真盲审多模型交叉验证、人工确认 Source API 写回门禁与副本回归、CLI + Skill + 零依赖 MCP）：
https://github.com/hyr106/assertboard

#嘉立创EDA AI生态热身赛
#嘉立创EDA CLI API AI硬件开发工具生态热身赛
```

> 赛事要求：视频的**发布话题或简介**须完整保留 `#嘉立创EDA AI生态热身赛`（README 已含）。

## 7. 提交前自检

- [ ] 视频在评审期间可正常查看（平台链接可访问、未设为仅自己可见）
- [ ] 简介含统一话题 `#嘉立创EDA AI生态热身赛`
- [ ] 视频中出现的每个数字都能在仓库里找到出处（对照 `script.md` 第 5 节）
- [ ] 限制与未实现项已在镜头 9 口头说明（对照 `script.md` 第 6 节）
- [ ] 未出现 API key 与夹具模式报告
- [ ] EDA 客户端里的工程文件未被保存修改（`git status` 中 `cases/` 无改动）

## 8. 录完之后要回改仓库的三处（别忘）

| 文件 | 现状 | 录完后改为 |
|---|---|---|
| `README.md` 第一节表格 | `项目演示视频 \| ❌ 未开始 \| 作品提交前完成` | 改为已完成并附视频链接 |
| `docs/acceptance-table.md` D6 节 | `交付：演示视频 \| 未做 \| 赛事必需项` | 改为已做并附链接 |
| `docs/project-brief.md` 落地状态表 | `4 \| ⚠️ 除演示视频外均已具备` | 改为全部具备（视频已发布） |

改完提交推送，保持「开发记录连续留痕」这一条赛事要求。
