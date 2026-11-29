# 仓位研究曲线日更 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 用户已授权写完直接实现；本会话内联执行，不在任务间询问，不提交 git。

**Goal:** 金标准曲线停在 2026-11-26；用同一套趋势＋广度算法把后续交易日追加到 sidecar，平台只读拼接后画到最新成功日。

**Architecture:** 冻结 CSV 只读。`append_research_extension` 在 postclose 行情日更成功后按 Qlib 日历补缺口：窗口净值在重叠日缩放到已存 `ew_nav`，60 日均线用已入库序列滚动，指数收盘走 Tushare `000985.CSI`。`load_research_series` 拼接 sidecar；GET 仍不跑 Qlib。

**Tech Stack:** Python 3.12（`/opt/anaconda3/envs/qlib/bin/python`）、pandas、FastAPI、现有 `compute_market_signals` / `decide_exposure`、Tushare `index_daily`、bash postclose。

## Global Constraints

- 规格：`docs/superpowers/specs/2026-11-29-exposure-research-daily-extension-design.md`
- 金标准三份 CSV 与 `SOURCES.json` 字节不得改变
- GET `/api/exposure/research-series` 只读：不调用 Qlib、`compute_market_signals`、Tushare
- 续更挂在现有工作日 20:00 `run_postclose_cron.sh`，仅当 `tushare/run_update_to_bin.sh` 退出 0；不新建 LaunchAgent，不改 YAML，不双调度
- 不写 `market_exposure_decisions`；不改发布、导入、Windows relay
- 研究 `review_status` 保持 `draft`；不引用 overlay 第 5.3 节收益
- 中证全指续更只用 Tushare `000985.CSI`，不用 Qlib `SH000985` 顶替
- Python：`/opt/anaconda3/envs/qlib/bin/python`；禁止 macOS heredoc/stdin 跑 Qlib 并行取数
- 测试不得写入生产 `live_trading/data/`
- **不要 git commit**，除非用户当次明确要求
- 前端系列含义不变：研究对照 + 中证全指 + 阈值/均线；不把实盘账本点画回图上

## File Structure

- `quant_platform/exposure_research.py` — 金标准 SHA 加载 + sidecar 拼接
- `live_trading/modules/exposure_research_extension.py` — 纯追加逻辑，日历/信号/指数收盘可注入
- `live_trading/scripts/append_exposure_research.py` — 文件入口：init Qlib、读配置、写 sidecar
- `live_trading/run_postclose_cron.sh` — `research_extension` 阶段
- `quant_platform/app.py` — 默认 sidecar 路径注入 GET
- 测试：`tests/quant_platform/test_exposure_research.py`、`tests/quant_platform/test_ledgers.py`、`tests/live_trading/test_exposure_research_extension.py`、`tests/live_trading/test_operational_wrappers.py`

---

### Task 1: 加载器拼接 sidecar

**Files:**
- Modify: `quant_platform/exposure_research.py`
- Test: `tests/quant_platform/test_exposure_research.py`

**Interfaces:**
- Consumes: 现有金标准 SHA 加载；sidecar 列 `datetime,breadth20,ew_below_ma60,ew_nav,ew_ma60,target_exposure,close`
- Produces: `load_research_series(root: Path, extension_path: Path | None = None) -> dict`；`GOLD_END = "2026-11-26"`；缺失/空 sidecar 返回金标准；损坏 sidecar 抛 `ResearchSeriesError`

- [ ] **Step 1: Write failing loader tests**

在 `tests/quant_platform/test_exposure_research.py` 追加（保留现有 tiny / SHA / 1532 测试）：

