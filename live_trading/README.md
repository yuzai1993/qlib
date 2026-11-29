# 全A Top5 生产实盘

2026-11-28 23:57 已把 Mac 生产调度切到 `alla_v2_top5d1f100_tb382_postclose_real_active`（与 Top5 共用策略 ID 和账本，100%/38.2% 动态仓位，等槽新买+老仓等比）。周一 11-30 竞价批次已换成新协议 `_002`。旧 `alla_v2_top5d1f100_postclose_real_active` 仅作回退，不得双调度。Windows relay 运行版本须为 `2026-11-28-topk-exposure-v1`。验收与操作见 [仓位控制验收与切换](TB382_EXPOSURE_CUTOVER.md)。量化平台「仓位信号」页只读账本。

2026-10-30已切换Mac生产调度到 `alla_v2_top5d1f100_postclose_real_active`：历史v2五种子模型、Topk5/drop1/hold1/跌出前100强卖、risk=1.0。实际策略ID为 `alla_v2_top5d1f100_postclose_real`，独立账本为 `live_trading/data/alla_v2_top5d1f100_postclose_real.db`，共享根为 `/Volumes/qmt_bridge`。交接现金244607元、空仓，原30万元资本与旧账本历史保留。

现网复用 `com.yuxianqi.qlib-live-scheduler`，工作日20:00运行原有 postclose→publish→evening 流程，含回执导入、行情更新、日报及Server酱告警。安装不会立即运行。首次定时触发为10月30日20:00，生成下一开市日11月2日的信号；已经发布的1030新版002批次不重复生成。

监控在 `http://127.0.0.1:8090`，右上角“账本”默认选择“全A Top5 · 新版”，可切换旧阶梯和CSI1000历史账本；全部账本查询只读。新账本没有首份盘后快照时仍显示现金和待执行计划，净值待首次日报生成。Windows继续使用[新版剪贴板QMT与relay](qmt_strategy/README_TOPK_CLIPBOARD.md)。

股票名称缓存在各自账本的 `stock_names` 表。新建账本后首次手工发布前，应加载 `~/.qlib_live_env`，运行 `/opt/anaconda3/envs/qlib/bin/python live_trading/scripts/refresh_stock_names.py --config alla_v2_top5d1f100_postclose_real_active`；日常盘后流水线已有名称刷新步骤。10月30日已补齐新账本5919条名称，执行计划的5只股票均已在页面核验，其他18张表的数据未改变。

Top5买单的“按可用现金分配”表示：卖单全部终态后，由Windows读取券商快照，一次冻结每只预算为“券商可用现金 × risk / 实际候选数”，再按报价、手续费和整手计算股数；不会在每笔成交后重新平分余额。Mac账本用于展示和核算，未必包含执行时的冻结款、转账及未同步成交。此次空仓、5只候选、risk=1，若券商现金仍为244607元，每只预算为48921.40元；该数值是当前条件下的预算，最终以执行时快照为准。

当前人工命令均使用显式操作配置：

```bash
launchctl print gui/$(id -u)/com.yuxianqi.qlib-live-scheduler
bash live_trading/run_import_cron.sh alla_v2_top5d1f100_tb382_postclose_real_active
bash live_trading/run_monitor_cron.sh report alla_v2_top5d1f100_tb382_postclose_real_active
# 仅在查明阶段缺失、确认没有并发任务后人工恢复：
bash live_trading/run_scheduler_cron.sh alla_v2_top5d1f100_tb382_postclose_real_active
```

部署与验证记录：`live_trading/logs/exposure_control_20261128/`、`live_trading/logs/bt_v5_services_enabled_20261030.json`。调度日志为 `live_trading/logs/alla_v2_top5d1f100_tb382_postclose_real_active_scheduler.{stdout,stderr}.log`。详细交接见 [仓位控制验收与切换](TB382_EXPOSURE_CUTOVER.md) 与 [BT v5切换记录](BT_V5_CUTOVER.md)。

