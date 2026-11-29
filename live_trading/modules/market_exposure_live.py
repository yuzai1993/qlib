"""Load complete market sessions and produce an auditable, stateless exposure decision."""
from dataclasses import asdict, replace
import json
import math
import os
from pathlib import Path

import pandas as pd

from qlib.contrib.strategy.market_exposure import (
    ExposureDecision, ExposurePolicy, MarketSignalError, decision_for_signal_date,
)


def market_calendar(**kwargs):
    from qlib.data import D
    return D.calendar(**kwargs)


def build_market_signals(*args, **kwargs):
    from backtest.scripts.evaluate.market_exposure_signals import build_market_signals as build
    return build(*args, **kwargs)


def compute_live_exposure_decision(config: dict, signal_date: str, project_root: Path) -> ExposureDecision:
    control = config["exposure_control"]
    policy = ExposurePolicy(**{key: control[key] for key in ExposurePolicy.__dataclass_fields__})
    try:
        calendar = pd.DatetimeIndex(market_calendar())
        stamp = pd.Timestamp(signal_date)
        if calendar.empty or calendar[-1] != stamp:
            raise MarketSignalError(f"data calendar last != signal_date {signal_date}")
        if not calendar.is_unique or not calendar.is_monotonic_increasing:
            raise MarketSignalError("data calendar must be sorted and unique")
        sessions = pd.DatetimeIndex(market_calendar(end_time=signal_date))[-control["lookback_sessions"]:]
        if len(sessions) < max(policy.trend_window, policy.breadth_window) + policy.recovery_closes:
            raise MarketSignalError("insufficient market lookback sessions")
        signals = build_market_signals(
            str(sessions[0].date()), signal_date, policy=policy,
            name_rule_re=control["name_rule_re"], universe_spec=config.get("universe_filter", {}),
            project_root=project_root,
        )
        if not signals.index.equals(sessions):
            raise MarketSignalError("market signals do not cover every calendar session")
        counts = signals["close_count"].iloc[-2:].astype(float)
        if not all(math.isfinite(value) and value > 0 for value in counts):
            raise MarketSignalError("missing close coverage counts")
        coverage = float(counts.iloc[-1] / counts.iloc[-2])
        if coverage < .97:
            raise MarketSignalError(f"close coverage {coverage:.4f} below 0.97")
        decision = decision_for_signal_date(signals, signal_date, policy)
        if decision.eligible_count <= 0:
            raise MarketSignalError("empty eligible universe")
        last = signals.iloc[-1]
        return replace(decision, audit={
            "ew_nav": float(last["ew_nav"]), "ew_ma60": float(last["ew_ma60"]),
            "above_count": int(last["above_count"]), "data_calendar_last": signal_date,
            "close_count": int(counts.iloc[-1]), "previous_close_count": int(counts.iloc[-2]),
            "close_coverage_ratio": coverage, "lookback_start": str(sessions[0].date()),
            "lookback_sessions": len(sessions), "allocation_id": control["allocation_id"],
            "breadth_threshold": policy.breadth_threshold,
        })
    except MarketSignalError:
        raise
    except Exception as exc:
        raise MarketSignalError(f"market exposure data failed: {exc}") from exc


def resolve_live_exposure(config, signal_date, project_root, *, override=None, reason=None):
    control = config.get("exposure_control")
    if control is None:
        if override is not None:
            raise ValueError("exposure override requires exposure_control")
        return None
    if override is not None:
        if control["mode"] != "enforce":
            raise ValueError("exposure override requires mode=enforce; shadow remains observational")
        if not isinstance(reason, str) or not reason.strip():
            raise ValueError("exposure override requires --override-reason")
        if override not in (control["normal_exposure"], control["defensive_exposure"]):
            raise ValueError("exposure override must use a frozen exposure level")
    try:
        decision = compute_live_exposure_decision(config, signal_date, project_root)
    except MarketSignalError as exc:
        if override is None:
            raise
        return ExposureDecision(
            signal_date, "NORMAL" if override == control["normal_exposure"] else "DEFENSIVE",
            float(override), (), None, None, None, None, None,
            audit={"mode": "override", "override_reason": reason.strip(),
                   "signal_error": str(exc), "allocation_id": control["allocation_id"]},
        )
    if override is not None:
        raise ValueError("exposure override is only allowed after a failed market signal")
    return decision


def exposure_audit_payload(decision, *, config, trade_date):
    payload = asdict(decision)
    audit = payload.pop("audit")
    payload.update(audit)
    payload.update(strategy_id=config["live"]["strategy_id"], trade_date=trade_date,
                   mode=audit.get("mode", config["exposure_control"]["mode"]),
                   policy_id=config["exposure_control"]["policy_id"],
                   parameters=config["exposure_control"])
    return payload


def annotate_filter_audit(decision, filter_stats=None, *, previous=None):
    """Reuse only prior filter telemetry; all recomputed market inputs remain new.

    Reusing saved predictions does not re-run the universe filter. Preserve its
    recorded count so an unchanged retry produces byte-identical audit evidence.
    The recorder still compares every decision and observed market input.
    """
    stats = filter_stats
    if stats is None and previous is not None:
        prior_audit = previous.get("audit") or {}
        if "filter_n_keep" in prior_audit:
            stats = {"n_keep": prior_audit["filter_n_keep"]}
    if stats is None or decision.eligible_count == stats.get("n_keep"):
        return decision
    warning = (f"market eligible count {decision.eligible_count} differs from "
               f"prediction filter n_keep {stats.get('n_keep')}")
    return replace(decision, audit=dict(decision.audit, universe_warning=warning,
                                       filter_n_keep=stats.get("n_keep")))


def write_exposure_audit(path, payload):
    """Atomic immutable publication audit; retries cannot replace revised inputs."""
    path = Path(path)
    rendered = json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True, allow_nan=False) + "\n"
    if path.exists():
        if json.loads(path.read_text()) != json.loads(rendered):
            raise MarketSignalError(f"exposure audit conflict: {path}")
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    try:
        with temporary.open("w") as stream:
            stream.write(rendered)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)
