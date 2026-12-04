# Qlib 实验规范标准（EXPERIMENT_STANDARD）

版本：v2.21（2026-12-04）
状态：生效中
适用范围：本仓库内所有模型迭代与策略迭代实验（人工或 agent 执行）。

2026-12-04，用户在完整同口径比较后明确要求将 **v5 真阶梯 Top3×H5＋趋势广度阈值 0.35** 晋升为执行层研究基线 **s7**（`baseline/phase-m-v1-bt-v7`）。正常仓位100%、防守仓位38.2%、连续3日恢复、存续层等比调仓，100万元、实盘费率，冻结窗2020-08-03~2026-12-04。复用已完成五种子信号与连续账户，无新增训练或回测。夏普1.342505略高于同窗s6回放的1.323094，但CAGR低0.5447个百分点、最大回撤深1.2675个百分点。模型基线仍为v5，仓位控制Benchmark仍为e1（广度0.40）。生产配置及其s6引用保持现状，此次晋升仅变更研究执行层基线。详见第1.6节。

2026-12-02，经用户确认，仓位控制 Benchmark 以**大跌发生前已生效的防守仓位 F1** 为主指标。按同窗比较选定 **e1**（`baseline/market-exposure-tb382`）为当前对照。标签、执行时点、判定规则和结果见第 1.7 节。

2026-11-29，用户明确要求将实盘趋势＋广度 100%/38.2%、三日恢复、等槽新买+老仓等比晋升为执行层回测基线 **s6**（`baseline/phase-m-v1-bt-v6`），后续策略回测沿用该仓位规则；并另开仓位控制实验轨道，以下跌判断召回/精确率/F1/准确率为观察指标，最初对照为同一套实盘 TB382 规则（`baseline/market-exposure-tb382`，e1）。当天超参网格按次日任意下跌 F1 选出 **e2**（`baseline/market-exposure-e2`，recovery=3、广度阈值 0.50）。e2 在 v2 全窗 CAGR 未超过 s6，执行层对照仍为 s6；未切换实盘仓位 YAML。s6 使用实盘费率（买 9.54e-05、卖 0.0005954、最低 5 元）、100 万账户、窗 2020-08-03~2026-11-26；与 s5 的 0.00021/0.00071、risk=0.90、截止 2026-07-31 窗口不是同一口径。模型研究基线仍为 v5。生产 YAML 策略 ID 不变，`bt_baseline` 指向 s6。

2026-11-07，用户明确要求将旧标签样本的等样本n=10五种子模型晋升为 **v5 · H20等样本10档／patience50**（`training-target/h20-quantile10-p50-v5`）。直接复用已完成模型与官方预测，零新增训练；来源清单见 `backtest/experiments/models/training-target/quantile10-p50-v5/configs/model-manifest.json`。当时执行层baseline仍是s5（历史v2×Top5/drop1/hold1/f100），生产配置不随该次研究模型晋升切换。主格、时间窗、费用和评测方法均不变；历史段落中的“当前”按对应批准日期理解。

2026-11-01目录整理（用户明确要求）：`backtest/result/`只保留当前平台维护实验及其现存必要依赖；本轮保留22目录，删除6个旧CSI运行目录，两份生产切换审计归`live_trading/logs/`，不改历史指标或重建已缺产物。当前平台使用`maintenance/cleanup_experiment_artifacts.py --result-retention platform --only-result`（默认dry-run，执行另加`--apply`）；本轮及该模式不删除mlruns。脚本按`prepare/train/evaluate/report/register/maintenance`分类，旧CSI基线模式及下文历史保留协议不改变，不能拿它代替平台范围；具体见`backtest/scripts/README.md`。

2026-11-01保留范围例外（用户明确要求）：删除CSI1000全历史冻结预测`csi1000_full.pkl`及`backtest/models/baselines/`中的B1-M/B6-M研究副本和清单。预测manifest及条目标记为`retired`并保留原SHA/覆盖与模型绑定；模型原清单、文件指纹及删除核验保存在`_catalog/audits/20261101-model-baseline-retirement/`，仅作历史凭证，不作为运行时输入。下文CSI1000冻结模型路径记录原协议，当前文件已移除；缺失或退役输入不能用于研究或清理门禁，也不得自动改用实盘/训练目录副本。重新研究须显式重建并验证模型清单、指定新预测输出目录。当前全A模型、`live_trading/models/`全部模型、历史指标与结果保留；不修改评测口径、生产配置或当前全A模型v2/策略s5。

2026-10-31 策略命名说明（用户明确要求）：全A执行层策略版本统一展示为 **sN**，模型仍使用 **vN**；2026-12-04 起当前为模型v5、策略s7。s编号对应历史冻结登记的`bt_version: vN`，原实验ID、登记原件和生产配置文件名保持可追溯；该命名调整不改变策略参数、指标、版本选择或晋升事实。

2026-10-31 归档范围说明：按用户明确要求，现存实验归档与登记仅保留全A模型及 `phase-m-v1-bt` 策略方向。其它实验结果档案已删除；下文 CSI1000 条款保留历史研究定义，参数、评估口径及时间划分未因此改动。当前保留范围见 `backtest/experiments/README.md`。
同日按用户要求归并完全重复的策略候选、删除当前失败档案，并把14个策略源变体按5个参数组展示；保留23个源实体、24条登记事件和9个Benchmark。参数组只负责目录组织及展示，不登记新事件、不决定晋升、不改写成员指标；后续失败实验仍按本规范登记。本次归档核验见 `backtest/experiments/_catalog/audits/20261031-strategy-experiment-groups/`。
修改本文件需用户明确批准；agent 不得自行修改评测口径或时间划分。

2026-10-31，用户明确要求将全A当前模型基线选回 **v2 · M0 H20 ES（Top5早停）**。本次只变更当前选择，不重训、不重编号、不改历史指标或实验对照；登记以最新`current_baseline: true`事件为准，不能再按最高版本号推断当前模型。v3/v4保留为历史研究版本；s5及当前生产Top5配置保持各自既有参数。下文旧修订中的“当前”只表示相应批准时点。

2026-10-30 运行状态勘误（按用户本轮仓库整理要求同步，仅更新实盘状态说明）：Mac 生产调度已使用 `live_trading/configs/alla_v2_top5d1f100_postclose_real_active.yaml`，历史 v2 五种子、top5/drop1/hold1/f100、risk_degree=1.0；工作日 20:00，统一监控 8090。旧全A阶梯、CSI1000 与 CSI300 配置作为历史/回退保留。下文各次修订中的“未切换”描述只记录相应批准时点；研究模型 v4、s5 的 100 万/risk_degree=0.90/原费用/历史窗口及全部评测和保留规则保持原定义。详见 `live_trading/BT_V5_CUTOVER.md`。

本次修订（v2.17）由用户于 2026-10-29 明确批准：将历史模型 **v2 · M0 H20 ES** 五种子合成信号 × `TopkDropoutStrategy(topk=5,n_drop=1,hold_thresh=1,force_sell_rank=100,risk_degree=0.90)` 晋升为执行层回测基线 **s5**。保留100万账户、原费用和原历史窗口；该窗口已经用于模型早停与策略比较，属于历史选型窗口，不是独立样本外检验。模型研究基线仍为 **v4 · M0 H20 RankIC ES**。本次仅批准隔离环境的离线实盘适配，30万当前费用与新增期间结果另作诊断；生产实盘配置、资金持仓、数据库、调度、桥接和QMT均未因本次晋升而激活或切换。

本次修订（v2.16）由用户于 2026-08-23 **明确批准**：把 **v4 RankIC ES × 真阶梯 k3×h5**（`CohortLadderStrategy` topk=3 horizon=5）晋升为执行层回测基线 **s4**。晋升依据是组合规则对齐主格 top3×h5，不是对 s3 逐维占优。v2.15 由用户于 2026-08-22 **明确批准**：Phase M v1 **训练早停**改回评估窗上的 `daily_rank_ic`；把「v3 + RankIC 早停」官方合成信号晋升为模型基线 **v4 · M0 H20 RankIC ES**；总报告第 1 块增加**全局 RankIC**（官方合成信号、全宇宙日截面 Spearman，读 `ensemble.h5.rank_ic_mean`）。**评测主格不变**，仍是 top3×h5 扣费净年化/波动/夏普。v4 不是重跑 v1：v1 是 499 天次日 RankIC + `valid_frame_70.pkl`；v4 仍用 `valid_frame_t5h5es.pkl`（约 1454 天，H5 标签只作 RankIC 的 y）。v2.14 由用户于 2026-08-22 **明确批准**：Phase M v1 每个实验的主指标都是 **top3×h5**；分年、分风格只报这一格，不再叉乘 k×h。v2.13 将官方主格与早停改为 top3×h5，并按净年化晋升 **v3**。v2.12 修了前视窗截断，并把执行层回测基线提升为 **s3**。CSI1000 历史 Phase M / Phase S 轨道（B6-M / B4-S、IC/RankIC、邻域规则）保持不变。两套轨道禁止混比。

---

## 0. 硬性约束（先读这里）

本仓库同时维护两套研究轨道，**禁止混用指标、时间窗或 baseline**：

| 轨道 | 用途 | 模型基线 | 策略基线 | 评估口径 | 报告入口 |
|---|---|---|---|---|---|
| CSI1000 研究/实盘 | 历史 Phase M 已收尾；当前 Phase S | **B6-M** | **B4-S** | Phase M：IC/RankIC（三池）；Phase S：扣费绝对收益 + 邻域行 | `report.html` / `strategy_stability_report.html` |
| Phase M v1（全A / regime-adapt） | 现行全A 模型迭代 | **v5 · H20等样本10档／patience50** | 本轨道只改模型，不套用 B4-S 选型 | 主格 = 五种子合成信号上的 top3×h5 扣费净年化/波动/夏普（无北极星）；总报告另报官方合成信号的全局 h5 RankIC；执行层对照另见第 1.6 节 | `phase_m_v1_report.html` + 各实验详细报告；执行层回测 `phase_m_v1_bt_report.html` |