当前 Top5 的 parity 配置在 `backtest/experiments/_shared/deployment-parity/alla_v2_top5d1f100_parity.yaml`。2026-10-31 整理后，保留的 parity 配置统一归入 `backtest/experiments/`，`backtest/configs/` 不再维护 parity；旧阶梯 K1 对照档位于 `backtest/experiments/_shared/deployment-parity/alla_v4_ladder_k1h5_parity.yaml`；CSI300、阶梯 K3 与两套 CSI1000 的对应 parity 已删除，相关 live 配置和账本仅作历史查阅，不能直接恢复发布。

## 旧阶梯运行说明（历史留档，当前生产以上文为准）

此前活动系统是 `alla_v4_ladder_k1h5_postclose_real`。模型是 v4 五种子 RankIC ES
日截面 z-score 等权，执行是收盘集合竞价 `prType=11`：竞价前提交，买单按最后成交价
上浮 0.2%，卖单按下浮 0.2%，再夹到当日涨跌停。策略曾用 **top1 × horizon=5、
仓位 100%、期初 30 万** 观察，并预留 100 万的
`alla_v4_ladder_k3h5_postclose_real`，这是当时的切换计划。K3 现仅保留历史配置/账本供只读查阅，已删除对应 parity 并移除 live YAML 的 parity 映射，不能直接恢复发布；恢复前须重建并验证配对。历史研究基线 BT v4 的 k3×h5 配置保持不变。

**执行开关是 QMT 策略的启停，不是 `LIVE_OK_` / `PR49_LIVE_OK_`。**
Mac 只发布信号；Windows 上策略在跑、inbox 有 LIVE 批次，到点就会下单。不要为日常交易建 marker。
发布 wrapper 会主动 unset `LIVE_TRADING_CONFIRM`。

生产根是 `/Users/yuxianqi/Project/qlib`，不是 `qlib_exp` worktree。真实资金账号只通过本机
`QMT_REAL_ACCOUNT_ID` 与 QMT UI 绑定，不写入 Git。

## 固定契约

| 项目 | 值 |
|---|---|
| 历史 K1 配置 | `live_trading/configs/alla_v4_ladder_k1h5_postclose_real.yaml` |
| 对照配置 | `backtest/experiments/_shared/deployment-parity/alla_v4_ladder_k1h5_parity.yaml` |
| 股票池 / benchmark | 全A 四重过滤 / `SH000985` |
| 账户口径 | 账本期初 300,000 元、价值调整 0；真实账号只在 QMT 本地绑定 |
| 策略 | `CohortLadderStrategy` topk=1 horizon=5 risk_degree=1.0 |
| 模型 | v4 五种子日截面 z-score 等权 |
| 账本 | `live_trading/data/alla_v4_ladder_k1h5_postclose_real.db` |
| 账户 | QMT 策略源码里的 `ACCOUNT_ID`；启停策略即开关 |
| 执行 | 收盘集合竞价 `prType=11`，14:57:05 提交 / 15:00:05 撤单 / 15:00:30 终态 / 17:00 再拍账户快照；限价=竞价前最后成交价买卖各偏 0.2% |
| 授权 | 无 marker。QMT 启停即开关 |
| 历史 K3 配置 | `alla_v4_ladder_k3h5_postclose_real`（原切换计划：100 万、top3×h5、risk 0.90；现仅供只读查阅，恢复前须重建并验证配对） |

这不是旧 CSI1000 的「欠仓到 30 只再卖」。每天买当日第 1 名开一层，持满 5 个交易日到期卖；
同一只可以多层叠加。每日买入预算是 `总资产 × 1.0 / 5`，再和现金取小。买单只带
`target_value`、计划股数为 0；QMT 用竞价前最后成交价算整手，买单按该价上浮 0.2% 预留现金。
同名到期卖与当日买在 bridge 提交时刻净额化。

## 账本现金与费用

- 现金由账本按成交、费用、出入金及公司行为维护；不使用券商快照现金覆盖或校正。
  22:00 之前的券商现金不准；即使是 22:00 之后的快照，也不自动替换账本现金。
  快照仍保留作持仓核对，活动配置的 `monitor.broker_reconcile.cash_check` 保持 `false`。
- 按本账户约定，过户费仅沪市买卖双向收取，深市不收；佣金和卖出印花税规则不变。
- 人工现金校正必须有明确金额和原因，记入 `cash_flows` 的 `CORRECTION`，保留审计记录。

