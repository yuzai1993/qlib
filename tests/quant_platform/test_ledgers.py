"""Monitor selection must isolate complete ledgers without changing their contents."""

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from quant_platform.app import create_app
from quant_platform.exposure_research import load_research_series


def ledger_fixture(root, name, cash, *, pending=1, snapshot=True):
    from live_trading.modules.fill_importer import LiveRecorder
    from live_trading.modules.monitor_store import MonitorStore

    db = root / "live_trading/data" / f"{name}.db"
    recorder = LiveRecorder(str(db))
    recorder.set_cash(cash)
    recorder.record_batch("shared-batch", "2026-10-30", "LIVE", pending)
    recorder.record_orders("shared-batch", [
        {
            "client_order_id": f"order-{i}", "stock_code": "600000.SH",
            "instrument_qlib": "SH600000", "side": "BUY", "quantity": 0,
            "target_value": cash / pending, "price_type": "CLOSE_AUCTION_TOPK_CASH_V1",
            "limit_price": 0, "priority": i,
        }
        for i in range(pending)
    ])
    store = MonitorStore(str(db))
    if snapshot:
        store.upsert_daily_snapshot({
            "date": "2026-10-29", "cash": cash, "market_value": 0,
            "total_value": cash, "position_count": 0,
        })
    store.record_pipeline_event("2026-10-30", "report", "OK", name)
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE batches SET strategy_id=?, signal_date='2026-10-29'", (name,))
        conn.execute("INSERT INTO predictions VALUES ('2026-10-29','SH600000',?,1)", (cash,))
        conn.execute(
            "INSERT INTO fills (batch_id,client_order_id,mode,stock_code,side,status,message) "
            "VALUES ('shared-batch','receipt','LIVE','600000.SH','BUY','REJECTED',?)", (name,),
        )
    conn.close()
    # Stabilize the fixture before hashing: live WAL coordination is tested by
    # the recorder suite, and SQLite can create coordination sidecars in ro mode.
    conn = sqlite3.connect(db)
    conn.execute("PRAGMA journal_mode=DELETE")
    conn.close()
    config = {
        "storage": {"db_path": str(db.relative_to(root))},
        "live": {"bridge_root": str(root / "bridge"), "strategy_id": name},
        "monitor": {"benchmark_name": name},
    }
    config_path = root / "live_trading/configs" / f"{name}.yaml"
    config_path.parent.mkdir(parents=True, exist_ok=True)
    config_path.write_text(yaml.safe_dump(config))
    return config


def client_for(root, config=None, exposure_research_root=None, exposure_research_extension=None):
    research = root / "research"
    research.mkdir(exist_ok=True)
    kwargs = {"live_config": config, "project_root": root}
    if exposure_research_root is not None:
        kwargs["exposure_research_root"] = exposure_research_root
    if exposure_research_extension is not None:
        kwargs["exposure_research_extension"] = exposure_research_extension
    return TestClient(
        create_app(research, root / "archive", **kwargs),
        base_url="http://127.0.0.1:8090",
    )


def file_state(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in root.rglob("*") if p.is_file()}


def test_catalog_deduplicates_database_aliases_and_prefers_explicit_default_config(tmp_path):
    old = ledger_fixture(tmp_path, "old", 123)
    current = ledger_fixture(tmp_path, "new", 456)
    alias = {**current, "live": {**current["live"], "strategy_id": "prepared-alias"}}
    (tmp_path / "live_trading/configs/00_prepared.yaml").write_text(yaml.safe_dump(alias))
    with client_for(tmp_path, current) as client:
        response = client.get("/api/ledgers")
        assert response.status_code == 200
        catalog = response.json()
        assert len(catalog["ledgers"]) == 2
        selected = next(row for row in catalog["ledgers"] if row["id"] == catalog["default_ledger"])
        assert selected["strategy_id"] == "new"
        assert str(tmp_path) not in response.text
        assert ".db" not in response.text
        assert client.get("/api/overview").json()["cash"] == 456


