# 仓位研究曲线日更设计

日期：2026-11-29（Asia/Shanghai）

状态：用户已确认；实现计划见 `docs/superpowers/plans/2026-11-29-exposure-research-daily-extension.md`。图表展示见 `docs/superpowers/specs/2026-11-29-exposure-signal-charts-design.md`。

依据：图上研究线目前停在金标准最后一日 2026-11-26。用户要求接到 2026-11-27，并在之后每个交易日用同一套金标准算法续更。实盘账本点仍不画上图。

## 1. 目标与边界

- 三张图的研究对照、广度、等权净值、60 日均线、目标仓位、右轴中证全指延伸到最新已成功续更的交易日。
- 金标准三份 CSV 字节不变。
- 平台 `GET /api/exposure/research-series` 仍只读，请求路径不调用 Qlib、`compute_market_signals` 或 Tushare。
- 续更挂在现有工作日 20:00 postclose 流水线，行情日更成功之后；不新建 LaunchAgent，不与旧配置双调度。
- 不写 `market_exposure_decisions`，不改发布、导入、Windows relay。
- 研究 `review_status` 保持 `draft`。不引用 overlay 第 5.3 节收益。
- 不为这次改动提交 git，除非用户当次明确要求。

## 2. 已冻结选择

| 项 | 选择 |
|---|---|
| 口径 | 金标准同一套 `ExposurePolicy` 与 `compute_market_signals` / `decide_exposure` |
| 历史 | 2020-08-03～2026-11-26 只用冻结 CSV |
| 续更 | 只追加金标准结束日之后的交易日 |
| 净值衔接 | 在「已入库研究序列的最后一日」把窗口净值缩放到该日已存 `ew_nav`，再只取其后新日 |
| 60 日均线 | 用「金标准 `ew_nav` + 已缩放新点」滚动 60 日，不用短窗口从 1.0 重起的均线 |
| 中证全指 | 续更日用 Tushare `000985.CSI` 收盘，除以金标准 `base_close`（2020-08-03） |
| 写入时机 | postclose 在 `tushare/run_update_to_bin.sh` 成功后 |
| 失败 | 不挡发布；图停在最后一次成功日期 |
| 幂等 | 该日已有且逐列相等则跳过；不等则拒绝覆盖 |

## 3. 数据

### 3.1 冻结金标准（只读）

路径仍为 `tests/live_trading/fixtures/market_exposure/`：

- `breadth_trend_20261126.csv`
- `decisions_defense382.csv`
- `sh000985_20261126.csv`
- `SOURCES.json`

SHA 与行数 1532、日期对齐规则不变。禁止改字节、禁止重算替换。

### 3.2 续更文件（运行时写入）

路径：`live_trading/data/market_exposure_research_extension.csv`（该目录已被 gitignore）。

列（缺一不可）：

```
datetime,breadth20,ew_below_ma60,ew_nav,ew_ma60,target_exposure,close
```

- `datetime`：信号日，`YYYY-MM-DD`，严格晚于 `2026-11-26`，升序、不重复。必须从金标准结束日的下一交易日起连续，中间不得跳过交易日。
- `breadth20` / `ew_nav` / `ew_ma60` / `target_exposure`：有限浮点。
- `ew_below_ma60`：布尔。
- `close`：当日 Tushare `000985.CSI` 收盘；缺失则为空字符串，该日 `benchmark_nav` 为 `null`，其它列仍可写入。
- 禁止 `NaN` 写入文件（用空字符串表示缺失收盘）。

测试注入临时目录，不写生产 `live_trading/data/`。

### 3.3 新日怎么算

生产配置：`alla_v2_top5d1f100_tb382_postclose_real_active`。宇宙与政策与仓位控制相同：`name_rule_re`、`universe_filter`、`ExposurePolicy(trend_window=60, breadth_window=20, breadth_threshold=0.4, recovery_closes=3, normal=1.0, defensive=0.382)`。`lookback_sessions=130`。

对每个待写入日期 `D`（`D` 为 Qlib 日线日历中、晚于已入库研究序列最后一日、且 `<= QLIB_LIVE_BUSINESS_DATE` 的交易日；已入库最后一日起初是 `2026-11-26`）：