## 未调度的配置

| 配置 | 状态 |
|---|---|
| `alla_v4_ladder_k3h5_postclose_real` | 仅留历史配置/账本供只读查阅；2026-10-31 已删除对应 parity 配置并移除 live YAML 的 parity 映射，不能直接恢复发布 |
| `csi1000_b6m_b2s_postclose` / `csi1000_b6m_b2s_postclose_real` | 已停用，仅留历史账本/配置信息；2026-10-31 已删除对应 parity 配置，缺少 parity 时发布门禁会报错，不能直接恢复发布。没有 `PAUSED` 行时 CLI `--get` 会显示默认 ACTIVE，这不是停机证明 |
| `csi300_topk10_live` | 更早的 B1 正式盘，仅留历史配置/账本供只读查阅；2026-10-31 已删除对应 parity 配置并移除 live YAML 的 parity 映射，不能直接恢复发布 |

CSI1000 一手 SELL / 快照 / marker 验收原文已迁到
[CSI1000 一手 SELL 验收](qmt_strategy/CSI1000_OPERATOR_SELL_RUNBOOK.md)，
不要把它当成现网日常命令。探针清单见
[PR49_PROBE_CHECKLIST.md](qmt_strategy/PR49_PROBE_CHECKLIST.md)。

## 文件与数据流

```text
T 日 20:00 Mac  postclose（导入 → postmarket → Tushare 日更 → 股票名 → 成功才日报）
             → 发布下一开市日 protocol-v2 批次 → evening 完整性检查
                                  │
                                  ▼
T+1 日 Windows QMT  14:57:05 提交 → prType=11 last±0.2% → 15:00:30 终态 / 17:00 再拍账户快照
```

现网工作日 20:00 启动，行情完整性检查通过后才发布。发布只装信号日前 150 个日历日的特征表
（滚动窗由 Qlib 自动向前取）。旧 cron 示例中的 22:30 不是现网时间。

BUY 计划只携带 `target_value`。只有查询到真实委托号才记录 `ACCEPTED`。持久日志在
`D:\qmt_bridge\logs`。

## 本地只读检查

```bash
/opt/anaconda3/envs/qlib/bin/python \
  live_trading/scripts/check_backtest_parity.py \
  --config alla_v4_ladder_k1h5_postclose_real

openssl dgst -sha256 live_trading/models/v4_rankices/s42/trained_model
openssl dgst -sha256 live_trading/models/v4_rankices/s1000/trained_model
openssl dgst -sha256 live_trading/models/v4_rankices/s2000/trained_model
openssl dgst -sha256 live_trading/models/v4_rankices/s3000/trained_model
openssl dgst -sha256 live_trading/models/v4_rankices/s4000/trained_model

/opt/anaconda3/envs/qlib/bin/python \
  live_trading/scripts/run_publish_signals.py \
  --config alla_v4_ladder_k1h5_postclose_real \
  --trade-date YYYY-MM-DD --dry-run
```

正式发布默认拒绝 stale signal，并在写共享目录前通过五种子 SHA 和 Live/Backtest parity 门禁。
`st_daily.csv` 缺失或 `max_date` 落后于 `signal_date` 时发布失败，须先成功跑完日更。

## 外部环境

密钥与账户放在 `~/.qlib_live_env`，不要提交：

```bash
export TUSHARE_TOKEN='...'
export LIVE_CONFIG_ID='alla_v4_ladder_k1h5_postclose_real'
```

发布器不读账号环境变量，批次头也不再带 `mode` / `account_environment` / `account_id`。
QMT 用策略源码里的 `ACCOUNT_ID` 下单。`QMT_REAL_ACCOUNT_ID` 只给探针/快照工具用。

Windows 安装与生产渲染见 [QMT 部署说明](qmt_strategy/README_QMT.md)。仓库里的
`qmt_signal_bridge.py` 是保守模板（集合竞价、一手上限、不抵销）。生产形态由
`live_trading/scripts/render_qmt_runtime.py` 渲出：收盘集合竞价、开启阶梯抵销、
`MAX_ORDER_QUANTITY=0`。不要直接拿仓库模板当生产脚本。

