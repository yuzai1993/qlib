# 仓位信号研究对照曲线 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 在量化平台「仓位信号」页画出研究金标准曲线、账本决策点和中证全指对照，不改交易路径、不重算信号。

**Architecture:** 金标准 CSV 只读加载为 `GET /api/exposure/research-series`；账本历史继续走现有 exposure API，并按 `signal_date` 对齐附带 `benchmark_close`。前端三张双轴 ECharts，研究画线、实盘画点、右轴中证全指。

**Tech Stack:** Python 3.12（`/opt/anaconda3/envs/qlib/bin/python`）、FastAPI、SQLite 只读账本、ECharts 5（页面已加载）、Node 测试（`node:test` + 现有假 DOM）。

## Global Constraints

- 规格：`docs/superpowers/specs/2026-11-29-exposure-signal-charts-design.md`
- 平台只读：不写生产账本、不回填 `market_exposure_decisions`、不调用 `compute_market_signals` / Qlib 服务请求路径
- 不用 `SH000985` 或任何指数均线替代等权净值趋势条件
- 不改发布、导入、Windows relay、LaunchAgent
- 研究 `review_status` 保持 `draft`；不引用第 5.3 节收益
- 原金标准两份 CSV 字节不得改变：`breadth_trend_20261126.csv`、`decisions_defense382.csv`
- Python：`/opt/anaconda3/envs/qlib/bin/python`；禁止 macOS heredoc/stdin 跑 Qlib 并行取数
- 一次性导出脚本放 `/private/tmp/qlib-exposure-charts-20261129/`，用完删除
- **不要 git commit**，除非用户当次明确要求
- 现有仓位卡片/表格语义保持：缺字段「无记录」，不捏造

---

### Task 1: 冻结中证全指收盘夹具

**Files:**
- Create: `/private/tmp/qlib-exposure-charts-20261129/dump_sh000985.py`（任务结束删除）
- Create: `tests/live_trading/fixtures/market_exposure/sh000985_20261126.csv`
- Modify: `tests/live_trading/fixtures/market_exposure/SOURCES.json`
- Test: `tests/live_trading/test_market_exposure.py`（已有 `test_fixture_sha256_matches_sources_manifest`；新增对齐测试）

**Interfaces:**
- Consumes: 金标准日期索引来自 `breadth_trend_20261126.csv`；本机 Qlib `SH000985` `$close`
- Produces: `sh000985_20261126.csv` 列 `datetime,close`，行集合等于金标准日期（1532 行）；缺收盘为空字符串；`SOURCES.json` 增加该文件的 `source` 与 `sha256`

- [ ] **Step 1: Write the failing alignment test**

在 `tests/live_trading/test_market_exposure.py` 追加：

```python
def test_sh000985_fixture_aligns_to_gold_dates():
    gold = pd.read_csv(FIXTURES / "breadth_trend_20261126.csv", index_col=0, parse_dates=True)
    bench = pd.read_csv(FIXTURES / "sh000985_20261126.csv", index_col=0, parse_dates=True)
    assert list(bench.columns) == ["close"]
    assert bench.index.equals(gold.index)
    assert len(bench) == 1532
    first = bench.loc[pd.Timestamp("2020-08-03"), "close"]
    assert pd.notna(first) and float(first) > 0
```

- [ ] **Step 2: Run test to verify it fails**

Run:

```bash
cd /Users/yuxianqi/Project/qlib
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading/test_market_exposure.py::test_sh000985_fixture_aligns_to_gold_dates tests/live_trading/test_market_exposure.py::test_fixture_sha256_matches_sources_manifest -q
```

Expected: FAIL，原因是 `sh000985_20261126.csv` 不存在，或 `SOURCES.json` 尚未收录该文件。

- [ ] **Step 3: Dump SH000985 closes with a file script (not heredoc)**

```bash
mkdir -p /private/tmp/qlib-exposure-charts-20261129
```

写入 `/private/tmp/qlib-exposure-charts-20261129/dump_sh000985.py`：

```python
from pathlib import Path
import pandas as pd
import qlib
from qlib.data import D

ROOT = Path("/Users/yuxianqi/Project/qlib")
GOLD = ROOT / "tests/live_trading/fixtures/market_exposure/breadth_trend_20261126.csv"
OUT = ROOT / "tests/live_trading/fixtures/market_exposure/sh000985_20261126.csv"

qlib.init(provider_uri=str(Path.home() / ".qlib/qlib_data/cn_data"), region="cn", kernels=1)
gold = pd.read_csv(GOLD, index_col=0, parse_dates=True)
start, end = gold.index.min(), gold.index.max()
raw = D.features(["SH000985"], ["$close"], start_time=start, end_time=end)
close = raw.droplevel("instrument")["$close"].rename("close")
close.index = pd.to_datetime(close.index)
aligned = close.reindex(gold.index)
assert len(aligned) == len(gold)
aligned.to_csv(OUT, index_label="datetime", date_format="%Y-%m-%d")
print(f"rows={len(aligned)} na={int(aligned.isna().sum())} first={aligned.iloc[0]}")
```

