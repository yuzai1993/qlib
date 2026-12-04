# Agent 指南

## 实验规范（强制）

凡涉及模型训练、因子/标签设计、策略调参、回测对比等实验类任务，**必须先阅读并遵循**：

- `backtest/EXPERIMENT_STANDARD.md`（单一事实来源）

多轮实验、预算内自主试验和中断续跑使用项目技能 [qlib-experiment-harness](.agents/skills/qlib-experiment-harness/SKILL.md)；先读上述标准，再读 [Harness 操作协议](docs/research/experiment_harness.md)，通过正式状态工具检查进度和预算。本入口不改变下列规则或授予晋升、生产操作权限。

不可协商的要点：

1. CSI1000 研究模型基线为 B6-M；研究策略基线为 B4-S（`topk=22,n_drop=2,hold_thresh=2,risk_degree=0.90`，见 `backtest/EXPERIMENT_STANDARD.md`）。CSI1000 历史实盘研究配置 `live_trading/configs/csi1000_b6m_b2s_postclose_real.yaml`（参数已切到 B4-S）与 `live_trading/configs/csi1000_b6m_b2s_postclose.yaml` 仅保留历史账本/配置信息；2026-10-31 已删除两份对应 parity 配置，缺少 parity 时发布门禁会报错，不能直接恢复发布。2026-11-28 起，Mac 当前生产配置为 `alla_v2_top5d1f100_tb382_postclose_real_active`（策略 ID 仍为 `alla_v2_top5d1f100_postclose_real`；趋势＋广度 100%/38.2%、等槽新买+老仓等比；历史 v2 五种子、top5/drop1/hold1/f100、risk_degree=1.0；生产根 `/Users/yuxianqi/Project/qlib`），工作日 20:00 调度，平台监控端口 8090。旧 `alla_v2_top5d1f100_postclose_real_active` 仅作回退，不得与新配置同时调度。旧 `alla_v4_ladder_k1h5_postclose_real` 保留作历史/回退，不能按活动配置调用；`alla_v4_ladder_k3h5_postclose_real` 与 `csi300_topk10_live` 仅保留历史配置/账本供只读查阅，2026-10-31 已删除对应 parity 配置并移除 live YAML 的 parity 映射，不能直接恢复发布，恢复前须重建并验证配对。parity 配置统一归入 `backtest/experiments/`，`backtest/configs/` 不再维护 parity；旧阶梯 K1 对照档位于 `backtest/experiments/_shared/deployment-parity/alla_v4_ladder_k1h5_parity.yaml`；当前 Top5 的配对在 `backtest/experiments/_shared/deployment-parity/alla_v2_top5d1f100_tb382_parity.yaml`；无仓位控制的历史配对仍在 `alla_v2_top5d1f100_parity.yaml`。Windows 执行器启停另行核验。部署记录见 `live_trading/BT_V5_CUTOVER.md`。Phase M v1（全A）当前模型基线为 **v5 · H20等样本10档／patience50**（`training-target/h20-quantile10-p50-v5`；2026-11-07用户明确晋升旧标签n=10五种子，登记以最新`current_baseline: true`为准；早停=评估窗`top5_h5_net_ann`、patience50，现行评估仍为Top3×H5）。v2/v3/v4保留历史版本与原实验对照。执行层研究回测基线为 **s7 · v5 真阶梯 Top3×H5 × 趋势＋广度阈值0.35，仓位100%/38.2%**（`ExposureLadderStrategy` 基于 `CohortLadderStrategy`，topk=3、horizon=5、三日恢复、存续层等比调仓；`baseline/phase-m-v1-bt-v7`）。s7 使用100万、实盘费率、窗2020-08-03至2026-12-04，用户于2026-12-04明确晋升。s5/s6保留历史定义；本次研究晋升不切换生产，生产配置及其bt_baseline仍指向s6。仓位控制实验轨道当前对照为 **e1**（`baseline/market-exposure-tb382`，恢复 3 日、广度阈值 0.40）。按中证全指最差 5% 交易日和下跌前已生效的防守仓位计算大跌日 F1，同窗 F1 相同保留当前对照，详见实验标准第 1.7 节。模型研究基线为v5，生产Top5 的资金与 risk_degree=1.0 由仓位规则给出。CSI1000 每个方向表第一行为对应 baseline；Phase M v1 总报告是四块（历史 baseline 版本 / 分年 / 分风格 / 实验记录），第 1 块含全局 RankIC。CSI1000 Phase S 的 baseline 表须附邻域行（与上行同列，取轴向邻域各绝对指标 P25；不单独挂邻域 IR P25 列），晋升前必看。
2. 模型与策略分开迭代：Phase M 只改模型（看 IC/RankIC），Phase S 只改策略（看扣费绝对收益夏普/年化/回撤，以及 Alpha/Beta/基准涨幅；晋升看邻域行绝对指标 P25，不是自身点复制）。
3. 固定 5 种子 [42, 1000, 2000, 3000, 4000]；默认只在基线训练池（CSI1000）训练，在 3 个测试集（csi1000/csi300/csi500）上评估（全A 默认不测）；仅训练样本类实验才更换训练池。
4. 时间划分固定：valid 2020-01-13~2021-07-15，test 2021-07-16~2026-07-16；禁止用 test 调参。
5. 每个实验（含失败的）登记 `backtest/experiments/registry.jsonl` 并更新 HTML 报告。CSI1000 每个方向一张表；Phase M v1 按第 5.1.2 节四块重建 `phase_m_v1_report.html`。
6. 实验结束后清理 `mlruns/` 与 `backtest/result/`：只保留当前 baseline 与最佳合格候选五种子产物，避免磁盘打爆（详见规范 6.3）。