def test_every_monitor_route_uses_the_selected_ledger_and_clients_stay_isolated(tmp_path):
    old = ledger_fixture(tmp_path, "old", 123)
    ledger_fixture(tmp_path, "new", 456, pending=5, snapshot=False)
    with client_for(tmp_path, old) as client:
        rows = client.get("/api/ledgers").json()["ledgers"]
        ids = {row["strategy_id"]: row["id"] for row in rows}
        for name, cash, planned in [("new", 456, 5), ("old", 123, 1), ("new", 456, 5)]:
            def get(path):
                response = client.get(path, params={"ledger": ids[name]})
                assert response.status_code == 200, response.text
                return response.json()

            overview = get("/api/overview")
            assert overview["strategy_id"] == name
            assert overview["cash"] == cash
            assert get("/api/positions")["cash"] == cash
            assert get("/api/cashflows")["cash"] == cash
            assert get("/api/batches")[0]["planned"] == planned
            detail = get("/api/batches/shared-batch")
            assert len(detail["orders"]) == planned
            assert detail["fills"][0]["message"] == name
            assert get("/api/batches/shared-batch/fills")[0]["message"] == name
            assert get("/api/predictions")["data"][0]["score"] == cash
            assert get("/api/predictions/summary")["mean_score"] == cash
            assert get("/api/predictions/daily-mean")[0]["mean_score"] == cash
            assert get("/api/predictions/dates") == ["2026-10-29"]
            assert get("/api/predictions/instruments")[0]["instrument"] == "SH600000"
            assert get("/api/pipeline")["days"]["2026-10-30"]["report"]["message"] == name
            assert get("/api/alerts") == []
            assert get("/api/corporate-actions")["events"] == []
            assert len(get("/api/nav")) == (0 if name == "new" else 1)
        # Selection is request state; an unscoped request still reads the server default.
        assert client.get("/api/overview").json()["cash"] == 123


@pytest.mark.parametrize("unsafe", ["../new", "/etc/passwd", "file:///etc/passwd", "new.db", "x' OR 1=1--", ""])
def test_unknown_or_unsafe_ledger_is_rejected_without_falling_back(tmp_path, unsafe):
    config = ledger_fixture(tmp_path, "old", 123)
    with client_for(tmp_path, config) as client:
        for route in ["/api/overview", "/api/nav", "/api/batches/shared-batch/fills"]:
            response = client.get(route, params={"ledger": unsafe})
            assert response.status_code == 404
            assert unsafe not in response.json()["detail"] or unsafe == ""
            assert str(tmp_path) not in response.text


def test_discovery_excludes_missing_malformed_outside_and_old_schema_without_mutation(tmp_path):
    valid = ledger_fixture(tmp_path, "valid", 123)
    config_root = tmp_path / "live_trading/configs"
    (config_root / "malformed.yaml").write_text("[invalid: [")
    missing = {**valid, "storage": {"db_path": "live_trading/data/missing/sub.db"}}
    (config_root / "missing.yaml").write_text(yaml.safe_dump(missing))
    outside = tmp_path / "private.db"
    with sqlite3.connect(outside) as conn:
        conn.execute("CREATE TABLE secret (value TEXT)")
    conn.close()
    (config_root / "outside.yaml").write_text(yaml.safe_dump({**valid, "storage": {"db_path": str(outside)}}))
    legacy = tmp_path / "live_trading/data/legacy.db"
    with sqlite3.connect(legacy) as conn:
        conn.execute("CREATE TABLE daily_snapshot (date TEXT)")
    conn.close()
    (config_root / "legacy.yaml").write_text(yaml.safe_dump({**valid, "storage": {"db_path": str(legacy)}}))
    (tmp_path / "live_trading/data/escape.db").symlink_to(outside)
    (config_root / "escape.yaml").write_text(yaml.safe_dump({**valid, "storage": {"db_path": "live_trading/data/escape.db"}}))
    before = file_state(tmp_path / "live_trading")
    with client_for(tmp_path, missing) as client:
        catalog = client.get("/api/ledgers").json()
        assert [row["strategy_id"] for row in catalog["ledgers"]] == ["valid"]
        assert catalog["default_ledger"] == catalog["ledgers"][0]["id"]
        assert client.get("/api/overview").json()["cash"] == 123
        assert client.get("/api/research").status_code == 200
    assert file_state(tmp_path / "live_trading") == before
    assert not (tmp_path / "live_trading/data/missing").exists()