Run:

```bash
/opt/anaconda3/envs/qlib/bin/python /private/tmp/qlib-exposure-charts-20261129/dump_sh000985.py
```

Expected: `rows=1532`，`first` 为正数。不得前向填充。

- [ ] **Step 4: Record SHA in SOURCES.json**

```bash
/opt/anaconda3/envs/qlib/bin/python -c 'import hashlib,pathlib; p=pathlib.Path("tests/live_trading/fixtures/market_exposure/sh000985_20261126.csv"); print(hashlib.sha256(p.read_bytes()).hexdigest())'
```

把结果写入 `SOURCES.json` 的 `files.sh000985_20261126.csv`：

```json
"sh000985_20261126.csv": {
  "source": "~/.qlib/qlib_data/cn_data/features/sh000985/close.day.bin",
  "sha256": "<step 输出的 hex>"
}
```

不要改另外两个 `sha256`。

- [ ] **Step 5: Run tests to verify they pass**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/live_trading/test_market_exposure.py::test_sh000985_fixture_aligns_to_gold_dates tests/live_trading/test_market_exposure.py::test_fixture_sha256_matches_sources_manifest tests/live_trading/test_market_exposure.py::test_decisions_match_research_defense382_exactly -q
```

Expected: 3 passed。`breadth_trend_20261126.csv` 与 `decisions_defense382.csv` 的 SHA 仍与原 `SOURCES.json` 一致。

- [ ] **Step 6: Skip git commit** unless the user explicitly asks.

---

### Task 2: 只读研究序列加载器

**Files:**
- Create: `quant_platform/exposure_research.py`
- Test: `tests/quant_platform/test_exposure_research.py`

**Interfaces:**
- Consumes: Task 1 的三份 CSV + `SOURCES.json`
- Produces:

```python
class ResearchSeriesError(ValueError): ...

EXPECTED_ROWS = 1532
BASE_DATE = "2020-08-03"
POLICY_ID = "trend_breadth_r3_100_382_v1"
SOURCE_ID = "research_gold_defense382"

def load_research_series(root: Path) -> dict: ...
```

返回 dict 键恰好为：`source`、`policy_id`、`start`、`end`、`base_date`、`base_close`、`benchmark`、`benchmark_name`、`dates`、`target_exposure`、`breadth20`、`breadth_threshold`、`ew_nav`、`ew_ma60`、`benchmark_nav`。数组与 `dates` 等长。非数 → `None`。禁止 `float("nan")`。`benchmark`=`"SH000985"`，`benchmark_name`=`"中证全指"`，`breadth_threshold`=`0.4`。`base_close` 为 2020-08-03 的正收盘；若该日缺失/非正则 `base_close is None` 且 `benchmark_nav` 全为 `None`。`target_exposure` 取 `decisions_defense382.csv` 的 `defense382` 列，不调用 `decide_exposure`。

- [ ] **Step 1: Write failing tests**

`tests/quant_platform/test_exposure_research.py`：

```python
import hashlib
import json
from pathlib import Path

import pandas as pd
import pytest

from quant_platform.exposure_research import ResearchSeriesError, load_research_series

FIXTURES = Path("/Users/yuxianqi/Project/qlib/tests/live_trading/fixtures/market_exposure")


def _write_csv(path, text):
    path.write_text(text)


def _sha_manifest(root, files):
    manifest = {"files": {}}
    for name in files:
        digest = hashlib.sha256((root / name).read_bytes()).hexdigest()
        manifest["files"][name] = {"source": name, "sha256": digest}
    (root / "SOURCES.json").write_text(json.dumps(manifest))


def test_tiny_fixture_normalizes_benchmark_nav(tmp_path):
    _write_csv(tmp_path / "breadth_trend_20261126.csv",
               "datetime,breadth20,ew_below_ma60,ew_nav,ew_ma60\n"
               "2020-08-03,0.5,False,1.2,1.1\n"
               "2020-08-04,0.3,True,1.1,1.15\n")
    _write_csv(tmp_path / "decisions_defense382.csv",
               "datetime,raw_weak,defensive,defense382\n"
               "2020-08-03,False,False,1.0\n"
               "2020-08-04,True,True,0.382\n")
    _write_csv(tmp_path / "sh000985_20261126.csv",
               "datetime,close\n2020-08-03,4000\n2020-08-04,4400\n")
    _sha_manifest(tmp_path, [
        "breadth_trend_20261126.csv", "decisions_defense382.csv", "sh000985_20261126.csv",
    ])
    payload = load_research_series(tmp_path)
    assert payload["dates"] == ["2020-08-03", "2020-08-04"]
    assert payload["target_exposure"] == [1.0, 0.382]
    assert payload["benchmark_nav"] == [1.0, 1.1]
    assert payload["base_close"] == 4000
    assert payload["source"] == "research_gold_defense382"
    assert all(v == v for row in (payload["ew_nav"], payload["breadth20"]) for v in row)


