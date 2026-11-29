# 仓位信号页：研究对照曲线设计

日期：2026-11-29（Asia/Shanghai）

状态：用户已确认规格。实现计划见 `docs/superpowers/plans/2026-11-29-exposure-signal-charts.md`。

依据：仓位页现有卡片与表格只读账本；用户要求增加图表展示信号、两项依赖指标、阈值曲线，并用研究金标准补足历史。

## 1. 目标与边界

在实盘监控「仓位信号」页增加三张纵向图，同时展示：

- 研究金标准（冻结 1532 个信号日，2020-08-03～2026-11-26）及其后按同一口径日更的续更段
- 中证全指对照（三张图右轴同一条归一化曲线；金标准段为冻结 Tushare `000985.CSI`）

账本已发布决策仍只出现在卡片、弱市窗口和历史表，不叠到图上。

平台仍然只读。浏览器不算仓位信号，不把指数或其均线当作趋势条件。不写生产账本，不回填历史决策，不改调度、relay 或成交路径。研究 `review_status` 保持 `draft`。不引用第 5.3 节收益数字。

现有卡片、弱市窗口、执行对照和历史表保留。无实盘决策时卡片仍空态，但只要研究序列可读就画图。

## 2. 已冻结选择

| 项 | 选择 |
|---|---|
| 历史 | 金标准曲线；图上不叠实盘点 |
| 布局 | 三张纵向图，共用时间轴与缩放 |
| 默认窗口 | 最近约两年，可拖到 2020-08-03 |
| 中证全指 | 每张图右轴；按 2020-08-03 收盘 = 1 归一 |
| 趋势阈值 | 只使用等权净值的 60 日均线，不用指数均线 |

## 3. 数据

### 3.1 研究序列（唯一来源）

继续使用现有金标准，不复制第二份决策口径：

- `tests/live_trading/fixtures/market_exposure/breadth_trend_20261126.csv`（`breadth20`、`ew_nav`、`ew_ma60`）
- `tests/live_trading/fixtures/market_exposure/decisions_defense382.csv`（`defense382` → `target_exposure`）
- 新增 `tests/live_trading/fixtures/market_exposure/sh000985_20261126.csv`（`datetime,close`）
- 更新同目录 `SOURCES.json`，为三份文件记录来源路径和 SHA-256

金标准中证全指夹具来自 Tushare `000985.CSI`（见 `SOURCES.json`），按金标准日期对齐。缺日留空，不前向填充、不插值。不得把 `benchmark-ew.csv` 或指数均线当作趋势条件。macOS 禁止用 heredoc/stdin 跑会触发 Qlib 并行取数的代码。

服务端按 `close / close[2020-08-03]` 得到 `benchmark_nav`。该日收盘缺失则整列中证全指标为不可用，三张图右轴不画，其它研究序列照常。`benchmark_nav` 在起点必须是 1。不得把 `benchmark-ew.csv` 当作中证全指。

决策序列用现有 `decide_exposure` 口径：`defense382` 与默认 `ExposurePolicy`（正常 1.0 / 防守 0.382）逐日一致。服务端不在请求时重算市场信号，只读已核验文件。

读取前核 SHA。金标准任一文件缺失、SHA 不符、行数不是 1532、日期对不齐：接口返回 503，不返回半截曲线，不回退到现场重算。2026-11-26 之后的交易日由独立续更文件拼接，规则见 `docs/superpowers/specs/2026-11-29-exposure-research-daily-extension-design.md`。

### 3.2 实盘序列

沿用 `GET /api/exposure/latest` 与 `GET /api/exposure/history`。历史默认仍 60 条，上限仍 366；仓位页请求 `limit=366`，足够覆盖金标准结束后逐日增加的实盘点。

每条决策可附带 `benchmark_close`：仅当 `daily_snapshot.date == signal_date` 且该行 `benchmark_close` 有限且为正。日期对不齐、缺列或缺值则该点的中证全指为 `null`，其它字段照常。禁止用相邻日期或券商快照日期顶替。前端用研究序列给出的起点收盘把实盘 `benchmark_close` 除到同一 `benchmark_nav`；起点收盘不可用则实盘也不画指数点。

`ew_nav` / `ew_ma60` 继续来自决策 `audit_json`，缺字段显示「无记录」，图上该点为空。实盘净值按账本原值画点，不按研究序列再缩放；与金标准衔接处允许因行情版本出现小缺口。只有中证全指用同一 `base_close` 归一。

图的 x 轴用研究序列 `dates`（金标准加续更）。账本历史仍只给下方表格。

### 3.3 新接口

`GET /api/exposure/research-series`

