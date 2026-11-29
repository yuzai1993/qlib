# Top5 趋势与广度仓位控制：开发验收与切换

2026-11-28 开发并在当晚完成 Windows 部署、周一未认领批次替换与 Mac 调度切换。依据 [冻结方案](../docs/superpowers/plans/2026-11-28-live-trend-breadth-exposure-control.md)。活动配置为 `alla_v2_top5d1f100_tb382_postclose_real_active`，默认 `enforce`，与旧配置共用策略 ID、账本和桥目录。旧 `alla_v2_top5d1f100_postclose_real_active` 仅作回退。

## 冻结行为

模型保持历史 v2 五种子，Top5/drop1/hold1/前100强卖不变。全A复权等权净值低于60日均线且合格池20日广度低于40%时防守；连续3个非弱市收盘恢复。T日信号用于T+1日收盘，正常100%、防守38.2%。新票每只 `cap/5`，保留老仓按原权重等比例缩放；容忍带0.05、最低调整金额3000元。

Mac冻结减仓股数和买入目标总权重。Windows在卖单终态后用实际持仓、可用现金和全部持仓的新鲜报价定量；每个尚未发送的买单再次校验现金、持仓数和仓位上限，已冻结请求不重编号码。新价型为 `CLOSE_AUCTION_TOPK_EXPOSURE_V1`，旧价型继续支持，文件桥拒绝新价型。

日历、交易日连续性、有限数、收盘覆盖率97%任一失败即拒绝发布。只有 enforce 模式且信号计算确已失败，才接受冻结档位的 `--exposure-override` 和非空 `--override-reason`；未知指标记空，不伪造正常市场信号。shadow 保持旧订单行为并拒绝人工覆盖。

决策以 `(strategy_id, signal_date)` 幂等保存，关键输入变化拒绝覆盖；发布前原子写审计JSON。预览只读账本、不写决策或批次。发布、导入、postclose保留原配置锁，并共享 `strategy_<strategy_id>.lock` 内核锁，嵌套流水线通过真实继承文件描述符验证持锁。

平台新增 `#exposure` 与 `/api/exposure/latest`、`/api/exposure/history?limit=60`，按所选账本只读展示。历史账本缺表显示空态；缺指标显示无记录。实际仓位优先使用可信券商快照，日期或来源不一致明确标记。成交金额上限在快照到齐后的日报中核对并记CRIT，不丢弃已经发生的真实成交；这避免回执先于快照时无法入账。

## 验证证据与尚未通过的门禁

- 金标准1532个信号日的决策与冻结研究逐日一致；130交易日短回看与全历史计算有独立单测。
- 新旧协议、减仓/加仓、失败关闭、审计、只读预览、共享锁、平台API/页面均有回归测试。最终Python快速集2264项通过（1项依赖真实数据的slow核验单独保留失败），前端138项通过；parity、shell语法与`git diff --check`通过。计数与源码指纹保存在 `live_trading/logs/exposure_control_20261128/validation.json`。
- 新实盘配置与配对配置检查通过。诊断账户为100万元，实盘配置的30万元原始账本资本另行核验；244607元仍是历史交接收益起点，不改变资金或历史收益。
- Chrome桌面行为验收完成：从预测页点击仓位页、刷新保持 `#exposure`、决策与只读API一致、无页面脚本异常。使用仓库外隔离fixture，没有写生产账本。证据为同目录 `browser-validation.json`、`exposure-page.png`。
- 最新真实只读预览采用2026-11-27信号，防守38.2%，广度18.4752%，净值/均线0.895466，收盘覆盖率99.9617%；生成4卖3买，其中2笔为减仓，新买每只目标7.64%。`latest-preview.json` 仅为开发预览，**没有发布，也不替换既有11-30旧协议批次**，不能充当11-30新数据的G6。
- 全期本地复算趋势和目标仓位均与1532日金标准完全一致，但2020-10-14广度差0.0010762278超过原0.001门槛。原fixture和阈值未改；历史合格池/行情版本差异见新诊断实验 `docs/loader-validation.json`。这项严格数据门禁仍未通过。
- G1冻结实盘规则三账户诊断尚未完成。首个账户因停牌持仓缺执行价中止，失败已登记。修复后的源码触发原harness输入指纹漂移，工具拒绝技术重试；原合同、失败与累计成本保留，不能把失败或旧overlay收益写成新规则验收。详见 `backtest/experiments/strategies/topk-dropout/tb382-live-rule-20261128/`。
- 独立审查还修复了失败卖出不得重算其它减仓单、因子变化不得放大冻结实股数量；这些修复有回归验证，尚未获得完整历史账户验收。

## 部署顺序