def test_missing_base_close_nulls_benchmark_nav(tmp_path):
    _write_csv(tmp_path / "breadth_trend_20261126.csv",
               "datetime,breadth20,ew_below_ma60,ew_nav,ew_ma60\n2020-08-03,0.5,False,1.2,1.1\n")
    _write_csv(tmp_path / "decisions_defense382.csv",
               "datetime,raw_weak,defensive,defense382\n2020-08-03,False,False,1.0\n")
    _write_csv(tmp_path / "sh000985_20261126.csv", "datetime,close\n2020-08-03,\n")
    _sha_manifest(tmp_path, [
        "breadth_trend_20261126.csv", "decisions_defense382.csv", "sh000985_20261126.csv",
    ])
    payload = load_research_series(tmp_path)
    assert payload["base_close"] is None
    assert payload["benchmark_nav"] == [None]


def test_sha_mismatch_raises(tmp_path):
    for name, body in {
        "breadth_trend_20261126.csv": "datetime,breadth20,ew_below_ma60,ew_nav,ew_ma60\n2020-08-03,0.5,False,1.2,1.1\n",
        "decisions_defense382.csv": "datetime,raw_weak,defensive,defense382\n2020-08-03,False,False,1.0\n",
        "sh000985_20261126.csv": "datetime,close\n2020-08-03,4000\n",
    }.items():
        (tmp_path / name).write_text(body)
    (tmp_path / "SOURCES.json").write_text(json.dumps({
        "files": {"sh000985_20261126.csv": {"sha256": "0" * 64},
                  "breadth_trend_20261126.csv": {"sha256": hashlib.sha256((tmp_path/"breadth_trend_20261126.csv").read_bytes()).hexdigest()},
                  "decisions_defense382.csv": {"sha256": hashlib.sha256((tmp_path/"decisions_defense382.csv").read_bytes()).hexdigest()}}
    }))
    with pytest.raises(ResearchSeriesError, match="sha256"):
        load_research_series(tmp_path)


def test_gold_fixture_has_1532_rows_and_unit_benchmark():
    payload = load_research_series(FIXTURES)
    gold = pd.read_csv(FIXTURES / "decisions_defense382.csv", index_col=0, parse_dates=True)
    assert payload["dates"] == [str(d.date()) for d in gold.index]
    assert len(payload["dates"]) == 1532
    assert payload["target_exposure"] == [float(x) for x in gold["defense382"].tolist()]
    assert payload["benchmark_nav"][0] == 1.0
    assert payload["base_date"] == "2020-08-03"
    assert None not in payload["ew_nav"]
```

- [ ] **Step 2: Run tests to verify they fail**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_exposure_research.py -q
```

Expected: FAIL，`quant_platform.exposure_research` 无法 import。

- [ ] **Step 3: Write minimal loader**

`quant_platform/exposure_research.py`：