- 只读、无副作用、与所选账本无关（不要求 `ledger` 查询参数）。
- 加入 `quant_platform/app.py` 的 `MONITOR_PATHS`。
- 不走 SQLite。即使当前账本没有 `market_exposure_decisions` 也要能返回。
- 响应 JSON 字段固定为：`source`、`policy_id`、`start`、`end`、`base_date`、`base_close`、`benchmark`、`benchmark_name`、`dates`、`target_exposure`、`breadth20`、`breadth_threshold`、`ew_nav`、`ew_ma60`、`benchmark_nav`。
- `source` 为 `research_gold_defense382`；`policy_id` 为 `trend_breadth_r3_100_382_v1`；`benchmark` 为 `SH000985`；`benchmark_name` 为 `中证全指`；`breadth_threshold` 为 `0.4`；`base_date` 为 `2020-08-03`。
- 数组与 `dates` 等长。非数记 `null`。禁止 `NaN`。
- POST 不允许。

实现放在 `quant_platform` 的专用只读加载器中，路径相对于项目根；测试可注入临时夹具目录。不要让 `ledgers.py` 去读研究 CSV。

## 4. 页面

卡片网格之后、决策面板之前插入三张图，标题分别为「目标仓位」「20日市场广度」「全A等权净值」。图下保留现有面板和历史表。

每张图：

1. 左轴目标仓位阶梯（研究线）。无额外水平阈值线（档位本身就是 1.0 / 0.382）。
2. 左轴 `breadth20`（研究线）+ 水平虚线 40%。
3. 左轴 `ew_nav` 与 `ew_ma60`（研究线）。`ew_ma60` 即趋势阈值。

三张图右轴同一条中证全指研究线。图例为「研究对照」与「中证全指」。不画实盘账本点，也不画实盘中证全指。缺值断线，`connectNulls: false`。

视觉对齐现有概览净值图：ECharts、透明底、轴触发 tooltip。中证全指用比主序列更淡的线。三图 `echarts.connect` 共用 dataZoom；默认 `startValue` 约为 `end - 2 年`，可拖到全段。离开页面时释放全部实例。

无 ECharts 时三张图仍渲染容器；主序列可用现有 SVG `lineChart` 退化，右轴中证全指省略，并写明「中证全指需要 ECharts」。不要为双轴新写一套 SVG。

研究序列 503 或空：图区显示错误/空态，卡片与表格不受影响。无实盘决策：卡片空态，图仍画研究曲线。

## 5. 图表实例

`quant_platform/static/js/monitor_runtime.js` 的 `createChartManager` 现只跟踪一张图。保持 `replace(chart)` / `current()` / `clear()` 语义给概览和预测页。新增 `replaceAll(charts)`：释放上一组，跟踪多张，resize 时全部 `resize()`。仓位页用 `replaceAll`。不要改 `live_trading/web/static/js/monitor_runtime.js`，那是旧监控副本。

## 6. 明确不做

- 不用 `SH000985` 或任何指数均线替代等权净值条件（方案坑 S3）。
- 不在浏览器或平台请求里调用 Qlib / `compute_market_signals`。
- 不向 `market_exposure_decisions` 回填研究日。
- 不把 overlay / leftover-equal 收益画上图。
- 不改发布、导入、Windows relay、LaunchAgent。
- 不为这次改动提交 git，除非用户明确要求。

## 7. 测试与验收

Python（`tests/quant_platform/test_ledgers.py` 或新测试模块）：

- 无续更时 `research-series` 行数 1532，日期与金标准一致，`defense382` 与 `target_exposure` 一致，起点 `benchmark_nav == 1`。有续更时行数更多，金标准段不变。
- SHA 或行数损坏时 503，不写磁盘。
- 旧账本无决策表时 `latest` 仍空，但 `research-series` 仍 200。
- `history` 只在 `daily_snapshot.date == signal_date` 时带上 `benchmark_close`；错日快照不得出现该字段的有限值。
- POST 被拒绝。现有仓位 API 断言保持。

前端（扩展 `tests/quant_platform/test_monitor_ledgers.cjs` 与 `test_frontend.cjs`）：

- `#exposure` 请求 `research-series` 和 `history?limit=366`。
- 无决策时页面含三个图容器，不含伪造指标。
- 有决策时实盘点用账本字段，不把研究值填进卡片。
- `replaceAll` 释放上一组全部实例；切走仓位页后实例被 `clear`。

浏览器：生产 8090 打开 `#exposure`，确认三图、右轴中证全指、默认约两年、图例无实盘账本/实盘中证全指、卡片数字仍与 `/api/exposure/latest` 一致。无页面脚本异常。不得只靠一张静态截图。

## 8. 回退

去掉图容器、新接口、新 CSV 即可回到当前卡片页。金标准原两份 CSV 不得改字节。