```python
GOLD_END = "2026-11-26"


def _extension_csv(path, rows):
    header = "datetime,breadth20,ew_below_ma60,ew_nav,ew_ma60,target_exposure,close\n"
    path.write_text(header + rows)


def test_missing_extension_keeps_gold_1532():
    payload = load_research_series(FIXTURES, extension_path=FIXTURES / "missing.csv")
    assert len(payload["dates"]) == 1532
    assert payload["dates"][-1] == GOLD_END
    assert payload["source"] == "research_gold_defense382"
    assert payload["benchmark_nav"][0] == 1.0


def test_extension_appends_next_session_and_keeps_base_nav(tmp_path):
    gold = load_research_series(FIXTURES)
    last_nav = gold["ew_nav"][-1]
    _extension_csv(
        tmp_path / "ext.csv",
        "2026-11-27,0.35,True,2.5,2.4,0.382,4700\n",
    )
    payload = load_research_series(FIXTURES, extension_path=tmp_path / "ext.csv")
    assert payload["dates"][-1] == "2026-11-27"
    assert len(payload["dates"]) == 1533
    assert payload["dates"][0] == "2020-08-03"
    assert payload["ew_nav"][-2] == last_nav
    assert payload["ew_nav"][-1] == 2.5
    assert payload["target_exposure"][-1] == 0.382
    assert payload["benchmark_nav"][0] == 1.0
    assert payload["end"] == "2026-11-27"


def test_extension_overlap_or_disorder_raises(tmp_path):
    _extension_csv(tmp_path / "overlap.csv", "2026-11-26,0.3,False,1.0,1.0,1.0,4000\n")
    with pytest.raises(ResearchSeriesError, match="extension"):
        load_research_series(FIXTURES, extension_path=tmp_path / "overlap.csv")
    _extension_csv(
        tmp_path / "disorder.csv",
        "2026-11-28,0.3,False,1.0,1.0,1.0,4000\n"
        "2026-11-27,0.3,False,1.0,1.0,1.0,4000\n",
    )
    with pytest.raises(ResearchSeriesError, match="extension"):
        load_research_series(FIXTURES, extension_path=tmp_path / "disorder.csv")
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
cd /Users/yuxianqi/Project/qlib
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_exposure_research.py::test_missing_extension_keeps_gold_1532 tests/quant_platform/test_exposure_research.py::test_extension_appends_next_session_and_keeps_base_nav tests/quant_platform/test_exposure_research.py::test_extension_overlap_or_disorder_raises -q
```

Expected: FAIL，`load_research_series` 尚不接受 `extension_path`。

- [ ] **Step 3: Implement concat in `load_research_series`**

```python
GOLD_END = "2026-11-26"
EXTENSION_COLUMNS = (
    "breadth20", "ew_below_ma60", "ew_nav", "ew_ma60", "target_exposure", "close",
)


def _load_extension(path: Path) -> pd.DataFrame | None:
    if path is None or not Path(path).is_file():
        return None
    frame = pd.read_csv(path, index_col=0, parse_dates=True)
    if frame.empty:
        return None
    missing = [name for name in EXTENSION_COLUMNS if name not in frame.columns]
    if missing:
        raise ResearchSeriesError("extension columns missing")
    dates = [str(day.date()) for day in frame.index]
    if dates != sorted(set(dates)) or any(day <= GOLD_END for day in dates):
        raise ResearchSeriesError("extension dates invalid")
    return frame


def load_research_series(root: Path, extension_path: Path | None = None) -> dict:
    # existing gold SHA load ...
    extension = _load_extension(Path(extension_path) if extension_path is not None else None)
    if extension is not None:
        signals = pd.concat([signals, extension[list(signals.columns)]], axis=0)
        decisions = pd.concat(
            [decisions, extension[["target_exposure"]].rename(columns={"target_exposure": "defense382"})],
            axis=0,
        )
        bench = pd.concat([bench, extension[["close"]]], axis=0)
        dates = [str(day.date()) for day in signals.index]
        closes = bench["close"].reindex(signals.index)
        # rebuild payload with concatenated arrays; base_close still gold first close
```

金标准损坏时仍先 SHA 失败，不读 sidecar。`source` 仍为 `research_gold_defense382`。金标准 SHA 匹配时，仅在无 sidecar 的情况下强制 1532 行。

