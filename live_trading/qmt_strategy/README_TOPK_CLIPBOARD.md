# 10/30 新版 Top5 剪贴板部署

本说明用于 `alla_v2_top5d1f100_postclose_real`：v2 五种子模型，Topk5/drop1/hold1/跌出前100强卖，risk=1.0。QMT 与 relay 必须一起更新。当前版本为 QMT `2026-11-20-postclose-evidence-v1`、relay `2026-11-23-cleared-remark-v1`，能力包含 `snapshot-v1,topk-cash-v1,day-close-v1`；部署后须核对实际响应版本，不能以磁盘源码代替运行版本。

### 仓位控制 relay 开发版本（2026-11-28）

仓库 `clipboard_auto.py` 的新版本为 `2026-11-28-topk-exposure-v1`，同时接受旧 `CLOSE_AUCTION_TOPK_CASH_V1` 和新 `CLOSE_AUCTION_TOPK_EXPOSURE_V1`。此处记录代码能力，**不代表 Windows 已部署或调度已切换**；部署验收记录须另行保存。新版本仍使用现有 QMT `snapshot-v1` / `topk-cash-v1` 能力，新增预算逻辑只在外部 relay；本次无需改变 QMT 内置订单接口。

新协议每笔订单共享 `max_positions` 与 `exposure_cap`，`cash_risk_degree` 为 0。新买和 `exposure_topup` 加仓订单的 `quantity`、`target_value` 均为 0，携带 `target_weight`（该股目标**总**权重）；`exposure_trim` 卖单携带最终减仓股数。不要手工把权重订单改成金额、把减仓改成全卖，或让文件桥 `qmt_signal_bridge.py` 执行新价型；文件桥保持拒绝。

时段不变：14:55:00 开始卖出，14:57:05 等全部卖单终态后计算买入，14:59:00 停止新增买入。relay 请求买单股票及**全部实际持仓**的报价；持仓市值为股数乘新鲜 `last`，不用券商缓存的市值字段。单股需求为 `target_weight × (可用现金 + 实时持仓市值) − 当前持仓市值`。所有买单按现金及总仓位剩余额度同比例缩减，另留 `0.0006 × 总资产 + 2 × 5 × 候选笔数` 的费用缓冲。减仓未成交仍占用额度，加仓必须仍有持仓；缺失、过期或未来报价阻止买入。每笔尚未送达 QMT 的冻结买单还会核对当前仓位额度与已预留的未成交买单。

新协议仍保存原 `cash_plan`、快照、数量、限价及请求号。重启用保存快照确定性重算计划，任何不一致都拒绝继续；已提交请求只重发原请求。不得删 state、换编号或人为修改计划恢复执行。

部署顺序：先更新 Windows 实际任务 Actions 指向目录中的 `clipboard_auto.py`，保留其 `output/state` 和全部执行证据；核对源码 SHA-256 和新 `RELAY_SOURCE_VERSION`，离线加载新旧价型 fixture。SSH 不能做剪贴板往返，不得用 `auto --check` 绑定尚未替换的周一批次。2026-11-28 已把任务目录更新为 `2026-11-28-topk-exposure-v1`，并把 11-30 未认领的 `_001` 换成新协议 `_002`。

回退切回旧 Mac YAML 后仍使用兼容双协议的新 relay，沿用最新账本和已有 journal；旧协议靠每日换股逐渐回满。不得人工补仓或自动一次性拉满。

2026-11-09 外部 relay 修复版为 `2026-11-09-quote-retry-v1`，更新 `clipboard_auto.py` 和 `clipboard_relay.py`；本次无需修改 QMT 编辑器源码。操作者提供的计划任务 Action 已确认实际运行目录为 `D:\qmt_bridge\strategy\bt_v5_clipboard_20261030`，下文独立目录安装示例不是这台机器的当前路径。更新必须以任务的 `Actions` 为准。

