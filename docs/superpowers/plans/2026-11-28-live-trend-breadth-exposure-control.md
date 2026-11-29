# 全A Top5 实盘「趋势＋广度」总仓位控制 开发方案

## 2026-11-28 开发执行记录

- [x] 任务1纯函数与金标准；任务2加载器、冻结实盘分配策略和正式runner。
- [x] 任务3/4/5/5b/6/7：实盘信号、审计、订单、relay、监控页、parity与同账本锁已实现；保留旧协议字节与只读旧账本兼容。
- [x] 真实账本只读开发预览；Chrome点击进入、刷新和API一致性验收。没有发布新批次或修改调度。
- [ ] 任务2严格慢测验收：1532日趋势及目标仓位完全一致；历史广度最大差0.0010762278超过0.001，原阈值和fixture未改。
- [ ] 任务2b/G1：a1因停牌缺价失败，已登记并生成失败报告；修复后源码与冻结harness指纹不同，正式工具拒绝续跑。需要保留原成本/失败证据的可审计合同修订后，才能完成三个账户；不将任何旧收益数字当作通过。
- [x] 任务8 Windows部署、11-30 `_001`→`_002` 替换、LaunchAgent 切到新配置（2026-11-28 23:57）。12-01 竞价后核对仍待执行。
- [ ] Git提交/推送：按本计划“用户未要求提交”的原约定，保留开发分支工作改动。

详细行为、验证证据、未通过门禁和操作顺序见 [开发验收与切换记录](../../../live_trading/TB382_EXPOSURE_CUTOVER.md)。下文为原冻结方案；其“提交”步骤不代表已执行Git提交。

> **给执行本方案的 agent：** 先读 `AGENTS.md`、`backtest/EXPERIMENT_STANDARD.md`、`live_trading/README.md`、`live_trading/BT_V5_CUTOVER.md`、`live_trading/qmt_strategy/README_TOPK_CLIPBOARD.md`。本方案按任务拆分，每个任务都能单独测试和评审。步骤用 `- [ ]` 跟踪。文中标 **⚠️坑** 的地方是已知最容易写错的点，动手前必须逐条看完第 3 节。

**目标：** 把研究确定的“趋势＋市场广度、恢复3天、正常100%／防守38.2%”总股票仓位规则，按第 5.3 节等槽位（新买入 `cap/N`，老持仓等比例缩放）接入当前生产的全A Top5 实盘。用户 2026-11-28 已确认：不用研究 overlay；`rebalance_band=0.05`、`min_trade_value=3000`；信号失败拒绝发布；同一账本新配置；2026-11-30（周一）20:00 直接 `enforce`（取消 5 日影子）；量化平台实盘监控新增「仓位信号」页；回退不人工补仓。

**不要把** `equal-slot-exposure-20261128` 的 29.71% 当年化预期：那次回测是「留下的票每天均分」且 `band=0` / `min_trade=0`。本方案实盘分配是第 5.3 节。

**架构：** 纯计算逻辑（市场信号、仓位决策、调仓分配）只写一份，放在 `qlib/contrib/strategy/market_exposure.py`，实盘发布器和配对回测共用。Mac 侧负责算信号、决定目标仓位、生成减仓卖单和带目标权重的买单。Windows relay 新增一个执行协议，用券商实时快照按目标权重定买入预算，并在执行端再兜底一次总仓位上限。

**技术栈：** Python 3.12（`/opt/anaconda3/envs/qlib/bin/python`）、pandas、Qlib 数据接口、SQLite 账本、Windows 剪贴板 relay（`clipboard_auto.py`）。

---

## 0. 全局约束（每个任务都隐含遵守）

- 研究结论 `metadata.json.analysis.review_status` 仍是 `draft`，不晋升研究 overlay。用户已批准按本方案第 5.3 节做实盘 `enforce`，切换窗口见第 4 节。门禁 G4（5 日影子）由用户取消；**G5 不可取消**：周一 20:00 发布前 Windows relay 必须已能加载新价型，否则当天整批拒单、不会交易。
- 生产根目录是 `/Users/yuxianqi/Project/qlib`。生产调度入口是 LaunchAgent `com.yuxianqi.qlib-live-scheduler`，工作日 20:00 运行。
- 模型、选股参数一律不改：历史 v2 五种子、`TopkDropoutStrategy(topk=5, n_drop=1, hold_thresh=1, force_sell_rank=100)`。只增加总仓位控制。
- 验证回测与后续配对回测的**交易费用对齐当前生产**，不是 s5 研究基线费率：`open_cost=9.54e-05`、`close_cost=0.0005954`、`min_cost=5`（来自 `alla_v2_top5d1f100_postclose_real_active`：佣金 8.54e-05 + 过户 1e-05，卖出另加印花税 0.0005）。所有对照账户必须同一套费用；禁止把旧费率 0.00021/0.00071 的 overlay 结果拿来和新费率账户混比。
- 冻结的规则参数（逐字来自 `backtest/experiments/strategies/topk-dropout/breadth-recovery3-exposure-20261127/supplements/defense382/configs/frozen-study.json`）：
  - 弱市 = 全A等权净值 **严格低于** 其60日均线，**且** 合格股票中收盘价 **严格高于** 自身20日均线的占比 **严格低于** 0.40。
  - 任一收盘出现弱市，下一交易日收盘降到防守仓位。连续 3 个收盘都不是弱市，下一交易日收盘恢复正常仓位。
  - 正常仓位 1.0，防守仓位 0.382。
- 禁止在 macOS 上用 heredoc 或 stdin 运行会触发 Qlib 并行取数的代码（见 `docs/developer/qlib-shell-multiprocessing.md`）。验证脚本要写成文件再运行。
- 一次性核验脚本放在仓库外的任务临时目录（例如 `/private/tmp/qlib-exposure-<日期>-XXXX/`），任务结束按 `AGENTS.md` 的“任务收尾”规则清理。只有正式运行工具和可复用测试进仓库。
- 新增脚本只能放进 `backtest/scripts/{prepare,train,evaluate,report,register,maintenance}` 六类目录之一，或 `live_trading/scripts/`。不新增平铺工具。
- 所有测试从仓库根目录运行：`/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading -q`（需要 Qlib 数据的测试加 `@pytest.mark.slow`）。

---

## 1. 背景：研究里到底验证了什么

研究档案：`backtest/diagnostics/20261125_market_exposure/REPORT.md`，正式实验：`topk-dropout/breadth-recovery3-exposure-20261127` 下的 `supplements/defense382`。

| 项目 | 研究口径 |
|---|---|
| 区间 | 2020-08-03 至 2026-11-26，共 1,532 个交易日 |
| 资金、费用 | 100 万元，`open_cost=0.00021`、`close_cost=0.00071`、`min_cost=5` |
| 结果（100%/38.2%） | 扣费复合年化 32.92%，夏普 1.327，最大回撤 19.29%，实际均仓 77.78% |
| 切换次数 | 全期 69 次 |
| 信号与执行时序 | 收盘信号，下一交易日收盘按 Qlib 日频收盘价成交 |

实盘的资金规模（2026-10-30 交接时约 24.46 万元）、费用（`open_cost=9.54e-05`、`close_cost=5.954e-04`）、执行方式（收盘集合竞价，Windows 按券商快照定量）都和研究不同。**研究数字不能直接当作实盘预期**，第 3.1 节说明还有一个更大的差异。

研究的源码保存在实验目录的 `docs/reproduction-sources.json` 中（`policy.py`、`account_adapter.py`）。信号序列的构造代码在 `h7-market-error-risk-20261127/docs/input-extension.json` 的 `source.text` 字段。本方案的口径以这些源码为准。

---

## 2. 现状：为什么不能只改一个参数

当前生产执行协议是 `post_sell_cash_v1`，订单价型为 `CLOSE_AUCTION_TOPK_CASH_V1`。它的规则（`live_trading/qmt_strategy/clipboard_auto.py` 的 `guarded_plan`）：

1. 先卖：卖单只来自 TopkDropout 的换出和跌出前100强卖，都是整仓卖出。
2. 卖单全部终态后，读取券商快照，`空位 = max_positions − 当前持仓数`。
3. 买入候选只取**未持有**的股票，最多填满空位。每只预算 = `券商可用现金 × cash_risk_degree / 候选数`。
4. 协议校验禁止同一批次里同一只股票既买又卖，且 BUY 的 `target_value` 必须为 0（见 `signal_schema.validate_batch` 和 `clipboard_auto.load_batch`）。

因此：

- **降仓做不到**：从100%降到38.2%需要部分卖出现有持仓。现在没有任何地方会生成“部分减仓”的卖单。
- **恢复做不到**：从38.2%回到100%需要给现有持仓加仓。现协议只给空位买新股，5只都持有时空位为0，现金会闲置，直到每天换出1只才慢慢回补，和研究的次日恢复完全不同。
- 把 `cash_risk_degree` 改成 0.382 只会让新买入的股票少买，已有持仓不动，**不是**总仓位控制。⚠️坑：这是最容易出现的“看起来实现了”的假实现，评审时要拒绝。

---

## 3. 易错点清单（动手前必读）

### 3.1 ⚠️ 最大的坑：研究适配器的权重分配不能照搬

研究的 `TotalCapTop5` 适配器每天这样定仓：先让基础 TopkDropout（`risk_degree=0.9`）按“卖后现金 × 0.9 / 新买入数”给新股票定额，再把**所有**持仓按同一比例缩放到 `目标仓位 × 净值`。

这会产生研究报告里没有写出的副作用。在防守期，现金很多，新买入的那只按大部分现金定额，缩放后它的权重远大于老持仓；老持仓被逐日缩到接近0。恢复满仓那天也一样。用 `supplements/defense382/data/accounts/*/concentration.csv` 核对的结果：

| 账户 | 单只股票超过净值40%的天数占比 | 最大一只占股票仓位过半的天数占比 |
|---|---:|---:|
| 100%/38.2% 动态 | 9.7% | 25.7% |
| 与之均仓匹配的固定仓位 | 0.8% | 1.0% |
| 固定 100% | 0.0% | 0.0% |