def test_catalog_and_queries_fail_closed_if_ledger_disappears(tmp_path):
    config = ledger_fixture(tmp_path, "current", 123)
    with client_for(tmp_path, config) as client:
        ledger_id = client.get("/api/ledgers").json()["default_ledger"]
        db = tmp_path / config["storage"]["db_path"]
        db.unlink()
        assert client.get("/api/ledgers").json() == {"ledgers": [], "default_ledger": None}
        assert client.get("/api/overview", params={"ledger": ledger_id}).status_code == 503
        assert client.get("/api/overview").status_code == 503
        assert client.get("/api/health").json()["monitor_status"] == "unavailable"
        assert not db.exists()


def test_new_ledger_without_monitor_tables_displays_pending_plan_and_cash_without_initialization(tmp_path, monkeypatch):
    from live_trading.modules.fill_importer import LiveRecorder
    from live_trading.modules.monitor_store import MonitorStore

    config = ledger_fixture(tmp_path, "new", 244607, pending=5, snapshot=False)
    db = tmp_path / config["storage"]["db_path"]
    with sqlite3.connect(db) as conn:
        for table in ("daily_snapshot", "position_snapshot", "pipeline_events", "alerts"):
            conn.execute(f"DROP TABLE {table}")
    conn.close()
    before = file_state(tmp_path / "live_trading")

    def forbidden(*args, **kwargs):
        raise AssertionError("monitor selection must not initialize or migrate the ledger")

    monkeypatch.setattr(LiveRecorder, "_init_db", forbidden)
    monkeypatch.setattr(MonitorStore, "_init_db", forbidden)
    with client_for(tmp_path, config) as client:
        catalog = client.get("/api/ledgers").json()
        assert len(catalog["ledgers"]) == 1
        selected = {"ledger": catalog["default_ledger"]}
        overview = client.get("/api/overview", params=selected).json()
        assert overview["snapshot"] is None
        assert overview["cash"] == 244607
        assert client.get("/api/positions", params=selected).json()["cash"] == 244607
        assert client.get("/api/nav", params=selected).json() == []
        assert client.get("/api/alerts", params=selected).json() == []
        assert client.get("/api/pipeline", params=selected).json()["days"] == {}
        assert client.get("/api/positions/history", params={"date": "2026-10-29", **selected}).json()["positions"] == []
        detail = client.get("/api/batches/shared-batch", params=selected).json()
        assert len(detail["orders"]) == 5
        assert detail["reconcile"]["planned"] == 5
    assert file_state(tmp_path / "live_trading") == before


@pytest.mark.parametrize("column", ["is_fresh", "ordering_trusted"])
def test_incompatible_snapshot_metadata_is_not_listed_or_ready_and_is_never_migrated(tmp_path, column):
    config = ledger_fixture(tmp_path, "old-metadata", 123)
    db = tmp_path / config["storage"]["db_path"]
    with sqlite3.connect(db) as conn:
        conn.execute(f"ALTER TABLE broker_snapshot_imports DROP COLUMN {column}")
    conn.close()
    before = file_state(tmp_path / "live_trading")
    with client_for(tmp_path, config) as client:
        assert client.get("/api/ledgers").json() == {"ledgers": [], "default_ledger": None}
        assert client.get("/api/health").json()["monitor_status"] == "unavailable"
        assert client.get("/api/overview").status_code == 503
    assert file_state(tmp_path / "live_trading") == before