```python
from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path

import pandas as pd

EXPECTED_ROWS = 1532
BASE_DATE = "2020-08-03"
POLICY_ID = "trend_breadth_r3_100_382_v1"
SOURCE_ID = "research_gold_defense382"
FILES = (
    "breadth_trend_20261126.csv",
    "decisions_defense382.csv",
    "sh000985_20261126.csv",
)


class ResearchSeriesError(ValueError):
    pass


def _finite(value):
    if value is None or (isinstance(value, float) and not math.isfinite(value)):
        return None
    try:
        if pd.isna(value):
            return None
    except TypeError:
        pass
    number = float(value)
    return number if math.isfinite(number) else None


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_research_series(root: Path) -> dict:
    root = Path(root)
    try:
        manifest = json.loads((root / "SOURCES.json").read_text())["files"]
    except (OSError, KeyError, json.JSONDecodeError) as exc:
        raise ResearchSeriesError("research series manifest unreadable") from exc
    for name in FILES:
        path = root / name
        if not path.is_file():
            raise ResearchSeriesError(f"missing {name}")
        expected = (manifest.get(name) or {}).get("sha256")
        actual = _sha256(path)
        if expected != actual:
            raise ResearchSeriesError(f"sha256 mismatch: {name}")
    signals = pd.read_csv(root / FILES[0], index_col=0, parse_dates=True)
    decisions = pd.read_csv(root / FILES[1], index_col=0, parse_dates=True)
    bench = pd.read_csv(root / FILES[2], index_col=0, parse_dates=True)
    if not signals.index.equals(decisions.index) or not signals.index.equals(bench.index):
        raise ResearchSeriesError("research series dates misaligned")
    dates = [str(day.date()) for day in signals.index]
    if dates[0] != BASE_DATE:
        raise ResearchSeriesError("unexpected research start")
    closes = bench["close"].reindex(signals.index)
    base_close = _finite(closes.iloc[0]) if dates[0] == BASE_DATE else None
    if base_close is None or base_close <= 0:
        benchmark_nav = [None] * len(dates)
        base_close = None
    else:
        benchmark_nav = [
            None if _finite(value) is None else _finite(value) / base_close for value in closes.tolist()
        ]
    payload = {
        "source": SOURCE_ID,
        "policy_id": POLICY_ID,
        "start": dates[0],
        "end": dates[-1],
        "base_date": BASE_DATE,
        "base_close": base_close,
        "benchmark": "SH000985",
        "benchmark_name": "中证全指",
        "dates": dates,
        "target_exposure": [_finite(v) for v in decisions["defense382"].tolist()],
        "breadth20": [_finite(v) for v in signals["breadth20"].tolist()],
        "breadth_threshold": 0.4,
        "ew_nav": [_finite(v) for v in signals["ew_nav"].tolist()],
        "ew_ma60": [_finite(v) for v in signals["ew_ma60"].tolist()],
        "benchmark_nav": benchmark_nav,
    }
    if len(dates) < 1:
        raise ResearchSeriesError("empty research series")
    gold_sha = (manifest.get("decisions_defense382.csv") or {}).get("sha256")
    if gold_sha == "3ff11169ffe4da506713c2eb5324dab709a04f987e0eacf81cfb50f18a6be792" and len(dates) != EXPECTED_ROWS:
        raise ResearchSeriesError("unexpected research row count")
    return payload
```

`3ff11169…` 必须与当前 `SOURCES.json` 里 `decisions_defense382.csv` 的 sha 一致。tiny 测试夹具用自己的 sha，因此不强制 1532。

- [ ] **Step 4: Run tests to verify they pass**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_exposure_research.py -q
```

Expected: 全部 passed。

- [ ] **Step 5: Skip git commit** unless the user explicitly asks.

---

### Task 3: 安装 `GET /api/exposure/research-series`

**Files:**
- Modify: `quant_platform/app.py`（`MONITOR_PATHS`、`create_app` 增加可选 `exposure_research_root`、注册 GET）
- Test: `tests/quant_platform/test_ledgers.py`（追加，不改现有断言）

**Interfaces:**
- Consumes: `load_research_series(root)`、`ResearchSeriesError`
- Produces: `GET /api/exposure/research-series` → 200 + Task 2 payload；错误 → 503 `{"detail": "..."}`；不读 SQLite；不要求 `ledger` 查询参数（有则忽略）

默认 root：`(project_root or Path(__file__).resolve().parents[1]) / "tests/live_trading/fixtures/market_exposure"`。测试注入 `exposure_research_root=tmp_path`。

- [ ] **Step 1: Write failing API tests**

在 `tests/quant_platform/test_ledgers.py` 追加（沿用现有 `client_for` / `ledger_fixture` / `file_state`）。因 `create_app` 尚无 `exposure_research_root`，先改测试用真实夹具或在 Step 3 一并加参数。测试：

```python
from quant_platform.exposure_research import load_research_series

GOLD_ROOT = Path("/Users/yuxianqi/Project/qlib/tests/live_trading/fixtures/market_exposure")


def test_research_series_api_is_ledger_independent_and_read_only(tmp_path):
    config = ledger_fixture(tmp_path, "current", 123)
    old = ledger_fixture(tmp_path, "old", 456)
    with sqlite3.connect(tmp_path / old["storage"]["db_path"]) as conn:
        conn.execute("DROP TABLE market_exposure_decisions")
    conn.close()
    before = file_state(tmp_path / "live_trading")
    with client_for(tmp_path, config) as client:
        response = client.get("/api/exposure/research-series")
        assert response.status_code == 200, response.text
        payload = response.json()
        expected = load_research_series(GOLD_ROOT)
        assert payload["dates"] == expected["dates"]
        assert payload["benchmark_nav"][0] == 1.0
        assert payload["target_exposure"] == expected["target_exposure"]
        ids = {row["strategy_id"]: row["id"] for row in client.get("/api/ledgers").json()["ledgers"]}
        again = client.get("/api/exposure/research-series", params={"ledger": ids["old"]})
        assert again.status_code == 200
        assert again.json()["dates"] == payload["dates"]
        assert client.get("/api/exposure/latest", params={"ledger": ids["old"]}).json() == {
            "decision": None, "execution": None,
        }
        assert client.post("/api/exposure/research-series").status_code in {403, 405}
    assert file_state(tmp_path / "live_trading") == before