实例：2026-11-13 恢复满仓当天，SZ300774 占净值 72.3%。2026-11-17 防守期，新买入的 SH688359 占 31.4%，而另外四只合计只有 6.6%。

所以研究的 32.92%/19.29% 里混入了“集中押注最新一只股票”的效果。`equal-slot-exposure-20261128` 已用实盘费率验证「留下均分」相对 overlay 能去掉集中度，但用户选定的实盘规则是第 5.3 节（新票等槽、老仓等比、band=0.05、min_trade=3000），与那次回测不同。任务 2b 必须按**冻结的实盘分配**再跑一次诊断回测并登记，数字只作描述，不调参、不晋升。**禁止**把 overlay 或留下均分账户的年化当作第 5.3 节的实盘预期。

**也不要为了“对齐研究”把这个集中行为搬进实盘**：按研究适配器定仓，单票可能接近满仓，这是未经评审的风险。

### 3.2 信号计算的坑

| 编号 | 坑 | 正确做法 |
|---|---|---|
| S1 | 用未复权价算均线 | 广度和等权净值都用 Qlib 的 `$close`（复权价）。下单限价用的是 `$close/$factor`，两者正好相反，不要复用 `get_prev_close`。 |
| S2 | 两个池子混用 | 等权净值用**全部**匹配 `^(SH60\|SH68\|SZ00\|SZ30)` 的股票（含 ST、次新），不过滤。广度的分子、分母只用**合格池**（`universe_filter` 四重过滤后保留的股票）。 |
| S3 | 用指数代替等权净值 | 不能用 `SH000985`（中证全指）或任何指数的均线代替。必须用个股日收益的等权平均累乘。 |
| S4 | `pct_change` 默认前向填充 | 必须写 `close.pct_change(fill_method=None)`。否则停牌复牌日的收益会按停牌前价格计算，和研究不一致。 |
| S5 | 均线窗口内的缺失值 | 20日均线用 `close.rolling(20, min_periods=20).mean()`，按行计数，窗口内有缺失值即为 NaN，该股记为“不在均线上方”，但仍计入分母。60日均线同理，`min_periods=60`。 |
| S6 | 比较方向和等号 | `ew_nav < ew_ma60`、`breadth20 < 0.40`、`close > ma20` 全是严格不等号。 |
| S7 | **NaN 被当成“不是弱市”** | pandas 中 `NaN < 0.4` 返回 `False`，数据缺失时会静默得出“正常仓位100%”。决策前必须断言信号窗口内所有值都是有限数，否则失败关闭。 |
| S8 | `rolling(3, min_periods=1)` 掩盖历史不足 | 研究用 `min_periods=1` 是因为从全期开头算。实盘只取少量历史时，如果信号日之前不足3个有效交易日，`min_periods=1` 会少看几天。实盘必须要求恰好有连续3个有效收盘。 |
| S9 | 日历日与交易日混淆 | 回看长度按**交易日**取（用 `D.calendar`）。不要复用 `handler.inference_lookback_days: 150`，它是日历日，春节前后可能不够 60＋20＋3 个交易日。 |
| S10 | 数据不完整 | Tushare 日更部分失败时，`signal_date` 的收盘可能只覆盖一部分股票，广度会算错。增加覆盖率门禁：`signal_date` 有收盘价的股票数必须不少于前一交易日的 97%，并且 Qlib 日历最后一天必须等于 `signal_date`。 |
| S11 | 起点影响 | “净值低于均线”与净值的起点无关（两边同乘一个常数），所以实盘可以只取最近一段数据。但必须用测试证明短回看和全期计算的结果一致（任务 3 的回看无关性测试）。 |
| S12 | 阈值边界抖动 | 不同数据版本的广度最大差 0.0002（`input-extension.json` 的 `breadth_overlap_max_diff`）。全期有 22 天广度距 0.40 不到 0.005，40 天净值距均线不到 0.2%。这些天的判断可能因数据修订翻转。实盘每天记录距阈值的余量，余量过小时在日报中提示，但不改规则。 |
| S13 | 擅自“清洗” | 不要剔除新股首日之后的大涨、不要截尾、不要改成市值加权。任何“改进”都是新的研究，不属于本方案。 |

### 3.3 时序的坑

| 编号 | 坑 | 正确做法 |
|---|---|---|
| T1 | 差一天 | `signal_date`（T 日收盘）的决策用于 `trade_date`（T+1）收盘执行。研究的决策表以信号日为索引。测试必须断言：`trade_date` 用到的目标仓位 = 决策表在 `signal_date` 那一行的值。 |
| T2 | 用状态计数器 | 不要在数据库里存“已连续几天非弱市”的计数器。漏跑一天、重跑一天都会让计数器出错。每次都从行情历史无状态地重新计算，数据库只做审计记录。 |
| T3 | 首日即防守 | 截至 2026-11-26 收盘，市场处于防守档（广度约 7%）。若 11-30 发布时 `signal_date` 仍为防守档，12-01 竞价会把现有满仓减到约 38.2%。用户已接受该结果。 |
| T4 | `--reuse-predictions` 路径 | 该路径不会运行宇宙过滤。仓位信号必须独立计算，不能依赖 `filter_stats`。 |
| T5 | 业务日期 | 调度用 `QLIB_LIVE_BUSINESS_DATE` 固定业务日期。仓位信号的 `signal_date` 只能来自 `resolve_signal_calendar`，不能用系统时间。 |

### 3.4 下单与执行的坑

| 编号 | 坑 | 正确做法 |
|---|---|---|
| E1 | 减仓留下零股 | A 股卖出须为整百股（科创板 `688` 每笔至少 200 股），不足一手的余股只能一次性全部卖出。减仓数量向下取整到 100 股；减仓后剩余不足一手（科创板不足 200 股）时，改为整仓卖出。 |
| E2 | 小额调仓被最低佣金吃掉 | 账户约 24 万元，最低佣金 5 元。研究平均每天约 6 笔订单（大部分是小额缩放）。实盘必须有调仓容忍带和最小交易金额（第 4 节第 2 项）。 |
| E3 | 买入预算用账本现金 | Mac 账本现金不含冻结款和未同步的转账，`post_sell_cash_v1` 就是为此把定量放到 Windows。新协议中买入预算仍由 Windows 按券商快照计算，Mac 只给目标权重。 |
| E4 | 用 `market_value` 字段算持仓市值 | 盘中 QMT 的持仓市值字段可能不是最新价。Windows 端用 `股数 × 新鲜报价 last` 计算，报价必须通过现有 `quote_evidence` 的新鲜度检查。快照请求的 `symbols` 必须包含全部持仓，而不只是买入候选。 |
| E5 | 执行端不兜底 | Mac 侧的减仓按 T 日收盘价计算，T+1 价格变化后，股票仓位可能高于目标。Windows 端买入前必须再检查一次：`持仓市值 + 本次买入预算 ≤ exposure_cap × 总资产 − 费用缓冲`，超出时按比例缩小买单。 |
| E6 | 新字段破坏旧批次字节 | 发布幂等性依赖批次文件逐字节一致。`SignalOrder.to_json_line` 新增字段为 0 时必须从 JSON 中删去（与现有 `max_positions`、`cash_risk_degree` 的处理方式相同），用旧批次 fixture 测试字节不变。 |
| E7 | 只改了一端的校验 | 协议校验有四处：Mac `signal_schema.validate_order/validate_batch`、Mac `fill_importer`（导入时校验持久化订单）、Windows `clipboard_auto.load_batch`、文件桥 `qmt_signal_bridge.py`。新价型要在前三处同时支持，文件桥保持拒绝（当前不用文件桥）。 |
| E8 | relay 断点续跑不确定 | `validate_guarded_plan` 会用保存的快照重新计算一次计划，并要求和冻结计划**完全相等**。新的计划函数必须是确定性的：列表按固定键排序，不依赖字典遍历顺序或当前时间，浮点计算顺序固定。 |
| E9 | 部署顺序反了 | 旧 relay 遇到未知价型会拒绝整批（当天不交易）。必须先部署能同时处理新旧价型的 Windows relay，确认旧批次照常执行，再切 Mac 配置。 |
| E10 | 卖不掉的持仓 | 跌停、停牌导致减仓卖单未成交时，持仓仍占用仓位额度。执行端按卖后**实际**持仓计算剩余额度，不能按计划假设已卖出。 |
| E11 | 监控页把新价型的买单显示为 0 元 | `quant_platform/static/js/monitor.js` 只把旧价型识别为“执行时定额”。要同时识别新价型。用户还要求在实盘监控下新增独立「仓位信号」页（任务 5b），不能只改概览卡片。 |
| E12 | 两个配置共用一个账本绕过锁 | 锁文件按配置名命名（`.locks/<config>_postclose.lock`）。如果新旧两个配置指向同一个 `strategy_id` 和账本，两个配置的任务可能并发写同一账本。只能有一个配置被调度，并在发布器中按 `strategy_id` 再加一把锁。 |

### 3.5 回测与治理的坑

| 编号 | 坑 | 正确做法 |
|---|---|---|
| G1 | 拿研究数字当上线依据 | 留下均分对照已登记为 `equal-slot-exposure-20261128`，**不是**实盘预期。实盘数字只看任务 2b：第 5.3 节 + `band=0.05` + `min_trade=3000` + 实盘费率、100 万。不调参、不晋升。 |
| G2 | parity 门禁漏掉新参数 | `backtest_parity.py` 必须逐项比较仓位控制参数，缺一侧即失败。 |
| G3 | 研究的“下一交易日收盘成交”与实盘的“竞价前报价定量” | 配对回测中，减仓股数按前一交易日收盘价计算（模拟 Mac），买入按当日收盘价和卖后现金定量（模拟 Windows）。差异写入实验记录，不要声称完全等价。 |
| G4 | 用测试期调参 | 不搜索阈值、窗口或防守仓位。容忍带和最小交易金额在跑回测前由用户定死，回测后不按结果改。 |