## 任务收尾（强制）

- 一次性迁移、修复和核验脚本优先放在仓库外的任务临时目录，并记录其路径；正式运行工具才放入仓库。
- 完成必要验证后，删除本任务创建且已无后续用途的临时脚本、专用 fixture、工作副本和临时备份；不得把这些材料作为任务结果遗留。
- 保留正式运行脚本、可复用测试、审计 JSON、必要文档及实际研究配置、报告、数据和模型；临时工具清理不得替代实验产物保留规则。
- 删除前先检查引用，同步修正文档和测试；可复用逻辑需要保留时，先归入正式模块再删除一次性入口。
- 只清理来源和用途已确认的任务材料，不按宽泛名称或目录批量删除用户原件、其它任务材料或大模型。
- 收尾检查 `git status`、`git diff --check` 和任务临时目录，确认引用有效、必要证据已保存且无临时工具残留。

## 环境注意事项

- 2026-11-01用户要求`backtest/result/`只保留当前平台维护实验及必要模型/预测依赖；当前22目录。正式清理用`backtest/scripts/maintenance/cleanup_experiment_artifacts.py --result-retention platform --only-result`先dry-run、核对后再加`--apply`；该模式不删除mlruns。完整五种子、当前BT模型和预测的严格保护不变；本轮前已缺的普通历史产物仅记录，不重训补造。脚本统一位于`prepare/train/evaluate/report/register/maintenance`六类，具体入口见`backtest/scripts/README.md`，禁止再新增平铺工具或遗留一次性脚本。

- 2026-11-01用户明确删除CSI1000 full冻结预测（`_shared/phase-s/predictions/b6-m/csi1000_full.pkl`）及`backtest/models/baselines/`中的B1-M/B6-M研究副本。预测处只保留已标`retired`的清单和历史协议；模型原清单与指纹在`_catalog/audits/20261101-model-baseline-retirement/`，审计不作为运行时输入。默认研究调用与清理门禁应明确拒绝退役或缺失输入，不得自动替代或静默恢复。当前全A模型、`live_trading/models/`全部模型、历史结果与实盘parity继续保留。重启旧研究须显式重建并验证模型清单及预测输入。
- `_shared`中有归属的历史v1指标与三份报告已归所属实验，研究文档在`docs/research/`；旧路径仍由`_catalog/path_map.json`兼容。旧审计日志及重复快照已压缩，历史字段的退役引用见`_catalog/audits/README.md`与`20261101-shared-catalog-cleanup/audit-compaction.json`，不可把旧快照当当前目录状态。

- 全A模型版本使用`vN`，执行层策略版本展示使用`sN`（当前模型v5、研究策略s7，生产仍用s6规则）。冻结原始登记的`bt_version: vN`与`baseline/phase-m-v1-bt-vN` ID保留审计和兼容用途；平台、CSV及新生成报告使用统一展示字段，禁止把策略版本当作模型版本。