1. CSI1000 轨道：当前研究模型基线为 **B6-M**，见第1节；该轨道模型迭代已收尾。历史实验的`baseline_ref`不改写，HTML每个方向表格第一行仍为该方向对应baseline。Phase M v1轨道：当前模型基线为 **v5**（第1.5节，H20等样本10档，评估窗Top5×H5净年化早停、patience50）；总报告按第5.1.2节四块排版。历史v1、v2、v3、v4保留版本来源与指标。
2. 模型与策略**分开迭代**。CSI1000 轨道当前进入 Phase S，只使用 `backtest/models/baselines/<model-ref>/manifest.json` 指向的单一冻结模型，只改策略；当前研究策略基线为 B4-S。该轨道 Phase M 的五种子训练与评估要求不变。Phase M v1 只改模型（特征/标签/加权/结构），用第 5.1.2 节口径评估，不得与 CSI1000 Phase S 回测数字混排或互相覆盖。
3. CSI1000 Phase M 看 **IC / RankIC**；CSI1000 Phase S 报告主展示为**扣费绝对收益**口径（年化/夏普/Alpha/Beta/基准涨幅/卡玛/波动/回撤/换手）；邻域选型另看**邻域 IR P25**。Phase M v1 **取消北极星**，主格为 **top3 × h5**，主指标为扣费净年化、扣费波动（HAC 年化标准差）、扣费夏普（净年化/波动）。
4. CSI1000 轨道：每个模型变体 **5 个固定种子，默认只在基线训练池（CSI1000）训练**（共 5 次训练），训练好的模型在 **3 个测试集**（csi1000/csi300/csi500）上评估 IC/RankIC，**研究主目标池为 CSI1000**。全A 暂不作为该轨道默认测试集（实验设计显式要求时再加）。仅训练样本类实验（更换训练池/起点/样本加权等）才使用其他训练池。Phase M v1：固定 5 种子 `[42, 1000, 2000, 3000, 4000]`，默认在**全A**长窗训练，评估宇宙为全A（三过滤，见 5.1.2）。
5. 默认时间划分固定（第 3 节）：CSI1000 Phase M 的评估集为 2020-01-13 ~ 2021-07-15、正式 test 截止 **2026-07-16**，**禁止用测试集调参**。CSI1000 Phase S：CSI1000 2020-01-13 ~ 2026-07-31 全历史连续区间允许用于策略比较与选型；该结果属于 `full_history_in_sample`，不得表述为样本外检验。仅第 3.4 节由用户明确批准的 post-2020 forward 成对实验使用其专用时间切分。**Phase M v1 评估窗为 2020-08-03 ~ 2026-07-31**（与 CSI1000 旧 test 截止 2026-07-16 不同；禁止把两套窗口上的数字直接对比）。
6. 每个实验必须登记到 `backtest/experiments/registry.jsonl`（配置路径 + 结果路径），并更新对应 HTML 报告。CSI1000 Phase M → `report.html`；CSI1000 Phase S → `strategy_stability_report.html`；Phase M v1 → `phase_m_v1_report.html`（四块，见第 5.1.2 节）+ 该实验详细报告。
7. **实验结束后必须同时清理 `mlruns/` 和 `backtest/result/`**（见第 6.3 节）。当前 CSI1000 Phase M 自动清理只保留模型 baseline 与超过它的最佳候选实验组，避免磁盘被打爆。

---

## 1. 基线定义（B6-M / B4-S）

研究基线与实盘配置分离维护。当前 Mac 生产配置是 `live_trading/configs/alla_v2_top5d1f100_postclose_real_active.yaml`，对应 `backtest/experiments/_shared/deployment-parity/alla_v2_top5d1f100_parity.yaml`；parity 配置统一归入 `backtest/experiments/`，`backtest/configs/` 不再维护 parity；旧全A阶梯 K1 对照档位于 `backtest/experiments/_shared/deployment-parity/alla_v4_ladder_k1h5_parity.yaml`。`live_trading/configs/csi300_topk10_live.yaml` 的 B1 模型与 B1-S 策略为历史正式盘；该配置与 `live_trading/configs/alla_v4_ladder_k3h5_postclose_real.yaml` 仅保留历史配置/账本供只读查阅，2026-10-31 已删除对应 parity 配置并移除 live YAML 的 parity 映射，不能直接恢复发布。历史 s4 研究基线与配置保留不变。CSI1000 研究基线仍为 B6-M / B4-S；两套历史配置 `live_trading/configs/csi1000_b6m_b2s_postclose.yaml`、`live_trading/configs/csi1000_b6m_b2s_postclose_real.yaml` 仅保留历史账本/配置信息，2026-10-31 已删除对应 parity 配置。缺少 parity 时发布门禁会报错，不能直接恢复发布。

### 1.1 模型基线 B6-M

| 项 | 值 |
|---|---|
| 基线版本 | `B6 v1.0`（B6-M，2026-07-31，由用户明确要求将超参冠军提升） |
| Phase M 五种子评估组 | `model-hyperparam/valid-rankic-search-v1` 的冻结胜者 `rankic-es-lr010`，固定种子 `[42, 1000, 2000, 3000, 4000]` |
| Phase S 冻结模型 | seed 4000 单模型；按 CSI1000 valid RankIC 选择，artifact 与 SHA-256 见 `backtest/models/baselines/b6-m/manifest.json` |
| 训练池 | CSI1000 |
| 来源 | B5（Alpha158+range、DoubleEnsemble、H40+CSRankNorm）之上，仅把学习率改为 0.1，并用固定次日 CSI1000 valid RankIC 早停与选型；registry `baseline/b6-m` 记录研究指标，baseline manifest 记录 Phase S 单模型 artifact |
| 特征 | Alpha158 + `range`（`backtest.features.technical.Alpha158Technical`，6 个密集区间/事件频率特征），handler start_time=2003-01-02 |
| 训练区间 | fit 2016-01-02 ~ 2020-01-10（csi1000 完整样本池） |
| 标签 | 累计未来 H40：`Ref($close, -41)/Ref($close, -1) - 1` |
| 标签处理 | `learn_processors`: DropnaLabel + CSRankNorm(fields_group=label)（覆盖 Alpha158 默认 CSZScoreNorm） |
| 模型 | `backtest.models.rankic_early_stop.RankICEarlyStoppingDEnsembleModel`（base_model=gbm，num_models=3，enable_sr/enable_fs=True，epochs=200，early_stopping_rounds=20） |
| 超参 | loss=mse, learning_rate=0.1，其余子模型 LGB 参数沿用 B5；早停指标为固定次日 valid 日 RankIC，有效 valid 截止 2021-07-13（见 `backtest/configs/model-hyperparam/rankic-es-lr010/`） |
| 数据处理 | infer_processors 含 ProcessInf，与实盘配置一致 |

五种子 test 固定一日正式指标以 registry `baseline/b6-m` 为准；H40 self-eval 仅为诊断。B5-M 及更早基线是历史对照，旧实验的 `baseline_ref` 不改写。Phase S 使用 `backtest/models/baselines/b6-m/manifest.json` 冻结的 seed 4000 单模型，但不自动切换实盘 B1 artifact。

### 1.2 策略基线 B4-S

| 项 | 值 |
|---|---|
| 基线版本 | `B4-S v1.0`（2026-08-08，由用户在审查邻域 IR P25 后明确要求提升 `topk-t22-d2-h2-r090`） |
| 冻结模型 | `B6 v1.0`；artifact 与 SHA-256 见 `backtest/models/baselines/b6-m/manifest.json` |
| 策略 | `TopkDropoutStrategy(topk=22, n_drop=2, risk_degree=0.90, hold_thresh=2, only_tradable=false, forbid_all_trade_at_limit=false)` |
| 研究账户 | 10,000,000（全历史稳定性主表与 baseline 锚点） |
| 选型依据 | B3-S 邻域 540 网格的邻域 IR P25 审查 + 用户确认；窗口 CSI1000 full 2020-01-13 ~ 2026-07-31；`full_history_in_sample`，不得表述为样本外检验 |
| registry | `baseline/b4-s-on-b6-m`；配置 `backtest/configs/baseline-strategy/b4-s/topk-t22-d2-h2_csi1000_full.yaml` |
| 历史基线 | B3-S（`topk=20, n_drop=2, hold_thresh=10, risk_degree=0.95`）与 B2-S 保留为历史对照 |
| 成交价 | close |
| 涨跌停限制 | limit_threshold=0.095 |
| 费率 | open_cost=0.00021, close_cost=0.00071, min_cost=5, trade_unit=100（按 QMT 2026-07-16 实际费用校准） |

注意：历史回测配置存在多套费率口径（如 0.0005/0.0015、0.0000954/0.0005954）。**本规范下所有策略回测统一采用上表实盘费率**，与历史结果对比时需注明费率口径。

回测指标除扣费绝对收益/超额收益外，必须计算相对基准的 CAPM **Alpha / Beta**（rf=0，日收益协方差）及**基准涨幅**（区间累计）。

**邻域行（晋升硬门）**：

- **轴向邻域**：策略参数网格上曼哈顿距离 ≤ 1 的点（自身 + 只改一个维度的相邻格）。
- **`strategy_stability_report.html` baseline 表**：每个 baseline 占两行，**列完全相同**（扣费年化/夏普/Alpha/Beta/基准涨幅/卡玛/波动/回撤/换手），不再单独挂「邻域 IR P25」列或行：
  - **上行（自身点）**：该候选自己的扣费绝对收益指标；
  - **邻域行**：同名各列均为轴向邻域内该绝对收益指标的 **25% 分位**（稳健下界），不是上行数字的复制。
- 邻域实验内部选型仍可用扣费超额 IR 的邻域 P25（`neighbor_ir_p25`）作排序键；baseline 报告展示以邻域行绝对指标 P25 为准。
- **晋升前必须先审查邻域行**（年化/夏普/回撤等是否相对自身点明显塌陷）；建议写入 registry（`neighbor_metrics_p25`，可选保留 `neighbor_ir_p25` 供邻域实验审计）。不得只凭单点夏普/年化晋升。

B1-S（`topk=10, n_drop=2, hold_thresh=1`）及其模型专属锚点继续作为历史审计记录，不再进入当前 Phase S artifact 清理白名单。