---

## 4. 上线前确认事项（2026-11-28 用户已冻结）

执行 agent **不得改**下列值。写入任务 2b 的 `configs/frozen-study.json` 和实盘 YAML。

| 项 | 冻结值 | 用户原话/来源 |
|---|---|---|
| 1 分配 | 第 5.3 节：新买入 `cap/N`，老持仓等比例缩放；**禁止**研究 overlay；**禁止**把留下均分回测当实盘实现 | 「1. 5.3」 |
| 2 容忍带 / 最小成交 | `rebalance_band=0.05`，`min_trade_value=3000` | 「2. 按推荐来」 |
| 3 信号失败 | `on_signal_failure: block`：拒绝发布并告警；仅允许带 `--override-reason` 的 `--exposure-override` | 「3. 按建议来」 |
| 4 账本 | 沿用 `strategy_id=alla_v2_top5d1f100_postclose_real` 与现账本；新建 `alla_v2_top5d1f100_tb382_postclose_real_active.yaml`；旧 YAML 只作回退；**禁止**两配置同账本双调度 | 「4. 按建议来」 |
| 5 切换窗口 | 见下方时间表。取消 ≥5 日影子（门禁 G4 用户取消）。量化平台实盘监控新增独立「仓位信号」页（任务 5b） | 「5. 下周一开始实盘直接切换」+ 新 tab |
| 6 回退补仓 | 不人工一次性补仓；切回旧协议后靠每日换股慢慢回满 | 「6. 回退就不要人工补仓了，慢慢回满」 |
| 7 回测资金 | 100 万元（研究口径）；不搜 24 万实盘敏感性 | 此前已确认 |
| 8 费用 | `open_cost=9.54e-05`、`close_cost=0.0005954`、`min_cost=5` | 此前已确认 |

### 4.1 切换时间表（执行 agent 必须按此理解「周一切换」）

用户 2026-11-28 23:00 澄清：**周一 11-30 竞价成交的那批信号就要由新方案生成**（信号日 11-27 → 交易日 11-30）。周五 20:00 已用旧协议发布 `20261130_alla_v2_top5d1f100_postclose_real_001`（5 笔，仍在桥 `inbox/`），必须在周一 Windows 任务启动（14:54:54）前被替换。

| 时刻 | 做什么 | 成交日 |
|---|---|---|
| 周末～11-30 上午 | 代码合入；Windows relay 部署并核验运行版本 `2026-11-28-topk-exposure-v1` | — |
| 11-30 14:30 前 | 用新 YAML 对信号日 11-27 做只读预览给用户确认 → 把未被认领的 `_001` 移到 `archive/superseded/`，发布新协议 `_002`，账本 `supersede_batch(_001, _002)`。Qlib 日历仍须停在 11-27，否则信号门禁会拒绝（11-30 盘后数据更新前完成） | — |
| 11-30 周一竞价 | **第一笔按新协议成交**。信号日 11-27 为防守档（广度 18.5%），实盘会减到约 38.2%（T3，用户已接受） | 11-30 |
| 11-30 20:00 前 | LaunchAgent 切到新 YAML（唯一活动配置） | 11-30 信号 → 12-01 |

⚠️坑：
- relay 发现同一天桥里有两批会**整批拒绝**（`multiple batches for today`），所以旧 `_001` 必须移出 `inbox/`，不能只多发一批。
- 现成的 `override_main_signal.py --replace-source` 只能换成「单笔卖单」批次，不能用来发新方案整批；需要一个通用的「替换未认领批次」入口（同样的未认领检查、归档、`supersede_batch` 顺序），并补测试。
- 若 Windows relay 在周一 14:54 前未装好，新价型批次会被旧 relay **整批拒绝、当天不交易**（E9）。此时应保留旧 `_001`，周一按旧方案交易，晚上再切。不得用「跳过影子」当借口跳过 Windows 部署。

### 4.2 仍禁止擅自决定的事

- 改阈值、窗口、防守仓位、分配规则、band、min_trade。
- 把 overlay 或留下均分年化写进生产文档当预期。
- 影子与 enforce 双配置同账本并行。
- 回退时人工补仓或自动一次性拉满。

---

## 5. 设计

### 5.1 文件结构

| 文件 | 动作 | 职责 |
|---|---|---|
| `qlib/contrib/strategy/market_exposure.py` | 新建 | 纯函数：`ExposurePolicy`、`compute_market_signals`、`decide_exposure`、`decision_for_signal_date`、`plan_exposure_rebalance`。不导入 `qlib.data`，不读文件。 |
| `backtest/scripts/evaluate/market_exposure_signals.py` | 新建 | 从 Qlib 读复权收盘价和合格池，调用纯函数。实盘与回测共用。 |
| `qlib/contrib/strategy/signal_strategy.py` | 修改 | 新增 `ExposureControlledTopkStrategy(TopkDropoutStrategy)`，用于配对回测。 |
| `backtest/scripts/evaluate/run_exposure_parity_backtest.py` | 新建 | 配对回测入口：生成决策序列，运行回测，输出指标。 |
| `live_trading/modules/order_manager.py` | 修改 | 新策略下生成减仓卖单、加仓买单和新买单，并附目标权重。 |
| `live_trading/modules/order_planner.py` | 修改 | 新执行策略 `post_sell_exposure_v1` 映射到价型 `CLOSE_AUCTION_TOPK_EXPOSURE_V1`。 |
| `live_trading/modules/signal_schema.py` | 修改 | 新增 `exposure_cap`、`target_weight` 字段和校验。 |
| `live_trading/modules/live_config.py` | 修改 | 校验 `exposure_control` 段。 |
| `live_trading/modules/backtest_parity.py` | 修改 | 比较 `exposure_control` 参数。 |
| `live_trading/modules/fill_importer.py` | 修改 | 新列迁移、新价型导入校验、`market_exposure_decisions` 表。 |
| `live_trading/scripts/run_publish_signals.py` | 修改 | 计算并记录仓位决策，传入订单生成；`--exposure-override`。 |
| `live_trading/modules/pipeline_monitor.py` | 修改 | 日报显示档位、目标仓位与实际仓位，切换档位时告警。 |
| `quant_platform/static/index.html`、`quant_platform/static/js/platform.js`、`quant_platform/static/js/monitor.js`、`quant_platform/app.py`、`quant_platform/ledgers.py` | 修改 | 实盘监控新增「仓位信号」页；识别新价型。 |
| `live_trading/qmt_strategy/clipboard_auto.py` | 修改 | 新协议的加载、计划、断点校验。 |
| `live_trading/configs/alla_v2_top5d1f100_tb382_postclose_real_active.yaml` | 新建 | 新生产配置。用户取消影子期，默认 `mode: enforce`、`execution_policy: post_sell_exposure_v1`。 |
| `backtest/experiments/_shared/deployment-parity/alla_v2_top5d1f100_tb382_parity.yaml` | 新建 | 配对回测配置。 |
| `tests/live_trading/fixtures/market_exposure/` | 新建 | 金标准数据副本和 SHA 记录。 |
| `tests/live_trading/test_market_exposure.py` 等 | 新建 | 见各任务。 |

### 5.2 信号与决策（纯函数，参考实现）

```python
# qlib/contrib/strategy/market_exposure.py
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np
import pandas as pd


class MarketSignalError(ValueError):
    """Market exposure inputs are incomplete; callers must fail closed."""


@dataclass(frozen=True)
class ExposurePolicy:
    trend_window: int = 60
    breadth_window: int = 20
    breadth_threshold: float = 0.40
    recovery_closes: int = 3
    normal_exposure: float = 1.0
    defensive_exposure: float = 0.382

    def __post_init__(self):
        for name in ("trend_window", "breadth_window", "recovery_closes"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
                raise ValueError(f"{name} must be a positive integer")
        if not 0 < self.breadth_threshold < 1:
            raise ValueError("breadth_threshold must be in (0, 1)")
        if not 0 <= self.defensive_exposure < self.normal_exposure <= 1:
            raise ValueError("require 0 <= defensive < normal <= 1")


def compute_market_signals(
    close: pd.DataFrame, eligible: pd.DataFrame, policy: ExposurePolicy,
) -> pd.DataFrame:
    """close: adjusted $close, rows=sessions, columns=ALL name-rule instruments.
    eligible: bool, same sessions; columns outside close are ignored."""
    if not close.index.is_monotonic_increasing or not close.index.is_unique:
        raise MarketSignalError("close index must be sorted unique sessions")
    eligible = (
        eligible.reindex(index=close.index, columns=close.columns)
        .fillna(False).astype(bool)
    )
    ew_return = close.pct_change(fill_method=None).mean(axis=1)
    ew_nav = (1.0 + ew_return.fillna(0.0)).cumprod()
    ew_ma = ew_nav.rolling(policy.trend_window, min_periods=policy.trend_window).mean()
    ma = close.rolling(policy.breadth_window, min_periods=policy.breadth_window).mean()
    above = (close.gt(ma) & eligible).sum(axis=1)
    denominator = eligible.sum(axis=1)
    breadth = above / denominator.replace(0, np.nan)
    out = pd.DataFrame({
        "ew_return": ew_return,
        "ew_nav": ew_nav,
        "ew_ma60": ew_ma,
        "ew_below_ma60": ew_nav.lt(ew_ma),
        "breadth20": breadth,
        "above_count": above.astype(int),
        "eligible_count": denominator.astype(int),
    })
    out["valid"] = out["ew_ma60"].notna() & out["breadth20"].notna()
    return out


def decide_exposure(signals: pd.DataFrame, policy: ExposurePolicy) -> pd.DataFrame:
    """Full-history decisions, indexed by signal date (applies to the NEXT session)."""
    if not signals["valid"].all():
        bad = list(signals.index[~signals["valid"]][:5])
        raise MarketSignalError(f"invalid market signals on {bad}")
    raw_weak = signals["ew_below_ma60"].astype(bool) & signals["breadth20"].lt(
        policy.breadth_threshold
    )
    defensive = (
        raw_weak.astype(int)
        .rolling(policy.recovery_closes, min_periods=1).max().eq(1)
    )
    target = np.where(defensive, policy.defensive_exposure, policy.normal_exposure)
    return pd.DataFrame(
        {"raw_weak": raw_weak, "defensive": defensive, "target_exposure": target},
        index=signals.index,
    )


@dataclass(frozen=True)
class ExposureDecision:
    signal_date: str
    regime: str                      # "NORMAL" | "DEFENSIVE"
    target_exposure: float
    raw_weak_window: tuple[bool, ...]  # oldest -> signal_date
    breadth20: float
    ew_nav_to_ma60: float
    eligible_count: int
    breadth_margin: float            # breadth20 - threshold
    trend_margin: float              # ew_nav / ew_ma60 - 1


def decision_for_signal_date(
    signals: pd.DataFrame, signal_date: str, policy: ExposurePolicy,
) -> ExposureDecision:
    """Live entry: require exactly `recovery_closes` valid sessions ending at signal_date."""
    stamp = pd.Timestamp(signal_date)
    if signals.index[-1] != stamp:
        raise MarketSignalError(
            f"latest market signal {signals.index[-1].date()} != signal_date {signal_date}"
        )
    window = signals.iloc[-policy.recovery_closes:]
    if len(window) != policy.recovery_closes or not window["valid"].all():
        raise MarketSignalError("insufficient valid sessions for recovery window")
    for column in ("ew_nav", "ew_ma60", "breadth20"):
        if not np.isfinite(window[column].to_numpy(dtype=float)).all():
            raise MarketSignalError(f"non-finite {column} in decision window")
    decisions = decide_exposure(window, policy)
    last = signals.loc[stamp]
    defensive = bool(decisions["defensive"].iloc[-1])
    return ExposureDecision(
        signal_date=signal_date,
        regime="DEFENSIVE" if defensive else "NORMAL",
        target_exposure=float(decisions["target_exposure"].iloc[-1]),
        raw_weak_window=tuple(bool(x) for x in decisions["raw_weak"]),
        breadth20=float(last["breadth20"]),
        ew_nav_to_ma60=float(last["ew_nav"] / last["ew_ma60"]),
        eligible_count=int(last["eligible_count"]),
        breadth_margin=float(last["breadth20"] - policy.breadth_threshold),
        trend_margin=float(last["ew_nav"] / last["ew_ma60"] - 1.0),
    )
```

