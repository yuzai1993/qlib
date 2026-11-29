"""Read-only assertions shared by tests against the evolving real catalog."""

from backtest.scripts.register.experiment_registry import decode_registry_line


def assert_current_registry_contract(root, snapshot):
    registry = root / "backtest/experiments/registry.jsonl"
    latest = {}
    for line in registry.read_text().splitlines():
        if line.strip():
            event = decode_registry_line(line, registry)
            latest[event["exp_id"]] = event
    declared = {
        eid for eid, event in latest.items()
        if any(event.get(key) is True for key in ("current_baseline", "current_bt", "current"))
    }
    # The user-selected model v5 and historical-model-v2 execution s5 are
    # independent baselines; new experiments must not silently promote either.
    assert declared == {"training-target/h20-quantile10-p50-v5", "baseline/phase-m-v1-bt-v5"}
    assert latest["training-target/h20-quantile10-p50-v5"]["baseline_version"] == "v5"
    assert latest["baseline/phase-m-v1-bt-v5"]["bt_version"] == "v5"
    for key in ("records", "benchmarks", "experiment_records"):
        rows = snapshot[key]
        assert len(rows) == len({r["id"] for r in rows}), key
    for key in ("records", "benchmarks"):
        assert {r["id"] for r in snapshot[key] if r["current"]} == declared, key