- 2026-10-31 按用户明确要求，`backtest/experiments/` 保留全A模型6个及 `phase-m-v1-bt` 策略源实验17个，共23个源实体、24条登记事件；当前失败策略已删除，后续实验仍须按规范登记失败事件。重复候选已归入s2/s3/s4/s5来源；14个策略变体归5组，另有3条独立策略，平台记录页显示6模型＋8策略入口，Benchmark单独保留4模型＋5策略版本。组元数据为 `entity_type: experiment_group`，成员在 `<规则族>/<组名>/variants/<变体>/`，组本身不进registry、不决定晋升；结论编辑只写组的 `metadata.json.analysis`。审计见 `backtest/experiments/_catalog/audits/20261031-strategy-experiment-groups/`。H1/H5/H10及H20 v1已归入训练目标汇总，v1冻结来源由 `historical_baselines` 保留，供历史对照与模型产物保护；v3重复单种子集成已删除。CSI1000条款保留历史研究定义，不表示旧归档仍存在。历史范围审计见 `backtest/experiments/_catalog/audits/20261031-retained-experiments/validation.json`。
- 模型实验按实际改动放在 `models/training-target/`、`early-stopping/`、`model-structure/`；`metadata.json.archive_path` 为实际位置，原 `exp_id` 与v3逻辑详情路径由显式别名兼容。中文名和类型在元数据中维护；人工分析写 `analysis`，不改写冻结历史JSON或指标，也不能据此晋升。具体登记方式见 `backtest/experiments/README.md`。
- 平台研究源与必要研究原件统一在 `/Users/yuxianqi/Project/qlib`；旧 `qlib_exp` 工作区已移除。历史元数据中的旧路径只保留作来源审计，活动路径以 `backtest/experiments/_catalog/audits/repository_migration_20261030/manifest.json` 与实际配置为准。
- macOS 下禁止用 heredoc/stdin 运行会触发 Qlib 并行取数的代码（详见 `docs/developer/qlib-shell-multiprocessing.md`）。
- Python 解释器：`/opt/anaconda3/envs/qlib/bin/python`。

## Cursor Cloud specific instructions

Qlib is a pure-Python quantitative-research library (`pyqlib`). There is no long-running
server or GUI; you "run the app" by executing quant workflows/experiments from the terminal
(e.g. `qrun <config>.yaml` or `python qlib/cli/run.py <config>.yaml`) and by running the test
suite. Standard install/lint/test/build commands live in the `Makefile` and `pyproject.toml`
(`[project.optional-dependencies]`); refer to those rather than duplicating them.

The environment snapshot already has all dependencies installed (via `make dev`), the Cython
extensions compiled, and sample data downloaded. The notes below cover only the non-obvious
gotchas discovered during setup.

### Environment gotchas (already applied in the snapshot)

- The `Makefile` invokes `python`, but the base image only ships `python3`. A
  `/usr/bin/python -> python3` symlink is in place. Don't assume a bare `python` on a fresh box.
- System Python is PEP 668 "externally managed". `pip` is configured with
  `global.break-system-packages=true` (in `~/.config/pip/pip.conf`) so `pip install` works. All
  packages install into the user site (`~/.local`), not system site.
- Console scripts (`black`, `flake8`, `pylint`, `mypy`, `nbqa`, `qrun`, `jupyter`) live in
  `~/.local/bin`. That dir is added to `PATH` in `~/.bashrc`. Interactive shells get it; if you
  run a non-login/non-interactive shell, either use `python -m <tool>` or prepend
  `~/.local/bin` to `PATH` yourself.
- `apt` must be forced to IPv4 (`sudo apt-get -o Acquire::ForceIPv4=true ...`); `archive.ubuntu.com`
  only resolves to IPv6 here and hangs otherwise. `security.ubuntu.com` may still be unreachable,
  which is fine.

### Running workflows / experiments

- `MLFLOW_ALLOW_FILE_STORE=true` MUST be set (exported in `~/.bashrc`). The installed mlflow
  (3.x) rejects the filesystem tracking backend that Qlib uses by default; without this env var
  `qrun`/workflows crash with an `MlflowException` about "maintenance mode".
- Hello-world / smoke run (needs the cn sample data below):
  `qrun examples/benchmarks/LightGBM/workflow_config_lightgbm_Alpha158.yaml`
  It trains LightGBM on Alpha158, reports signal IC/ICIR, and runs a backtest with portfolio
  analysis.

### Data (downloaded into the snapshot; not tracked by git)

Workflows and most tests need data that is NOT in the repo. It is downloaded to
`~/.qlib/qlib_data/cn_data` and `tests/.data/rl`. If missing, re-download:

- Daily cn sample data: `python scripts/get_data.py qlib_data --name qlib_data_simple --target_dir ~/.qlib/qlib_data/cn_data --interval 1d --region cn`
- RL test data: `python scripts/get_data.py download_data --file_name rl_data.zip --target_dir tests/.data/rl`

### Testing

- Run from the `tests/` dir: `cd tests && python -m pytest . -m "not slow"`. The `rl/` tests
  require the RL data above.
- `dependency_tests/test_mlflow.py::test_creating_client` is a timing assertion (client creation
  < 10ms) that is flaky under parallel CPU load; it passes when run in isolation. CI retries the
  suite up to 3x for this reason. Treat an isolated pass as green.
- `make black` may report reformat diffs purely due to the installed Black version being newer
  than the version the repo was formatted with (`.pre-commit-config.yaml` pins Black 23.7.0);
  `flake8` is clean. This is version drift, not a code defect.