- [ ] **Step 4: Run tests to verify they pass**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_exposure_research.py -q
```

Expected: PASS。

---

### Task 2: API 注入默认 sidecar 路径

**Files:**
- Modify: `quant_platform/app.py`
- Modify: `tests/quant_platform/test_ledgers.py`

**Interfaces:**
- Consumes: `load_research_series(root, extension_path=...)`
- Produces: `create_app(..., exposure_research_extension: Path | None = None)`；默认 `(project_root)/live_trading/data/market_exposure_research_extension.csv`；缺失文件时 GET 仍 1532

- [ ] **Step 1: Write failing API tests**

`client_for` 增加 `exposure_research_extension=None` 并传入 `create_app`。追加：

```python
def test_research_series_api_appends_sidecar_when_present(tmp_path):
    config = ledger_fixture(tmp_path, "current", 123)
    sidecar = tmp_path / "ext.csv"
    sidecar.write_text(
        "datetime,breadth20,ew_below_ma60,ew_nav,ew_ma60,target_exposure,close\n"
        "2026-11-27,0.35,True,2.5,2.4,0.382,4700\n"
    )
    with client_for(
        tmp_path, config, exposure_research_root=GOLD_ROOT,
        exposure_research_extension=sidecar,
    ) as client:
        payload = client.get("/api/exposure/research-series").json()
        assert payload["dates"][-1] == "2026-11-27"
        assert len(payload["dates"]) == 1533
        assert payload["benchmark_nav"][0] == 1.0
```

保留 `test_research_series_api_is_ledger_independent_and_read_only`：`project_root=tmp_path` 时默认 sidecar 不存在，响应仍 1532 且 `dates[-1]==2026-11-26`。在该测试中补一行：

```python
assert payload["dates"][-1] == "2026-11-26"
assert len(payload["dates"]) == 1532
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_ledgers.py::test_research_series_api_is_ledger_independent_and_read_only tests/quant_platform/test_ledgers.py::test_research_series_api_appends_sidecar_when_present -q
```

Expected: 新测试 FAIL（`create_app` / `client_for` 尚无 `exposure_research_extension`）。

- [ ] **Step 3: Wire default path in `create_app`**

```python
def create_app(..., exposure_research_extension: Path | None = None):
    root = Path(project_root or Path(__file__).resolve().parents[1])
    extension_for_exposure = Path(exposure_research_extension) if exposure_research_extension is not None else (
        root / "live_trading/data/market_exposure_research_extension.csv"
    )
    def exposure_research_series():
        return load_research_series(research_root_for_exposure, extension_path=extension_for_exposure)
```

GET 仍忽略 `ledger`。

- [ ] **Step 4: Run tests to verify they pass**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_ledgers.py tests/quant_platform/test_exposure_research.py -q
```

Expected: PASS。

---

### Task 3: 追加模块（可注入日历/信号/收盘）

**Files:**
- Create: `live_trading/modules/exposure_research_extension.py`
- Test: `tests/live_trading/test_exposure_research_extension.py`

**Interfaces:**
- Consumes: 金标准三份 CSV；`decide_exposure`；调用方注入的 `calendar_dates`、`load_window_signals(start, end) -> DataFrame`（含 `ew_nav`,`breadth20`）、`load_index_close(date) -> float | None`
- Produces: `append_research_extension(...) -> dict`，写入 sidecar；`ExtensionConflictError`、`ExtensionComputeError`

弱市判定与 `decide_exposure` 相同。近 3 日窗口用**已入库序列**最后 2 日 + 新日（首日入库最后 2 日即金标准 11-25/11-26，之后随 sidecar 滚动）。不得永远钉死金标准最后 2 日。

- [ ] **Step 1: Write failing append tests**