def test_research_series_sha_failure_is_503(tmp_path):
    config = ledger_fixture(tmp_path, "current", 123)
    broken = tmp_path / "broken-research"
    broken.mkdir()
    research = tmp_path / "research"
    research.mkdir()
    from quant_platform.app import create_app
    app = create_app(research, tmp_path / "archive", live_config=config,
                     project_root=tmp_path, exposure_research_root=broken)
    with TestClient(app, base_url="http://127.0.0.1:8090") as client:
        response = client.get("/api/exposure/research-series")
        assert response.status_code == 503
        assert "detail" in response.json()
```

`create_app` 增加 `exposure_research_root` 参数；第二测试在该参数落地前会因 TypeError 失败，属预期。

- [ ] **Step 2: Run the first test to verify it fails**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_ledgers.py::test_research_series_api_is_ledger_independent_and_read_only -q
```

Expected: FAIL，404 或 catch-all 503（`unavailable_monitor`），因为 `MONITOR_PATHS` 尚无该路径或未注册路由。

- [ ] **Step 3: Wire the route**

`quant_platform/app.py`：

1. `MONITOR_PATHS` 增加 `"exposure/research-series"`。
2. `create_app(..., exposure_research_root: Path | None = None)`。
3. 在 `ledgers.install_routes(app)` 之后注册：

```python
from .exposure_research import ResearchSeriesError, load_research_series

research_root_for_exposure = Path(exposure_research_root) if exposure_research_root is not None else (
    Path(project_root or Path(__file__).resolve().parents[1])
    / "tests/live_trading/fixtures/market_exposure"
)

@app.get("/api/exposure/research-series")
def exposure_research_series():
    try:
        return load_research_series(research_root_for_exposure)
    except ResearchSeriesError as exc:
        return JSONResponse({"detail": str(exc)}, status_code=503)
```

该路由必须在 `@app.get("/api/{monitor_path:path}")` 之前注册。不要把加载放进 `ledgers.py`。

- [ ] **Step 4: Run API tests plus existing exposure tests**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_ledgers.py -q
```

Expected: 全部 passed，包括原有 latest/history 断言。

- [ ] **Step 5: Skip git commit** unless the user explicitly asks.

---

### Task 4: 历史决策附带对齐的 `benchmark_close`

**Files:**
- Modify: `quant_platform/ledgers.py`（`Ledger.exposure`）
- Test: `tests/quant_platform/test_ledgers.py`

**Interfaces:**
- Consumes: `daily_snapshot.date`、`daily_snapshot.benchmark_close`；`decision.signal_date`
- Produces: 每条 history/latest 决策可含 `benchmark_close: float | None`。仅当 `date == signal_date` 且值有限且 `> 0`。错日快照不得给出有限值。缺列/缺表按 `None`，不得 500。

- [ ] **Step 1: Write failing tests**

```python
def test_exposure_history_attaches_same_day_benchmark_close_only(tmp_path):
    config = ledger_fixture(tmp_path, "current", 100000)
    exposure_fixture(tmp_path, config, day="2026-10-29", trade_day="2026-10-30")
    db = tmp_path / config["storage"]["db_path"]
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE daily_snapshot SET date='2026-10-28', benchmark_close=5000 WHERE date='2026-10-29'")
        conn.execute(
            "INSERT INTO daily_snapshot (date,cash,total_value,benchmark_close) VALUES ('2026-10-29',1,1,4952.5)"
        )
    conn.close()
    with client_for(tmp_path, config) as client:
        latest = client.get("/api/exposure/latest").json()["decision"]
        assert latest["signal_date"] == "2026-10-29"
        assert latest["benchmark_close"] == 4952.5
        rows = client.get("/api/exposure/history", params={"limit": 1}).json()
        assert rows[0]["benchmark_close"] == 4952.5


def test_exposure_history_does_not_borrow_mismatched_benchmark_close(tmp_path):
    config = ledger_fixture(tmp_path, "current", 100000)
    exposure_fixture(tmp_path, config, day="2026-10-29", trade_day="2026-10-30")
    db = tmp_path / config["storage"]["db_path"]
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE daily_snapshot SET date='2026-10-28', benchmark_close=5000")
    conn.close()
    with client_for(tmp_path, config) as client:
        decision = client.get("/api/exposure/latest").json()["decision"]
        assert decision["benchmark_close"] is None
```

`ledger_fixture` 写入的快照日是 `2026-10-29`，与 `exposure_fixture` 默认 `signal_date` 相同；第一测试先把原行改到 10-28，再插入对齐 10-29 的行，避免 `INSERT OR REPLACE` 语义干扰。若 `daily_snapshot` 以 `date` 为主键，这样是安全的。

- [ ] **Step 2: Run tests to verify they fail**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_ledgers.py::test_exposure_history_attaches_same_day_benchmark_close_only tests/quant_platform/test_ledgers.py::test_exposure_history_does_not_borrow_mismatched_benchmark_close -q
```