Mac 的 `live.bridge_root` 必须指向已挂载的共享目录。调度/导入/发布会先跑
`live_trading/scripts/ensure_bridge_mount.sh`，复用当前用户可访问的已有 SMB 挂载；
断开时通过系统 NetFS 服务自动重连。默认 `/Volumes/qmt_bridge` 由系统创建，
不要求普通用户执行 `sudo` 或在 `/Volumes` 下自行建目录。可在 `~/.qlib_live_env`
覆盖 `QLIB_BRIDGE_SMB_URL`（默认 `//qmtshare@192.168.0.110/qmt_bridge`，也接受 `smb://`）。

自动连接使用 `NoUI`，需要当前登录用户已有可用的 SMB 凭据（例如首次在 Finder
连接时保存到钥匙串）；不会弹出登录框等待输入。调度必须加载到 `gui/<uid>` 用户会话：
cron 的独立认证会话可能被钥匙串 ACL 拒绝（`NetFS status 80 / EAUTH`），即使同一用户
在终端中连接正常。不要通过放宽钥匙串权限或把密码写入脚本解决。连接最多等 45 秒，随后复核
配置路径确为挂载点且 `inbox` 可写；不能把本地同名目录误当成已连接的共享盘。
网络/认证失败会打印无凭据的错误并阻止后续调度。已有挂载失效时只尝试普通卸载，
忙碌则停止，不强制卸载。自定义的 `QLIB_BRIDGE_ROOT` 必须与 `live.bridge_root`
一致，且指向共享卷的挂载根目录。
`/Volumes` 下的一级挂载目录名须与 SMB 共享名一致；若要另取目录名，使用当前
用户可创建的目录。名称不匹配会在连接前拒绝，避免挂到非预期目录。

```bash
test -d /Volumes/qmt_bridge/inbox
test -w /Volumes/qmt_bridge/inbox
```

## 调度

[用户 LaunchAgent](launchd/com.yuxianqi.qlib-live-scheduler.plist) 是 macOS 现网调度模板：

- 在已登录用户的 `gui/<uid>` 会话中，每个工作日 **20:00** 启动一次；
- Python 调度器再按交易所日历检查业务日期：休市日不运行导入、预测和发布，记录 `calendar.json` 的 `SKIPPED_CLOSED_DAY`；日历查询失败则报错停止，不能猜测是否开市；
- `RunAtLoad=false`、`KeepAlive=false`，安装、登录或任务失败时不额外启动流水线；运行期间用 `caffeinate -i` 防止空闲睡眠；
- launchd 会在睡眠后补交定时事件，入口 `run_scheduler_launchd.sh` 只允许工作日 20:00–23:59 启动；跨日唤醒会跳过并记录日志，需按缺失业务日期人工恢复；
- 入口固定 `QLIB_LIVE_BUSINESS_DATE`，挂载或流水线跨午夜时，阶段回执、行情截止日、日报日期和下一开市日计算仍使用入口的业务日期；不要在 `~/.qlib_live_env` 固定设置该变量；
- 先串行运行回执导入、`postmarket`、Tushare 行情更新和股票名称缓存刷新；仅在行情更新成功后运行 `report`；
- Tushare 日更（`run_update_to_bin.sh`）在复权巡检之后会增量刷新 ST 日频名单
  `scripts/data_collector/tushare/st_daily.csv`；发布脚本按 `signal_date` 做四重宇宙过滤，
  命中 ST / 退市整理期则剔除。缓存缺失或落后于 `signal_date` 时发布失败；
- postclose 完成后立即发布下一开市日，发布完成后立即运行 `evening` 完整性检查；
- 三个阶段之间没有额外定时或等待。

调度器把每日阶段回执原子写到
`live_trading/.scheduler/<config>/<YYYY-MM-DD>/<stage>.json`。每次调用都按
postclose → publish → evening 的固定顺序补齐尚无回执的阶段；无论成功还是失败，每阶段每天都只自动尝试一次。某阶段失败会让整条流水线最终返回非零，但不会阻止后续阶段执行，失败后按告警人工恢复，不会盲目重试。