注意 `decision_for_signal_date` 只把最后 3 行交给 `decide_exposure`，`rolling(3, min_periods=1)` 在恰好 3 行时，最后一行看的就是完整的 3 天，不会因为历史不足而少看（坑 S8）。

### 5.3 调仓分配规则（用户已冻结：等槽新买 + 老仓等比）

**禁止**实现研究 overlay（全局 `ratio` 缩放计划单导致新票集中）。**禁止**实现 `equal-slot-exposure-20261128` 的「留下的票每天均分」。实盘只实现本节。`allocation_id` 固定为 `equal_slot_new_proportional_kept_v1`。

记号：`cap` = 目标总股票仓位；`N` = `max_positions`（5）；`NAV` = 计划净值；`K` = TopkDropout 换出后保留的老持仓；`B` = 新买入股票（不超过空位数）。

1. 每个新买入股票的目标权重 = `cap / N`（等槽位）。
2. 老持仓目标总权重 `W_target = max(0, cap − |B| × cap / N)`。
3. 老持仓当前总权重 `W_now = Σ 股数 × 价格 / NAV`。卖不出去的持仓（锁定）权重记为 `W_locked`。
4. 若 `|W_now − W_target| ≤ rebalance_band`，老持仓不动。
5. 否则缩放比例 `r = max(0, W_target − W_locked) / (W_now − W_locked)`，可调的老持仓都按 `r` 等比例缩放：
   - `r < 1` 时生成减仓卖单（坑 E1、E2 的取整规则）。
   - `r > 1` 时生成加仓买单，买单携带该股缩放后的**目标总权重**。
6. 新买单携带目标权重 `cap / N`。

这样设计的效果：

- 正常档（`cap=1.0`）日常换出 1 只时，老 4 只约占 80%，`W_target = 80%`，落在容忍带内不动，新股票拿到约 20%。行为与现在的生产版本基本一致。
- 转入防守：`W_target = 38.2% − 7.64% = 30.56%`，老持仓按同一比例减仓，保持相对权重（与研究的“等比例缩放”一致）。
- 恢复正常：老持仓按同一比例加仓。
- 单只股票的目标权重不超过 `cap / N` 再加上老持仓自然上涨带来的漂移，不会出现研究里新股票占70%的情况。

参考实现：

```python
@dataclass(frozen=True)
class Holding:
    instrument: str          # qlib code, e.g. "SH600000"
    shares: int
    price: float             # Mac: signal_date unadjusted close; backtest: prior-close
    sellable: bool = True


@dataclass(frozen=True)
class ExposurePlan:
    cap: float
    nav: float
    kept_weight: float
    kept_target_weight: float
    action: str                                   # "HOLD" | "TRIM" | "TOPUP"
    trims: dict = field(default_factory=dict)     # instrument -> shares to sell
    topup_weights: dict = field(default_factory=dict)  # instrument -> target total weight
    new_buy_weight: float = 0.0


def min_lot(instrument: str) -> int:
    return 200 if instrument.upper().startswith("SH688") else 100


def plan_exposure_rebalance(
    *, kept, new_buys, nav, cap, max_positions, band, min_trade_value,
) -> ExposurePlan:
    if not (math.isfinite(nav) and nav > 0):
        raise ValueError("nav must be positive")
    if not 0 < cap <= 1 or max_positions <= 0 or len(new_buys) > max_positions:
        raise ValueError("invalid cap/max_positions/new_buys")
    kept = sorted(kept, key=lambda h: h.instrument)
    slot = cap / max_positions
    values = {h.instrument: h.shares * h.price for h in kept}
    kept_weight = sum(values.values()) / nav
    locked_weight = sum(values[h.instrument] for h in kept if not h.sellable) / nav
    target = max(0.0, cap - slot * len(new_buys))
    base = dict(cap=cap, nav=nav, kept_weight=kept_weight,
                kept_target_weight=target, new_buy_weight=slot if new_buys else 0.0)
    adjustable = kept_weight - locked_weight
    if abs(kept_weight - target) <= band or adjustable <= 0:
        return ExposurePlan(action="HOLD", **base)
    ratio = max(0.0, target - locked_weight) / adjustable
    if ratio < 1:
        trims = {}
        for h in kept:
            if not h.sellable:
                continue
            sell = int(h.shares * (1 - ratio)) // 100 * 100
            if h.shares - sell < min_lot(h.instrument):
                sell = h.shares
            if sell <= 0 or (sell != h.shares and sell < min_lot(h.instrument)):
                continue
            if sell != h.shares and sell * h.price < min_trade_value:
                continue
            trims[h.instrument] = sell
        return ExposurePlan(action="TRIM", trims=trims, **base)
    topups = {
        h.instrument: values[h.instrument] / nav * ratio
        for h in kept
        if h.sellable and values[h.instrument] * (ratio - 1) >= min_trade_value
    }
    return ExposurePlan(action="TOPUP", topup_weights=topups, **base)
```

### 5.4 新执行协议 `CLOSE_AUCTION_TOPK_EXPOSURE_V1`

批次内每笔订单共享同一组合同字段：`price_type`、`max_positions`、`exposure_cap`。`cash_risk_degree` 必须为 0（新协议不用它）。

| 订单类型 | `side` | `reason` | `quantity` | `target_value` | `target_weight` | 约束 |
|---|---|---|---|---|---|---|
| 换出／强卖 | SELL | `topk_dropout` / `force_sell` | 整仓股数 | 0 | 0 | 不变 |
| 减仓 | SELL | `exposure_trim` | 整百股（或整仓） | 0 | 0 | 必须是持仓股 |
| 新买入 | BUY | `topk_dropout` | 0 | 0 | `cap/N` | 必须是未持有股票，受空位限制 |
| 加仓 | BUY | `exposure_topup` | 0 | 0 | 该股目标总权重 | 必须是持仓股；`0 < target_weight ≤ exposure_cap` |

同一批次仍禁止同一只股票既买又卖、或同方向重复出现。

Windows relay 买入阶段（卖单全部终态后）的计算：

```python
def exposure_plan(self, orders, observation, observed_at):
    snapshot = observation["snapshot"]
    held = guarded_snapshot(snapshot)
    contract = self.journal["batch"]["orders"][0]
    cap = contract["exposure_cap"]
    cash = finite(snapshot["account"]["available_cash"], "available cash")
    quotes = snapshot.get("quotes", {})
    positions = {p["stock_code"]: p for p in snapshot["positions"] if p["shares"]}
    held_value = {}
    for code in sorted(positions):
        evidence = quote_evidence(quotes.get(code), observed_at)
        if evidence["status"] != "FRESH":
            raise QuoteUnavailable("held quote not fresh: " + code)
        held_value[code] = positions[code]["shares"] * finite(quotes[code]["last"], "last", minimum=0.000001)
    total = cash + sum(held_value.values())
    slots = max(0, contract["max_positions"] - len(held))
    new = [o for o in orders if o["reason"] != "exposure_topup" and o["stock_code"] not in held][:slots]
    topup = [o for o in orders if o["reason"] == "exposure_topup" and o["stock_code"] in held]
    want = {}
    for o in sorted(new + topup, key=lambda o: o["client_order_id"]):
        current = held_value.get(o["stock_code"], 0.0)
        want[o["client_order_id"]] = max(0.0, o["target_weight"] * total - current)
    fee_buffer = 0.0006 * total + 2 * 5.0 * len(want)  # 与研究适配器同口径：费率×净值 + 2×笔数×最低佣金
    headroom = max(0.0, cap * total - sum(held_value.values()) - fee_buffer)
    spend = min(cash, headroom)
    requested = sum(want.values())
    scale = min(1.0, spend / requested) if requested > 0 else 0.0
    allocations = {cid: value * scale for cid, value in want.items()}
    # 之后对每笔订单沿用现有 prepare_orders(dict(order, target_value=allocation), local_snapshot, observed_at)
```

