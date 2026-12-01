"""仓位控制的实际防守大跌日 F1 和历史次日下跌识别报告。"""
from __future__ import annotations

if __package__ in (None, ""):
    import sys as _sys
    from pathlib import Path as _Path
    _sys.path.insert(0, str(_Path(__file__).resolve().parents[3]))

from html import escape
from pathlib import Path
from urllib.parse import quote

from backtest.scripts.maintenance.research_layout import report_href, resolve_research_path
from backtest.scripts.register.experiment_registry import load_registry as _load_registry_rows
from quant_platform.research import EXPOSURE_METRICS, LEGACY_EXPOSURE_METRICS, TAIL_EXPOSURE_PROTOCOL, ResearchCatalog

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "backtest/experiments/reports/market_exposure_report.html"


def fmt(value, kind):
    if value is None:
        return "—"
    if kind == "pct":
        return f"{value*100:.2f}%"
    if kind == "integer":
        return f"{value:.0f}"
    return f"{value:.4f}"


def _detail_href(raw: str | None, output: Path, root: Path) -> str:
    if not isinstance(raw, str) or not raw or "\x00" in raw or "\\" in raw:
        return ""
    path = Path(raw)
    if path.is_absolute() or ".." in path.parts or path.suffix.lower() != ".html":
        return ""
    target = resolve_research_path(path, root)
    if target == output or not target.is_relative_to(root / "backtest/experiments") or not target.is_file():
        return ""
    return quote(report_href(target, output, root), safe="/.-_~")


def write_all(root: Path = ROOT) -> Path:
    root = root.resolve()
    output = root / OUT.relative_to(ROOT)
    registry = root / "backtest/experiments/registry.jsonl"
    details = {row["exp_id"]: row.get("detail_report") for row in _load_registry_rows(registry)}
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
        "<p>现行主指标为中证全指大跌日 F1。按完整窗最差 5% 收益日定义大跌；收益开始前已成交的防守仓位为预测正类。"
        "信号日 D 在 D+1 收盘成交，首段完整持仓收益截至 D+2 收盘。</p>",
    ]
    groups = {}
    for record in rows:
        if record.get("exposure_metric_protocol") == TAIL_EXPOSURE_PROTOCOL:
            key = (True, tuple(record.get("exposure_source_window") or ()), record.get("comparison_key"))
        else:
            key = (False, (), "")
        groups.setdefault(key, []).append(record)
    for (is_tail, window, _), group in sorted(groups.items(), key=lambda item: not item[0][0]):
        columns = EXPOSURE_METRICS if is_tail else LEGACY_EXPOSURE_METRICS
        title = ("实际防守与大跌日 · " + escape(" 至 ".join(window))) if is_tail else "历史口径 · 次日指数收益低于零"
        parts.append(f"<h2>{title}</h2><table><thead><tr><th>实验</th><th>展示规则</th>" +
                     "".join(f"<th>{label}</th>" for _, label, _ in columns) + "<th>结论</th></tr></thead><tbody>")
        for record in group:
            metrics = record.get("metrics") or {}
            cls = "current" if record.get("current_exposure") else ""
            name = escape(record.get("name") or record["id"])
            if record.get("current_exposure"):
                name += " · 当前"
            href = _detail_href(details.get(record["id"]), output, root)
            if href:
                name = f'<a href="{escape(href, quote=True)}">{name}</a>'
            cells = "".join(f"<td>{fmt(metrics.get(key), kind)}</td>" for key, _, kind in columns)
            conclusion = (record.get("analysis") or {}).get("conclusion") or record.get("conclusion") or ""
            rule = escape(record.get("exposure_rule") or record.get("version") or "—")
            parts.append(f"<tr class='{cls}'><td>{name}</td><td>{rule}</td>{cells}<td>{escape(conclusion)}</td></tr>")
        parts.append("</tbody></table>")
    parts.append("</body></html>")
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text("".join(parts), encoding="utf-8")
    return output


if __name__ == "__main__":
    print(write_all())