### 1.3 历史基线 B0 v1.0

B0-M 为 CSI300、Alpha158、LGBM、fit 2006-01-02 ~ 2020-01-10；B0-S 与历史 B1-S 相同。历史实验的 `baseline_ref: B0 v1.0` 与指标继续保留，不改写历史对照关系。

### 1.4 基线变更流程

只有当某实验按本规范完成完整评估（第 4/5 节）、结果对比数据经用户确认后，才可将其提升为新基线；提升时在本文件更新当前基线定义并记录版本号与日期。agent 不得自行提升基线。

本次 B6-M 提升、Phase M 收尾、B2-S / B3-S / B4-S 提升、以及 2026-08-19 Phase M v1 的日频 ST 切口径、**M0 H20 ES** 模型提升、2026-08-22 的前视窗截断口径修正、**s3** 执行层提升、2026-08-22 用户明确批准的 **主格改 top3×h5 并按净年化晋升 v3**、同日用户明确批准的 **早停改回 daily_rank_ic 并晋升 v4**、以及 2026-08-23 用户明确批准的 **s4 真阶梯 k3×h5**，均已获用户明确确认。CSI1000 研究实盘配置随 B4-S 同步；CSI300 B1 正式实盘配置仍保留。2026-08-27 用户批准把全A 观察实盘切到 `alla_v4_ladder_k1h5_postclose_real`（30 万、top1×h5、仓位 100%），**不改变** s4 研究基线（仍是 k3×h5）。B5-M、B1-S、B2-S、B3-S、M0 H20、M0 H20 ES、M0 H20 t3h5es、s1 / s2 / s3 与更早基线保留为历史对照。

### 1.5 Phase M v1 模型基线（v5 · H20等样本10档／patience50）

本基线只服务全A模型研究，不替换CSI1000 B6-M或执行层s5。2026-11-07用户在标签分档及n网格对比后明确晋升；原实验及历史baseline的指标、对照关系保持不变。

| 项 | 值 |
|---|---|
| 基线版本 | **v5 · H20等样本10档／patience50** |
| registry | `training-target/h20-quantile10-p50-v5`，`baseline_version: v5`，最新事件`current_baseline: true` |
| 来源 | `training-target/label-grading-p50-20261106-v1` 内部 `quantile10-old`；由 `training-target/quantile-n-p50-20261107-v1` 单旧样本网格复用比较 |
| 训练池／窗口 | 全A，2004-01-02～2020-07-31；冻结5,448,963条有序有效样本与M0权重 |
| 模型／特征 | 每种子单LightGBM，沿用H20/patience50冻结超参；Alpha158＋range，164列，无regime特征 |
| 标签 | 旧快照H20累计收益 `Ref($close,-21)/Ref($close,-1)-1`，按日截面等样本10档，同档同标签；并列组按中秩归档 |
| 标签编码 | ordinal 0～9，固定仿射 `scale=0.34774330479829896`、`offset=-1.564601411089059`；保留原参考训练行拟合的尺度，不对旧组重估，分档后不再次CSRankNorm |
| 早停 | `top5_h5_net_ann`，`eval_window`，patience=50，上限200轮；H5退出完整落窗，实际1448日 |
| 五种子 | [42, 1000, 2000, 3000, 4000] |
| 训练session | `labelgrade_20261106_quantile10_old_s{seed}`；本次晋升零新增fit |
| 完整来源 | `backtest/experiments/models/training-target/quantile10-p50-v5/configs/model-manifest.json`，逐模型/预测SHA与原训练回执 |
| 官方信号 | 五种子逐日截面z-score后等权合成，只评估一次 |
| 评估窗／主格 | 2020-08-03～2026-07-31；H5信号截止2026-07-23，1448日；Top3×H5净年化/波动/夏普及全局H5 RankIC |
| 指标来源 | `backtest/experiments/models/training-target/quantile10-p50-v5/metrics/model-evaluation.json` 的 `pools.all.ensemble` |
| 解释限制 | 历史选型窗口参与早停；不是独立样本外。n=10为已测网格夏普最高，n=7净年化最高；不据此宣称普遍降噪稳健性 |

直觉约数（以JSON为准）：主格扣费净年化32.05%、波动56.66%、夏普0.5656、全局H5 RankIC 0.099098。禁止以五种子指标均值替代官方合成信号指标。该模型晋升不改变执行层s5及生产使用的历史v2。

#### 1.5.1 历史基线 v3 · M0 H20 t3h5es

`regime-adapt/m0-h20-t3h5es-v1`（`baseline_version: v3`）是 2026-08-22 当日短暂的 Phase M v1 模型基线。配方与历史v2相同，但早停为 `top3_h5_net_ann`。读 `eval_regime_m0_t3h5es/eval_m0h20.json`：约净年化 **+29.7%**、波动 57.6%、夏普 0.52、非扣费 +33.6%、`n_days` 1448。训练 session `regimeadaptfast_m0h20_t3h5es_s{42,1000,2000,3000,4000}` 保留。历史实验的 `baseline_ref` 不改写。

#### 1.5.2 v2 · M0 H20 ES 的历史登记与现行选择

`regime-adapt/m0-h20-t5h5-es-v1`（`baseline_version: v2`）在2026-08-19至2026-08-22曾为Phase M v1模型基线，2026-10-31按用户要求重新选为当前模型，2026-11-07由v5接替。训练标签固定H20、早停为`top5_h5_net_ann`。2026-08-22起官方主格改为top3×h5后，该行改读`eval_regime_m0_labels/eval_m0h20es_k123h2345.json`：约净年化 **+30.2%**、波动58.2%、夏普0.52、非扣费+34.1%、`n_days` 1448；2026净年化约+9.8%。当时主格top5×h5的约数（+28.6% / 56.1% / 0.51，2026 −0.3%）只作历史尺子对照。训练session `regimeadaptfast_m0h20_t5h5es_s{42,1000,2000,3000,4000}`保留。

#### 1.5.3 历史基线 v1 · M0 H20

`regime-adapt/m0-h20-label-v4`（`baseline_version: v1`）是 2026-08-16 至 2026-08-19 的 Phase M v1 模型基线，早停为冻结 499 天次日 RankIC。2026-08-22 起该行官方评估改读 `eval_regime_m0_labels/eval_m0h20_k123h2345.json`（top3×h5）：约净年化 **+29.3%**、波动 56.7%、夏普 0.52、`n_days` 1448；2026 净年化约 +11.0%。当时主格 top5×h5 约数（+29.1% / 55.5% / 0.52，2026 +3.6%）只作历史尺子对照。8/16 的静态 `st_names` 数字、8/20 超额口径约数、以及 `eval_m0h20_st_daily.seedmean.json` 的五种子均值不再作官方口径。历史实验的 `baseline_ref` 不改写。

2026-10-31移除v1独立实验档案与活动登记，其冻结来源记录归入训练目标汇总的`historical_baselines`，继续服务v2历史对照与模型产物保留。历史v1不等于四标签对照中的H20（v3）：后者早停为Top3×H5，不能混用数值或重写来源。

#### 1.5.4 历史基线 v4 · M0 H20 RankIC ES

`regime-adapt/m0-h20-rankices-v1`（`baseline_version: v4`）于2026-08-22获批晋升，2026-10-31起保留为历史研究版本。它沿用H20训练目标，早停为全评估窗H5标签`daily_rank_ic`，不是v1的499天次日RankIC。五种子session `regimeadaptfast_m0h20_rankices_s{42,1000,2000,3000,4000}`保留；官方Top3×H5源JSON `eval_regime_ablation/eval_m0h20_rankices.json`约净年化+30.6%、波动57.8%、夏普0.53、全局RankIC0.0999。历史指标、版本和实验对照均不改写。

### 1.6 Phase M v1 执行层回测基线 s7

本基线服务全A真实执行层研究。2026-12-04 用户明确批准 v5 真阶梯＋广度0.35 接替 s6。模型研究版本v5与执行层版本s7分别管理。仓位控制轨道仍以第1.7节e1为对照，生产仍为历史v2 Top5 TB382。

| 项 | 值 |
|---|---|
| 回测基线版本 | **s7**（2026-12-04，用户明确批准） |
| registry | `baseline/phase-m-v1-bt-v7`；来源 `cohort-ladder/v5b35-s6-full-20261204` 的 `b35` 臂 |
| 冻结模型 | **v5 · H20等样本10档／patience50**，`training-target/h20-quantile10-p50-v5`；五种子 `[42,1000,2000,3000,4000]`；清单 `models/training-target/quantile10-p50-v5/configs/model-manifest.json` |
| 官方信号 | 五种子先做日截面z-score再等权合成，只回测一次连续账户，不平均五次回测指标 |
| 策略 | `ExposureLadderStrategy`，基于 `CohortLadderStrategy`：`topk=3,horizon=5,risk_degree=1.0`，每日新建Top3层，允许同票多层，持满5个交易日到期卖；成交限制下的未卖余量保留 |
| 仓位规则 | 等权全A趋势低于MA60且20日广度小于 **0.35** 时防守；连续3日恢复；正常仓100%、防守仓38.2%；存续层等比调仓；D收盘信号在D+1收盘执行，初始目标仓100% |
| 账户与窗口 | 1,000,000；2020-08-03~2026-12-04，共1538个交易日 |
| 过滤与撮合 | 日频ST、成交额≥1000万、上市≥60日、近60交易日有成交；`market_cn` 涨跌停；收盘成交 |
| 费用 | 买 `9.54e-05`、卖 `0.0005954`、最低5元、100股整手 |
| 基准 | 等权全A，与同窗s6回放使用相同序列 |
| 年化与夏普 | `annualized_return` 为CAGR：累计净值的 `250/n` 次方减1；算术年化为日均扣费收益×250；夏普为算术年化除以日收益样本标准差×√250 |
| 官方指标 | CAGR **30.3459%**、累计 **410.5984%**、夏普 **1.342505**、最大回撤 **−21.1548%**、波动 **21.4576%**；精确值读 `strategies/cohort-ladder/v5-ladder-tb35-s7/metrics/s7_ladder_tb35.json` 的 `ensemble` |
| 冻结配置与来源 | `strategies/cohort-ladder/v5-ladder-tb35-s7/configs/s7_ladder_tb35.json`；模型、预测分段、过滤掩码、行情与原始逐日账户均保留路径/SHA；研究适配器源文按配置中的归档引用恢复到仓库外，不是生产YAML |
| 选型限制 | `historical_selection_window`，窗口已用于模型早停及策略比较，不是独立样本外检验 |