要点：

- 总资产用 `可用现金 + Σ 股数 × 新鲜报价` 计算（坑 E4），不用 QMT 的市值字段。
- `headroom` 是执行端的总仓位兜底（坑 E5）。
- 所有列表按 `client_order_id` 或代码排序（坑 E8）。
- 计划冻结、断点续跑、去重逻辑沿用 `guarded_plan` / `validate_guarded_plan` / `guarded_step` 的现有结构，只替换预算计算，不另起一套状态机。

---

## 6. 任务

### 任务 1：纯函数模块与金标准测试

**文件：**
- 新建：`qlib/contrib/strategy/market_exposure.py`（第 5.2、5.3 节代码）
- 新建：`tests/live_trading/fixtures/market_exposure/breadth_trend_20261126.csv`（复制自 `backtest/experiments/strategies/topk-dropout/h7-market-error-risk-20261127/data/breadth-trend.csv`，SHA-256 应为 `4b76391e9bbae4f8cac1adfdb7c0854efdc289205623968bcfc0a688be18ebcf`）
- 新建：`tests/live_trading/fixtures/market_exposure/decisions_defense382.csv`（解压 `.../supplements/defense382/data/decisions.csv.gz`，列为 `datetime,raw_weak,defensive,defense382`）
- 新建：`tests/live_trading/fixtures/market_exposure/SOURCES.json`（记录两份来源路径和 SHA）
- 新建：`tests/live_trading/test_market_exposure.py`

**接口：**
- 产出：`ExposurePolicy`、`MarketSignalError`、`compute_market_signals`、`decide_exposure`、`ExposureDecision`、`decision_for_signal_date`、`Holding`、`ExposurePlan`、`min_lot`、`plan_exposure_rebalance`。

- [x] **步骤 1：复制金标准数据并核对 SHA**（实验目录中的原文件未纳入 Git，必须复制成测试 fixture）

```bash
mkdir -p tests/live_trading/fixtures/market_exposure
cp backtest/experiments/strategies/topk-dropout/h7-market-error-risk-20261127/data/breadth-trend.csv \
   tests/live_trading/fixtures/market_exposure/breadth_trend_20261126.csv
gzip -dc backtest/experiments/strategies/topk-dropout/breadth-recovery3-exposure-20261127/supplements/defense382/data/decisions.csv.gz \
   > tests/live_trading/fixtures/market_exposure/decisions_defense382.csv
shasum -a 256 tests/live_trading/fixtures/market_exposure/*.csv
```

预期：`breadth_trend_20261126.csv` 的 SHA 为 `4b76391e9bbae4f8cac1adfdb7c0854efdc289205623968bcfc0a688be18ebcf`。不一致说明研究档案被改动过，停止并报告，不要继续。

- [x] **步骤 2：写失败的测试**

```python
# tests/live_trading/test_market_exposure.py
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from qlib.contrib.strategy.market_exposure import (
    ExposurePolicy, Holding, MarketSignalError, compute_market_signals,
    decide_exposure, decision_for_signal_date, plan_exposure_rebalance,
)

FIXTURES = Path(__file__).parent / "fixtures" / "market_exposure"
POLICY = ExposurePolicy()


def _golden_signals():
    s = pd.read_csv(FIXTURES / "breadth_trend_20261126.csv", index_col=0, parse_dates=True)
    s["eligible_count"] = -1  # 研究金标准没有保存分母，用占位值；实盘输出必须是真实计数
    s["valid"] = s["ew_ma60"].notna() & s["breadth20"].notna()
    return s


def test_decisions_match_research_defense382_exactly():
    expected = pd.read_csv(FIXTURES / "decisions_defense382.csv", index_col=0, parse_dates=True)
    got = decide_exposure(_golden_signals(), POLICY)
    assert len(got) == 1532
    assert got.index.equals(expected.index)
    assert got["raw_weak"].tolist() == expected["raw_weak"].tolist()
    assert got["defensive"].tolist() == expected["defensive"].tolist()
    np.testing.assert_allclose(got["target_exposure"], expected["defense382"], atol=0, rtol=0)


def test_live_window_equals_full_history_for_every_day():
    signals = _golden_signals()
    full = decide_exposure(signals, POLICY)
    for i in range(2, len(signals)):
        day = signals.index[i]
        decision = decision_for_signal_date(signals.iloc[: i + 1], str(day.date()), POLICY)
        assert decision.target_exposure == full["target_exposure"].iloc[i], day


def test_last_known_day_is_defensive():
    decision = decision_for_signal_date(_golden_signals(), "2026-11-26", POLICY)
    assert decision.regime == "DEFENSIVE" and decision.target_exposure == 0.382


def test_nan_breadth_fails_closed_instead_of_defaulting_to_normal():
    signals = _golden_signals().copy()
    signals.loc[signals.index[-1], "breadth20"] = np.nan
    signals["valid"] = signals["ew_ma60"].notna() & signals["breadth20"].notna()
    with pytest.raises(MarketSignalError):
        decision_for_signal_date(signals, str(signals.index[-1].date()), POLICY)


def test_short_history_fails_closed():
    signals = _golden_signals().iloc[:2]
    with pytest.raises(MarketSignalError):
        decision_for_signal_date(signals, str(signals.index[-1].date()), POLICY)


def test_stale_signal_date_fails_closed():
    with pytest.raises(MarketSignalError):
        decision_for_signal_date(_golden_signals(), "2026-11-27", POLICY)


def test_compute_signals_uses_strict_comparisons_and_no_ffill():
    dates = pd.bdate_range("2026-01-01", periods=65)
    close = pd.DataFrame({"SH600000": 10.0, "SZ000001": 10.0}, index=dates)
    close.iloc[30, 1] = np.nan  # suspension: return on resume must be NaN, not vs pre-suspension close
    close.iloc[31:, 1] = 20.0
    eligible = pd.DataFrame(True, index=dates, columns=close.columns)
    out = compute_market_signals(close, eligible, POLICY)
    assert out["ew_return"].iloc[31] == 0.0  # only SH600000 contributes (0%), SZ000001 NaN
    assert out["breadth20"].iloc[-1] == 0.0  # close == ma20 is NOT above (strict)
    assert bool(out["ew_below_ma60"].iloc[-1]) is False


def test_trim_floors_to_lot_and_clears_small_remainder():
    kept = [Holding("SH600000", 1000, 10.0), Holding("SH688001", 250, 10.0)]
    plan = plan_exposure_rebalance(kept=kept, new_buys=[], nav=12500.0, cap=0.382,
                                   max_positions=5, band=0.05, min_trade_value=0.0)
    assert plan.action == "TRIM"
    assert plan.trims["SH600000"] == 600          # 1000*(1-0.382) = 618 -> 600
    assert plan.trims["SH688001"] == 250          # 154 -> 100, remainder 150 < 200 -> full exit


def test_star_trim_below_min_lot_is_skipped():
    kept = [Holding("SH688001", 300, 10.0)]
    plan = plan_exposure_rebalance(kept=kept, new_buys=[], nav=3000.0, cap=0.382,
                                   max_positions=5, band=0.05, min_trade_value=0.0)
    assert plan.trims == {}                       # 185 -> 100 < 200 and remainder 200 is legal


def test_within_band_holds():
    kept = [Holding(f"SH60000{i}", 1000, 20.0) for i in range(4)]
    plan = plan_exposure_rebalance(kept=kept, new_buys=["SZ000001"], nav=100000.0, cap=1.0,
                                   max_positions=5, band=0.05, min_trade_value=3000.0)
    assert plan.action == "HOLD" and plan.new_buy_weight == pytest.approx(0.2)


def test_restore_tops_up_proportionally():
    kept = [Holding("SH600000", 1000, 10.0), Holding("SH600001", 500, 10.0)]
    plan = plan_exposure_rebalance(kept=kept, new_buys=[], nav=100000.0, cap=1.0,
                                   max_positions=5, band=0.05, min_trade_value=0.0)
    assert plan.action == "TOPUP"
    assert plan.topup_weights["SH600000"] == pytest.approx(2 * plan.topup_weights["SH600001"])
    assert sum(plan.topup_weights.values()) == pytest.approx(1.0)


def test_unsellable_holding_consumes_budget():
    kept = [Holding("SH600000", 5000, 10.0, sellable=False), Holding("SH600001", 5000, 10.0)]
    plan = plan_exposure_rebalance(kept=kept, new_buys=[], nav=100000.0, cap=0.382,
                                   max_positions=5, band=0.05, min_trade_value=0.0)
    assert "SH600000" not in plan.trims
    assert plan.trims["SH600001"] == 5000  # locked 50% already exceeds 38.2% target
```

- [x] **步骤 3：运行测试，确认失败**

运行：`/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading/test_market_exposure.py -q`
预期：`ModuleNotFoundError: qlib.contrib.strategy.market_exposure`。

- [x] **步骤 4：按第 5.2、5.3 节写实现**，然后运行同一命令，预期全部通过。如果 `test_decisions_match_research_defense382_exactly` 失败，先查第 3.2 节 S6、S8，**不要修改 fixture**。

- [ ] **步骤 5：提交**（用户未要求提交，暂不 git commit）

```bash
git add qlib/contrib/strategy/market_exposure.py tests/live_trading/test_market_exposure.py tests/live_trading/fixtures/market_exposure
git commit -m "feat: add trend-breadth market exposure policy (pure functions)"
```

### 任务 2：留下均分对照回测（已完成）+ 加载器/策略骨架（仍要做）

留下均分 vs overlay 对照已关闭（`equal-slot-exposure-20261128`）。本任务剩余工作是给任务 2b 和实盘共用的加载器、`ExposureControlledTopkStrategy`（**必须实现第 5.3 节，不是留下均分**）。正式实验规范仍适用。任务 2b 才是门禁 G1。