Expected: FAIL，`benchmark_close` 不在决策 dict 中。

- [ ] **Step 3: Attach the field in `Ledger.exposure`**

在 `quant_platform/ledgers.py` 的 `exposure()` 里，读完 decisions 后：

```python
def _same_day_benchmark_close(conn, signal_date):
    if not conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='daily_snapshot'"
    ).fetchone():
        return None
    columns = {row[1] for row in conn.execute("PRAGMA table_info(daily_snapshot)")}
    if "benchmark_close" not in columns:
        return None
    row = conn.execute(
        "SELECT benchmark_close FROM daily_snapshot WHERE date=? LIMIT 1",
        (signal_date,),
    ).fetchone()
    if row is None:
        return None
    value = row["benchmark_close"]
    if value is None or not math.isfinite(value) or value <= 0:
        return None
    return float(value)

# inside the loop, after assembling decision:
decision["benchmark_close"] = _same_day_benchmark_close(conn, decision["signal_date"])
```

不要用 `ORDER BY date DESC` 的最近快照。不要用 `broker_account_snapshot`。

- [ ] **Step 4: Run ledger tests**

```bash
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_ledgers.py -q
```

Expected: 全部 passed。

- [ ] **Step 5: Skip git commit** unless the user explicitly asks.

---

### Task 5: `createChartManager.replaceAll`

**Files:**
- Modify: `quant_platform/static/js/monitor_runtime.js`
- Test: `tests/quant_platform/test_frontend.cjs`

**Interfaces:**
- Consumes: 现有 `replace(chart)` / `clear()` / `current()`
- Produces: `replaceAll(charts: iterable)` 释放上一组全部实例，跟踪新数组；`resize` 对每个调用 `resize()`；`clear()` 释放全部；`replace(chart)` 等价于 `replaceAll(chart ? [chart] : [])`；`current()` 仍返回数组最后一项或 `null`（保持现有单图测试）

不要修改 `live_trading/web/static/js/monitor_runtime.js`。

- [ ] **Step 1: Write the failing test**

在 `tests/quant_platform/test_frontend.cjs` 追加：

```javascript
test('chart manager replaceAll resizes every chart and disposes the previous set', () => {
    const resizeHandlers = [];
    const c = R.createChartManager({addEventListener(name, handler) {
        assert.equal(name, 'resize'); resizeHandlers.push(handler);
    }});
    const chart = () => ({disposed: 0, resized: 0, dispose() { this.disposed += 1; }, resize() { this.resized += 1; }});
    const a = chart(), b = chart(), d = chart();
    c.replaceAll([a, b]);
    resizeHandlers[0]();
    assert.equal(a.resized, 1);
    assert.equal(b.resized, 1);
    c.replaceAll([d]);
    assert.equal(a.disposed, 1);
    assert.equal(b.disposed, 1);
    resizeHandlers[0]();
    assert.equal(d.resized, 1);
    assert.equal(c.current(), d);
    c.clear();
    assert.equal(d.disposed, 1);
    assert.equal(c.current(), null);
});
```

- [ ] **Step 2: Run test to verify it fails**

```bash
node --test tests/quant_platform/test_frontend.cjs
```

Expected: FAIL，`replaceAll` is not a function。

- [ ] **Step 3: Implement replaceAll**

把 `quant_platform/static/js/monitor_runtime.js` 的 `createChartManager` 改为：

```javascript
function createChartManager(resizeTarget) {
    let activeCharts = [];
    resizeTarget.addEventListener('resize', () => {
        activeCharts.forEach(chart => chart.resize());
    });
    return {
        replace(chart) {
            return this.replaceAll(chart ? [chart] : []);
        },
        replaceAll(charts) {
            const next = [...charts].filter(Boolean);
            activeCharts.forEach(chart => {
                if (!next.includes(chart)) chart.dispose();
            });
            activeCharts = next;
            return activeCharts[activeCharts.length - 1] || null;
        },
        clear() {
            activeCharts.forEach(chart => chart.dispose());
            activeCharts = [];
        },
        current() { return activeCharts[activeCharts.length - 1] || null; },
    };
}
```

- [ ] **Step 4: Run frontend runtime tests**

```bash
node --test tests/quant_platform/test_frontend.cjs
```

Expected: 全部 passed，包括原 `replace`/`clear` 测试。

- [ ] **Step 5: Skip git commit** unless the user explicitly asks.

---

### Task 6: 仓位页三张图

**Files:**
- Modify: `quant_platform/static/js/monitor.js`（`renderExposure`、绘图、空态）
- Modify: `tests/quant_platform/test_monitor_ledgers.cjs`（`defaultData`、现有 exposure 测试、新测试）