分层推进以 `QLIB_LIVE_BUSINESS_DATE` 为截止日，手工导入可用 `run_import_fills.py --date YYYY-MM-DD` 指定。上海时间 15:00 前最多结算到前一天，不能提前结算当天。按交易日历顺序补齐尚未结算的开市日；不再读取最新计划批次的未来日期。未到业务日、回执缺失或仍为非终态时不推进，也不写入“零成交”空层。真正的开市日无计划时仍记空层；已过时的重复导入不再次推进。历史版本若已写入未来空层，须先备份、按实际回执重建分层，不能简单修改日期。

两项依赖权威收盘价的对账只能放在 `report`，因为 `postmarket` 跑在行情更新之前：
`NETTING_CLOSE_MISMATCH`（bridge 定量用价是否等于权威收盘价）与 `FILL_RATIO_*`
（买入侧加权成交率与回退触发：连续 3 日 < 80%，或任一日 < 50%）。行情更新失败会连带跳过
`report`，这两项当天就没有对账证据——必须先修好数据再手工补跑
`run_monitor_cron.sh report alla_v4_ladder_k1h5_postclose_real`。

`run_postclose_cron.sh` 即使遇到导入、postmarket 或股票名称刷新告警也会继续后续步骤；
行情更新失败时跳过研究曲线续更和日报。股票名称刷新到本地 SQLite，Web 页面只读本地数据。
该脚本在整个流水线期间持有 `.locks/<config>_postclose.lock`，并与发布任务双向锁检查；
任一方向发现并发都失败关闭。

所有 wrapper 都支持位置参数 config ID，也支持 `LIVE_CONFIG_ID` / `QLIB_LIVE_CONFIG_ID`，
默认 `alla_v4_ladder_k1h5_postclose_real`。残留 `.locks/<config>_*.lock` 时应先确认没有任务运行，再人工删除。监控 WARN/CRIT 的退出码会原样返回。系统不自动重试失败阶段或补发。

部署或迁移机器时先检查现有任务。确认没有旧 CSI300 / CSI1000 调度及重复任务，
按实际生产根目录调整 plist 路径，在当前用户下安装（不要用 `sudo`）：

```bash
mkdir -p ~/Library/LaunchAgents live_trading/logs
cp live_trading/launchd/com.yuxianqi.qlib-live-scheduler.plist ~/Library/LaunchAgents/
plutil -lint ~/Library/LaunchAgents/com.yuxianqi.qlib-live-scheduler.plist
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.yuxianqi.qlib-live-scheduler.plist
launchctl print gui/$(id -u)/com.yuxianqi.qlib-live-scheduler
crontab -l
```

确认 LaunchAgent 已加载后，备份 crontab 并只移除本策略的旧 `run_scheduler_cron.sh` 条目。
保留其他任务；不要再安装 [旧 cron 示例](crontab.csi1000_postclose.example)。
更新已加载的 plist 前先确认任务没有运行，再 `launchctl bootout gui/$(id -u)/com.yuxianqi.qlib-live-scheduler`，复制并重新 `bootstrap`。
入口日志为 `live_trading/logs/<config>_scheduler.stdout.log` 和 `_scheduler.stderr.log`，共享盘认证失败也会落盘。

## 监控服务

实盘监控已整合到[量化研究平台](../quant_platform/README.md)，由 macOS `launchd` 常驻托管，登录后自动启动，异常退出后自动拉起。服务只监听本机
`127.0.0.1:8090`，旧 8082 不再单独运行，不会直接暴露给局域网。仓库模板是
`live_trading/launchd/com.yuxianqi.qlib-live-monitor.plist`，部署到
`~/Library/LaunchAgents/` 后由 `launchctl` 加载。

```bash
launchctl print gui/$(id -u)/com.yuxianqi.qlib-live-monitor
curl --noproxy 127.0.0.1 --fail http://127.0.0.1:8090/api/overview
open http://127.0.0.1:8090
```

标准输出与错误日志分别写入
`live_trading/logs/alla_v4_ladder_k1h5_postclose_real_web_service.stdout.log` 和
`live_trading/logs/alla_v4_ladder_k1h5_postclose_real_web_service.stderr.log`。
统一入口直接运行 `python -m quant_platform`，只读加载活动配置和账本，不加载交易密钥。旧 `run_web_service.sh` 保留为回退入口。`run_monitor_cron.sh` 仍负责快照、告警与日报，不受 Web 服务整合影响。