同窗s6回放的夏普为1.323094、CAGR为30.8906%、累计423.8660%、最大回撤−19.8873%。s7夏普高0.019411，CAGR低0.5447个百分点，累计收益低13.2677个百分点，最大回撤深1.2675个百分点。用户确认上述取舍后晋升。s6官方旧窗截至2026-11-26，旧指标保持冻结，同窗差值取[完整配对报告](experiments/strategies/cohort-ladder/v5b35-s6-full-20261204/reports/detail.html)。

总报告维护历史baseline、分年、分风格和实验记录四块，当前行为s7，s1–s6保留历史版本。用 `build_phase_m_v1_bt_report.py` 重建。后续策略研究从最新明确 `current_bt` 读取s7及其v5模型身份，按冻结配置对照，不把生产s6或独立仓位基线e1当成当前策略基线。晋升审计见[审计JSON](experiments/strategies/cohort-ladder/v5-ladder-tb35-s7/docs/promotion.json)。

#### 1.6.2 历史回测基线 s6

s6于2026-11-29晋升，于2026-12-04由s7接替研究current_bt。以下保留晋升时的冻结定义。s6使用v2模型、TopkDropout选股与实盘TB382仓位规则；生产配置仍使用此规则。

| 项 | 值 |
|---|---|
| 回测基线版本 | **s6**（2026-11-29，用户批准晋升实盘 TB382 等槽） |
| registry | `baseline/phase-m-v1-bt-v6`；来源 `topk-dropout/equal-slot-exposure-20261128` |
| 冻结模型 | **历史模型 v2 · M0 H20 ES**：`regime-adapt/m0-h20-t5h5-es-v1`；五种子 `regimeadaptfast_m0h20_t5h5es_s{42,1000,2000,3000,4000}`；早停 `top5_h5_net_ann`，并非 v4 RankIC ES 或研究模型 v5 |
| 官方信号 | 五种子 pred 先做**日截面 z-score**，再等权平均，**只回测这一次** |
| 禁止 | 用五次回测指标的算术平均充当官方数字 |
| 策略 | `ExposureControlledTopkStrategy`：选股 `topk=5,n_drop=1,hold_thresh=1,force_sell_rank=100`；仓位 趋势＋广度 100%/38.2%、`recovery_closes=3`、`breadth_threshold=0.40`、等槽新买+老仓等比 |
| 账户 | 1,000,000 |
| 窗 | 2020-08-03 ~ 2026-11-26 |
| 过滤 | 日频 `st_daily` + 成交额≥1000万 + 上市≥60日 + 近60交易日连续有成交 |
| 涨跌停 | `limit_threshold: market_cn`（主板 9.5%、创业板/科创板 19.5%） |
| 费用 | 买 `9.54e-05`、卖 `0.0005954`、最低5元、100股整手、收盘价成交（当前生产费率） |
| 基准 | 等权全A |
| 总报告 | `backtest/experiments/reports/phase_m_v1_bt_report.html` |
| 官方年化 | **CAGR**：\((1+\text{累计})^{250/n}-1\)。JSON 字段 `annualized_return` |
| 审计年化 | 算术：日均扣费收益 ×250，字段 `annualized_return_arith` |
| 夏普 | 算术年化 /（日收益标准差 ×√250），分子不用 CAGR |
| 官方数字 | 读 `backtest/experiments/strategies/topk-dropout/tb382-equal-slot-s6/metrics/s6_tb382.json` 的 `ensemble`；来源 equal-slot `slots` 账户。直觉约数：CAGR +29.71%、夏普 1.288、回撤 −19.89%、实际均仓 77.72%。以JSON为准，不手填报告数字 |
| 可复核来源 | 持久化JSON保存原结果、日收益CSV、parity YAML 与风格标签的路径及SHA-256 |
| 选型限制 | `historical_selection_window`：2020-08-03~2026-11-26；与 s5 费用、risk_degree、截止日不是同一口径，禁止混比绝对收益 |

**TopkDropout含义**：目标最多5只；普通轮换最多1只/日，并非每天必换。`hold_thresh=1`是普通卖出的最低持有门槛，不是满1天必卖。掉出有效评分前100或个股缺失有效分数时强卖，不占普通 `n_drop`、不受最低持有期限制，但仍须遵守可成交限制。仓位由 TB382 规则给出 100% 或 38.2%，等槽分配新买、老仓等比缩放。

s6保留在历史BT表，冻结配置 `s6_tb382.yaml` 供历史与生产规则对照。2026-12-04起后续研究默认对照第1.6节s7。

### 1.6.0 历史回测基线 s5

`baseline/phase-m-v1-bt-v5` 是 2026-10-29~2026-11-29 的执行层锚点：v2 × TopkDropout `topk=5,n_drop=1,hold_thresh=1,force_sell_rank=100,risk_degree=0.90`，100万、买 0.00021 / 卖 0.00071、窗 2020-08-03~2026-07-31。官方CAGR +34.8%、夏普 1.18、回撤 −33.0%。来源 `regime-adapt/m0h20es-all-top5d1f100-bt`；JSON `backtest/experiments/strategies/topk-dropout/v2-top5-hold-f100/variants/bt-v5/metrics/all_top5d1f100_m0h20es.json`。历史数字不改写，不能与 s6 混比。

**TopkDropout含义**：目标最多5只；普通轮换最多1只/日，并非每天必换。`hold_thresh=1`是普通卖出的最低持有门槛，不是满1天必卖。掉出有效评分前100或个股缺失有效分数时强卖，不占普通 `n_drop`、不受最低持有期限制，但仍须遵守可成交限制。此配置买入金额按卖出后现金的90%分配，不强制每天将总仓位调回90%。

本次晋升依据是用户在历史比较后确认收益、波动与换手的取舍，不是逐维占优：相对 s4，CAGR +34.8%/+26.3%、夏普1.18/1.04、回撤−33.02%/−32.96%、波动29.0%/25.7%、换手73.3/44.3。候选2021～2023收益均低于s4，优势较依赖2025；这些限制随报告保存。晋升不等于实盘激活。

s5的总报告版式、风格标签与历史数字仍按原晋升时点理解；2026-11-29由s6接替，2026-12-04起当前为s7。

### 1.7 仓位控制实验基线 e1

仓位控制轨道 `all_a_exposure` 的正式口径为 `effective_tail5_csi985_v1`。每个候选和对照使用相同的中证全指（SH000985）收盘日历、窗口与大跌日期。主指标为大跌日 F1，辅助披露精确率、召回率、防守日数、大跌日数和混淆矩阵。

- **标签与样本**　只取信号、成交、收益三个收盘都在窗口内的完整区间。将这些区间的指数日收益由低到高排序，前 `ceil(0.05 × N)` 天为大跌日，同收益按日期先者优先。其余日期也进入混淆矩阵。大跌日通过事后排序确定，只用于评分。
- **防守时点**　D 收盘生成信号，D+1 收盘执行，首次完整承担 D+1 至 D+2 的指数收益。每个收益日按区间起点已经生效的防守状态记预测正类，连续防守按交易日分别计数。前一收盘刚产生的预警可单列诊断。
- **选型**　以同口径、同窗的完整计数计算 `F1 = 2TP / (2TP + FP + FN)`。候选的未舍入 F1 严格更高才优于当前对照，平分保留当前对照。展示精确率和召回率以解释取舍，版本变更按 1.4 节确认。历史选型窗与独立验证窗须明确标注。

本次在已复评的 e1 和 e2 之间，用户选定 e1 为当前 Benchmark（`baseline/market-exposure-tb382`，最新登记 `current_exposure: true`）。两版均连续 3 日恢复，正常仓 100%、防守仓 38.2%。正式窗为 2020-08-03 至 2026-11-26，可评分收益日从 2020-08-05 开始，合计 1,530 天，其中大跌 77 天。

| 版本 | 广度阈值 | 命中 / 防守日 | 精确率 | 召回率 | 大跌日 F1 |
|---|---:|---:|---:|---:|---:|
| **e1 · 当前** | 0.40 | 37 / 540 | 6.85% | 48.05% | **0.1199** |
| e2 | 0.50 | 41 / 623 | 6.58% | 53.25% | 0.1171 |

2026-11-29 的 e2 是原网格按次日任意下跌选出的历史版本。旧标签为 D 至 D+1 指数收益小于零，原全窗 1,531 个标签，e1 / e2 的原 F1 分别为 0.4114 / 0.4374。两套指标分别展示。详见[大跌日对照与逐项计数](experiments/strategies/topk-dropout/exposure-net-timing-20261202/supplements/tail-prf/reports/detail.html)和[仓位控制总报告](experiments/reports/market_exposure_report.html)。

#### 1.6.1 历史回测基线 s1 / s2 / s3 / s4

`baseline/phase-m-v1-bt-v1` 是 2026-08-19 当日的执行层锚点：修复后的 M0 H20（RankIC 早停）× top5d1 均值信号回测。`baseline/phase-m-v1-bt-v2` 是 2026-08-19~2026-08-22 的锚点：M0 H20 ES × top5d1（`hold_thresh=1`，无强制卖出）。`baseline/phase-m-v1-bt-v3` 是 2026-08-22~2026-08-23 的锚点：M0 H20 ES × TopkDropout `topk=5, n_drop=1, hold_thresh=5, force_sell_rank=100`（对 s2 逐维占优：CAGR +30.1%/+23.1%、夏普 1.06/0.86、回撤 −34.7%/−39.2%）。三者晋升后均保留在历史 baseline 表，不改写数字。