```python
from pathlib import Path
import pandas as pd
import pytest

from live_trading.modules.exposure_research_extension import (
    ExtensionConflictError, ExtensionComputeError, append_research_extension,
)


def _write_gold(root: Path, n=60, last="2026-11-26", ew_nav=2.0, breadth=0.5, below=False):
    idx = pd.bdate_range(end=last, periods=n)
    signals = pd.DataFrame({
        "breadth20": breadth, "ew_below_ma60": below, "ew_nav": ew_nav, "ew_ma60": ew_nav,
    }, index=idx)
    decisions = pd.DataFrame({
        "raw_weak": False, "defensive": False, "defense382": 1.0,
    }, index=idx)
    bench = pd.DataFrame({"close": 4000.0}, index=idx)
    signals.to_csv(root / "breadth_trend_20261126.csv", index_label="datetime")
    decisions.to_csv(root / "decisions_defense382.csv", index_label="datetime")
    bench.to_csv(root / "sh000985_20261126.csv", index_label="datetime")
    return idx


def _window(ew_at_p, ew_at_d, breadth_d, p="2026-11-26", d="2026-11-27"):
    def load(start, end):
        assert end == d
        return pd.DataFrame({
            "ew_nav": [ew_at_p, ew_at_d],
            "breadth20": [0.5, breadth_d],
        }, index=pd.to_datetime([p, d]))
    return load


def test_append_scales_nav_and_rolls_ma60(tmp_path):
    gold = tmp_path / "gold"
    gold.mkdir()
    _write_gold(gold)
    sidecar = tmp_path / "ext.csv"
    calendar = [str(d.date()) for d in pd.bdate_range(end="2026-11-27", periods=80)]
    result = append_research_extension(
        gold_root=gold, extension_path=sidecar, business_date="2026-11-27",
        calendar_dates=calendar, load_window_signals=_window(1.0, 1.1, 0.2),
        load_index_close=lambda d: 4700.0,
    )
    frame = pd.read_csv(sidecar, index_col=0, parse_dates=True)
    row = frame.loc[pd.Timestamp("2026-11-27")]
    assert result["written"] == ["2026-11-27"]
    assert row["ew_nav"] == pytest.approx(2.2)
    assert row["ew_ma60"] == pytest.approx((59 * 2.0 + 2.2) / 60)
    assert bool(row["ew_below_ma60"]) is False
    assert row["breadth20"] == pytest.approx(0.2)
    assert row["target_exposure"] == pytest.approx(1.0)
    assert row["close"] == pytest.approx(4700.0)


def test_append_is_idempotent_and_refuses_conflict(tmp_path):
    gold = tmp_path / "gold"
    gold.mkdir()
    _write_gold(gold)
    sidecar = tmp_path / "ext.csv"
    calendar = [str(d.date()) for d in pd.bdate_range(end="2026-11-27", periods=80)]
    kwargs = dict(
        gold_root=gold, extension_path=sidecar, business_date="2026-11-27",
        calendar_dates=calendar, load_window_signals=_window(1.0, 1.1, 0.2),
        load_index_close=lambda d: 4700.0,
    )
    append_research_extension(**kwargs)
    before = sidecar.read_bytes()
    again = append_research_extension(**kwargs)
    assert again["skipped"] == ["2026-11-27"]
    assert sidecar.read_bytes() == before
    with pytest.raises(ExtensionConflictError):
        append_research_extension(
            **{**kwargs, "load_window_signals": _window(1.0, 1.2, 0.2)},
        )
    assert sidecar.read_bytes() == before


def test_append_allows_empty_index_close(tmp_path):
    gold = tmp_path / "gold"
    gold.mkdir()
    _write_gold(gold)
    sidecar = tmp_path / "ext.csv"
    calendar = [str(d.date()) for d in pd.bdate_range(end="2026-11-27", periods=80)]
    append_research_extension(
        gold_root=gold, extension_path=sidecar, business_date="2026-11-27",
        calendar_dates=calendar, load_window_signals=_window(1.0, 1.1, 0.2),
        load_index_close=lambda d: None,
    )
    text = sidecar.read_text()
    assert "2026-11-27" in text
    frame = pd.read_csv(sidecar, index_col=0, parse_dates=True)
    assert pd.isna(frame.loc[pd.Timestamp("2026-11-27"), "close"])
    assert frame.loc[pd.Timestamp("2026-11-27"), "ew_nav"] == pytest.approx(2.2)


def test_append_refuses_stale_calendar(tmp_path):
    gold = tmp_path / "gold"
    gold.mkdir()
    _write_gold(gold)
    sidecar = tmp_path / "ext.csv"
    calendar = [str(d.date()) for d in pd.bdate_range(end="2026-11-26", periods=80)]
    with pytest.raises(ExtensionComputeError, match="calendar"):
        append_research_extension(
            gold_root=gold, extension_path=sidecar, business_date="2026-11-27",
            calendar_dates=calendar, load_window_signals=_window(1.0, 1.1, 0.2),
            load_index_close=lambda d: 4700.0,
        )
    assert not sidecar.exists()
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading/test_exposure_research_extension.py -q
```