指数日线会按交易日历校验日期、代码和 OHLC 价格，每个代码最多尝试 3 次；
任一指数仍缺失时，日更返回非零并走现有失败告警，不再仅记 warning 后报成功。
首次历史采集从接口返回的首个有效日期验证覆盖；已有本地历史时以历史起点约束回补完整性。
日报缺少有效基准收盘价时记录 `BENCHMARK_MISSING`（WARN），保留账户估值，
基准和超额收益显示为空。历史基准有缺口时记录 `BENCHMARK_HISTORY_MISSING`，
累计基准收益保持为空，不能恢复取价后直接归零；须按日期补齐缺失日及后续快照的基准字段。

## 日常命令

```bash
# 查看今天三个阶段的自动尝试状态
find live_trading/.scheduler/alla_v4_ladder_k1h5_postclose_real/$(date +%Y-%m-%d) \
  -maxdepth 1 -name '*.json' -print

# 当日收盘流水线（导入 → 检查 → 更新 → 日报）
bash live_trading/run_postclose_cron.sh alla_v4_ladder_k1h5_postclose_real

# 发布下一开市日
bash live_trading/run_publish_cron.sh alla_v4_ladder_k1h5_postclose_real

# 数据库没有下一交易日批次时，检查发布日志后人工补发（不要加入 crontab）
bash live_trading/run_publish_catchup_cron.sh alla_v4_ladder_k1h5_postclose_real

# 数据库已有批次但共享文件缺失时，按明确交易日幂等重发
bash live_trading/run_publish_cron.sh \
  alla_v4_ladder_k1h5_postclose_real YYYY-MM-DD

# 导入并打印 planned/terminal/missing
bash live_trading/run_import_cron.sh alla_v4_ladder_k1h5_postclose_real

# 分阶段监控
bash live_trading/run_monitor_cron.sh postmarket alla_v4_ladder_k1h5_postclose_real
bash live_trading/run_monitor_cron.sh report alla_v4_ladder_k1h5_postclose_real
bash live_trading/run_monitor_cron.sh evening alla_v4_ladder_k1h5_postclose_real

# 查看 durable 执行状态（无行时默认 ACTIVE，不是「已确认在跑」）
/opt/anaconda3/envs/qlib/bin/python \
  live_trading/scripts/set_execution_state.py \
  --config alla_v4_ladder_k1h5_postclose_real --get
```

人工恢复前先查看
`live_trading/logs/alla_v4_ladder_k1h5_postclose_real_publish_cron.log`。
若 SMB 不可访问，先恢复挂载；若 `postclose` 锁存在，先确认盘后流水线是否仍在运行。
不要和正在跑的调度任务叠在一起手工补跑。

## 失败关闭与恢复

- parity、模型 SHA、目标信号日、账户环境/账号、共享目录或批次内容冲突任一失败：不发布；
- 同 batch 的字节完全相同：幂等成功；不同：拒绝覆盖；
- QMT 重启：从 `processing/` 和 `state/active_*.json` 恢复，已标记提交的订单不重提；
- 活动状态损坏：保留 `.corrupt_*` 证据并把整批视为可能已提交，只查询/撤单/终结，绝不重提；
- 畸形或超限批次：移入 archive；已有同名归档不覆盖，使用 `.repeat_*` 保留两份；
- 14:57:05 提交竞价、15:00:05 撤未完成单，15:00:30 写终态；
- 回滚：卸载调度 LaunchAgent、停止 QMT 策略、保留 SQLite 与 bridge archive。不要自动恢复旧 CSI300 / CSI1000 调度。

发生账本/券商持仓股数对不上时，先停 QMT 策略并停止下一日 LIVE 发布，再按委托、成交和账户快照核对。
日常对账只比持仓股数，先不对现金和费用；账本价值调整固定为 0。任何人工账本修正都应使用有审计记录的管理入口。
`execution_state=PAUSED` 不再挡住主发布器；要当天不下单，停 Windows 上的 QMT 策略。