`baseline/phase-m-v1-bt-v4` 是 2026-08-23~2026-10-29 的执行层锚点：模型 v4 RankIC ES 五种子均值信号 × `CohortLadderStrategy(topk=3,horizon=5,risk_degree=0.90)`，100万原费用；每日买当日top3、允许同票多层、持满5个交易日到期卖。其晋升依据是规则对齐模型主格，不是对s3逐维占优。官方CAGR +26.3%、夏普1.04、回撤−33.0%、换手44.3；原JSON `backtest/result/phase_s_regime/all_ladder_k3h5/m0h20rankices.json` 保留，报告使用持久化副本，不改写历史数字。2026-08-28延长窗仍是单独诊断。

---

## 2. 迭代模式

```
Phase M（模型迭代）            Phase S（策略迭代）
改：特征/标签/模型/超参    →    改：策略类型/参数/调仓规则
冻结：B4-S 策略                冻结：Phase M 选出的最优模型
指标：IC / RankIC              指标：扣费绝对夏普 / 年化 / 回撤 + Alpha/Beta；晋升前必看邻域 IR P25
                    ↑ 当前已切换，冻结 B6-M ↑
```

- Phase M 配置必须使用 `run.mode=train_only`，只训练并保存模型；**不得随模型训练自动运行策略回测**。如确需参考策略回测，必须在模型评估完成后使用冻结模型另行运行，且 B4-S 参数原样不变，结果不参与 Phase M 选型。
- Phase S 期间**不重训模型**：模型只允许从 `backtest/models/baselines/<model-ref>/manifest.json` 解析，逐项校验 baseline ID、目录边界、文件大小与 SHA-256；不得从 `mlruns/`、历史 `backtest/result/` 或实盘目录隐式寻找替代模型。每个 model-ref 使用 manifest 指向的单一冻结 artifact 生成预测，并在同一份冻结分数上比较策略，不做多种子集成。
- 同时改模型和策略的实验结果**不予采信、不进 registry**。
- Phase M v1（全A / regime-adapt）是独立的模型迭代轨道：只改模型，用第 5.1.2 节口径；不套用上图 CSI1000 Phase S 的 B4-S 冻结策略选型，也不把 B6-M 从 CSI1000 轨道撤下。

---

## 3. 数据与时间划分（固定）

### 3.1 时间划分

| 分段 | 区间 | 用途 |
|---|---|---|
| 训练集 train | 见 3.2，止于 2020-01-10 | 拟合模型 |
| 评估集 valid | Phase M：2020-01-13 ~ 2021-07-15；Phase S 仅历史审计/复现 | Phase M 早停、调参、中间筛选；Phase S 不作新选型 |
| 测试集 test | Phase M：2021-07-16 ~ 2026-07-16；Phase S：2021-07-16 ~ 2026-07-31（仅历史审计/复现） | Phase M 最终评估（禁止参与任何调参决策） |
| Phase S 全历史 full | CSI1000：2020-01-13 ~ 2026-07-31 | 策略比较与选型；`full_history_in_sample`，非样本外检验 |

handler 时间：`start_time=2003-01-02`，Phase M `end_time >= 2026-07-16`、Phase S `end_time >= 2026-07-31`，`fit_start_time/fit_end_time` = 对应池的 train 区间。

**Phase M v1 评估窗（与上表 CSI1000 轨道不同，必须分开写）**：常用评估窗为 **2020-08-03 ~ 2026-07-31**，训练窗为 **2004-01-02 ~ 2020-07-31**。该窗口由用户在本轨道中已使用，并于 2026-08-16 批准写入本规范。CSI1000 轨道的 valid/test 硬约束（test 截止 2026-07-16）不变；禁止把 Phase M v1 数字与 CSI1000 Phase M test 数字直接对比。

### 3.2 四个训练/测试池

| 池 | instruments | train 起点 | train 终点 | benchmark |
|---|---|---|---|---|
| CSI300 | `csi300` | 2006-01-02 | 2020-01-10 | SH000300 |
| CSI500 | `csi500` | 2016-01-02 | 2020-01-10 | SH000905 |
| CSI1000 | `csi1000` | 2016-01-02 | 2020-01-10 | SH000852 |
| 全A | `all` | 2006-01-02 | 2020-01-10 | 中证全指 SH000985 本地无数据，训练/回测配置暂用 SH000300 占位（Phase M 只看 IC/RankIC 不受影响；全A 策略回测结论仅供参考） |

- **默认训练池 = 基线训练池 CSI1000**（train 2016-01-02 ~ 2020-01-10）；**默认测试集 = csi1000 / csi300 / csi500**，其中 CSI1000 为研究主目标池。用同一个训练好的模型分别打分评估（跨池推理只需取数打分，无需重训）。
- **全A**：暂不纳入默认测试矩阵；若实验显式要求评估全A，剔除评估日距该股数据起始不足 60 个交易日的股票（次新股）；ST / 退市整理期一律按日频名单 `scripts/data_collector/tushare/st_daily.csv` 剔除（`eval_ic_multi_pool.py` 默认启用，缓存缺失则退出）。
- 上表中其余池的训练配置仅用于**训练样本类实验**（direction 如 `train-data`：更换训练池、调整训练起点、样本加权等）；此类实验须在 registry 中注明所用训练池，并与相同训练池的基线组对比。
- Phase S 默认在**研究主目标池**（当前 CSI1000）的连续全历史 `full` 段（2020-01-13 ~ 2026-07-31）执行比较与选型；`valid` / `test` 只供历史审计或复现，其余池作稳健性参考。所有 full 结果必须标注 `full_history_in_sample`，不得表述为样本外检验。当前 Mac 实盘是独立的全A Top5 配置；研究目标池变更不自动切换实盘配置或改写历史 B1。

### 3.3 种子

Phase M 固定 5 个种子：`[42, 1000, 2000, 3000, 4000]`。不得增删或挑选种子；不得只报最优种子。CSI1000 历史轨道报告 5 种子指标均值与标准差。Phase M v1 官方主格是五种子**合成信号一次评估**，不是五种子指标均值；逐种子格子只作稳健性。Phase S 不重训、不重新选种子，统一使用 `backtest/models/baselines/` 中 manifest 已冻结的单一 artifact。

### 3.4 Post-2020 固定截点成对实验（一次性批准协议）

用户于 2026-07-31 明确要求：后续实盘目标改为当前研究最优模型，并允许在已选定的 `rankic-es-lr010` 超参版本上继续研究 2020 年后的训练样本。为避免把 2021-2026 同时作为训练和测试，批准以下一次性 forward 协议：

| 分组 | train | valid | test |
|---|---|---|---|
| stale control | 2016-01-02 ~ 2020-01-10 | 2023-01-03 ~ 2024-06-28 | 2024-07-01 ~ 2026-07-16 |
| post-2020 expanded | 2016-01-02 ~ 2022-12-30 | 2023-01-03 ~ 2024-06-28 | 2024-07-01 ~ 2026-07-16 |

协议约束：

1. 两组均使用 `model-hyperparam/valid-rankic-search-v1` 已冻结胜者的完整结构与超参；除 train 终点及对应 handler `fit_end_time` 外不得改变模型变量。
2. 两组均在 CSI1000 训练，使用固定五种子，并在共同 test 上评估 csi1000/csi300/csi500。结论只按两组在同一 forward test 上的成对差异给出，不得把 forward 数值直接与原 B5 的 2021-07-16 ~ 2026-07-16 数值比较。
3. early stopping 仍使用固定次日 valid 日 RankIC；为防标签跨入 test，有效 valid 锚点固定为 2023-01-03 ~ 2024-06-26（valid 最后两个交易日不作为早停样本）。训练 H40 标签继续由 `PurgedHorizonDataset(label_horizon=40)` 清除边界样本。
4. test 不参与早停、调参或二次筛选。两个分组、配置哈希及结论规则必须在训练前写入冻结协议清单；实验完成后，无论结果好坏都须登记 registry 并更新 HTML。
5. 该协议不改变 B5 v1.0 基线定义，不自动提升研究基线，也不直接切换实盘。registry 行必须同时标记 `evaluation_comparable_to_baseline: false` 与 `cleanup_retention_eligible: false`，清理器不得把该 forward 指标用于当前 baseline 候选排序。
6. 若 expanded 组胜出，生产重训、DoubleEnsemble 实盘推理适配、shadow/SIMULATE 与切换仍是后续独立步骤；不得用本协议的 test 继续调 production 模型超参。

该成对实验最终为 `inconclusive`，只回答“加入 post-2020 样本是否改善共同 forward 窗口”。B6-M 的提升来自此前冻结的 valid 超参选择及原始 test 评估，**不是**由该 forward 结果驱动；B6-M 训练窗口仍固定为 2016-01-02 ~ 2020-01-10。

---

## 4. 运行矩阵

一个模型变体的默认评估 = 基线训练池（CSI1000）× 5 种子训练（5 次训练），训练好的模型在**默认 3 个测试集**（csi1000/csi300/csi500）上打分评估（仅推理，无需重训）。

- Phase M 的 5 次训练统一使用 `backtest/scripts/train/run_backtest.py` 的 `train_only` 模式；该模式只创建 train recorder 和 `trained_model`，不创建 SignalRecord、PortAnaRecord 或 backtest recorder。
- 除非实验设计中**事先明确**只评估特定测试集，否则不得省略默认三指数中的任何一个；全A 默认不跑。
- 训练样本类实验：训练池由实验设计决定，种子数（5）与默认测试集（3 指数）要求不变。

---

## 5. 指标与报告要求

暂不设固定通过门槛：agent 负责按统一口径产出对比数据，**是否采纳/提升基线由用户判断**；agent 不得自行宣布"通过"或修改基线。

### 5.1 Phase M（模型迭代）

仓库内有两套 Phase M 口径，按轨道选用，**禁止混报**。统一计算入口都是 `backtest/scripts/evaluate/eval_ic_multi_pool.py`，不得各自手写实现。

#### 5.1.1 历史轨道（CSI1000）：IC / RankIC

CSI1000 研究轨道的历史 Phase M 口径：test 段逐日截面 IC / RankIC 的时间均值，以及 ICIR / RankICIR（均值/标准差）。每个测试集先对 5 种子取均值。评测标签固定为默认 `Ref($close, -2)/Ref($close, -1) - 1`，**与训练标签无关**——这样不同标签设计的实验在同一把尺子下可比。该轨道报告入口仍是 `report.html`。