**文件：**
- 新建：`backtest/scripts/evaluate/market_exposure_signals.py`
- 修改：`qlib/contrib/strategy/signal_strategy.py`（新增 `ExposureControlledTopkStrategy`）
- 新建：`backtest/scripts/evaluate/run_exposure_parity_backtest.py`
- 新建：`backtest/experiments/_shared/deployment-parity/alla_v2_top5d1f100_tb382_parity.yaml`
- 新建：`tests/live_trading/test_market_exposure_loader.py`（`@pytest.mark.slow`）
- 新建：`tests/test_exposure_controlled_strategy.py`
- 实验档案：`backtest/experiments/strategies/topk-dropout/tb382-live-rule-<YYYYMMDD>/`

**接口：**
- 消费：任务 1 全部纯函数。
- 产出：
  - `load_market_frames(start: str, end: str, *, name_rule_re: str, universe_spec: dict, project_root: Path) -> tuple[pd.DataFrame, pd.DataFrame]`，返回 `(close_adjusted, eligible_bool)`。
  - `build_market_signals(start, end, *, policy, name_rule_re, universe_spec, project_root) -> pd.DataFrame`（`compute_market_signals` 的输出）。
  - `ExposureControlledTopkStrategy(*, exposure_caps: pd.Series, max_positions: int, rebalance_band: float, min_trade_value: float, **topk_kwargs)`。

- [ ] **步骤 1：写数据加载器。** 关键实现（来自研究源码 `input-extension.json` 的 `source.text`）：

```python
# backtest/scripts/evaluate/market_exposure_signals.py
import re
import pandas as pd
from qlib.data import D
from backtest.scripts.evaluate.universe_filter import build_keep_mask, parse_universe_filter
from qlib.contrib.strategy.market_exposure import compute_market_signals


def _spans(name_rule_re):
    pattern = re.compile(name_rule_re)
    return {
        code: periods
        for code, periods in D.list_instruments(D.instruments("all"), as_list=False).items()
        if pattern.match(code)
    }


def load_market_frames(start, end, *, name_rule_re, universe_spec, project_root):
    spans = _spans(name_rule_re)
    close = D.features(spans, ["$close"], start_time=start, end_time=end)["$close"]
    close = close.unstack("instrument").sort_index()
    sessions = close.index
    rows = [
        (day, code)
        for code, periods in sorted(spans.items())
        for a, b in periods
        for day in sessions[(sessions >= pd.Timestamp(a)) & (sessions <= pd.Timestamp(b))]
    ]
    index = pd.MultiIndex.from_tuples(rows, names=["datetime", "instrument"]).sort_values()
    spec = parse_universe_filter(universe_spec, project_root=project_root)
    eligible = build_keep_mask(index, spec).unstack("instrument").fillna(False).astype(bool)
    return close, eligible
```

⚠️坑：`$close` 是复权价，这里**不能**除以 `$factor`（S1）。合格池的行索引必须覆盖每只股票在上市区间内的每个交易日，包括停牌日，这与模型特征表的行一致，`build_keep_mask` 会用近60日交易天数剔除停牌股。

- [ ] **步骤 2：写慢速核对测试**，在完整区间重算并与金标准比较：

```python
# tests/live_trading/test_market_exposure_loader.py
import pytest

pytestmark = pytest.mark.slow

def test_loader_reproduces_research_signals(qlib_cn_data):
    # qlib_cn_data: fixture that runs qlib.init on ~/.qlib/qlib_data/cn_data (skip if absent)
    ...
```

验收标准（写成断言）：
- 2020-08-03 至 2026-11-26 的 `ew_below_ma60` 与金标准**逐日完全一致**。
- `breadth20` 最大绝对差 ≤ 0.001。
- 用重算信号得出的 `target_exposure` 与 `decisions_defense382.csv` 完全一致。若有不一致，只允许出现在金标准中广度距 0.40 不到 0.001 的日期，并在测试中逐日列出；其它不一致即失败。
- 注意：这个测试依赖本机行情数据版本。行情更新后差异可能变化，测试失败时先比对数据版本，再判断是否为代码问题。

运行：`/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading/test_market_exposure_loader.py -q -m slow`

- [ ] **步骤 3：写 `ExposureControlledTopkStrategy`**。在 `generate_trade_decision` 中：
  1. 用与 `TopkDropoutStrategy` 相同的选股和卖出规则得到换出卖单与新买入名单（复用 `select_topk_dropout`、`_sellable_holdings`、`cap_buy_to_free_slots`，不要复制粘贴一份新逻辑）。
  2. `cap = exposure_caps` 在**前一交易日**的值（`self.trade_calendar.get_step_time(trade_step, shift=1)` 的日期），首个交易日用 `normal_exposure`。断言取到的日期严格早于交易日（T1）。
  3. 老持仓价格用前一交易日收盘价（模拟 Mac），调用 `plan_exposure_rebalance` 得到减仓股数（G3）。卖不出去的标记 `sellable=False`。
  4. 先执行全部卖单，再用卖后现金和当日成交价，按第 5.4 节的 `exposure_plan` 逻辑定买入股数，包括 `headroom` 兜底。
  5. 记录每日审计：`cap`、`nav`、`kept_weight`、`action`、减仓与加仓笔数。

单元测试 `tests/test_exposure_controlled_strategy.py` 至少覆盖：cap 取前一交易日值、防守日生成减仓、恢复日生成加仓、`headroom` 兜底生效、卖不出的持仓占用额度。

- [ ] **步骤 4：写配对回测配置** `alla_v2_top5d1f100_tb382_parity.yaml`：在现有 `alla_v2_top5d1f100_parity.yaml` 基础上，`parity.execution_policy: post_sell_exposure_v1`，`parity.signal_price_type: CLOSE_AUCTION_TOPK_EXPOSURE_V1`，新增与实盘配置相同的 `exposure_control` 段（第 6 节任务 8 给出完整值）。本轮验证账户 `backtest.account: 1000000`，费用对齐当前生产 `open_cost=9.54e-05`、`close_cost=0.0005954`、`min_cost=5`。禁止沿用 s5 研究费率 `0.00021/0.00071`，也禁止复用旧费率 overlay 账户。

- [x] **步骤 5–6（已完成，留下均分对照）：** 实验 `equal-slot-exposure-20261128` 已用实盘费率、100 万、`band=0`、`min_trade=0`、留下均分 vs overlay 登记关闭。结论仅用于否决 overlay。**不得**把 29.71% 当年化预期，也不得把该适配器当实盘代码。

### 任务 2b：按冻结的第 5.3 节做诊断回测（不调参）

与任务 1 的纯函数、任务 6 的代码可并行；但生产文档和平台文案只能引用本任务数字。

- [ ] **步骤 1：冻结** `allocation_id=equal_slot_new_proportional_kept_v1`、`rebalance_band=0.05`、`min_trade_value=3000`、资金 100 万、实盘费率、区间 2020-08-03 至最新完整交易日。账户：动态 5.3、实际均仓匹配的固定仓位（最多修正一次）、固定 100%（同一分配器）。**不要**再跑 overlay。
- [ ] **步骤 2：实现** `plan_exposure_rebalance` 的回测策略包装（与实盘同一函数）。`band` 比较的是老持仓总权重与 `W_target`，不是每天把留下的票摊平。
- [ ] **步骤 3：登记** 新实验 ID（勿覆盖 `equal-slot-exposure-20261128`）。报告含年化/夏普/回撤/均仓/单票最大权重/日均订单/费用占比，并与留下均分 29.71% 并列注明「规则不同」。`review_status` 保持 `draft`。
- [ ] **步骤 4：** 一次性脚本放任务临时目录，结束后删除。不晋升。用户未要求等 2b 数字才写任务 3–8 代码；但 **G1 在 2b 登记前不算过**，dry-run 说明里不得引用 overlay 年化。

### 任务 3：实盘信号计算与审计记录

代码仍须支持 `shadow`（测试与回退用）。生产 YAML 默认 `enforce`（用户取消 5 日影子）。

**文件：**
- 修改：`live_trading/modules/live_config.py`（解析与校验 `exposure_control`）
- 修改：`live_trading/modules/fill_importer.py`（新表 `market_exposure_decisions`）
- 新建：`live_trading/modules/market_exposure_live.py`
- 修改：`live_trading/scripts/run_publish_signals.py`
- 测试：`tests/live_trading/test_market_exposure_live.py`、`tests/live_trading/test_live_config.py`、`tests/live_trading/test_run_publish_signals.py`

**接口：**
- 消费：`build_market_signals`、`decision_for_signal_date`。
- 产出：
  - `compute_live_exposure_decision(config: dict, signal_date: str, project_root: Path) -> ExposureDecision`
  - `LiveRecorder.save_exposure_decision(decision: ExposureDecision, *, trade_date: str, mode: str, policy_id: str, data_calendar_last: str) -> None`
  - `LiveRecorder.get_exposure_decision(signal_date: str) -> dict | None`

- [ ] **步骤 1：配置校验测试。** `exposure_control` 段字段全部必填（含 `allocation_id`，只能是 `equal_slot_new_proportional_kept_v1`），类型和取值范围严格校验；`mode` 只能是 `shadow` 或 `enforce`；`execution_policy=post_sell_exposure_v1` 时必须 `mode=enforce`；`mode=shadow` 时执行策略必须仍是 `post_sell_cash_v1`；`strategy.risk_degree` 必须等于 `normal_exposure`。
- [ ] **步骤 2：`compute_live_exposure_decision`。**
  - 用 `D.calendar(end_time=signal_date)` 取最后 `lookback_sessions`（默认 130）个交易日作为起点，不用日历日（S9）。
  - 覆盖率门禁（S10）：Qlib 日历最后一天必须等于 `signal_date`；`signal_date` 有收盘价的股票数 ≥ 前一交易日的 97%。
  - 一致性检查：`decision.eligible_count` 与当天发布器的 `filter_stats["n_keep"]` 比较，不一致时记 WARN 并写入审计（用户确认过的失败策略见第 4 节第 3 项）。