### Windows SSH 管理与通信恢复（2026-11-18）

Mac 可通过 `ssh qlib-windows` 连接当前 Windows 主机 `192.168.0.110` 的 `yuzai` 用户。Windows OpenSSH 服务已设置自动启动，仅允许 Mac 地址 `192.168.0.101` 使用专用公钥认证；Mac 私钥保存在 `~/.ssh/qlib_windows_ed25519`，主机公钥固定在 `~/.ssh/known_hosts_qlib_windows`。地址变化时须核对防火墙与授权公钥的来源限制，不能直接放宽为任意来源。

SSH 会话处于非交互会话，不能直接用于 QMT 剪贴板通信；relay 必须在 QMT 所在用户的交互桌面中运行。日常 `QlibClipboardRelayTop5` 仅启动 relay，仍要求 QMT 已登录且剪贴板策略正在运行。按本页 `auto --check` 步骤，以实际 `poll` 与账户快照响应验证通信，不能用客户端进程存在或信号 `.done` 文件代替。

本次 SSH 安装后启动失败的原因是主机私钥归个人用户持有并带个人访问权限；修正为 SYSTEM／Administrators 权限后，服务启动及 Mac 密钥登录通过。主机私钥权限要求见 [Win32-OpenSSH 官方说明](https://github.com/PowerShell/Win32-OpenSSH/wiki/Security-protection-of-various-files-in-win32-openssh)。生产机本地恢复审计为 `live_trading/logs/ssh_setup_20261118.json`，该运行记录按日志忽略规则保留在本机。

11月18日通信恢复后，只读检查返回 `READY`，5只持仓股数一致、无活动委托；正式 relay 在盘后将两笔未提交计划记为 `EXPIRED` 并回传快照，Mac 导入及盘后对账通过。恢复时，旧执行 journal 已完成收尾，11月19日的 `001` 批次（3卖3买）处于待执行状态。临时诊断任务和安装脚本已清理。

### 跨日旧委托缓存（2026-11-20）

QMT 重启重连后，券商仍可能回推前一日的零成交委托为“已报”。快照保留所有原始活动委托，并透传 `m_strInsertDate`、`m_strInsertTime` 为 `insert_date`、`insert_time`；relay 支持 `HHMMSS` 和 `HH:MM:SS` 两种时间表示，快照保留原值。仅凭重启或状态码不能判断它是今日挂单；委托字段定义见 [QMT 官方数据结构](https://dict.thinktrader.net/innerApi/data_structure.html)。

relay 只识别已明确结案的前日记录：委托日期早于执行日、提交时间在09:15～15:00内、零成交；同账号同策略的前日 journal 已导出回执及快照，且含人工确认 `operator_confirmed_day_order_expiry` 或自动核对 `verified_postclose_day_order_expiry` 审计，结案时间不得早于原交易日17点。原始父单、券商子单、确认清单及归档 `EXPIRED` 回执的编号、股票、方向和数量必须一致，回执完成标志与SHA-256有效；自动核对还须能从保存的基线与盘后快照复算，当前活动委托与已核对原记录一致。缺少证据、日期不明、隔夜提交、成交量变化及今日未知挂单仍阻止交易。回执按当前桥根下的 `archive/fills_<batch_id>.jsonl` 查找，不能删除这些运行证据来“清理缓存”。

`auto --check` 的 `working_orders` 继续显示原始委托，`reconciled_prior_orders` 单独列出通过上述核验的旧记录；正式执行也使用相同门禁。该处理不改写券商状态，不重放昨日订单，不以券商资金快照覆盖账本现金。本次运行核验保存在 `live_trading/logs/qmt_refresh_20261120.json`。

11月20日00:37，新 QMT 策略与 relay v2 的正式只读检查返回 `READY`：两笔旧委托均匹配昨日归档回执，三只持仓与账本一致，今日 `002` 批次的一卖三买通过验收，journal 无交易请求。正式任务仍于工作日14:54:54启动，临时诊断任务已撤除。夜间行情仍为昨日收盘，执行窗口会重新验证当日报价、资金和持仓；本次验收不代表已经成交。

### Windows 时间与报价异常

11月9日 Windows 的 `w32tm /query /status` 显示 `Free-running System Clock`、从未成功同步；NTP 实测系统慢约7.83秒。报价校验要求同日且 `-5 <= Windows时间 - 行情时间 <= 180` 秒，因此领先电脑超过5秒也会被旧版统一报为 `stale quote`。原卖出瞬间的报价未保留，精确卖出偏差不可追溯；当天保留的买入快照已重现相同校验错误。

修复版保持上述新鲜度限制。卖出窗口内，尚未提交的股票遇到无效或过期报价会重新查询，其他报价正常的卖单可继续提交；14:57:05后未提交者记为EXPIRED。已冻结的请求始终使用原订单号、数量和价格，响应丢失不创建替代订单。旧版已经写入的终态不会重新打开。买入仍等所有卖单终态，保留5只持仓上限和冻结现金预算。

`output/automation.status.json` 与共享日志副本新增 `runtime`（外部relay版本、实际路径和SHA-256）、`quote_diagnostics`（观察时间、行情时间、年龄、FRESH/FUTURE/STALE等状态）和 `quote_retry_errors`。最后一次失败证据即使随后恢复也保留，不能仅凭该历史字段判断当前仍有故障。`auto --check` 会显示同样的时间诊断，且不会下单；盘后报价停止更新而显示STALE属于正常现象。

先在**管理员 PowerShell**开启系统自动校时并同步：

```powershell
Set-Service W32Time -StartupType Automatic
Start-Service W32Time
w32tm /resync /rediscover
w32tm /query /status
w32tm /stripchart /computer:time.windows.com /samples:3 /dataonly
```

拒绝访问（0x80070005）表示窗口未提权；在原窗口执行 `Start-Process powershell -Verb RunAs`，经系统确认后在新窗口操作。若无可用时间数据，先检查 `w32tm /query /configuration` 与源连通性，不能把命令发出视为同步成功，也不通过放宽报价阈值掩盖时钟失准。命令说明见[微软 W32Time 文档](https://learn.microsoft.com/en-us/windows-server/networking/windows-time-service/windows-time-service-tools-and-settings)。

#### 固定源端口123不可达时的自动校时

11月9日的进一步对照中，Windows使用同一Cloudflare地址、同一种NTP请求，随机源端口两次成功，固定源端口123两次超时；此现象在独立Python查询中也重现。W32Time专用防火墙放行无效，测试规则已撤回；具体丢包设备尚未定位。W32Time只能使用源端口123，而`w32tm /stripchart`使用随机源端口，因此使用后者的可达路径实现独立校时。注意：实测`w32tm /resync`输出失败时也可能返回退出码0，不能单看退出码。

正式工具为`windows_clock_guard.ps1`，安装器为`install_clock_guard_task.ps1`，可复用测试位于`tests/live_trading/test_windows_clock_guard.ps1`（部署包内放同名文件供安装时运行）。管理员执行：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File "D:\qmt_bridge\strategy\bt_v5_clipboard_20261030\install_clock_guard_task.ps1"
```

安装器先运行测试，再将校时脚本复制到`C:\Program Files\QlibClockGuard`，明确设置目录与文件ACL：SYSTEM和Administrators可写，Users只读，拒绝重解析路径。`QlibClockGuard`以SYSTEM身份调用Windows自带PowerShell，每天09:00、14:40及开机两分钟后运行；失败最多间隔两分钟重试两次。任务不调用QMT或交易relay。

每次从Cloudflare、Apple、Microsoft各取两个`/rdtsc`样本，按源选择最低往返延迟样本；要求样本不超过30秒、往返延迟不超过1秒，至少两个独立源在250毫秒内一致。自动调整上限60秒；14:50～15:05内及跨入此区间的调整被拒绝。校前、校后采样均检测系统时钟是否中途跳变；校后必须重新取得多源共识且偏差不超过500毫秒，才写`SYNCHRONIZED`。默认不加`-Apply`时只检查。

结果与每次运行审计保存在`D:\qmt_bridge\logs\clock_sync`。安装器必须确认新的`run_id`、新的任务运行记录及退出码0，才报告本次安装验收成功：

```powershell
Get-ScheduledTaskInfo -TaskName QlibClockGuard
Get-Content D:\qmt_bridge\logs\clock_sync\clock.status.json -Raw
w32tm /stripchart /computer:time.cloudflare.com /samples:3 /dataonly
```

此方案修复并定期维护系统时钟，但没有恢复固定123端口的网络路径；W32Time自身可能仍显示`Local CMOS Clock`或未同步。应依据独立采样、`clock.status.json`与任务执行结果判断校时是否成功。不可将旧的`SYNCHRONIZED`记录当作当前状态，必须核对运行时间；原有报价新鲜度保护继续生效。

2026-11-09 23:35已在当前Windows主机安装并完成SYSTEM任务实测：Windows PowerShell 5.1下28项检查通过，时钟偏差由慢7.8502148秒降至慢0.0047421秒，校前和校后均取得上述三个时间源的共识。审计位于`live_trading/logs/clock_repair_20261109/clock_guard_deployment.json`；后续状态以每次新运行记录为准。

Mac 本次使用2026-10-29信号生成2026-10-30批次，序号002；初始可用现金244607元、空仓、无活动委托来自用户确认。买单在信号中金额和股数均为0，relay在执行时查询券商实际现金、持仓和委托后定量。不要手工把信号中的0改成预算或数量。

## 1. 停止旧程序并复制完整新包

旧QMT策略保持停止，旧 `QlibClipboardRelay` 任务和手动relay进程也停止。保留原 `output/state` 与执行记录。新旧两套不要同时运行。

Windows PowerShell：

```powershell
Disable-ScheduledTask -TaskName 'QlibClipboardRelay' -ErrorAction SilentlyContinue
Stop-ScheduledTask -TaskName 'QlibClipboardRelay' -ErrorAction SilentlyContinue
# 手动relay在原终端按Ctrl+C结束。

$target = 'D:\qmt_clipboard_top5'
New-Item -ItemType Directory -Path $target -Force | Out-Null
Copy-Item 'D:\qmt_bridge\strategy\bt_v5_clipboard_20261030\*' $target -Force
Set-Location $target
py --version
```

包内五个运行文件必须来自同一版：`qmt_clipboard.py`、`clipboard_relay.py`、`clipboard_auto.py`、`clipboard_settlement.py`、`install_clipboard_task.ps1`。外部relay使用普通Windows Python3.8+，只依赖标准库，无需安装Qlib。`D:\qmt_bridge`是共享根，Mac对应 `/Volumes/qmt_bridge`；它不是安装目录。首次安装使用新的 `D:\qmt_clipboard_top5`，保留旧目录作审计；后续更新继续用这个新目录，保留它自己的state，不能每天换目录来重跑。

## 2. 更新QMT内置策略

在大QMT新建内置Python策略，把包内 `qmt_clipboard.py` **整份源码**复制到编辑器，只把 `ACCOUNT_ID = ""` 填成本地实际资金账号，编译并在QMT界面绑定相同账号。账号和密码不要写回共享包。此路径使用 `qmt_clipboard.py`，不加载文件桥 `qmt_signal_bridge.py`。

外部relay与QMT须在同一个Windows用户的交互桌面运行；保持该用户登录，Windows时区为“中国标准时间”。避免远程桌面剪贴板重定向/同步覆盖通信。

启动这一个新QMT策略。QMT输出应含 `ready session=...`、新版本号及 `topk-cash-v1`。仅启动QMT时尚未收到交易请求，不会下单。

## 3. 只读往返验收

先运行status；不要同时启动另一个relay：

```powershell
py .\clipboard_relay.py status --timeout 30 --output-dir .\output
```

输出应为 `no orders`，并明确包含：

```text
source_version=2026-11-20-postclose-evidence-v1 capabilities=snapshot-v1,topk-cash-v1,day-close-v1
```

再检查今天的共享信号及账户：

```powershell
py .\clipboard_relay.py auto --check --timeout 30 --bridge-root D:\qmt_bridge --strategy alla_v2_top5d1f100_postclose_real --output-dir .\output
```

10月30日应看到 `READY`、批次 `20261030_alla_v2_top5d1f100_postclose_real_002`、`max_positions:5`、`cash_risk_degree:1.0`、初始 `positions:[]`、`working_orders:[]`，并核对券商实际可用现金约244607元。现金或持仓与确认状态不一致时先核对，不能用改信号、删除journal、换订单号解决。`NO_SIGNAL` 表示尚未找到当天该策略批次；旧能力或不完整账户查询会报错停止。

`--check`不会提交交易、不会冻结买入预算；盘前验收的报价不表示收盘时可成交。实际预算、报价和可用资金在交易窗口重新核对。

## 4. 安装或手动启动relay

确认只读检查通过后，由操作者安装新任务：

```powershell
powershell -ExecutionPolicy Bypass -File .\install_clipboard_task.ps1 -BridgeRoot D:\qmt_bridge -Strategy alla_v2_top5d1f100_postclose_real -TaskName QlibClipboardRelayTop5
Get-ScheduledTask -TaskName QlibClipboardRelayTop5 | Select-Object TaskName,State
```

新任务工作日14:54在当前用户桌面启动；安装不会立即执行。旧任务继续Disabled。若需要今天手动启动，选择下面一种，不要和计划任务各起一个进程：

```powershell
Start-ScheduledTask -TaskName QlibClipboardRelayTop5
# 或在本目录手动运行同一程序：
# py .\clipboard_relay.py auto --timeout 30 --bridge-root D:\qmt_bridge --strategy alla_v2_top5d1f100_postclose_real --output-dir .\output
```

启动auto后将按时间处理当天有效批次：卖单14:55后，买单14:57:05后，14:59停止新增买入请求，17:00导出账户快照，17:01退出。买入等待全部卖单终态；部分卖出剩余持仓仍占名额，其他活动委托阻止买入。新协议冻结候选和预算，失败候选的份额保留现金，重启沿用原请求。策略满仓上限5只，实际建仓可能因整手、费用或不可成交而少于5只。

## 5. 日志、回执与Mac后续导入

### 17点核对与独立回执（2026-11-20）

已确认终态逐笔导出为不可变的 `fills_<batch>_partial_<序号>_<摘要>.jsonl/.done`，不再因另一笔“已报、零成交”阻塞。全部结案后生成原路径 `fills_<batch>.jsonl/.done`，Mac 先导入同批按序编号的部分回执、再导入最终回执，累计成交量、金额和费用幂等。成交金额使用独立 DEAL 明细求和，避免原始委托均价截断。DEAL 查询缺失或冲突时，相应成交继续待核对，不把空查询当成零成交。

首笔持久化交易请求前保存持仓和逐笔成交基线。17:00 后重新核对同账号、同日、同会话的委托、全部新增成交与完整持仓；新增成交必须匹配本批次，基线持仓加减成交量必须等于盘后持仓。证据一致的正常时段当日零成交“已报”单记为 `EXPIRED`，message 标明“当日未成交”；部分成交未终态、UNKNOWN、额外手工交易、缺失基线或持仓矛盾均保留待核对。原始 QMT 状态不改写，也不伪造撤单。

最终回执落盘后，relay 发送不下单的 `close_day` 确认。QMT 仅在原始委托仍完全一致时允许下一日轮换会话；后续成交变化会使确认失效。journal 保存基线、盘后证据、回执摘要和确认请求，不得删除以重新执行。`postclose_reconcile_error`、`receipt_reconcile_error` 在 journal 与 `automation.status.json` 中解释待核对原因。自动结案需要本次新增的 `clipboard_settlement.py`；历史 journal 缺少基线时不自动补造。

11月20日实际批次已按三笔真实成交和一笔用户确认的未成交补齐4笔回执，并重建账本、日报和下一交易日计划。原11月23日001批次已隔离并标记被002替代，具体买量仍由原执行窗口核算。委托、持仓和现金明细保存在本机审计 `live_trading/logs/reconciliation_20261120.json`。

11月20日晚，1638项实盘模块测试通过，Windows包已部署并完成语法与摘要检查；当时因QMT维护暂缓编辑器更新。已有交易的journal必须保留，不可清除后重绑会话。临时验收任务已撤除，正式计划任务保持原设置。

11月23日维护后，先按用户确认结案一笔未成交委托，补齐当日3笔最终回执（另两笔成交已由部分回执导入）；现金和持仓未重复更新。用户随后加载新QMT源码，真实poll/snapshot验证上述版本及DEAL能力通过，持仓与账本一致，独立成交明细确认两笔成交及一笔零成交。重连会清空券商缓存的remark：外部relay仅对空串作单向兼容，不同非空备注仍拒绝；自动结案其余保存字段逐项相同，人工结案的账号、委托号、日期、数量、零成交、status50及归档摘要检查不变。261项相关回归通过。11月24日计划从当前账本重算一致，使用新快照离线重放旧委托门禁通过，不替代执行窗口的报价与资金检查。验收无交易请求，保留所有原journal和委托号；审计为 `live_trading/logs/qmt_acceptance_20261123.json` 和 `live_trading/logs/reconciliation_20261123.json`。

查看 `D:\qmt_clipboard_top5\output\automation.status.json`、该目录下的会话result/log及 `output\state`。共享副本在 `D:\qmt_bridge\logs\clipboard`，终态回执和账户快照在 `D:\qmt_bridge\outbound`。`COMPLETE`表示回执与快照导出完成，不表示全部买单成交；逐笔核对实际状态和成交量。

Mac 已于 2026-10-30 启用新版配置的工作日 20:00 调度，执行 postclose→publish→evening，包含回执导入；旧策略已停调度。此前一次性发布是切换准备步骤，不能作为当前调度状态。需要人工补导入时使用新版账本：

```sh
bash live_trading/run_import_cron.sh alla_v2_top5d1f100_postclose_real_active
```

实际共享配置为 `live_trading/configs/alla_v2_top5d1f100_postclose_real_active.yaml`，桥指向 `/Volumes/qmt_bridge`，与离线准备配置使用同一新策略账本及策略ID。人工调用 wrapper 时显式传这个配置 ID，并以实际日期核对导入范围。Mac 调度与 Windows relay/QMT 的启停分别管理；当前状态及部署证据见 `live_trading/BT_V5_CUTOVER.md`，Windows 执行器仍须现场核验。

该配置的收益统计从新策略交接余额244607元开始，首份快照日为2026-10-30；中证全指以该日收盘4952.4951171875为基准，首日净值为1、基准收益为0，后续按收盘价连续计算。2026-11-03修正了此前误用10月29日收盘价的起点，并同步修正已有快照的基准收益及日超额收益；审计见`live_trading/logs/benchmark_rebase_audit/20261103-v2.json`。原始资本30万元和旧策略历史保留，不把此前损益当作新策略首日损益。

停止relay或QMT不会撤销已提交到券商的委托；出现UNKNOWN、会话变化或未导出前日journal时，保留状态并核对券商，不能删除state或换编号重放。