def test_selected_ledger_that_becomes_incompatible_returns_503_without_migration_details(tmp_path):
    config = ledger_fixture(tmp_path, "current", 123)
    with client_for(tmp_path, config) as client:
        ledger_id = client.get("/api/ledgers").json()["default_ledger"]
        db = tmp_path / config["storage"]["db_path"]
        with sqlite3.connect(db) as conn:
            conn.execute("ALTER TABLE broker_snapshot_imports DROP COLUMN is_fresh")
        conn.close()
        response = client.get("/api/overview", params={"ledger": ledger_id})
        assert response.status_code == 503
        assert "migration" not in response.text
        assert str(db) not in response.text


@pytest.mark.parametrize("loop_kind", ["config", "database"])
def test_discovery_skips_symlink_loops_without_blocking_research_or_valid_ledgers(tmp_path, loop_kind):
    config = ledger_fixture(tmp_path, "valid", 123)
    config_root = tmp_path / "live_trading/configs"
    if loop_kind == "config":
        path = config_root / "loop.yaml"
        path.symlink_to(path)
    else:
        path = tmp_path / "live_trading/data/loop.db"
        path.symlink_to(path)
        (config_root / "loop.yaml").write_text(yaml.safe_dump({
            **config, "storage": {"db_path": str(path)},
        }))
    with client_for(tmp_path, config) as client:
        rows = client.get("/api/ledgers").json()["ledgers"]
        assert [row["strategy_id"] for row in rows] == ["valid"]
        assert client.get("/api/overview").json()["cash"] == 123
        assert client.get("/api/research").status_code == 200
        assert client.get("/api/analyses").status_code == 200


@pytest.mark.parametrize("monitor", [None, [], "invalid"])
def test_malformed_optional_config_section_is_not_advertised(tmp_path, monitor):
    valid = ledger_fixture(tmp_path, "valid", 123)
    malformed = ledger_fixture(tmp_path, "malformed", 456)
    malformed["monitor"] = monitor
    (tmp_path / "live_trading/configs/malformed.yaml").write_text(yaml.safe_dump(malformed))
    with client_for(tmp_path, valid) as client:
        assert [row["strategy_id"] for row in client.get("/api/ledgers").json()["ledgers"]] == ["valid"]
        assert client.get("/api/overview").json()["cash"] == 123


@pytest.mark.parametrize("mutation", [
    "ALTER TABLE signal_orders DROP COLUMN priority",
    "ALTER TABLE corporate_actions DROP COLUMN ex_date",
    "ALTER TABLE pipeline_events RENAME TO old_pipeline; "
    "CREATE TABLE pipeline_events AS SELECT trade_date,stage,status,message,created_at FROM old_pipeline; "
    "DROP TABLE old_pipeline",
    "ALTER TABLE alerts RENAME TO old_alerts; "
    "CREATE TABLE alerts AS SELECT trade_date,level,rule,message,channel,sent_ok,created_at FROM old_alerts; "
    "DROP TABLE old_alerts",
])
def test_catalog_rejects_schema_missing_columns_needed_to_order_monitor_queries(tmp_path, mutation):
    config = ledger_fixture(tmp_path, "old-schema", 123)
    db = tmp_path / config["storage"]["db_path"]
    with sqlite3.connect(db) as conn:
        conn.executescript(mutation)
    conn.close()
    with client_for(tmp_path, config) as client:
        assert client.get("/api/ledgers").json() == {"ledgers": [], "default_ledger": None}
        assert client.get("/api/health").json()["monitor_status"] == "unavailable"
        assert client.get("/api/batches/shared-batch").status_code == 503