Expected: FAIL，模块不存在。

- [ ] **Step 3: Implement `append_research_extension`**

核心规则：

1. 已入库 = 金标准 + 已有 sidecar。
2. 待写日期 = 日历中 `> stored.last` 且 `<= business_date` 的交易日。
3. 若待写非空：`calendar_dates[-1]` 必须等于待写最后一日。
4. 对每个 `D`：取以 `D` 结尾的 `lookback_sessions` 窗；`scale = stored.ew_nav[P] / window.ew_nav[P]`；`ew_nav[D] = window.ew_nav[D] * scale`；`ew_ma60[D] = mean(stored.ew_nav[-59:] + [ew_nav[D]])`；`breadth20` 不缩放。
5. 用已入库最后 `recovery_closes-1` 日的 `ew_below_ma60`/`breadth20` 加新日，调用 `decide_exposure`。
6. 幂等：已有且逐列相等则跳过；不等抛 `ExtensionConflictError` 且不改文件。
7. `close` 缺失写成空字符串。原子写（先写临时文件再 replace）。

- [ ] **Step 4: Run tests to verify they pass**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading/test_exposure_research_extension.py tests/quant_platform/test_exposure_research.py -q
```

Expected: PASS。

---

### Task 4: CLI 与 postclose 阶段

**Files:**
- Create: `live_trading/scripts/append_exposure_research.py`
- Modify: `live_trading/run_postclose_cron.sh`
- Modify: `tests/live_trading/test_operational_wrappers.py`
- Modify: `live_trading/README.md`（盘后阶段列表补一行 `research_extension`）

**Interfaces:**
- Consumes: `load_live_config`、`append_research_extension`、`build_market_signals`、Tushare `000985.CSI`
- Produces: 文件入口 `live_trading/scripts/append_exposure_research.py --config <id>`；postclose 在 `update_status==0` 时于 `report` 之前跑该入口

- [ ] **Step 1: Write failing postclose tests**

更新 `_run_postclose_fixture` 的 `fake_python`：

```bash
if [[ "$1" == */with_strategy_lock.py ]]; then exec real python; fi
if [[ "$1" == */append_exposure_research.py ]]; then
  printf 'research_extension\n' >> "$POSTCLOSE_TEST_TRACE"
  exit "${FAKE_RESEARCH_EXT_STATUS:-0}"
fi
# existing stock_names stub
```

期望 trace：

- 成功：`import, postmarket, update, stock_names, research_extension, report`
- 日更失败：`import, postmarket, update, stock_names`（无 research_extension、无 report）
- 续更失败：仍跑 `report`，总退出非零

摘要含 `research_extension=0` 或 `SKIPPED`。

另加 `test_postclose_skips_research_extension_when_update_fails` 与 `test_postclose_report_runs_after_research_extension_failure`。

- [ ] **Step 2: Run tests to verify they fail**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading/test_operational_wrappers.py::test_postclose_success_is_serial_and_zero tests/live_trading/test_operational_wrappers.py::test_postclose_skips_report_when_update_fails -q
```