#### 指标含义与关注优先级

| 优先级 | 指标 | 含义 | 怎么用 |
|---|---|---|---|
| **最高优先（主指标）** | **RankIC** | 预测分数与真实收益的截面 Spearman 秩相关时间均值 | 直接对应选股排序能力（Topk 吃的是排序）；先看各测试集 RankIC 是否相对当前基线整体抬升 |
| **次优先** | **RankICIR** | RankIC 均值 / RankIC 标准差 | 排序信号的时间稳定性；均值升但 RankICIR 明显下降说明信号不稳 |
| 参考 | IC | 截面 Pearson 相关时间均值 | 对极端值更敏感，作辅助对照 |
| 参考 | ICIR | IC 均值 / IC 标准差 | Pearson 口径下的时间稳定性 |

读表顺序：同一方向内先看研究主目标池 **CSI1000 RankIC** → 再看 **CSI1000 RankICIR** 是否同步改善 → 最后用 CSI300 / CSI500 确认不是以严重牺牲跨池泛化换取主池提升。

**报告要求**：
1. 每个测试集给出 5 种子均值（HTML 以一指标一列展示，便于横向对比）；
2. 附研究主目标池（CSI1000）测试集上的逐种子成对比较结果（`backtest/scripts/evaluate/eval_protocol.py: pairwise_win_count`）作为稳健性参考；
3. 不得只报最优种子或只报表现好的测试集。

#### 5.1.2 现行全A 轨道：Phase M v1

现行全A / regime-adapt **模型迭代**使用本口径。统一计算入口仍是`backtest/scripts/evaluate/eval_ic_multi_pool.py`。**取消北极星**。主格：**五种子日截面z-score等权合成后再算top3×h5**。当前该轨道模型基线为 **v5（H20等样本10档／patience50，Top5早停）**（第1.5节）；评估主格仍为Top3×H5。执行层回测仍是独立对照（第1.6节），不得与主格×238/h直接相减。

合成方式由 `ensemble_preds.blend_score_series` / `eval_ic_multi_pool.official_head_from_preds` 计算，结果写入 eval JSON 的 `pools.<pool>.ensemble`。`seed_mean` 仍保留五种子指标算术平均，只作稳健性，**不得**作为总报告第 1～3 块或 registry 官方 `metrics`。

**主指标**（总报告第 1～3 块展示这些）：

| 优先级 | 指标 | 含义 |
|---|---|---|
| 主指标 | 扣费净年化 | 主格 top3×h5 头部等权绝对收益，扣费后按 ×238/h 年化 |
| 主指标 | 扣费波动 | 绝对收益序列 HAC 年化标准差 |
| 主指标 | 扣费夏普 | 净年化 / 波动 |
| 主表次列 | 非扣费年化 | 未扣交易成本的头部绝对年化 |
| 主表次列 | 日换手 | 见下方定义 |
| 主表次列 | 全局 RankIC | 官方合成信号、全宇宙、h5 标签的日 Spearman 均值（`ensemble.h5.rank_ic_mean`）；只进第 1 块，不铺进分年/分风格 |

**子维度**（一律只读主格 top3×h5，禁止再叉乘 k×h）：

- 总报告第 2 块 / 实验详细报告分年：2020–2026，每个指标一张表，列=年
- 总报告第 3 块 / 实验详细报告分风格：D / F / T，每个指标一张表，列=风格
- 全期网格 `k∈{1,2,3,4,5} × h∈{2,3,4,5}` 只可作详细 HTML 的全期稳健性表，**不得**铺进分年或分风格

**过滤**（评估宇宙；top-k 与等权基准同口径）：

1. ST 日频名单：`scripts/data_collector/tushare/st_daily.csv`（Phase M 评估默认启用，可用 `--st-daily` 覆盖路径；缓存缺失则退出）。来源 Tushare stock_st（按交易日，2017-01-03 起）+ namechange（区间展开，回溯至 1999，并用 stock_basic.delist_date 覆盖退市整理期）；同名含「退」的整理期股票一并剔除。回测与实盘发布查同一份缓存。
2. 成交额 ≥ 1000 万：本地无 `$amount`，用 `$volume × ($close/$factor) × 100`
3. 上市 ≥ 60 交易日
4. 另保留 t+1 涨停/零量剔除（`--exclude-limit-up`）；封板阈值与回测同一套 `market_cn`（主板 9.5%、科创板 19.5%、创业板 2020-08-24 起 19.5%）
5. **前视窗必须完整落在评估窗内**：标签在日 t 记入 t+1→t+h+1 的收益，故末端 h+1 个评估日的平仓日越出窗口，其收益在窗口内无法兑现，一律截断（`eval_ic_multi_pool.label_window_cutoff`，截断日写入 JSON 的 `label_window_cutoff` 供审计）。不截断会让评估偷看窗口外行情：2026-07 末 6 天（权重 4.3%）曾贡献当年头部收益的 77%，把 2026 净年化从 −0.2% 抬到 +38.0%，即主格与执行层回测 35pp 缺口的全部来源（v2.12 修复，见 LESSONS 2026-08-22）。

**日换手** = 相隔 h 日的单边换手 / h（h=5 全换仓 → 日换手 20%）。年化成本 = `238 × 日换手 × 0.092%`（买 0.021% + 卖 0.071%）。

训练：全A 长窗 2004-01-02 ~ 2020-07-31；评估窗常用 2020-08-03 ~ 2026-07-31；固定 5 种子 `[42, 1000, 2000, 3000, 4000]`。

**报告要求**：

1. 总报告 `phase_m_v1_report.html` 固定四块，由 `build_phase_m_v1_report.py` 生成，禁止手工编辑、禁止按 direction 分表：
   1. **历史 baseline**：每个曾晋升的模型基线一行，版本号 `v1`、`v2`、…（当前基线标「当前」）。主格五指标 + 全局 RankIC + 详细报告链接。
   2. **分年**：每个主指标一张表，行=baseline 版本，列=2020–2026；只读 top3×h5。
   3. **分风格**：每个主指标一张表，行=baseline 版本，列=D / F / T；只读 top3×h5。
   4. **历史实验记录**：一次实验一行（日期 / 名称 / 假设 / 详细报告链接），不含与 baseline 混排的指标对比。`state=archived` 或无 `phase_m_protocol=v1` 的行不进入此块。
2. 每个实验另有详细 HTML：主指标必须是 top3×h5；分年/分风格同样只报这一格。全期 k×h 网格可保留作稳健性，不得再叉乘进分年/分风格。registry 行须带 `phase_m_protocol: "v1"` 与 `detail_report`；baseline 行另须带 `baseline_version`。
3. 数字从 eval JSON 的 `ensemble`（无则回退 `seed_mean`）/ registry `metrics` 读取，禁止手写死数字。
4. 不得与 CSI1000 轨道的 IC/RankIC 或 Phase S 回测数字混排。无 `phase_m_protocol=v1` 的历史 regime-adapt 行不进入总报告。
5. 未按现行日频 ST 重评的侧翼模型（H1/H2/H3/H5/H10/H40、feat、sample 等）已归档，不得再写回总报告对比表。
6. 禁止用五种子指标均值当官方主格；也禁止拿 Phase M 主格净年化（×238/h）和执行层回测 CAGR / 算术年化并排当同一列。

#### 5.1.3 Phase M 头部 与 执行层回测：对齐规则（强制）

两条线**不是同一个组合**，任何跨线对比必须先做以下三步，否则数字无意义（2026-08-19 定，起因是 2025/2026 出现 50pp 量级的假缺口）：

| 维度 | Phase M 头部 | 执行层回测 |
|---|---|---|
| 收益含义 | **绝对**（头部等权 h 日前瞻收益） | **绝对**（账户净值） |
| 年化 | `mean × 238 / h`（算术，标签是 h 日收益） | 主数字 **CAGR**（累计净值 \(^{250/n}-1\)）；算术 `mean × 250` 只作审计 |
| 基准 | 过滤后可成交池等权（剔 ST/小额/新股/t+1 涨停） | `bench_ew_all.csv` 全池等权（不过滤） |
| 持有期 | 满 h 个交易日**到期必卖** | 当前s7：满5个交易日到期卖，遵守成交限制；历史s5/s6为TopkDropout，无固定到期 |
| 入场只数 | 每天等权 k 只 | 当前s7：每日Top3新层、允许同票多层，按趋势＋广度0.35控制目标仓位100%/38.2% |

两边都是绝对收益后，仍须对齐时间单位才能比数量级；**不得**把 Phase M 的 `×238/h` 和回测 CAGR（或算术 ×250）直接相减。JSON 里仍保留 `ann_excess` 作审计，报告不读。

s7与历史s4均采用Top3×H5真阶梯，**主格 ×238/h 净年化仍不能用来预期回测 CAGR**；s7另有仓位控制。年化定义、基准宇宙、费率与可成交性须分别说明。要评估某个执行层策略，只能跑那个策略本身。

### 5.2 Phase S（策略迭代）

**报告主展示口径**（与 `strategy_stability_report.html` baseline 表一致）：扣费绝对收益年化、夏普、Alpha、Beta、基准涨幅、卡玛、年化波动、最大回撤、年化单边换手。经 `strategy_stability_metrics` 汇总的回测（Phase M v1 执行层、regime Phase S）主年化为 **CAGR**，算术年化只作审计；夏普分子仍是算术年化。CSI1000 邻域表仍读 Qlib 既有字段，不在本次改写。

**邻域选型 / 报告口径**：

| 角色 | 指标 |
|---|---|
| 报告主指标（自身点行） | 扣费绝对收益夏普 / 年化（及 Alpha/Beta/基准涨幅等） |
| 邻域行 | 与自身点行**同名同列**的绝对收益指标，取值均为轴向邻域内该指标的 P25 |
| 邻域实验排序键（不单独占 baseline 表列） | 邻域扣费超额 IR P25（`neighbor_ir_p25`） |
| 副指标 | 扣费超额 IR / 年化 / 最大回撤、换手（登记审计） |