1. 完成G1诊断及严格数据核验处置。Windows按 [relay说明](qmt_strategy/README_TOPK_CLIPBOARD.md) 更新实际任务目录，核验运行版本 `2026-11-28-topk-exposure-v1`；用新旧价型fixture证明均可加载。磁盘源码存在不算部署成功。
2. 用户2026-11-28要求：11-30周一竞价即按新方案执行（信号日11-27）。G5通过后、11-30 14:50前（建议上午），用发布器的`--replace-unclaimed`把未认领的旧`20261130_..._001`换成新协议`_002`：先预检旧批未被认领（无回执、无processing/archive副本、同日无其它批次、未过14:50），记录替换审计，再在新批可见前把旧批移至`archive/superseded/`并在账本标记替换。同日桥内两批会被relay整批拒绝。Windows未就绪则不替换，周一按旧方案交易。
   - ⚠️周一替换前**不要**在Windows跑`auto --check`：relay一旦看到旧`_001`就会写入当日journal，之后换成`_002`会以“batch changed after journal creation”拒绝。替换前可经`ssh qlib-windows`确认当日journal`<state>\2026-11-30_alla_v2_top5d1f100_postclose_real.json`不存在。
   - 必须在11-30盘后数据更新前执行；否则Qlib日历超过信号日11-27，信号门禁会拒绝。使用`--reuse-predictions`，复用周五已落库的同一份预测分数。
3. 11-30 20:00前把LaunchAgent唯一活动配置改为新配置，旧配置取消调度。

```sh
set -a && . ~/.qlib_live_env && set +a
# 预览（只读，不写账本和桥）；正式执行去掉 --dry-run
/opt/anaconda3/envs/qlib/bin/python live_trading/scripts/run_publish_signals.py \
  --config alla_v2_top5d1f100_tb382_postclose_real_active \
  --trade-date 2026-11-30 --seq 2 --reuse-predictions --dry-run \
  --replace-unclaimed 20261130_alla_v2_top5d1f100_postclose_real_001 \
  --replace-reason "user 2026-11-28: Monday 11-30 trades on frozen tb382 exposure rule"
```

2026-11-28 23:37 只读预览（信号日 11-27，防守 38.2%，预检通过）：卖 688323 全部 2900、301123 全部 1200，减 603315 3700、002536 1100；买 603124、300819、688598，各目标 7.64%。

用户 2026-11-28 决定：历史广度差 0.0010762278 作为行情版本差异记录在案，不阻断上线（1532 日决策全部一致）；G1 冻结规则诊断不阻断周一上线，另开新实验补跑，补跑前不得引用任何第 5.3 节收益数字。
4. 12-01竞价后核对卖单终态、实际仓位、费用、零股及平台与账本一致性。取消5日影子不取消Windows验收或失败关闭。

```sh
/opt/anaconda3/envs/qlib/bin/python live_trading/scripts/check_backtest_parity.py \
  --config alla_v2_top5d1f100_tb382_postclose_real_active
# 先按运行说明加载本机环境，trade-date必须是最后完整signal_date的下一开市日。
/opt/anaconda3/envs/qlib/bin/python live_trading/scripts/run_publish_signals.py \
  --config alla_v2_top5d1f100_tb382_postclose_real_active \
  --trade-date YYYY-MM-DD --dry-run --audit-preview /private/tmp/top5-exposure-preview.json
```

## 2026-11-28 操作记录

1. Windows 任务 `QlibClipboardRelayTop5` 实际目录 `D:\qmt_bridge\strategy\bt_v5_clipboard_20261030`。备份 `clipboard_auto.py.bak.20261128T2353` 后写入 SHA `e2df3cc447b8ce67b33919676cfea9efc63e35464f870a7a41ae34ac619f2c9f`。任务 Python 导入版本 `2026-11-28-topk-exposure-v1`。离线 `load_batch` 同时通过旧 `CLOSE_AUCTION_TOPK_CASH_V1`（周五 `_001` 副本）和新 `CLOSE_AUCTION_TOPK_EXPOSURE_V1` fixture。当时无 python relay 进程、无 `2026-11-30_*.json` journal。SSH 不能做剪贴板 `auto --check`。
2. 23:57 用 `--replace-unclaimed` 把 `20261130_..._001`（5 笔旧协议）换成 `_002`（7 笔新协议）。inbox 仅剩 `_002`；`_001` 在 `archive/superseded/`；账本 `superseded_by=_002`；决策为防守 38.2%。订单与 23:37 只读预览一致。
3. 23:59 备份后 `bootout`/`bootstrap` 安装 `com.yuxianqi.qlib-live-scheduler`（`not running`，工作日 20:00）与 `com.yuxianqi.qlib-live-monitor`（`running`，8090 返回 200）。两者 `ProgramArguments` 均为 `alla_v2_top5d1f100_tb382_postclose_real_active`。包装脚本、crontab 示例与平台 CLI 默认值已同步。crontab 无第二份调度。周一 20:00 起 postclose→publish 走新 YAML。
4. 12-01 竞价后仍须核对卖单终态、实际仓位、费用、零股及平台与账本一致性。G1 诊断另开实验，补跑前不得引用第 5.3 节收益。

回退时停止调度、核对当天委托终态，再改回旧配置。保留新账本和全部执行journal，不清除去重状态；不人工补仓、不自动拉满，靠后续每日换股逐步恢复。