def exposure_fixture(root, config, *, day="2026-10-29", trade_day="2026-10-30", regime="DEFENSIVE"):
    db = root / config["storage"]["db_path"]
    audit = {"ew_nav": 0.97, "ew_ma60": 1.0, "above_count": 70,
             "close_count": 5000, "previous_close_count": 5001,
             "close_coverage_ratio": 5000 / 5001,
             "allocation_id": "equal_slot_new_proportional_kept_v1", "breadth_threshold": 0.4}
    with sqlite3.connect(db) as conn:
        conn.execute(
            "INSERT INTO market_exposure_decisions "
            "(strategy_id,signal_date,trade_date,mode,policy_id,regime,target_exposure,raw_weak_window,"
            "breadth20,ew_nav_to_ma60,eligible_count,breadth_margin,trend_margin,data_calendar_last,audit_json,computed_at) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (config["live"]["strategy_id"], day, trade_day, "enforce", "trend_breadth_r3_100_382_v1",
             regime, 0.382 if regime == "DEFENSIVE" else 1.0, "[true,false,false]", 0.07, 0.97,
             1000, -0.33, -0.03, day, json.dumps(audit), day + "T20:00:00+08:00"),
        )
    conn.close()


def test_exposure_api_reads_decisions_audit_and_date_matched_broker_snapshot_without_writes(tmp_path):
    config = ledger_fixture(tmp_path, "current", 61800)
    exposure_fixture(tmp_path, config)
    exposure_fixture(tmp_path, config, day="2026-10-28", trade_day="2026-10-29", regime="NORMAL")
    db = tmp_path / config["storage"]["db_path"]
    with sqlite3.connect(db) as conn:
        conn.execute("INSERT INTO broker_account_snapshot (batch_id,trade_date,total_asset,market_value,ts) "
                     "VALUES ('shared-batch','2026-10-30',100000,38200,'2026-10-30T17:00:00+08:00')")
        conn.execute("INSERT INTO broker_snapshot_imports "
                     "(batch_id,trade_date,import_sequence,imported_at,ordering_trusted,is_fresh,evidence_strategy_id) "
                     "VALUES ('shared-batch','2026-10-30',1,'2026-10-30T17:00:00',1,1,'current')")
    conn.close()
    before = file_state(tmp_path / "live_trading")
    with client_for(tmp_path, config) as client:
        response = client.get("/api/exposure/latest")
        assert response.status_code == 200, response.text
        latest = response.json()
        assert latest["decision"]["regime"] == "DEFENSIVE"
        assert latest["decision"]["raw_weak_window"] == [True, False, False]
        assert latest["decision"]["ew_nav"] == 0.97
        assert latest["decision"]["above_count"] == 70
        assert latest["decision"]["allocation_id"] == "equal_slot_new_proportional_kept_v1"
        assert "audit_json" not in latest["decision"]
        assert latest["execution"]["actual_exposure"] == 0.382
        assert latest["execution"]["source"] == "broker_account_snapshot"
        assert latest["execution"]["aligned"] is True
        assert latest["execution"]["batch_id"] == "shared-batch"
        rows = client.get("/api/exposure/history", params={"limit": 1}).json()
        assert [row["signal_date"] for row in rows] == ["2026-10-29"]
        assert client.get("/api/exposure/history", params={"limit": 10000}).status_code == 422
        assert client.post("/api/exposure/latest").status_code in {403, 405}
    assert file_state(tmp_path / "live_trading") == before


def test_exposure_api_handles_old_ledger_and_isolates_selected_strategy(tmp_path):
    current = ledger_fixture(tmp_path, "current", 123)
    old = ledger_fixture(tmp_path, "old", 456)
    exposure_fixture(tmp_path, current)
    with sqlite3.connect(tmp_path / old["storage"]["db_path"]) as conn:
        conn.execute("DROP TABLE market_exposure_decisions")
    conn.close()
    before = file_state(tmp_path / "live_trading")
    with client_for(tmp_path, current) as client:
        ids = {row["strategy_id"]: row["id"] for row in client.get("/api/ledgers").json()["ledgers"]}
        assert client.get("/api/exposure/history", params={"ledger": ids["old"]}).json() == []
        assert client.get("/api/exposure/latest", params={"ledger": ids["old"]}).json() == {"decision": None, "execution": None}
        latest = client.get("/api/exposure/latest", params={"ledger": ids["current"]}).json()
        assert latest["decision"]["strategy_id"] == "current"
        assert latest["execution"]["source"] == "daily_snapshot"
        assert latest["execution"]["aligned"] is False
        assert latest["execution"]["date"] == "2026-10-29"
        assert client.get("/api/exposure/latest", params={"ledger": "../private"}).status_code == 404
    assert file_state(tmp_path / "live_trading") == before