Expected: 成功用例 FAIL，trace 缺 `research_extension`（或 fake_python 把追加脚本当成 stock_names）。

- [ ] **Step 3: Implement CLI and postclose hook**

`append_exposure_research.py`：`qlib.init(..., kernels=1)`；日历 `D.calendar(end_time=business_date)`；`load_window_signals` 调 `build_market_signals`；`load_index_close` 调 Tushare，失败返回 `None`。默认 `--gold-root tests/live_trading/fixtures/market_exposure`，`--extension-path live_trading/data/market_exposure_research_extension.csv`。

`run_postclose_cron.sh`：

```bash
if [[ "$update_status" -eq 0 ]]; then
    run_stage research_extension \
        "$PYTHON" "${SCRIPT_DIR}/scripts/append_exposure_research.py" \
        --config "$CONFIG_ID"
    research_extension_status=$?
    run_stage report \
        "${SCRIPT_DIR}/run_monitor_cron.sh" report "$CONFIG_ID"
    report_status=$?
else
    echo "research_extension skipped: market data update failed"
    echo "report skipped: market data update failed"
fi
echo "postclose summary: import=${import_status} postmarket=${postmarket_status} update=${update_status} stock_names=${stock_names_status} research_extension=${research_extension_status:-SKIPPED} report=${report_status:-SKIPPED}"
```

README 在「行情更新失败时跳过日报」旁注明同时跳过研究曲线续更。

- [ ] **Step 4: Run tests to verify they pass**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading/test_operational_wrappers.py tests/live_trading/test_exposure_research_extension.py tests/quant_platform/test_exposure_research.py tests/quant_platform/test_ledgers.py -q
```

Expected: PASS。

---

### Task 5: 补写 2026-11-27 并核验图表

**Files:**
- Runtime write: `live_trading/data/market_exposure_research_extension.csv`（gitignore，不入库）
- 不改金标准夹具

- [ ] **Step 1: Confirm Qlib calendar last is 2026-11-27 with a file script**

写入 `/private/tmp/qlib-exposure-extension-20261129/check_calendar.py`（任务结束删除），`kernels=1`，打印 `D.calendar()` 最后一日。Expected: `2026-11-27`。

- [ ] **Step 2: Run the CLI once**

```bash
cd /Users/yuxianqi/Project/qlib
source "$HOME/.qlib_live_env"
QLIB_LIVE_BUSINESS_DATE=2026-11-27 /opt/anaconda3/envs/qlib/bin/python \
  live_trading/scripts/append_exposure_research.py \
  --config alla_v2_top5d1f100_tb382_postclose_real_active
```

Expected: sidecar 含 `2026-11-27`；再跑一次不改字节。

- [ ] **Step 3: Confirm GET last date**

```bash
curl -sS http://127.0.0.1:8090/api/exposure/research-series \
  | /opt/anaconda3/envs/qlib/bin/python -c "import json,sys; p=json.load(sys.stdin); print(p['dates'][-1], len(p['dates']), p['benchmark_nav'][0])"
```

Expected: `2026-11-27 1533 1.0`。若 8090 仍为旧进程，等 KeepAlive 重启后再查。

- [ ] **Step 4: Hard-refresh `#exposure`**

确认三张图研究线与中证全指接到 2026-11-27；卡片仍来自 `/api/exposure/latest`。无页面脚本异常。

- [ ] **Step 5: Cleanup temp scripts**

删除 `/private/tmp/qlib-exposure-extension-20261129/`。核对金标准三份 CSV SHA 未变。

---

## Self-review

- 规格 §3 缩放/MA/Tushare/幂等 → Task 3–5
- 规格 §4 postclose → Task 4
- 规格 §5 只读拼接 → Task 1–2
- 规格 §7 1532/1533/overlap/idempotent/empty close/调度 → 对应测试
- 无 TBD；无 git commit 步骤
- `decide_exposure` 窗口用已入库尾部，与「重叠日缩放」同一口径
