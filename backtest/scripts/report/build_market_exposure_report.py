"""仓位控制实验总报告：次日中证全指下跌判断。"""
from __future__ import annotations

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))

from html import escape
from pathlib import Path

from backtest.scripts.register.experiment_registry import load_registry as _load_registry_rows
from quant_platform.research import ResearchCatalog

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "backtest/experiments/reports/market_exposure_report.html"
COLS = [
    ("recall", "召回率", "pct"),
    ("precision", "精确率", "pct"),
    ("f1", "F1", "num"),
    ("accuracy", "准确率", "pct"),
    ("defensive_rate", "防守日占比", "pct"),
]


def fmt(value, kind):
    if value is None:
        return "—"
    return f"{value*100:.1f}%" if kind == "pct" else f"{value:.3f}"


def write_all(root: Path = ROOT) -> Path:
    snapshot = ResearchCatalog(root).snapshot()
    rows = [
        record for record in snapshot["records"]
        if record.get("experiment_type") == "market_exposure"
    ]
    rows.sort(key=lambda record: (not record.get("current_exposure"), record.get("date") or "", record["id"]))
    parts = [
        "<!DOCTYPE html><html lang='zh'><head><meta charset='utf-8'><title>仓位控制实验</title>",
        "<style>body{font-family:-apple-system,'PingFang SC',sans-serif;margin:24px;color:#1c2733}",
        "table{border-collapse:collapse}th,td{border:1px solid #e2e8f0;padding:6px 8px;font-size:13px}",
        "th{background:#f8fafc}.current{background:#dbeafe;font-weight:600}</style></head><body>",
        "<h1>仓位控制实验</h1>",
        "<p>标签：次日中证全指收益 &lt; 0。预测正类：当日决策为防守。晋升规则：F1 提高且召回不低于对照 0.5 个百分点。</p>",
        "<table><thead><tr><th>实验</th>" + "".join(f"<th>{label}</th>" for _, label, _ in COLS) + "<th>结论</th></tr></thead><tbody>",
    ]
    for record in rows:
        metrics = record.get("metrics") or {}
        cls = "current" if record.get("current_exposure") or record.get("current") else ""
        name = escape(record.get("name") or record["id"])
        if record.get("current_exposure"):
            name += " · 当前"
        cells = "".join(f"<td>{fmt(metrics.get(key), kind)}</td>" for key, _, kind in COLS)
        conclusion = (record.get("analysis") or {}).get("conclusion") or record.get("conclusion") or ""
        parts.append(f"<tr class='{cls}'><td>{name}</td>{cells}<td>{escape(conclusion)}</td></tr>")
    parts.append("</tbody></table></body></html>")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("".join(parts), encoding="utf-8")
    return OUT


if __name__ == "__main__":
    print(write_all())
