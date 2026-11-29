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


GOLD_END = "2026-11-26"


def _extension_csv(path, rows):
    path.write_text(
        "datetime,breadth20,ew_below_ma60,ew_nav,ew_ma60,target_exposure,close\n" + rows
    )


def test_missing_extension_keeps_gold_1532():
    payload = load_research_series(FIXTURES, extension_path=FIXTURES / "missing.csv")
    assert len(payload["dates"]) == 1532
    assert payload["dates"][-1] == GOLD_END
    assert payload["source"] == "research_gold_defense382"
    assert payload["benchmark_nav"][0] == 1.0


def test_extension_appends_next_session_and_keeps_base_nav(tmp_path):
    gold = load_research_series(FIXTURES)
    last_nav = gold["ew_nav"][-1]
    _extension_csv(tmp_path / "ext.csv", "2026-11-27,0.35,True,2.5,2.4,0.382,4700\n")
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