- [ ] **步骤 3：`market_exposure_decisions` 表。** 主键 `(strategy_id, signal_date)`；字段：`trade_date`、`mode`、`policy_id`、`regime`、`target_exposure`、`raw_weak_window`（JSON）、`breadth20`、`ew_nav_to_ma60`、`eligible_count`、`breadth_margin`、`trend_margin`、`data_calendar_last`、`computed_at`。同一 `signal_date` 重算时，如果关键字段不同，**拒绝覆盖**并报错（数据被修订时必须人工确认），相同则幂等。迁移沿用 `fill_importer.py` 现有的 `ALTER TABLE ... ADD COLUMN` 写法。
- [ ] **步骤 4：接入发布器。** 在得到 `signal_date` 和分数之后、生成订单之前计算决策。`--dry-run` / `--audit-preview` 不写库（与现有约定一致），但要把决策打印出来并写进预览 JSON。`--reuse-predictions` 路径也必须计算决策（T4）。影子模式下订单生成完全不变。
- [ ] **步骤 5：审计 JSON。** 每次非预览发布在 `live_trading/logs/<strategy_id>/exposure/<signal_date>.json` 原子写入决策、策略参数、数据日历、覆盖率统计。
- [ ] **步骤 6：测试。** 用伪造的 `build_market_signals` 返回值测试：正常档、防守档、NaN 失败关闭、日历落后失败关闭、覆盖率不足失败关闭、重算冲突拒绝覆盖、dry-run 不写库。运行 `/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading -q`，全部通过后提交。

### 任务 4：订单生成（Mac）

**文件：**
- 修改：`live_trading/modules/order_manager.py`
- 修改：`live_trading/modules/order_planner.py`
- 修改：`live_trading/modules/signal_schema.py`
- 测试：`tests/live_trading/test_order_manager.py`、`test_order_planner.py`、`test_signal_schema.py`、新建 `test_exposure_orders.py`

**接口：**
- 消费：`plan_exposure_rebalance`、`ExposureDecision`。
- 产出：
  - `OrderManager.generate_orders(..., exposure_cap: float | None = None)`：`exposure_cap=None` 时行为与现在完全相同。
  - 意图字典新增键：SELL 减仓 `{"instrument","direction":"SELL","target_shares","reason":"exposure_trim","shares_are_final":True}`；BUY `{"instrument","direction":"BUY","target_value":0.0,"target_weight": float,"reason":"topk_dropout"|"exposure_topup"}`。
  - `SignalOrder` 新字段 `exposure_cap: float = 0.0`、`target_weight: float = 0.0`。
  - 常量 `EXPOSURE_TOPK_PRICE_TYPE = "CLOSE_AUCTION_TOPK_EXPOSURE_V1"`。

- [ ] **步骤 1：字节稳定测试先行（E6）。** 用现有 `post_sell_cash_v1` 和 `CLOSE_AUCTION_LIMIT` 批次各生成一份订单行，断言新增字段后 `to_json_line()` 的输出字节与修改前完全一致（把修改前的输出作为字符串常量写进测试）。
- [ ] **步骤 2：`to_json_line` 在 `exposure_cap == 0 and target_weight == 0` 时删除这两个键。**
- [ ] **步骤 3：校验规则**（`validate_order` / `validate_batch`），逐条写测试：
  - 新价型要求 `max_positions > 0`、`0 < exposure_cap ≤ 1`、`cash_risk_degree == 0`；旧价型要求 `exposure_cap == 0 and target_weight == 0`。
  - 新价型 BUY：`quantity == 0`、`target_value == 0`、`0 < target_weight ≤ exposure_cap`、`reason in {"topk_dropout","exposure_topup"}`。
  - 新价型 SELL：`target_weight == 0`、`reason in {"topk_dropout","force_sell","exposure_trim"}`。
  - 全批合同字段一致；禁止同股票既买又卖或重复。
- [ ] **步骤 4：`OrderManager` 生成订单。** 顺序：TopkDropout 换出卖单 → 计算 `kept`（换出后的老持仓，价格用 `prev_close`，即 `signal_date` 未复权收盘）→ `plan_exposure_rebalance(nav=total_value, cap=exposure_cap, ...)` → 减仓卖单、加仓买单 → 新买单（`target_weight = plan.new_buy_weight`）。`hold_thresh` 未满足的老持仓视为 `sellable=False`。⚠️坑：`prev_close` 缺价的持仓不能当成 0 元（会把老持仓权重算低、触发错误加仓），缺价直接报错。
- [ ] **步骤 5：`OrderPlanner`。** `execution_policy == "post_sell_exposure_v1"` 时使用新价型，携带 `max_positions`、`exposure_cap`，BUY 携带 `target_weight`。减仓卖单的股数已是最终值，不再取整。
- [ ] **步骤 6：场景测试**（`test_exposure_orders.py`），每个场景断言完整的订单列表：满仓转防守（4 只减仓＋1 卖 1 买）、防守期日常换股（只换 1 只，老持仓不动）、恢复满仓（加仓＋可能的新买）、容忍带内不动、持仓数超过 5 只时不买、`prev_close` 缺价报错。运行全部 live 测试后提交。

### 任务 5：账本导入与监控（Mac）

**文件：**
- 修改：`live_trading/modules/fill_importer.py`
- 修改：`live_trading/modules/pipeline_monitor.py`
- 修改：`quant_platform/ledgers.py`、`quant_platform/static/js/monitor.js`
- 测试：`tests/live_trading/test_fill_importer.py`、`test_pipeline_monitor.py`、`tests/quant_platform/test_ledgers.py`、`tests/quant_platform/test_monitor_ledgers.cjs`

- [ ] **步骤 1：`signal_orders` 表新增列** `exposure_cap REAL NOT NULL DEFAULT 0`、`target_weight REAL NOT NULL DEFAULT 0`，迁移幂等；`record_publish_plan` 与读取路径同步。
- [ ] **步骤 2：导入校验**（`fill_importer.py` 约第 1659 行附近）。新价型 BUY 校验持久化的合同字段；成交额不再与 `target_value` 比较（为 0），改为校验 `成交额 ≤ target_weight × 当日快照总资产 × 1.02 + 一手金额`，超出记 CRIT。
- [ ] **步骤 3：日报与告警。** 日报新增一节：信号日档位、目标仓位、广度及距阈值余量、净值/均线比、执行后实际股票仓位（快照市值 / 总资产）。告警规则：
  - 档位切换（NORMAL↔DEFENSIVE）：INFO 通知。
  - 执行后实际仓位高于目标 10 个百分点以上：WARN（多为减仓未成交）。
  - 恢复正常档后次日实际仓位低于 85%：WARN（多为加仓未成交或现金不足一手）。
  - `|breadth_margin| < 0.005` 或 `|trend_margin| < 0.002`：日报提示“临界”。
- [ ] **步骤 4：监控页价型。** `monitor.js` 把新价型也识别为执行时定额，显示 `target_weight` 百分比。概览可有一行档位摘要，**完整展示走任务 5b**。
- [ ] **步骤 5：测试并提交。**

### 任务 5b：量化平台「仓位信号」页（用户 2026-11-28 新增）

用户要求：实盘监控增加独立 tab，展示仓位信号以及依赖的指标。不要塞进「预测信号」。

**文件：**
- 修改：`quant_platform/static/index.html`（`#monitor-nav` 在「预测信号」后增加「仓位信号」，`data-page="exposure"`）
- 修改：`quant_platform/static/js/platform.js`（合法 page 列表、`isMonitor`、标题 `仓位信号`）
- 修改：`quant_platform/static/js/monitor.js`（`monitorPages`、`pages.exposure`、渲染）
- 修改：`quant_platform/app.py`（只读 API 白名单）
- 修改：`quant_platform/ledgers.py`（读 `market_exposure_decisions`，无表则空列表）
- 测试：`tests/quant_platform/` 现有 monitor / ledgers 测试扩展；必要时新增 `test_exposure_page.cjs`

**只读 API（建议）：**
- `GET /api/exposure/latest`：当前策略最近一条决策 + 依赖指标。
- `GET /api/exposure/history?limit=60`：按 `signal_date` 倒序。

页面必须展示（缺字段显示「无记录」，禁止捏造）：

| 区块 | 字段 |
|---|---|
| 决策 | `signal_date`、`trade_date`、`mode`（shadow/enforce/override）、`regime`、`target_exposure`、`allocation_id`、`policy_id` |
| 窗口 | `raw_weak_window`（3 格，旧→新） |
| 趋势 | `ew_nav`、`ew_ma60`、`ew_nav_to_ma60`、`trend_margin` |
| 广度 | `breadth20`、`above_count`、`eligible_count`、`breadth_margin`、阈值 0.40 |
| 数据 | `data_calendar_last`、覆盖率（若审计 JSON 有） |
| 执行对照 | 最近批次实际股票仓位 vs 目标（来自快照；对不齐则注明） |
| 历史 | 最近约 60 个信号日表格，档位切换行高亮 |

⚠️坑：
- `quant_platform` 只读账本，不计算信号、不加载交易密钥、不调用 Qlib 重算。
- 无决策表时页面空态，不能 500。
- 哈希路由 `#exposure` 与现有 `#predictions` 并列；刷新不丢页。
- 浏览器验证：桌面宽度点进该 tab，确认最新决策与账本 JSON 一致（用户规则：改 UI 必须验证行为，不是只截一张图）。

- [ ] **步骤 1：** 路由与空态测试先红。
- [ ] **步骤 2：** API + 渲染。
- [ ] **步骤 3：** 用 fixture 决策行断言页面文案含档位、广度、均线余量。
- [ ] **步骤 4：** 提交（可与任务 5 同 PR）。

### 任务 6：Windows relay 新协议