def test_exposure_missing_audit_indicators_are_not_invented(tmp_path):
    config = ledger_fixture(tmp_path, "current", 123)
    exposure_fixture(tmp_path, config)
    with sqlite3.connect(tmp_path / config["storage"]["db_path"]) as conn:
        conn.execute("UPDATE market_exposure_decisions SET audit_json='{}',breadth20=NULL,mode='override'")
    conn.close()
    with client_for(tmp_path, config) as client:
        decision = client.get("/api/exposure/latest").json()["decision"]
        assert decision["breadth20"] is None
        assert decision["ew_nav"] is None
        assert decision["above_count"] is None
        assert decision["close_coverage_ratio"] is None


def test_exposure_history_attaches_same_day_benchmark_close_only(tmp_path):
    config = ledger_fixture(tmp_path, "current", 100000)
    exposure_fixture(tmp_path, config, day="2026-10-29", trade_day="2026-10-30")
    db = tmp_path / config["storage"]["db_path"]
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE daily_snapshot SET date='2026-10-28', benchmark_close=5000 WHERE date='2026-10-29'")
        conn.execute(
            "INSERT INTO daily_snapshot "
            "(date,cash,market_value,total_value,position_count,benchmark_close) "
            "VALUES ('2026-10-29',1,0,1,0,4952.5)"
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


def test_exposure_latest_nulls_non_numeric_same_day_benchmark_close(tmp_path):
    config = ledger_fixture(tmp_path, "current", 100000)
    exposure_fixture(tmp_path, config, day="2026-10-29", trade_day="2026-10-30", regime="DEFENSIVE")
    db = tmp_path / config["storage"]["db_path"]
    with sqlite3.connect(db) as conn:
        conn.execute(
            "UPDATE daily_snapshot SET benchmark_close=? WHERE date=?",
            ("not-a-number", "2026-10-29"),
        )
    conn.close()
    with client_for(tmp_path, config) as client:
        response = client.get("/api/exposure/latest")
        assert response.status_code == 200, response.text
        decision = response.json()["decision"]
        assert decision["benchmark_close"] is None
        assert decision["regime"] == "DEFENSIVE"
        assert decision["signal_date"] == "2026-10-29"


GOLD_ROOT = Path("/Users/yuxianqi/Project/qlib/tests/live_trading/fixtures/market_exposure")


def test_research_series_api_is_ledger_independent_and_read_only(tmp_path):
    config = ledger_fixture(tmp_path, "current", 123)
    old = ledger_fixture(tmp_path, "old", 456)
    with sqlite3.connect(tmp_path / old["storage"]["db_path"]) as conn:
        conn.execute("DROP TABLE market_exposure_decisions")
    conn.close()
    before = file_state(tmp_path / "live_trading")
    with client_for(tmp_path, config, exposure_research_root=GOLD_ROOT) as client:
        response = client.get("/api/exposure/research-series")
        assert response.status_code == 200, response.text
        payload = response.json()
        expected = load_research_series(GOLD_ROOT)
        assert payload["dates"] == expected["dates"]
        assert payload["dates"][-1] == "2026-11-26"
        assert len(payload["dates"]) == 1532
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


def test_research_series_sha_failure_is_503(tmp_path):
    config = ledger_fixture(tmp_path, "current", 123)
    broken = tmp_path / "broken-research"
    broken.mkdir()
    research = tmp_path / "research"
    research.mkdir()
    app = create_app(research, tmp_path / "archive", live_config=config,
                     project_root=tmp_path, exposure_research_root=broken)
    with TestClient(app, base_url="http://127.0.0.1:8090") as client:
        response = client.get("/api/exposure/research-series")
        assert response.status_code == 503
        assert "detail" in response.json()
