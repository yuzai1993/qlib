"""Portable validation of CSI All-Share exposure evaluations and benchmark identities."""

from datetime import date
import math


TAIL_PROTOCOL = "effective_tail5_csi985_v1"
TAIL_LABEL = "csi985_bottom5pct_return"
LEGACY_PROTOCOL = "next_session_csi985_negative"
REFERENCE_WINDOWS = {
    "primary": ("2020-08-03", "2026-07-31", 1452),
    "official_full": ("2020-08-03", "2026-11-26", 1530),
}


def current_exposure_baseline(rows, *, protocol=None):
    """Later events supersede earlier selections, including explicit demotions."""
    latest = {row["exp_id"]: row for row in rows}
    selected = [
        row
        for row in latest.values()
        if row.get("report_kind") == "market_exposure_baseline"
        and row.get("current_exposure") is True
    ]
    if len(selected) != 1:
        raise ValueError(
            f"expected one current exposure baseline, found {len(selected)}"
        )
    row = selected[0]
    if (
        protocol is not None
        and row.get("exposure_metric_protocol", LEGACY_PROTOCOL) != protocol
    ):
        raise ValueError(
            "current exposure baseline has a different exposure metric protocol"
        )
    return row


def validate_tail_evaluation(doc):
    """Return the effective metric cell after checking its definition, dates, counts and rates."""
    if doc.get("exposure_metric_protocol") != TAIL_PROTOCOL or not isinstance(
        doc.get("tail_detection"), dict
    ):
        raise ValueError(f"evaluation requires {TAIL_PROTOCOL} and tail_detection")
    c = doc["tail_detection"]
    if (
        c.get("stage") != "effective"
        or c.get("label") != TAIL_LABEL
        or c.get("predicted_positive") != "defensive"
    ):
        raise ValueError(
            "tail_detection requires effective held exposure, CSI All-Share bottom 5%, defensive positive"
        )
    src = c.get("source_window")
    if (
        not isinstance(src, list)
        or len(src) != 2
        or not isinstance(c.get("window"), str)
        or not c["window"]
    ):
        raise ValueError("tail_detection requires a named source window")
    if doc.get("backtest_window", src) != src:
        raise ValueError("tail_detection source window differs from evaluation window")
    reference = REFERENCE_WINDOWS.get(c["window"])
    if reference and tuple(src) != reference[:2]:
        raise ValueError("tail_detection uses the wrong dates for its named window")
    try:
        begin, end = map(date.fromisoformat, src)
        first, last = map(date.fromisoformat, (c["start"], c["end"]))
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("invalid tail_detection dates") from exc
    if (
        not begin < first <= last == end
        or c.get("first_return", c["start"]) != c["start"]
        or c.get("last_return", c["end"]) != c["end"]
    ):
        raise ValueError("tail_detection return dates differ from source window")
    if "rule" in c and "rule" in doc and c["rule"] != doc["rule"]:
        raise ValueError("tail_detection rule differs from evaluation rule")
    if any(
        type(c.get(key)) is not int or c[key] < 0
        for key in ("tp", "fp", "tn", "fn", "tail_days", "n_days")
    ):
        raise ValueError("tail_detection requires nonnegative integer counts")
    tp, fp, tn, fn, n = (c[key] for key in ("tp", "fp", "tn", "fn", "n_days"))
    k = c["tail_days"]
    if reference and (n != reference[2] or first.isoformat() != "2020-08-05"):
        raise ValueError(
            "tail_detection differs from the frozen reference return calendar"
        )
    if (
        n < 1
        or n > (end - first).days + 1
        or n != tp + fp + tn + fn
        or k != (n + 19) // 20
        or tp + fn != k
    ):
        raise ValueError("inconsistent tail_detection sample size and worst-5% counts")
    for key, expected in (("n", n), ("k", k), ("alarm_days", tp + fp)):
        if key in c and (type(c[key]) is not int or c[key] != expected):
            raise ValueError(f"inconsistent tail_detection {key}")
    expected_rates = {
        "precision": tp / (tp + fp) if tp + fp else 0.0,
        "recall": tp / k,
        "f1": 2 * tp / (2 * tp + fp + fn),
        "accuracy": (tp + tn) / n,
        "defensive_rate": (tp + fp) / n,
    }
    if "positive_rate" in c:
        expected_rates["positive_rate"] = k / n
    for key, expected in expected_rates.items():
        value = c.get(key)
        if type(value) not in (float, int) or not math.isclose(
            value, expected, abs_tol=1e-12, rel_tol=1e-12
        ):
            raise ValueError(f"inconsistent tail_detection {key}")
    return c