**文件：**
- 修改：`live_trading/qmt_strategy/clipboard_auto.py`
- 测试：`tests/live_trading/test_clipboard_guarded_auto.py`、新建 `tests/live_trading/test_clipboard_exposure_auto.py`
- 文档：`live_trading/qmt_strategy/README_TOPK_CLIPBOARD.md`

- [ ] **步骤 1：`load_batch`** 接受新价型：合同字段一致性、`cash_risk_degree == 0`、`0 < exposure_cap ≤ 1`、BUY `target_weight` 范围、`reason` 白名单。旧价型逻辑完全不变。
- [ ] **步骤 2：`guarded()` 与 `guarded_step`** 对两个价型都走卖后再买的流程（卖单 14:55:00 起，买单 14:57:05 起，14:59:00 截止），不改时间窗。
- [ ] **步骤 3：新增 `exposure_plan`**（第 5.4 节代码），在 `guarded_step` 中按价型选择 `guarded_plan` 或 `exposure_plan`；`guarded_observation` 的 `symbols` 传入“买单股票 ∪ 当前全部持仓”（E4）。
- [ ] **步骤 4：`validate_guarded_plan`** 对新价型调用 `exposure_plan` 重算并要求与冻结计划完全相等（E8）。买入时的持仓数检查改为：新买入股票数 + 卖后持仓数 ≤ `max_positions`；加仓股票必须仍在持仓中，否则 SKIPPED。
- [ ] **步骤 5：`RELAY_SOURCE_VERSION`** 改为带日期的新版本号，例如 `2026-12-XX-topk-exposure-v1`（以实际日期为准）。
- [ ] **步骤 6：测试**（使用现有测试中的假 exchange 写法）：
  - 旧价型批次的全部现有测试不改动且通过。
  - 防守切换：卖单终态后不买（新买权重之外无额度时）。
  - 恢复：加仓预算 = `target_weight × 总资产 − 现持仓市值`，现金不足时按比例缩小。
  - `headroom` 兜底：持仓因上涨已超过 `cap`，买单全部缩为 0。
  - 持仓报价不新鲜：失败关闭，不买。
  - 断点续跑：保存后重新加载，冻结计划相等；篡改快照后拒绝。
  - 减仓卖单数量超过可卖数量：SKIPPED（沿用现有 `prepare_orders`）。
- [ ] **步骤 7：文件桥** `qmt_signal_bridge.py` 加一个测试，断言新价型被拒绝（E7）。提交。

### 任务 7：parity 门禁与配置

**文件：**
- 修改：`live_trading/modules/backtest_parity.py`
- 修改：`live_trading/modules/live_config.py`
- 新建：`live_trading/configs/alla_v2_top5d1f100_tb382_postclose_real_active.yaml`
- 测试：`tests/live_trading/test_backtest_parity.py`、`test_live_config.py`

- [ ] **步骤 1：`execution_policy` 白名单** 增加 `post_sell_exposure_v1`，沿用 `post_sell_cash_v1` 的全部约束（TopkDropout、收盘竞价、`max_positions == topk`、`initial_buy_count is None`、`only_tradable is False`、`forbid_all_trade_at_limit is False`），并要求 `exposure_control.mode == "enforce"`。
- [ ] **步骤 2：parity 比较** 新增 `exposure_control.*` 全部键（`policy_id`、`name_rule_re`、`trend_window`、`breadth_window`、`breadth_threshold`、`recovery_closes`、`normal_exposure`、`defensive_exposure`、`rebalance_band`、`min_trade_value`），一侧缺失即失败（G2）。`name_rule_re` 还必须等于 `handler.filter_pipe[0].name_rule_re`。
- [ ] **步骤 3：新配置文件**。复制 `alla_v2_top5d1f100_postclose_real_active.yaml`，保持 `strategy_id`、`db_path`、`bridge_root` 不变。用户取消影子期，生产文件直接 enforce：

```yaml
strategy:
  class: TopkDropoutStrategy
  topk: 5
  n_drop: 1
  hold_thresh: 1
  initial_buy_count: null
  force_sell_rank: 100
  risk_degree: 1.0
  only_tradable: false
  forbid_all_trade_at_limit: false
  execution_policy: post_sell_exposure_v1
  max_positions: 5
exposure_control:
  mode: enforce
  policy_id: trend_breadth_r3_100_382_v1
  allocation_id: equal_slot_new_proportional_kept_v1
  name_rule_re: ^(SH60|SH68|SZ00|SZ30)
  trend_window: 60
  breadth_window: 20
  breadth_threshold: 0.40
  recovery_closes: 3
  normal_exposure: 1.0
  defensive_exposure: 0.382
  rebalance_band: 0.05
  min_trade_value: 3000.0
  lookback_sessions: 130
  on_signal_failure: block
parity:
  backtest_config: backtest/experiments/_shared/deployment-parity/alla_v2_top5d1f100_tb382_parity.yaml
```

parity YAML 的 `execution_policy` / `exposure_control` 必须与实盘逐键相同。单测仍覆盖 `mode: shadow` + `post_sell_cash_v1` 组合（回退路径）。

- [ ] **步骤 4：同账本单一调度锁（E12）。** 发布器、postclose、导入在持有现有配置锁的同时，再获取 `.locks/strategy_<strategy_id>.lock`；获取失败即退出。写测试模拟两个配置并发。
- [ ] **步骤 5：`--exposure-override`**（第 4 节第 3 项）。仅在 `on_signal_failure: block` 导致发布失败后由操作者使用；必须同时给 `--override-reason`；取值只能是 `normal_exposure` 或 `defensive_exposure`；写入 `market_exposure_decisions`（`mode=override`）和审计 JSON。测试覆盖缺少原因时拒绝。
- [ ] **步骤 6：运行全部测试**：

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading tests/quant_platform -q
/opt/anaconda3/envs/qlib/bin/python live_trading/scripts/check_backtest_parity.py --config alla_v2_top5d1f100_tb382_postclose_real_active
```

预期：测试全部通过（已知需要旧 v4 训练产物的导出测试按 `BT_V5_CUTOVER.md` 的说明单独排除），parity 检查通过。提交。

### 任务 8：上线（2026-11-30 20:00 enforce；无 5 日影子）

用户已批准跳过阶段 A。执行 agent 仍须完成 B→C→D→E。周一白天把 dry-run 订单发给用户看一眼（G6），不要等用户再发明新规则。

- [ ] **阶段 A：取消。** 不跑 5 日影子，不把新 YAML 以 `mode: shadow` 接入 LaunchAgent。
- [x] **阶段 B：部署 Windows relay（硬前置，E9）。** 2026-11-28 23:53 写入任务目录，版本 `2026-11-28-topk-exposure-v1`；新旧价型 `load_batch` 均通过。
- [x] **阶段 C：** 用户冻结周一竞价即走新方案。23:57 用 `--replace-unclaimed` 把 `_001` 换成 `_002`；23:59 LaunchAgent 切到 `alla_v2_top5d1f100_tb382_postclose_real_active`。
- [ ] **阶段 D：12-01 竞价后核对**：减仓是否终态、实际仓位 vs 目标、费用、零股、平台「仓位信号」是否与账本一致。异常按回退处理。
- [x] **阶段 E：文档。** `AGENTS.md`、`live_trading/README.md`、`TB382_EXPOSURE_CUTOVER.md`、`README_TOPK_CLIPBOARD.md` 已更新。研究 `review_status` 仍 `draft`。Git 提交仍未执行。

**回退（用户已冻结：不人工补仓）：** 停止 LaunchAgent → 当天委托终态 → LaunchAgent 改回 `alla_v2_top5d1f100_postclose_real_active` → 下一批次旧协议。旧协议**不会**给剩余老仓加仓；防守档 38.2% 只能靠每日换股把现金买进新票，仓位慢慢回满。**禁止**人工一次性补仓，**禁止**自动拉满。不得删 relay 状态文件或用旧库覆盖新成交。

---

## 7. 门禁汇总

| 门禁 | 通过条件 | 谁确认 |
|---|---|---|
| G0 | 第 4 节已冻结（2026-11-28） | 用户 ✓ |
| G1 | 任务 2b 已登记（第 5.3 节 + band 0.05 + min_trade 3000 + 实盘费率）；不得引用 overlay/留下均分年化为实盘预期 | 评审 agent；描述性数字不阻塞编码 |
| G2 | 任务 1 金标准：决策与研究逐日一致 | 评审 agent |
| G3 | 全部 live、quant_platform 测试通过（含「仓位信号」页）；parity 检查通过 | 评审 agent |
| G4 | **用户取消**（原 5 日影子） | — |
| G5 | 新 relay 已部署并核验运行版本；旧价型与新价型都能加载（2026-11-28 23:53） | 操作者 ✓ |
| G6 | 信号日 11-27 的新方案预览订单经用户确认后，已替换 `_001` 为 `_002`（23:57） | 用户 ✓ |

---

## 8. 评审 checklist（每个 PR 都要过）

- [ ] 没有用 `$close/$factor` 计算信号；没有用指数代替等权净值。
- [ ] 所有比较都是严格不等号；NaN 不会默认成“正常档”。
- [ ] 决策用的是 `signal_date` 那一行，作用于 `trade_date`；没有状态计数器。
- [ ] 回看长度按交易日；有日历与覆盖率门禁。
- [ ] 减仓股数整百、不留不足一手的余股；小于 `min_trade_value` 的调整被跳过。
- [ ] 新字段为 0 时 JSON 字节与旧版完全相同。
- [ ] 四处协议校验同步修改；文件桥拒绝新价型。
- [ ] relay 计划函数确定性；断点续跑测试通过。
- [ ] 执行端有 `headroom` 总仓位兜底；持仓市值用新鲜报价计算。
- [ ] parity 比较覆盖全部 `exposure_control` 键。
- [ ] 同一 `strategy_id` 不会被两个配置同时调度。
- [ ] 实盘监控有独立「仓位信号」页，展示决策与依赖指标，只读账本。
- [ ] 回退路径不包含人工/自动补仓。
- [ ] 一次性脚本不在仓库内；`git status`、`git diff --check` 干净。