说明：邻域行展示的是**邻域分位指标**，不是把自身点再抄一行；读表时上行看尖峰、邻域行看局部平坦度。baseline 表**不再**单独展示「邻域 IR P25」列/行。

**选型与报告要求**：

1. 首先校验所评估 model-ref 的 baseline manifest、模型路径与 SHA-256；记录 raw prediction 路径、SHA-256、精确索引覆盖、handler/config SHA 与数据版本。Phase S 不做多种子集成。
2. 策略网格、主指标与并列规则须在运行前预登记；在 CSI1000 `full` 段（2020-01-13 ~ 2026-07-31）对当前策略 baseline 与全部预登记候选作统一比较和选型。该比较必须显式标注 `full_history_in_sample`，不得表述为样本外检验。
3. 将 full-period 比较、胜者、baseline 对照、扣费绝对收益指标（含 Alpha/Beta/基准涨幅）一并登记到 registry，并从 registry 重建唯一活动的 Phase S 报告 `strategy_stability_report.html`；baseline 表必须含自身点行 + 邻域行（同列、邻域行取绝对指标 P25，无单独邻域 IR P25 列）；邻域段展示列与 baseline 绝对收益列一致；不得再把 `valid` 冻结胜者和一次性 `test` 打开作为新 Phase S 的选型流程。
4. **晋升门**：任何策略晋升为研究 baseline 前，必须先计算并展示其邻域行（`neighbor_metrics_p25`），写入 registry，且经用户确认；禁止仅凭单点绝对夏普/年化晋升。
5. 新 Phase S 方向使用 `baseline_ref: B4-S v1.0`，并准确填写 `frozen_model_ref: B6 v1.0`。若未来更换冻结模型，须在该模型上重新建立策略对照锚点，不得跨模型复用数值。

### 5.3 历史教训

- 单种子单次运行的 IR 差异可达 ±0.3 以上（见 `20260718_115728_label_horizon_multiseed` 的归因分析），top10 集中持仓会放大信号噪声——**任何单种子结论无效**。
- 5 种子均值 + 成对胜出是 CSI1000 历史轨道当前成本下的最低置信要求；仍不足以支撑绝对收益承诺，只用于相对淘汰。Phase M v1 官方主格改为合成信号一次评估后，逐种子均值不再是官方数字。

---

## 6. 实验登记规范

### 6.1 命名

- 实验方向（direction）：短横线小写，如 `label-design`、`feature-ablation`、`model-arch`、`strategy-sweep`、`train-data`。
- 实验 ID（exp_id）：`<direction>/<变体名>`，如 `label-design/cum_h10`、`baseline/b0-m`、`train-data/csi1000`。
- 实验档案：模型放在 `backtest/experiments/models/<类型>/<简名>/`；策略按执行规则放在 `strategies/<规则族>/<简名>/`，同类参数组的源实验放在 `<规则族>/<组名>/variants/<变体>/`。`metadata.json.archive_path` 声明实际位置，原exp_id不变，元数据明确kind、track、experiment_type、资产和共享依赖；显式别名兼容历史路径。组使用 `entity_type: experiment_group`，不代替源实验登记或取得晋升资格。不改写历史phase字段。
- 实验独有配置放在所属源实验的 `configs/`，文件名含变体与种子，保持冻结配置原字节及SHA。共享研究基线和通用模板继续保留权威配置；实盘parity统一在 `backtest/experiments/_shared/deployment-parity/`，生产配置直接引用，不依赖某次实验或参数组。
- `config_loader` 支持新完整路径、唯一文件名以及 `_catalog/path_map.json` 中明确登记的旧路径别名；不通过文件名猜测已清理的产物。
- 结果目录：`backtest/result/<时间戳>_<变体名>/`（run_backtest.py 默认行为，note 字段填变体名）。

### 6.2 registry（必填）

每个实验（含判负的）完成后，向 `backtest/experiments/registry.jsonl` 追加一个实验事件。
登记入口统一使用 `backtest/scripts/register/experiment_registry.py`：当前 JSONL 为轻量事件索引，
完整 JSON 保存在所属实验的 `records/<SHA-256>.json`。v3 索引保留按原 exp_id 构造的逻辑 `detail_path`，通过明确的路径别名解析分类后的实际位置，按原文件字节校验 SHA-256；共享入口自动维护目录元数据。人工分析结论写入元数据 `analysis`，不替代正式登记结论，不改变指标或晋升授权。
旧完整内联行、v1 和 v2 索引仍兼容；统一读取器返回完整事件，不去重、不改变历史顺序。迁移不重新序列化历史详情或修改其中的来源审计路径。
索引、详情均为长期登记记录，不参与运行产物清理；详情缺失、哈希或元字段不一致时必须报错。
存储格式与迁移校验说明见 `backtest/experiments/README.md`。以下为完整逻辑事件示例，字段要求不变：

```json
{
  "exp_id": "label-design/cum_h10",
  "direction": "label-design",
  "phase": "M",
  "date": "2026-07-18",
  "hypothesis": "10 日累计标签比 1 日标签信噪比更高，预期 RankIC 提升",
  "baseline_ref": "B1 v1.0",
  "seeds": [42, 1000, 2000, 3000, 4000],
  "train_pool": "csi300",
  "test_pools": ["csi300", "csi500", "csi1000"],
  "data_version": "2026-07-16",
  "configs": ["backtest/configs/label-design/cum_h10/csi300_lgbm_cum_h10_s42.yaml"],
  "result_dirs": ["backtest/result/20260718_122513_ms_cum_h10_s42"],
  "metrics_summary": {"csi500": {"rank_ic_mean": 0.061, "rank_icir": 0.45}},
  "conclusion": "regress",
  "note": "RankIC 全测试集低于 B1，判负"
}
```

字段要求：
- **`hypothesis` 必填，且必须在实验开跑前写好**（改了什么、预期哪个指标为什么会变好）；事后只按该口径解读结果，防止"事后找亮点"。
- **`baseline_ref` 必填**：写明对照的 baseline 版本（当前如 `B1 v1.0`）；同一 `direction` 内不得混用多个版本。HTML 该方向表第一行即此版本对应的 baseline 指标。
- **`data_version` 必填**：填当时数据日历的最后交易日（`eval_ic_multi_pool.py` 输出中自动带出）。数据前复权重标定不改变 Alpha158 特征值（全部为比值形态），但历史修正/补数会轻微改变截面构成，此字段用于事后解释不同时间实验结果的差异，无需做数据快照。
- Phase S 行另须填写 **`frozen_model_ref`**、manifest/模型/预测 artifact 与 SHA、selection segment、**`evaluation_mode: full_history_in_sample`**、冻结策略参数、费率、benchmark 及三项扣费指标；模型必须来自 `backtest/models/baselines/<model-ref>/manifest.json`。新 Phase S full-period 行缺少该 `evaluation_mode` 不得登记为完成的选型结果。
- Phase M v1行另须填写 **`phase_m_protocol: "v1"`**、`baseline_ref`（当前为`training-target/h20-quantile10-p50-v5`，该基线行写`self`）、`detail_report`，以及主格主指标（`net_ann` / `net_ann_vol` / `net_sharpe` / `ann` / 日换手`turnover`；可选`rank_ic_mean`）。baseline行另须`baseline_version`（历史版本v1 / v2 / v3 / v4，当前v5）；当前选择按最新显式`current_baseline: true`事件，不按最大版本号推断。归并的v1来源只作历史引用，不恢复活动实验。历史实验的`baseline_ref`不改写。

### 6.3 mlruns 与 result 清理（强制，防磁盘打爆）

**当前平台范围补充（2026-11-01用户明确要求）**：对现存全A实验归档，result保留按当前平台维护的全部实验、历史Benchmark和现存模型/预测依赖，而非仅版本化基线。使用`--result-retention platform --only-result`查看计划，确认后同命令加`--apply`。必要的现存模型缺失、输入SHA不符或路径不安全时拒绝删除；本轮前已缺的普通历史产物只告警并保留来源。下文无参数命令仍描述旧基线模式，其CSI门禁与mlruns规则保持原定义。

`mlruns/` 与 `backtest/result/` 默认 gitignore，训练、预测和回测会持续堆积 artifact。**每次实验收尾（无论成败）都必须在 registry 和 HTML 更新后运行统一清理**：

```bash
/opt/anaconda3/envs/qlib/bin/python \
  backtest/scripts/maintenance/cleanup_experiment_artifacts.py
# 确认 dry-run 白名单与删除列表后：
/opt/anaconda3/envs/qlib/bin/python \
  backtest/scripts/maintenance/cleanup_experiment_artifacts.py --apply
```

清理器以 registry 为唯一选择依据，按**完整五种子实验组**保留，不得按 test 结果挑单个 seed。

代码与训练原件位于不同工作区时，显式指定真实产物根与权威 registry；不自动搜索相邻目录。2026-10-30 已将必要研究原件迁入生产根并移除旧 `qlib_exp` 工作区，当前只读核对命令为：

```bash
/opt/anaconda3/envs/qlib/bin/python backtest/scripts/maintenance/cleanup_experiment_artifacts.py \
  --repo-root /Users/yuxianqi/Project/qlib \
  --registry /Users/yuxianqi/Project/qlib/backtest/experiments/registry.jsonl
```

以上仍是 dry-run；任何根缺失必要训练原件时报错是保护行为。迁移清单与元数据重定址见 `backtest/experiments/_catalog/audits/repository_migration_20261030/`，历史来源字符串保持审计语义。Phase M v1 按第 1.5 节保留版本化历史模型基线的完整五种子，执行层另保护当前 BT 的模型依赖和官方 ensemble；不能套用 CSI1000 的候选排名删除。旧 `plan_artifact_cleanup.py` 入口使用同一计划，有保留错误时拒绝导出删除脚本，实际执行时仍重新验证。

**长期保留组**：

1. 当前 Phase M baseline 五种子组；
2. 当前 baseline 下超过 baseline 的最佳 Phase M 候选五种子组，最多一个；没有合格候选则不保留候选；
3. 实盘单模型继续存放于 Git 跟踪目录，由 `live_trading/configs/csi300_topk10_live.yaml` 引用，不依赖 result session。