1. Qlib 日历最后一日必须等于本批要写入的最后一日；否则该批拒绝，已成功的更早续更日保留。
2. 用 `load_market_frames` / `compute_market_signals` 取以 `D` 结尾的 130 个交易日窗口。窗口必须包含重叠日 `P`（已入库研究序列的最后一日）。
3. 令 `scale = stored.ew_nav[P] / window.ew_nav[P]`。两者须有限且分母不为 0，否则失败。
4. 新日 `ew_nav[D] = window.ew_nav[D] * scale`。
5. `ew_ma60[D]` = 已入库 `ew_nav` 末 59 日再加 `ew_nav[D]`，共 60 日的算术平均。不足 60 日则失败（金标准已有 1532 日，不会发生）。
6. `ew_below_ma60[D] = ew_nav[D] < ew_ma60[D]`。
7. `breadth20[D]` 直接取窗口 `compute_market_signals` 的 `breadth20[D]`，不缩放。
8. 将金标准最后 2 日的 `ew_below_ma60` 与 `breadth20` 与新日拼成序列，按 `decide_exposure` 同一规则得到 `target_exposure[D]`（近 3 日任一弱市则 0.382，否则 1.0）。弱市定义不变：`ew_below_ma60` 且 `breadth20 < 0.4`。
9. Tushare `pro.index_daily(ts_code=000985.CSI)` 取 `D` 的收盘。失败或缺失：`close` 留空，不拿 Qlib `SH000985`、相邻日或前值顶替。
10. macOS 禁止用 heredoc/stdin 跑会触发 Qlib 并行取数的代码。入口是仓库内文件脚本，解释器 `/opt/anaconda3/envs/qlib/bin/python`。

一次运行可连续补多个缺口日（例如补 11-27）。每个日期写入前做幂等检查。

### 3.4 幂等与拒绝覆盖

对日期 `D`：

- 续更文件没有 `D`：追加。
- 已有 `D` 且 `breadth20`、`ew_below_ma60`、`ew_nav`、`ew_ma60`、`target_exposure`、`close`（空与空视为相等）与本次计算结果一致：不改文件。
- 已有 `D` 但任一列不同：退出非零、不改已有行。人工确认后才能删该日再跑。

不得把金标准日期写进续更文件。

## 4. 调度

改 `live_trading/run_postclose_cron.sh`：仅当行情日更阶段退出码为 0 时增加 `research_extension` 阶段。日更失败则跳过，行为与现有 `report` 阶段相同。

该阶段失败把 postclose 总状态打成非零并写日志，但后面的 `report` 仍按现有规则执行；发布由 scheduler 在 postclose 之后继续，续更失败不单独阻止 publish 入口（与现有「阶段失败不阻断后续阶段」一致）。

不改 LaunchAgent plist、不改 20:00 触发器、不增加第二个定时任务。

实现后立即手工跑一次，把 2026-11-27 写入续更文件（当日 Qlib 日历应已停在 11-27）。

## 5. 平台读取

`quant_platform/exposure_research.py` 的 `load_research_series`：

1. 仍先按 SHA 加载金标准三份文件；金标准损坏仍 503，不读续更、不重算。
2. 续更文件缺失或空：返回金标准 1532 日，200。
3. 续更文件存在：校验列、日期（均 `> 2026-11-26`、升序、无重复）。损坏则 503，不返回半截拼接。
4. 按日期拼接。`benchmark_nav` 全程用金标准 `base_close`。`dates[0]` 仍是 `2020-08-03`，`benchmark_nav[0]` 仍是 `1.0`。`end` 为拼接后最后一日。
5. 响应字段集合不变。`source` 仍为 `research_gold_defense382`。
6. 可注入续更路径；默认 `live_trading/data/market_exposure_research_extension.csv`。
7. GET 仍忽略 `ledger`，不读 SQLite。

前端不改系列含义：研究对照 + 中证全指 + 阈值/均线。默认窗口仍是最后一日往前约两年。

## 6. 明确不做

- 不改金标准三份 CSV 和它们的 SHA。
- 不在平台请求里跑 Qlib / Tushare / `compute_market_signals`。
- 不用 Qlib `SH000985` 或指数均线当趋势条件。
- 不把实盘账本点或实盘中证全指画回图上。
- 不从 2020 起重算整条线来「刷新」金标准段。
- 不把续更写入 `market_exposure_decisions`。
- 不新建 LaunchAgent。

## 7. 测试与验收

Python：

- 金标准 SHA 与 1532 行仍通过；无续更时 API 仍 1532 日、最后一日 2026-11-26。
- 夹具续更含 2026-11-27 时 API 最后一日为 2026-11-27，`ew_nav` 与金标准 11-26 连续（缩放后重叠日相等），`benchmark_nav[0] == 1`。
- 续更日期与金标准重叠或乱序 → 503。
- 追加脚本：同一输入跑两次，第二次不改字节；改计算结果再跑则非零且文件不变。
- 缺 000985 收盘时该日 `close` 为空，其它指标仍写入。
- 不改 `live_trading` 金标准夹具哈希。

调度：postclose 在日更成功后调用续更入口；日更失败时测试或脚本断言不调用续更。

浏览器：硬刷新 `#exposure`，研究线与中证全指接到 2026-11-27（续更成功后）；卡片仍只来自 `/api/exposure/latest`。无页面脚本异常。

## 8. 回退

删除或移走 `live_trading/data/market_exposure_research_extension.csv`，图回到 2026-11-26。去掉 postclose 新阶段即停止日更。金标准文件保持可独立画图。