**Interfaces:**
- Consumes: `GET /api/exposure/research-series`、`GET /api/exposure/history?limit=366`、`GET /api/exposure/latest`、`chartManager.replaceAll`、`window.echarts`
- Produces: 三个容器 `id="exposure-chart-target"`、`exposure-chart-breadth`、`exposure-chart-trend`。无决策仍渲染容器。卡片数字仍只来自 `latest.decision`。

x 轴 = 研究 `dates` ∪ 实盘 `signal_date` 升序。研究在金标准结束后为 `null`。实盘 `benchmark_nav = benchmark_close / research.base_close`（仅当两者有限且 `base_close > 0`）。实盘 `ew_nav`/`ew_ma60` 不按研究缩放。`connectNulls: false`。默认 dataZoom `startValue` = 最后日期往前 2 个日历年。三图 `echarts.connect('exposure-charts')`。离开页面现有 `PlatformMonitor.clear()` 已调用 `chartManager.clear()`。

无 ECharts：对每张图用 `PlatformHelpers.lineChart` 画左轴研究序列，并在图区加「中证全指需要 ECharts」。

研究序列请求失败：三个容器区域显示错误文案（使用 `esc`），卡片/表不受影响。

- [ ] **Step 1: Extend the monitor test double and write failing assertions**

在 `tests/quant_platform/test_monitor_ledgers.cjs` 的 `defaultData` 增加：

```javascript
if (url.pathname === '/api/exposure/research-series') return {
    source: 'research_gold_defense382', policy_id: 'trend_breadth_r3_100_382_v1',
    start: '2020-08-03', end: '2020-08-04', base_date: '2020-08-03', base_close: 4000,
    benchmark: 'SH000985', benchmark_name: '中证全指', breadth_threshold: 0.4,
    dates: ['2020-08-03', '2020-08-04'],
    target_exposure: [1, 0.382], breadth20: [0.5, 0.3],
    ew_nav: [1.2, 1.1], ew_ma60: [1.1, 1.15], benchmark_nav: [1, 1.1],
};
if (url.pathname === '/api/exposure/latest') return {decision: null, execution: null};
if (url.pathname === '/api/exposure/history') return [];
```

把现有 `exposure is a separate monitor route...` 测试改为：空决策仍出现「暂无仓位信号」，并且存在三个图 id。现有带决策测试继续断言卡片文案，并断言请求含 `research-series` 与 `history` 的 `limit=366`。

新增：

```javascript
test('exposure empty ledger still renders research chart mounts', async () => {
    const page = await monitorPage({hash: '#exposure'});
    assert.match(page.get('#content').textContent, /暂无仓位信号/);
    assert.ok(page.get('#exposure-chart-target'));
    assert.ok(page.get('#exposure-chart-breadth'));
    assert.ok(page.get('#exposure-chart-trend'));
    assert.equal(page.requests.some(url => url.pathname === '/api/exposure/research-series'), true);
    assert.equal(page.requests.some(url => url.pathname === '/api/exposure/history' && url.searchParams.get('limit') === '366'), true);
});
```

把原来 `history?limit=60` 的隐含依赖改掉：所有 exposure 页请求 history 使用 366。

- [ ] **Step 2: Run monitor tests to verify new assertions fail**

```bash
node --test tests/quant_platform/test_monitor_ledgers.cjs
```

Expected: FAIL，缺少三个图 id，或仍请求 `limit=60`。

- [ ] **Step 3: Implement rendering**

`renderExposure` 改为并行：

```javascript
const [latest, history, research] = await Promise.all([
    api('/exposure/latest'),
    api('/exposure/history?limit=366'),
    api('/exposure/research-series').catch(error => ({error: error.message})),
]);
```

无决策时不要 `return` 掉图。卡片空态 HTML 之后仍插入：

```html
<div class="panel"><h3>目标仓位</h3><div class="chart" id="exposure-chart-target" style="height:300px"></div></div>
<div class="panel"><h3>20日市场广度</h3><div class="chart" id="exposure-chart-breadth" style="height:300px"></div></div>
<div class="panel"><h3>全A等权净值</h3><div class="chart" id="exposure-chart-trend" style="height:300px"></div></div>
```

在 `content.innerHTML = html` 之后调用 `drawExposureCharts(research, history || [])`。

`drawExposureCharts` 要点：

```javascript
function unionDates(researchDates, liveRows) {
    const set = new Set(researchDates || []);
    for (const row of liveRows) if (row && row.signal_date) set.add(row.signal_date);
    return [...set].sort();
}

function mapByDate(dates, values) {
    const table = new Map();
    (dates || []).forEach((date, index) => table.set(date, values[index] ?? null));
    return table;
}

function align(axis, table) {
    return axis.map(date => {
        if (!table.has(date)) return null;
        const value = table.get(date);
        return validNumber(value) ? Number(value) : null;
    });
}
```