**Phase M 候选资格与排序**：

- CSI300、CSI500、CSI1000 三池五种子平均 RankIC 必须全部严格高于当前 baseline；
- baseline 与候选用于比较的 RankIC/RankICIR 必须是有限数值；NaN、Infinity 或缺失指标不得参与保留决策；
- 合格候选先按 CSI1000 RankIC 增量排序；
- CSI1000 RankIC 增量相同时，以 CSI1000 RankICIR 增量作为并列规则；
- 上述两项仍相同时，以三池 RankIC 平均增量作为第二并列规则；
- Phase M 与 Phase S 指标不可混排。当前清理器只自动评选 Phase M；进入 Phase S 前须先为第 5.2 节三项策略指标补齐独立 baseline/候选 schema 与清理测试，不得套用 RankIC 规则。

Phase S 的预测与回测 bundle 使用独立 retention schema：只长期保留 registry 中最新、显式 `cleanup_retention_eligible: true` 的策略 baseline 锚点所引用的 CSI1000 full-period 正式比较 session；历史 valid/test 扫参、旧策略 baseline、诊断回测不长期保留运行目录。单一冻结模型校验、精确预测覆盖校验及清理测试必须持续通过。

**`mlruns/` 保留内容**：

- 当前 baseline 与最佳候选仍存在的 train recorder（含 `artifacts/trained_model`）；
- 删除所有 backtest recorder、落选/失败 train recorder、未知历史实验和 `.trash/`。

**`backtest/result/` 保留内容**：

- 当前 baseline 与最佳候选 registry 行引用的五种子 session；
- 删除其他所有 session，包括判负、未超过 baseline、中途失败和已被更优候选替代的目录。

registry 中的历史 `result_dirs` 字符串允许指向已清理目录，它们是审计记录而非永久文件承诺。以下 Git 跟踪摘要永不参与清理：`registry.jsonl`、各实验的 `records/*.json` 与 `metadata.json`、配置、指标摘要、文档和 HTML 报告，以及 `_shared/`、`_catalog/audits/` 中的长期证据。

清理脚本默认 dry-run，只有显式 `--apply` 才删除；删除目标必须是 `mlruns/` 或 `backtest/result/` 的直接子目录。保留组必须具有规范中的完整五种子列表、五个现存 result session，且每个 session 能唯一解析到成功的 train experiment；任一条件不满足时脚本必须阻止全部删除。提升 baseline 后，旧 baseline 仅在仍是最佳候选时保留，否则由下一次清理删除。

---

## 7. HTML 报告规范

- `backtest/experiments/reports/report.html` 由 `backtest/scripts/report/build_experiment_report.py` 从 `registry.jsonl` 自动生成，是 **CSI1000 历史 Phase M（IC/RankIC）** 的规范入口；**不是 Phase S 的活动报告，也不是 Phase M v1 入口**。registry 仍是唯一数据源，禁止手工编辑 HTML。
- CSI1000 Phase M 报告顶部自动生成目录与指标说明；每个方向一张表，表格第一行固定为对应 baseline，指标为 4 项（RankIC / RankICIR / IC / ICIR）× 3 指数。带 `phase_m_protocol=v1` 的行不进入此报告。
- `backtest/experiments/reports/phase_m_v1_report.html` 由 `backtest/scripts/report/build_phase_m_v1_report.py` 从 registry 生成，是 **Phase M v1 模型评估总报告入口**。固定四块：历史 baseline 版本表、分年表、分风格表、历史实验记录。禁止按 direction 分表，禁止手工编辑 HTML。每个实验另有详细 HTML。
- `backtest/experiments/reports/phase_m_v1_bt_report.html` 由 `backtest/scripts/report/build_phase_m_v1_bt_report.py` 从 registry 生成，是 **Phase M v1 执行层回测总报告**。官方数字必须来自五种子均值信号单次回测（`report_kind=phase_m_v1_bt_baseline` / `phase_m_v1_bt`）。禁止与 CSI1000 `strategy_stability_report.html` 混排。
- `backtest/experiments/reports/strategy_stability_report.html` 是**唯一活动的 Phase S 报告**，由 `backtest/scripts/report/build_strategy_stability_report.py` 从 registry 生成。每次 Phase S full-period 登记后必须重建它，并显著展示 `evaluation_mode: full_history_in_sample` 与非样本外声明。
- 无效实验也要登记并保留在相应报告中，避免重复试错。
- 历史报告 `build_benchmark_html.py` 仅作为规范生效前旧实验的存档，不再新增内容。

---

## 8. 标准执行流程（checklist）

CSI1000 轨道 Phase M 已以 B6-M 收尾。该轨道 Phase S checklist：

```
[ ] 1. 从 `backtest/models/baselines/<model-ref>/manifest.json` 校验单一冻结模型；生成并冻结 raw predictions（路径 + SHA + 精确覆盖）
[ ] 2. 以 B2-S 建立组内 baseline，并冻结费用/benchmark/回测配置
[ ] 3. 在 registry 预登记策略网格、CSI1000 full-period 选型指标和并列规则，并标记 `full_history_in_sample`
[ ] 4. 在 CSI1000 2020-01-13 ~ 2026-07-31 全历史连续区间统一比较 B2-S 与全部预登记候选并选型；不得称为样本外检验
[ ] 5. 齐报 full-period 扣费超额 IR/年化/最大回撤与扣费分年度 IR，并将 B2-S 对照和胜者一并登记
[ ] 6. 从 registry 重建唯一活动的 Phase S 报告 `strategy_stability_report.html`；提升获批后只保留当前 Phase S baseline 的 CSI1000 full-period 正式比较 session
```

Phase M v1（全A / regime-adapt）checklist：

```
[ ] 1. 开跑前写好hypothesis；对照baseline为第1.5节当前v5 · H20等样本10档／patience50，历史实验仍用其原对照
[ ] 2. 全A 长窗训练（2004-01-02~2020-07-31），固定五种子；只改模型，不改策略
[ ] 3. 用 eval_ic_multi_pool.py 按第 5.1.2 节口径评估（主格 top3×h5；分年/分风格只报这一格，不叉乘 k×h；日频 ST + 成交额 + 上市 + 剔 t+1 涨停；官方合成信号须带 h5 RankIC）
[ ] 4. 登记 registry：phase_m_protocol=v1、baseline_ref、detail_report、主格主指标
[ ] 5. 重建phase_m_v1_report.html（四块）与该实验详细HTML；总报告第1块须含当前baseline版本（现为v5）与全局RankIC
[ ] 6. 若做执行层对照：五种子均值信号单次回测，对照当前 BT baseline（现为 s6），登记 report_kind=phase_m_v1_bt，重建 phase_m_v1_bt_report.html
[ ] 7. 仓位控制按第 1.7 节计算已生效防守仓位的大跌日 F1，对照当前 e1，登记 report_kind=market_exposure，重建 market_exposure_report.html
```


---

## 附录 A：相关脚本

| 脚本 | 用途 |
|---|---|
| `backtest/scripts/train/run_backtest.py` | `train_only` 模型训练、显式 `train_backtest` 兼容模式与 `backtest_only` 入口 |
| `backtest/scripts/evaluate/eval_ic_multi_pool.py` | **Phase M 统一评估入口**：CSI1000 轨道算 IC/RankIC；Phase M v1 算主格 top3×h5 扣费净年化/波动/夏普，以及官方合成信号的全局 RankIC（含全A 三过滤与 data_version） |
| `backtest/scripts/evaluate/dump_regime_preds.py` | 从训练 session 推理 test pred 并合成官方信号（回测 / RankIC 补算） |
| 旧 `patch_official_rank_ic.py`（已删除） | 一次性补丁已完成；正式评估入口已输出`ensemble.h5.rank_ic_mean`，历史数值继续保留 |
| `backtest/scripts/register/promote_phase_m_v1_rankices.py` | 把 RankIC 早停官方合成信号晋升为模型基线 v4 |
| `backtest/scripts/register/promote_bt_v4_ladder_k3h5.py` | 把 v4 × 真阶梯 k3×h5 晋升为执行层基线 s4 |
| `backtest/scripts/register/promote_bt_v5_top5d1f100.py` | 重放已批准的 v2 模型 × top5d1/hold1/f100 晋升，校验原始来源、补风格并保存可移植指标；不训练、不激活实盘 |
| `backtest/scripts/evaluate/eval_protocol.py` | daily_ic / summarize_ic / pairwise_win_count / yearly_ir |
| `backtest/scripts/evaluate/run_pred_backtest.py` | 基于现成 pred 分数回测（Phase S 用） |
| `backtest/scripts/evaluate/run_strategy_sweep.py` | 策略扫参（Phase S 用） |
| `backtest/scripts/evaluate/ensemble_preds.py` | 多种子预测集成（截面 z-score 等权） |
| `backtest/scripts/report/build_experiment_report.py` | **registry.jsonl → CSI1000 历史 Phase M HTML**（`report.html`） |
| `backtest/scripts/report/build_phase_m_v1_report.py` | **registry.jsonl → Phase M v1 总报告**（`phase_m_v1_report.html`，四块：baseline 版本 / 分年 / 分风格 / 实验记录） |
| `backtest/scripts/report/build_regime_m0_label_report.py` | M0 训练标签期限实验的详细报告（主指标 + 网格/风格/分年） |
| `backtest/scripts/register/register_regime_m0_labels.py` | 从 eval JSON snap 主指标并 upsert Phase M v1 的 M0 H20（v1）行 |
| `backtest/scripts/maintenance/cleanup_experiment_artifacts.py` | registry 驱动的 mlruns/result dry-run 与统一清理 |

## 附录 B：环境注意事项

- macOS 下禁止用 heredoc/stdin 运行会触发 Qlib 并行取数的代码，见 `docs/developer/qlib-shell-multiprocessing.md`。
- Python 解释器：`/opt/anaconda3/envs/qlib/bin/python`。
- 数据：`~/.qlib/qlib_data/cn_data`，跑实验前确认数据已更新到 `end_time` 之后。