实盘点序列：只在 `history` 出现的日期放值，其余 `null`（ECharts scatter 或 `line` + `showSymbol: true` + `lineStyle.width: 0`）。中证全指实盘：`validNumber(row.benchmark_close) && validNumber(research.base_close) && research.base_close > 0 ? row.benchmark_close / research.base_close : null`。

每张图 `yAxis: [{type:'value', scale:true}, {type:'value', scale:true}]`。右轴 series `yAxisIndex: 1`，名称「中证全指」。广度图加 `markLine` 或一条全 `0.4` 的虚线 series「广度阈值」。趋势图左轴两条：等权净值、60日均线。

默认窗：

```javascript
const end = axis.at(-1);
const startValue = axis.find(date => date >= String(new Date(Date.parse(end + 'T00:00:00+08:00') - 2 * 365 * 24 * 3600 * 1000).toISOString().slice(0, 10))) || axis[0];
```

时区用字符串更稳：`end` 为 `YYYY-MM-DD` 时，年份减 2 得到 `YYYY-MM-DD`（处理 2 月 29 日：若不存在则用 2 月 28 日）。

`research.error` 或缺少 `dates`：三个容器 `innerHTML = '<div class="empty">研究对照曲线暂不可用</div>'` 并 `chartManager.clear()`。

图例含「研究对照」「实盘账本」。tooltip `trigger: 'axis'`。

- [ ] **Step 4: Run monitor + frontend tests**

```bash
node --test tests/quant_platform/test_monitor_ledgers.cjs tests/quant_platform/test_frontend.cjs
```

Expected: 全部 passed。原卡片文案测试（防守、38.20%、无记录转义）仍然成立。

- [ ] **Step 5: Skip git commit** unless the user explicitly asks.

---

### Task 7: 浏览器验收与临时文件清理

**Files:**
- 无新仓库文件。可能修改 Task 6 的缺陷。
- Delete: `/private/tmp/qlib-exposure-charts-20261129/dump_sh000985.py` 及该目录

**Interfaces:**
- Consumes: 本机已在 8090 运行的平台（LaunchAgent monitor，配置 `alla_v2_top5d1f100_tb382_postclose_real_active`）
- Produces: 行为验收，不是单张截图

- [ ] **Step 1: Run focused automated suite**

```bash
cd /Users/yuxianqi/Project/qlib
/opt/anaconda3/envs/qlib/bin/python -m pytest tests/quant_platform/test_exposure_research.py tests/quant_platform/test_ledgers.py tests/live_trading/test_market_exposure.py -q
node --test tests/quant_platform/test_monitor_ledgers.cjs tests/quant_platform/test_frontend.cjs
```

Expected: 全部 passed。

- [ ] **Step 2: Hit the live API**

```bash
curl -sS 'http://127.0.0.1:8090/api/exposure/research-series' | /opt/anaconda3/envs/qlib/bin/python -c 'import json,sys; d=json.load(sys.stdin); print(len(d["dates"]), d["dates"][0], d["dates"][-1], d["benchmark_nav"][0], d["benchmark_name"])'
curl -sS 'http://127.0.0.1:8090/api/exposure/latest'
```

Expected: `1532 2020-08-03 2026-11-26 1.0 中证全指`。latest 卡片字段与页面一致。

- [ ] **Step 3: Browser-check `#exposure`**

打开 `http://127.0.0.1:8090/#exposure`。确认：三张图出现；右轴中证全指；默认约两年；把缩放拖到 2026-11 能看到 11-27 实盘点（若 latest 存在）；卡片目标仓位/广度/净值比与 `/api/exposure/latest` 一致；刷新哈希仍是 `#exposure`；无页面脚本异常。窄问题一下图是否仍在。

若 LaunchAgent 尚未加载新静态文件，硬刷新。不要重启成旧 YAML。

- [ ] **Step 4: Delete the dump script directory**

```bash
rm -rf /private/tmp/qlib-exposure-charts-20261129
```

确认仓库内没有该 dump 脚本。`git status` 只应出现夹具、平台代码和测试；不要把无关实验产物加进来。

- [ ] **Step 5: Skip git commit** unless the user explicitly asks.

---

## Spec coverage

| 规格 | 任务 |
|---|---|
| 金标准 + SH000985 冻结、SHA、1532 日 | Task 1–2 |
| `GET /api/exposure/research-series`、账本无关、503 | Task 3 |
| history `benchmark_close` 同日对齐 | Task 4 |
| 三图双轴、研究线、实盘点、阈值、默认两年 | Task 6 |
| `replaceAll` | Task 5 |
| 无决策仍画研究图 | Task 6 |
| 不用指数当趋势条件、不重算、不回填、不提交 | Global Constraints |
| 浏览器验收、清理临时脚本 | Task 7 |
| 原两份金标准 CSV 字节不变 | Task 1 |
