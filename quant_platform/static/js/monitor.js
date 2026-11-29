(function(){
/* 实盘监控仪表盘 SPA */

const content = document.getElementById('content');
const chartManager = MonitorRuntime.createChartManager(window);
const navigationTracker = window.PlatformNavigation;
const monitorPages = ['dashboard', 'batches', 'predictions', 'exposure'];
const ledgerStorageKey = 'qlib.monitor.ledger';
const ledgerSelect = document.getElementById('monitor-ledger');
const ledgerControl = document.getElementById('monitor-ledger-control');
let ledgerCatalogPromise = null;
let ledgerCatalog = [];
let selectedLedger = null;
let ledgerGeneration = 0;

async function api(path, ledger = selectedLedger) {
    const generation = ledgerGeneration;
    const scope = ledger ? `${path.includes('?') ? '&' : '?'}ledger=${encodeURIComponent(ledger)}` : '';
    try {
        const resp = await fetch('/api' + path + scope);
        if (generation !== ledgerGeneration) return null;
        if (!resp.ok) throw new Error(`${path}: HTTP ${resp.status}`);
        return await resp.json();
    } catch (error) {
        if (generation !== ledgerGeneration) return null;
        throw error;
    }
}

function rememberLedger() {
    try { window.localStorage.setItem(ledgerStorageKey, selectedLedger); } catch (_) { /* Storage may be disabled. */ }
}

async function loadLedgerCatalog() {
    if (!ledgerCatalogPromise) ledgerCatalogPromise = (async () => {
        const response = await fetch('/api/ledgers');
        if (!response.ok) throw new Error(`账本目录: HTTP ${response.status}`);
        const catalog = await response.json();
        ledgerCatalog = catalog.ledgers || [];
        const available = id => ledgerCatalog.some(ledger => ledger.id === id);
        const requested = new URLSearchParams(window.location.search).get('ledger');
        let remembered;
        try { remembered = window.localStorage.getItem(ledgerStorageKey); } catch (_) { /* Storage may be disabled. */ }
        selectedLedger = [requested, remembered, catalog.default_ledger].find(available) || null;
        ledgerSelect.innerHTML = ledgerCatalog.map(ledger =>
            `<option value="${esc(ledger.id)}">${esc(ledger.label || ledger.strategy_id)}</option>`).join('');
        ledgerSelect.value = selectedLedger || '';
        ledgerSelect.disabled = !selectedLedger;
        if (selectedLedger) rememberLedger();
    })().catch(error => { ledgerCatalogPromise = null; throw error; });
    await ledgerCatalogPromise;
}

ledgerSelect.onchange = () => {
    const ledger = ledgerSelect.value;
    if (ledger === selectedLedger || !ledgerCatalog.some(row => row.id === ledger)) return;
    selectedLedger = ledger;
    ledgerGeneration++;
    rememberLedger();
    const url = new URL(window.location.href);
    if (url.searchParams.has('ledger')) {
        url.searchParams.set('ledger', selectedLedger);
        window.history.replaceState(window.history.state, '', url);
    }
    resetPredictions();
    chartManager.clear();
    navigationTracker.begin(navigationTracker.currentPage());
    const dialog = document.getElementById('detail-dialog');
    if (dialog.open) dialog.close();
    document.getElementById('dialog-body').innerHTML = '';
    window.dispatchEvent(new Event('hashchange'));
};

function monitorPage(renderer) {
    return async token => {
        await loadLedgerCatalog();
        if (navigationTracker.isCurrent(token)) await renderer(token);
    };
}

/* ---------- 格式化 ---------- */

const validNumber = v => v != null && Number.isFinite(Number(v));
const fmtMoney = v => !validNumber(v) ? '—' :
    Number(v).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const fmtPct = v => !validNumber(v) ? '—' : `${(Number(v) * 100).toFixed(2)}%`;
const fmtNav = v => !validNumber(v) ? '—' : Number(v).toFixed(4);
const fmtSharpe = v => !validNumber(v) ? '—' : Number(v).toFixed(2);
const pctClass = v => v == null ? '' : (v >= 0 ? 'pos' : 'neg');
const navClass = v => v == null ? '' : (v >= 1 ? 'pos' : 'neg');
const fmtNum = v => !validNumber(v) ? '—' : Number(v).toLocaleString('zh-CN');
const esc = s => String(s ?? '').replace(/[&<>"']/g,
    c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));

/* ---------- 概览 ---------- */

async function renderDashboard(token) {
    const [ov, nav, pos] = await Promise.all([
        api('/overview'), api('/nav'), api('/positions'),
    ]);
    if (!navigationTracker.isCurrent(token)) return;
    const s = ov.snapshot;

    let html = `<h2>概览 <span class="card-sub">快照日 ${s ? esc(s.date) : '—'}</span></h2>`;

    if (!s) {
        html += '<div class="empty">当前账本暂无快照数据，持仓与现金以账本记录为准。</div>';
    } else {
        html += `<div class="card-grid">
            <div class="card"><div class="card-label">总资产</div>
                <div class="card-value">${fmtMoney(ov.total_value ?? s.total_value)}</div></div>
            <div class="card"><div class="card-label">净值</div>
                <div class="card-value ${navClass(ov.nav)}">${fmtNav(ov.nav)}</div></div>
            <div class="card"><div class="card-label">夏普</div>
                <div class="card-value ${pctClass(ov.sharpe)}">${fmtSharpe(ov.sharpe)}</div>
                <div class="card-sub">${ov.n_returns ? `${fmtNum(ov.n_returns)} 个交易日` : '样本不足'}</div></div>
            <div class="card"><div class="card-label">最大回撤</div>
                <div class="card-value ${pctClass(ov.max_drawdown)}">${fmtPct(ov.max_drawdown)}</div></div>
        </div>`;
        html += '<div class="chart" id="nav-chart"></div>';
    }

    html += '<h3>持仓</h3>' + positionsTable(pos);
    html += `<div class="card" style="margin-top:16px"><div class="card-label">累计交易费用</div>
        <div class="card-value">${fmtMoney(ov.total_fees)}</div></div>`;

    content.innerHTML = html;
    if (s) drawNavChart(nav, ov.benchmark_name || '基准');
}

function drawNavChart(nav, benchmarkName) {
    chartManager.clear();
    const el = document.getElementById('nav-chart');
    if (!el || !nav.length) return;
    if (!window.echarts) {
        PlatformHelpers.lineChart(el, nav.map(r => r.date), [
            {name:'账户', data:nav.map(r => 1 + (r.cumulative_return ?? 0))},
            {name:benchmarkName, data:nav.map(r => r.benchmark_cumulative_return == null ? null : 1 + r.benchmark_cumulative_return)},
        ]);
        return;
    }
    const chart = echarts.init(el);
    const dates = nav.map(r => r.date);
    const acct = nav.map(r => (1 + (r.cumulative_return ?? 0)).toFixed(4));
    const bench = nav.map(r => r.benchmark_cumulative_return == null ? null :
        (1 + r.benchmark_cumulative_return).toFixed(4));
    chart.setOption({
        backgroundColor: 'transparent',
        tooltip: { trigger: 'axis', valueFormatter: v => v == null ? '—' : Number(v).toFixed(4) },
        legend: { data: ['账户', benchmarkName] },
        grid: { left: 50, right: 20, top: 40, bottom: 30 },
        xAxis: { type: 'category', data: dates },
        yAxis: { type: 'value', scale: true,
                 axisLabel: { formatter: v => Number(v).toFixed(2) } },
        series: [
            { name: '账户', type: 'line', data: acct, showSymbol: false,
              lineStyle: { width: 2 } },
            { name: benchmarkName, type: 'line', data: bench, showSymbol: false,
              lineStyle: { width: 1.5, type: 'dashed' } },
        ],
    });
    chartManager.replace(chart);
}

function codeCell(code, name) {
    if (!name) return esc(code);
    return `${esc(code)} <span class="card-sub">${esc(name)}</span>`;
}

function scoreCell(score, rank) {
    if (score == null) return '—';
    const rankStr = rank != null ? ` <span class="card-sub">#${esc(rank)}</span>` : '';
    return `${Number(score).toFixed(4)}${rankStr}`;
}

function positionsTable(data) {
    const rows = data.positions || [];
    const cash = data.cash;
    const cashWeight = data.cash_weight;
    const predDate = data.prediction_date;
    if (!rows.length && cash == null) return '<div class="empty">无持仓</div>';
    let html = `<table><thead><tr>
        <th>代码 / 名称</th><th>数量</th><th>成本</th><th>现价</th>
        <th>市值</th><th>盈亏</th><th>权重</th>
        <th>预测分${predDate ? ` <span class="card-sub">${esc(predDate)}</span>` : ''}</th>
        </tr></thead><tbody>`;
    for (const p of rows) {
        html += `<tr><td style="text-align:left">${codeCell(p.stock_code, p.name)}</td>
            <td>${fmtNum(p.shares)}</td>
            <td>${p.avg_cost?.toFixed(2) ?? '—'}</td>
            <td>${p.close_price?.toFixed(2) ?? '—'}</td>
            <td>${fmtMoney(p.market_value)}</td>
            <td class="${pctClass(p.profit)}">${fmtMoney(p.profit)}</td>
            <td>${fmtPct(p.weight)}</td>
            <td>${scoreCell(p.score, p.score_rank)}</td></tr>`;
    }
    if (cash != null) {
        html += `<tr class="cash-row"><td style="text-align:left">现金</td>
            <td>—</td><td>—</td><td>—</td>
            <td>${fmtMoney(cash)}</td><td>—</td>
            <td>${cashWeight != null ? fmtPct(cashWeight) : '—'}</td>
            <td>—</td></tr>`;
    }
    html += '</tbody></table>';
    return html;
}

/* ---------- 批次与成交 ---------- */

async function renderBatches(token) {
    const batches = await api('/batches');
    if (!navigationTracker.isCurrent(token)) return;
    let html = '<h2>批次与成交</h2>';
    if (!batches.length) {
        content.innerHTML = html + '<div class="empty">暂无批次</div>';
        return;
    }
    html += `<div class="table-wrap"><table><thead><tr><th>批次</th><th>生命周期</th></tr></thead><tbody>`;
    for (const b of batches) {
        const isSuperseded = b.lifecycle_status === 'SUPERSEDED';
        html += `<tr class="clickable ${isSuperseded ? 'row-muted' : ''}" data-batch="${esc(b.batch_id)}" tabindex="0" role="button" aria-label="展开批次 ${esc(b.batch_id)}">
            <td>${esc(b.batch_id)} <span class="card-sub">⌄</span></td><td><span class="badge ${isSuperseded?'badge-warn':'badge-teal'}">${isSuperseded?'已失效':esc(b.lifecycle_status||'有效')}</span></td></tr>`;
        html += `<tr class="fills-row" id="fills-${esc(b.batch_id)}" style="display:none">
            <td colspan="2"></td></tr>`;
    }
    html += '</tbody></table></div>';
    content.innerHTML = html;

    content.querySelectorAll('tr.clickable').forEach(tr => {
        tr.onclick = () => toggleBatchDetail(tr.dataset.batch, token);
        tr.onkeydown = event => { if (event.key === 'Enter' || event.key === ' ') {event.preventDefault();tr.click();} };
    });
}

async function toggleBatchDetail(batchId, token) {
    if (!navigationTracker.isCurrent(token)) return;
    const row = document.getElementById('fills-' + batchId);
    if (row.style.display !== 'none') { row.style.display = 'none'; return; }
    const detail = await api(`/batches/${encodeURIComponent(batchId)}`);
    if (!navigationTracker.isCurrent(token)) return;
    const orders = detail.orders || [];
    const fills = detail.fills || [];
    const fillById = Object.fromEntries(fills.map(f => [f.client_order_id, f]));

    const signalDate = detail.signal_date;
    let html = `<h3 style="margin:8px 0">执行计划${signalDate
        ? ` <span class="card-sub">信号日 ${esc(signalDate)}</span>` : ''}</h3>`;
    if (!orders.length) {
        html += '<div class="empty" style="padding:16px">无执行计划（历史批次未入库；新发布的批次会自动保存）</div>';
    } else {
        html += `<table><thead><tr>
            <th>订单号</th><th>代码 / 名称</th><th>方向</th><th>数量</th>
            <th>目标买入金额</th><th>优先级</th><th>预测分</th><th>回执</th></tr></thead><tbody>`;
        for (const o of orders) {
            const f = fillById[o.client_order_id];
            let fillCell = '<span class="card-sub">等待回执</span>';
            if (f) {
                const stCls = ['REJECTED', 'ERROR'].includes(f.status) ? 'badge-crit'
                    : (f.status === 'FILLED' ? 'badge-ok' : 'badge-warn');
                fillCell = `<span class="badge ${stCls}">${esc(f.status)}</span>`
                    + (f.filled_qty
                        ? ` ${fmtNum(f.filled_qty)}@${f.avg_price?.toFixed(2) ?? '—'}`
                        : '');
            }
            const exposureBuy = o.side === 'BUY' && o.price_type === 'CLOSE_AUCTION_TOPK_EXPOSURE_V1';
            const deferredBuy = o.side === 'BUY' && (exposureBuy || o.price_type === 'CLOSE_AUCTION_TOPK_CASH_V1');
            const targetAmt = exposureBuy ? `目标权重 ${validNumber(o.target_weight) ? fmtPct(o.target_weight) : '无记录'}`
                : deferredBuy ? '按可用现金分配' : (o.side === 'BUY' ? fmtMoney(o.target_value) : '—');
            const quantity = deferredBuy ? '执行时计算' : fmtNum(o.quantity);
            html += `<tr>
                <td>${esc(o.client_order_id)}</td>
                <td style="text-align:left">${codeCell(o.stock_code, o.name)}</td>
                <td>${esc(o.side)}</td>
                <td>${quantity}</td>
                <td>${targetAmt}</td>
                <td>${esc(o.priority ?? '—')}</td>
                <td>${scoreCell(o.score, o.score_rank)}</td>
                <td style="text-align:left">${fillCell}</td></tr>`;
        }
        html += '</tbody></table>';
    }

    if (fills.length) {
        html += '<h3 style="margin:16px 0 8px">成交回执明细</h3>';
        html += `<table><thead><tr><th>订单号</th><th>代码 / 名称</th><th>方向</th>
            <th>状态</th><th>委托量</th><th>成交量</th><th>均价</th><th>费用</th><th>信息</th>
            </tr></thead><tbody>`;
        for (const f of fills) {
            const stCls = ['REJECTED', 'ERROR'].includes(f.status) ? 'badge-crit'
                : (f.status === 'FILLED' ? 'badge-ok' : 'badge-warn');
            html += `<tr><td>${esc(f.client_order_id)}</td>
                <td style="text-align:left">${codeCell(f.stock_code, f.name)}</td>
                <td>${esc(f.side)}</td>
                <td><span class="badge ${stCls}">${esc(f.status)}</span></td>
                <td>${fmtNum(f.requested_qty)}</td><td>${fmtNum(f.filled_qty)}</td>
                <td>${f.avg_price?.toFixed(2) ?? '—'}</td>
                <td>${f.applied_fee ? f.applied_fee.toFixed(2) : '—'}</td>
                <td style="text-align:left">${esc(f.message || '')}</td></tr>`;
        }
        html += '</tbody></table>';
    }

    row.children[0].innerHTML = html;
    row.style.display = '';
}

/* ---------- 预测信号 ---------- */

let predInstruments = [];
let predInstrumentResource = null;
let predPage = 0;
let predSortBy = 'rank';
let predSortOrder = 'asc';
let predToken = null;
let predSummaryGeneration = 0;
let predChartGeneration = 0;
let predSearchGeneration = 0;
const PRED_PAGE_SIZE = 50;

function resetPredictions() {
    predInstruments = [];
    predInstrumentResource = null;
    predPage = 0;
    predSortBy = 'rank';
    predSortOrder = 'asc';
    predToken = null;
    predSummaryGeneration++;
    predChartGeneration++;
    predSearchGeneration++;
}

function predDisplayCode(s) {
    return s.stock_code || s.instrument || '';
}

async function renderPredictions(token) {
    if (!predInstrumentResource) {
        const ledger = selectedLedger;
        predInstrumentResource = MonitorRuntime.createLazyResource(
            () => api('/predictions/instruments', ledger));
    }
    return MonitorRuntime.loadPredictionPage({
        loadDates: () => api('/predictions/dates'),
        isCurrent: () => navigationTracker.isCurrent(token),
        renderShell: dates => renderPredictionShell(dates, token),
        loadPrimary: () => Promise.all([
            loadPredSummary(token),
            loadPredMeanChart(token),
            predSearch(0, token),
        ]),
        instrumentResource: predInstrumentResource,
        acceptInstruments: rows => { predInstruments = rows || []; },
        rejectInstruments: () => { predInstruments = []; },
    });
}

function renderPredictionShell(dates, token) {
    predPage = 0;
    predSortBy = 'rank';
    predSortOrder = 'asc';
    predToken = token;

    let html = '<h2>预测信号</h2>';
    if (!dates.length) {
        content.innerHTML = html + `<div class="empty">暂无预测数据。
            新发布的批次会自动落库；历史数据可运行
            backfill_predictions.py 回填</div>`;
        return false;
    }

    const dateOptions = dates.map(d => `<option value="${esc(d)}">${esc(d)}</option>`).join('');
    html += `<div class="filters">
        <label>信号日期</label>
        <select id="pred-date">${dateOptions}</select>
        <label>标的（代码或名称）</label>
        <div class="autocomplete-wrap">
            <input type="text" id="pred-query" placeholder="如 600000.SH / 浦发银行" autocomplete="off">
            <div class="autocomplete-list" id="pred-query-ac"></div>
        </div>
        <button id="pred-search-btn">查询</button>
        <button id="pred-reset-btn" class="btn-muted">重置</button>
    </div>`;

    html += '<div id="pred-summary"></div>';
    html += `<h3>每日预测信号均值
        <span class="card-sub" id="pred-mean-sub">全市场</span></h3>
        <div class="chart" id="pred-mean-chart" style="height:300px"></div>`;
    html += '<h3>预测明细</h3>';
    html += '<div id="pred-info" class="card-sub" style="margin-bottom:8px"></div>';
    html += '<div id="pred-table"><div class="loading">加载中...</div></div>';
    html += '<div id="pred-pagination" style="margin-top:10px"></div>';
    content.innerHTML = html;

    setupPredAutocomplete(token);
    document.getElementById('pred-search-btn').onclick = () => {
        predSearch(0, token);
        loadPredMeanChart(token);
    };
    document.getElementById('pred-reset-btn').onclick = () => {
        document.getElementById('pred-query').value = '';
        predSearch(0, token);
        loadPredMeanChart(token);
    };
    document.getElementById('pred-date').onchange = () => {
        loadPredSummary(token);
        predSearch(0, token);
    };
    document.getElementById('pred-query').addEventListener('keydown', ev => {
        if (ev.key === 'Enter') {
            predSearch(0, token);
            loadPredMeanChart(token);
        }
    });

    return true;
}

function setupPredAutocomplete(token) {
    const input = document.getElementById('pred-query');
    const list = document.getElementById('pred-query-ac');
    let timer;
    input.addEventListener('input', () => {
        clearTimeout(timer);
        timer = setTimeout(() => {
            const q = input.value.trim().toLowerCase();
            if (!q) { list.innerHTML = ''; list.style.display = 'none'; return; }
            const matches = predInstruments.filter(s =>
                (s.instrument && s.instrument.toLowerCase().includes(q)) ||
                (s.stock_code && s.stock_code.toLowerCase().includes(q)) ||
                (s.name && s.name.toLowerCase().includes(q))
            ).slice(0, 10);
            if (!matches.length) { list.innerHTML = ''; list.style.display = 'none'; return; }
            list.innerHTML = matches.map(s =>
                `<div class="ac-item" data-code="${esc(predDisplayCode(s))}">
                    ${esc(predDisplayCode(s))} <span class="card-sub">${esc(s.name || '')}</span></div>`
            ).join('');
            list.style.display = 'block';
            list.querySelectorAll('.ac-item').forEach(item => {
                item.addEventListener('mousedown', ev => {
                    ev.preventDefault();
                    input.value = item.dataset.code;
                    list.innerHTML = '';
                    list.style.display = 'none';
                    predSearch(0, token);
                    loadPredMeanChart(token);
                });
            });
        }, 150);
    });
    input.addEventListener('blur', () => {
        setTimeout(() => { list.innerHTML = ''; list.style.display = 'none'; }, 200);
    });
}

function predQueryParams() {
    const q = (document.getElementById('pred-query')?.value || '').trim();
    if (!q) return {};
    // 含中日韩字符按名称查，否则按代码查
    return /[\u4e00-\u9fff]/.test(q) ? { name: q } : { instrument: q };
}

async function loadPredSummary(token) {
    if (!navigationTracker.isCurrent(token)) return;
    const generation = ++predSummaryGeneration;
    const date = document.getElementById('pred-date').value;
    const s = await api(`/predictions/summary?date=${encodeURIComponent(date)}&n=3`);
    if (!navigationTracker.isCurrent(token)
            || generation !== predSummaryGeneration) return;
    const box = document.getElementById('pred-summary');
    const item = (p, cls) => `<tr>
        <td>#${esc(p.rank)}</td>
        <td style="text-align:left">${codeCell(predDisplayCode(p), p.name)}</td>
        <td class="${cls}">${Number(p.score).toFixed(4)}</td></tr>`;
    box.innerHTML = `<div class="card-grid">
        <div class="card"><div class="card-label">信号日 ${esc(s.date || '—')}</div>
            <div class="card-value">${s.mean_score != null ? Number(s.mean_score).toFixed(4) : '—'}</div>
            <div class="card-sub">全市场均值 · ${fmtNum(s.count)} 只</div></div>
        <div class="card"><div class="card-label">Top 3</div>
            <table class="mini-table"><tbody>${(s.top || []).map(p => item(p, 'pos')).join('')}</tbody></table></div>
        <div class="card"><div class="card-label">Bottom 3</div>
            <table class="mini-table"><tbody>${(s.bottom || []).map(p => item(p, 'neg')).join('')}</tbody></table></div>
    </div>`;
}

function resolvePredInstrument(q) {
    /* 输入（QMT/qlib 代码或中文名）→ 唯一标的；解析失败返回 null。 */
    if (!q) return null;
    const lower = q.toLowerCase();
    return predInstruments.find(s =>
            (s.stock_code && s.stock_code.toLowerCase() === lower) ||
            (s.instrument && s.instrument.toLowerCase() === lower) ||
            s.name === q)
        || predInstruments.find(s =>
            (s.stock_code && s.stock_code.toLowerCase().includes(lower)) ||
            (s.instrument && s.instrument.toLowerCase().includes(lower)) ||
            (s.name && s.name.includes(q)))
        || null;
}

function isCompletePredInstrument(q) {
    return /^(?:[A-Za-z]{2}\d{6}|\d{6}\.[A-Za-z]{2})$/.test(q);
}

async function loadPredMeanChart(token) {
    if (!navigationTracker.isCurrent(token)) return;
    const generation = ++predChartGeneration;
    const q = (document.getElementById('pred-query')?.value || '').trim();
    const hit = resolvePredInstrument(q);
    const stockInstrument = hit
        ? (hit.instrument || hit.stock_code)
        : (isCompletePredInstrument(q) ? q : null);

    const meanReq = api('/predictions/daily-mean');
    const stockReq = stockInstrument
        ? api(`/predictions/daily-mean?instruments=${encodeURIComponent(stockInstrument)}`)
        : Promise.resolve(null);
    const [meanData, stockData] = await Promise.all([meanReq, stockReq]);
    if (!navigationTracker.isCurrent(token)
            || generation !== predChartGeneration) return;

    const stockLabel = hit
        ? `${predDisplayCode(hit)}${hit.name ? ' ' + hit.name : ''}`
        : (stockInstrument || '');
    const subEl = document.getElementById('pred-mean-sub');
    if (subEl) subEl.textContent = stockInstrument
        ? `全市场均值 vs ${stockLabel}` : '全市场';

    const el = document.getElementById('pred-mean-chart');
    if (!el) return;
    if (!meanData.length) {
        chartManager.clear();
        el.innerHTML = '<div class="loading">暂无数据</div>';
        return;
    }
    el.innerHTML = '';

    const dates = meanData.map(d => d.date);
    const series = [{
        name: '全市场均值', type: 'line', smooth: true,
        showSymbol: dates.length < 30,
        data: meanData.map(d => d.mean_score),
        lineStyle: { width: 2 },
    }];
    if (stockInstrument && stockData) {
        const byDate = Object.fromEntries(
            stockData.map(d => [d.date, d.mean_score]));
        series.push({
            name: stockLabel, type: 'line', smooth: true,
            showSymbol: dates.length < 30, connectNulls: true,
            data: dates.map(d => byDate[d] ?? null),
            lineStyle: { width: 2 },
        });
    }

    chartManager.clear();
    if (!window.echarts) { PlatformHelpers.lineChart(el, dates, series); return; }
    const chart = echarts.init(el);
    chart.setOption({
        backgroundColor: 'transparent',
        tooltip: {
            trigger: 'axis',
            valueFormatter: v => v == null ? '—' : Number(v).toFixed(6),
        },
        legend: series.length > 1
            ? { data: series.map(s => s.name), top: 0 } : undefined,
        grid: { left: 70, right: 20, top: series.length > 1 ? 36 : 20, bottom: 30 },
        xAxis: { type: 'category', data: dates },
        yAxis: { type: 'value', scale: true,
                 axisLabel: { formatter: v => Number(v).toFixed(4) } },
        series,
    });
    chartManager.replace(chart);
}

window.predSearch = async function (page, token = predToken) {
    if (!navigationTracker.isCurrent(token)) return;
    const generation = ++predSearchGeneration;
    const requestPage = page || 0;
    const sortBy = predSortBy;
    const sortOrder = predSortOrder;
    predPage = requestPage;
    const date = document.getElementById('pred-date').value;
    const params = new URLSearchParams({
        limit: PRED_PAGE_SIZE,
        offset: requestPage * PRED_PAGE_SIZE,
        sort_by: sortBy,
        sort_order: sortOrder,
    });
    if (date) params.set('date', date);
    const extra = predQueryParams();
    if (extra.instrument) params.set('instrument', extra.instrument);
    if (extra.name) params.set('name', extra.name);

    const result = await api('/predictions?' + params.toString());
    if (!navigationTracker.isCurrent(token)
            || generation !== predSearchGeneration) return;
    const rows = result.data || [];
    const total = result.total || 0;
    const offset = requestPage * PRED_PAGE_SIZE;

    document.getElementById('pred-info').textContent = total
        ? `共 ${total} 条，显示 ${offset + 1} - ${Math.min(offset + PRED_PAGE_SIZE, total)}`
        : '';

    const sortIcon = col => sortBy !== col ? ''
        : (sortOrder === 'asc' ? ' ▲' : ' ▼');

    let html;
    if (!rows.length) {
        html = '<div class="empty">无匹配的预测记录</div>';
    } else {
        html = `<table><thead><tr>
            <th class="sortable" data-col="rank">排名${sortIcon('rank')}</th>
            <th class="sortable" data-col="instrument">代码 / 名称${sortIcon('instrument')}</th>
            <th>信号日期</th>
            <th class="sortable" data-col="score">预测分数${sortIcon('score')}</th>
            </tr></thead><tbody>`;
        for (const p of rows) {
            html += `<tr><td>#${esc(p.rank)}</td>
                <td style="text-align:left">${codeCell(predDisplayCode(p), p.name)}</td>
                <td>${esc(p.date)}</td>
                <td>${Number(p.score).toFixed(6)}</td></tr>`;
        }
        html += '</tbody></table>';
    }
    document.getElementById('pred-table').innerHTML = html;

    document.querySelectorAll('#pred-table .sortable').forEach(th => {
        th.style.cursor = 'pointer';
        th.onclick = () => {
            const col = th.dataset.col;
            if (predSortBy === col) {
                predSortOrder = predSortOrder === 'asc' ? 'desc' : 'asc';
            } else {
                predSortBy = col;
                predSortOrder = col === 'score' ? 'desc' : 'asc';
            }
            predSearch(0, token);
        };
    });

    const totalPages = Math.ceil(total / PRED_PAGE_SIZE);
    let pag = '';
    if (totalPages > 1) {
        if (requestPage > 0) pag += `<button onclick="predSearch(${requestPage - 1})">上一页</button> `;
        pag += `<span class="card-sub">第 ${requestPage + 1} / ${totalPages} 页</span>`;
        if (requestPage < totalPages - 1) pag += ` <button onclick="predSearch(${requestPage + 1})">下一页</button>`;
    }
    document.getElementById('pred-pagination').innerHTML = pag;
};


/* ---------- 仓位信号：只展示账本审计，不在浏览器计算信号 ---------- */

const exposureValue = (value, format = fmtPct) => validNumber(value) ? format(value) : '无记录';
const exposureText = value => value == null || value === '' ? '无记录' : esc(value);
const exposureRegime = value => ({NORMAL: '正常', DEFENSIVE: '防守'}[value] || exposureText(value));
const exposureField = (label, value) => `<div class="detail-item"><small>${label}</small>${value}</div>`;

async function renderExposure(token) {
    const [latest, history, research] = await Promise.all([
        api('/exposure/latest'),
        api('/exposure/history?limit=366'),
        api('/exposure/research-series').catch(error => ({error: error.message})),
    ]);
    if (!navigationTracker.isCurrent(token)) return;
    let html = '<h2>仓位信号</h2>';
    const decision = latest?.decision;
    const chartPanels = '<div class="panel"><h3>目标仓位</h3><div class="chart" id="exposure-chart-target" style="height:300px"></div></div>'
        + '<div class="panel"><h3>20日市场广度</h3><div class="chart" id="exposure-chart-breadth" style="height:300px"></div></div>'
        + '<div class="panel"><h3>全A等权净值</h3><div class="chart" id="exposure-chart-trend" style="height:300px"></div></div>';
    if (!decision) {
        html += '<div class="empty">当前账本暂无仓位信号。旧协议账本或尚未发布的策略可能没有记录。</div>';
        html += chartPanels;
    } else {
    const d = decision, execution = latest.execution;
    const critical = (validNumber(d.breadth_margin) && Math.abs(d.breadth_margin) < 0.005)
        || (validNumber(d.trend_margin) && Math.abs(d.trend_margin) < 0.002);
    html += `<div class="card-grid">
        <div class="card"><div class="card-label">目标股票仓位 · ${exposureRegime(d.regime)}</div>
            <div class="card-value">${exposureValue(d.target_exposure)}</div><div class="card-sub">模式 ${exposureText(d.mode)}</div></div>
        <div class="card"><div class="card-label">20日市场广度</div><div class="card-value">${exposureValue(d.breadth20)}</div>
            <div class="card-sub">广度阈值 ${exposureValue(d.breadth_threshold)}</div></div>
        <div class="card"><div class="card-label">等权净值 / 60日均线</div><div class="card-value">${exposureValue(d.ew_nav_to_ma60, fmtNav)}</div>
            <div class="card-sub">趋势余量 ${exposureValue(d.trend_margin)}</div></div>
        <div class="card"><div class="card-label">收盘数据覆盖率</div><div class="card-value">${exposureValue(d.close_coverage_ratio)}</div>
            <div class="card-sub">行情日历 ${exposureText(d.data_calendar_last)}</div></div></div>`;
    if (critical) html += '<div class="notice warning">临界：指标接近趋势或广度阈值，数据修订可能改变档位判断。</div>';
    html += chartPanels;
    html += `<div class="panel"><h3>决策与恢复窗口</h3><div class="detail-grid">
        ${exposureField('信号日', exposureText(d.signal_date))}
        ${exposureField('执行日', exposureText(d.trade_date))}
        ${exposureField('信号规则', exposureText(d.policy_id))}
        ${exposureField('仓位分配规则', exposureText(d.allocation_id))}</div>
        <p class="subtitle">最近3个收盘，按旧 → 新排列；任一弱市维持防守，连续3个非弱市恢复正常。</p>
        <div class="exposure-window">${Array.from({length: 3}, (_, index) => {
            const weak = Array.isArray(d.raw_weak_window) ? d.raw_weak_window[index] : null;
            return `<span data-weak-close="${index}" class="badge ${weak === true ? 'badge-warn' : weak === false ? 'badge-ok' : 'badge-neutral'}">${weak === true ? '弱市' : weak === false ? '非弱市' : '无记录'}</span>`;
        }).join(' <span aria-hidden="true">→</span> ')}</div>
        ${d.override_reason ? `<div class="notice warning">人工覆盖原因：${exposureText(d.override_reason)}</div>` : ''}</div>`;
    html += `<div class="detail-grid"><div class="panel"><h3>趋势指标</h3><div class="detail-grid">
        ${exposureField('全A等权净值', exposureValue(d.ew_nav, fmtNav))}
        ${exposureField('60日均线', exposureValue(d.ew_ma60, fmtNav))}
        ${exposureField('净值 / 均线', exposureValue(d.ew_nav_to_ma60, fmtNav))}
        ${exposureField('趋势余量', exposureValue(d.trend_margin))}</div></div>
        <div class="panel"><h3>广度指标</h3><div class="detail-grid">
        ${exposureField('收盘高于20日均线', exposureValue(d.above_count, fmtNum))}
        ${exposureField('合格股票数', exposureValue(d.eligible_count, fmtNum))}
        ${exposureField('广度 / 阈值', `${exposureValue(d.breadth20)} / ${exposureValue(d.breadth_threshold)}`)}
        ${exposureField('广度余量', exposureValue(d.breadth_margin))}</div></div></div>`;
    html += `<div class="panel"><h3>数据与执行对照</h3><div class="detail-grid">
        ${exposureField('有效收盘数 / 前一交易日', `${exposureValue(d.close_count, fmtNum)} / ${exposureValue(d.previous_close_count, fmtNum)}`)}
        ${exposureField('行情日历最后日期', exposureText(d.data_calendar_last))}`;
    if (execution) {
        const broker = execution.source === 'broker_account_snapshot';
        html += exposureField(broker ? '券商快照实际股票仓位' : '账本估值股票仓位', exposureValue(execution.actual_exposure));
        html += exposureField('对照目标仓位', exposureValue(d.target_exposure));
        html += exposureField('快照日期', exposureText(execution.date));
        html += exposureField('快照来源', broker ? `券商快照 · ${exposureText(execution.batch_id)}` : '账本估值快照');
        html += '</div>';
        if (!execution.aligned) html += `<div class="notice warning">日期未对齐：快照为 ${exposureText(execution.date)}，目标用于 ${exposureText(d.trade_date)}。该快照不能证明目标执行日的成交结果。</div>`;
        else if (!broker) html += '<div class="notice">当前展示账本估值，尚无对应日期的可用券商快照。</div>';
    } else html += '</div><div class="notice">执行快照无记录，暂不能核对实际股票仓位。</div>';
    html += '</div><h3>最近仓位信号</h3>';
    if (!history?.length) html += '<div class="empty">历史无记录</div>';
    else {
        html += '<div class="table-wrap"><table><thead><tr><th>信号日</th><th>执行日</th><th>模式</th><th>档位</th><th>目标仓位</th><th>广度</th><th>趋势余量</th></tr></thead><tbody>';
        history.forEach((row, index) => {
            const changed = history[index + 1] && row.regime !== history[index + 1].regime;
            html += `<tr${changed ? ' class="current-row" data-regime-change="true"' : ''}>
                <td>${exposureText(row.signal_date)}</td><td>${exposureText(row.trade_date)}</td><td>${exposureText(row.mode)}</td>
                <td>${exposureRegime(row.regime)}${changed ? ' <span class="badge badge-teal">切换</span>' : ''}</td>
                <td>${exposureValue(row.target_exposure)}</td><td>${exposureValue(row.breadth20)}</td><td>${exposureValue(row.trend_margin)}</td></tr>`;
        });
        html += '</tbody></table></div>';
    }
    }
    content.innerHTML = html;
    drawExposureCharts(research);
}

function mapByDate(dates, values) {
    const table = new Map();
    (dates || []).forEach((date, index) => table.set(date, values[index] ?? null));
    return table;
}

function alignSeries(axis, table) {
    return axis.map(date => {
        if (!table.has(date)) return null;
        const value = table.get(date);
        return validNumber(value) ? Number(value) : null;
    });
}

function exposureStartValue(axis) {
    if (!axis.length) return null;
    const end = axis.at(-1);
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(end);
    if (!m) return axis[0];
    const year = Number(m[1]) - 2;
    const month = m[2];
    const day = (m[3] === '29' && month === '02') ? '28' : m[3];
    const start = `${String(year).padStart(4, '0')}-${month}-${day}`;
    return axis.find(date => date >= start) || axis[0];
}

function exposureResearchError() {
    chartManager.clear();
    for (const id of ['exposure-chart-target', 'exposure-chart-breadth', 'exposure-chart-trend']) {
        const el = document.getElementById(id);
        if (el) el.innerHTML = '<div class="empty">研究对照曲线暂不可用</div>';
    }
}

function buildExposureSeries(research, axis, leftKey) {
    const researchTable = mapByDate(research.dates, research[leftKey]);
    const benchmarkTable = mapByDate(research.dates, research.benchmark_nav);
    const benchmarkName = research.benchmark_name || '中证全指';
    return [
        {name: '研究对照', type: 'line', connectNulls: false, showSymbol: false,
            lineStyle: {width: 2}, data: alignSeries(axis, researchTable)},
        {name: benchmarkName, type: 'line', yAxisIndex: 1, connectNulls: false,
            showSymbol: false, lineStyle: {width: 1.5, type: 'dashed'},
            data: alignSeries(axis, benchmarkTable)},
    ];
}

function drawExposureChart(el, axis, series, extraSeries) {
    const allSeries = extraSeries ? [...series, ...extraSeries] : series;
    if (!window.echarts) {
        const leftSeries = allSeries.filter(s => s.yAxisIndex !== 1)
            .map(s => ({name: s.name, data: s.data}));
        window.PlatformHelpers.lineChart(el, axis, leftSeries);
        const notice = document.createElement('div');
        notice.className = 'notice';
        notice.textContent = '中证全指需要 ECharts';
        el.append(notice);
        return null;
    }
    const chart = echarts.init(el);
    const startValue = exposureStartValue(axis);
    chart.setOption({
        backgroundColor: 'transparent',
        tooltip: {trigger: 'axis', valueFormatter: v => v == null ? '—' : Number(v).toFixed(4)},
        legend: {data: allSeries.map(s => s.name), top: 0},
        grid: {left: 60, right: 60, top: 36, bottom: 50},
        xAxis: {type: 'category', data: axis},
        yAxis: [{type: 'value', scale: true, axisLabel: {formatter: v => Number(v).toFixed(2)}},
            {type: 'value', scale: true, axisLabel: {formatter: v => Number(v).toFixed(2)}}],
        dataZoom: [{type: 'inside', startValue, endValue: axis.at(-1)},
            {type: 'slider', startValue, endValue: axis.at(-1)}],
        series: allSeries,
    });
    return chart;
}

function drawExposureCharts(research) {
    if (!research || research.error || !Array.isArray(research.dates) || !research.dates.length) {
        return exposureResearchError();
    }
    const axis = [...(research.dates || [])];
    if (!axis.length) return exposureResearchError();
    chartManager.clear();
    const targetEl = document.getElementById('exposure-chart-target');
    const breadthEl = document.getElementById('exposure-chart-breadth');
    const trendEl = document.getElementById('exposure-chart-trend');
    const threshold = validNumber(research.breadth_threshold) ? Number(research.breadth_threshold) : 0.4;
    const thresholdSeries = {name: '广度阈值', type: 'line', connectNulls: false, showSymbol: false,
        lineStyle: {width: 1, type: 'dashed'}, data: axis.map(() => threshold)};
    const charts = [];
    if (targetEl) charts.push(drawExposureChart(targetEl, axis, buildExposureSeries(research, axis, 'target_exposure')));
    if (breadthEl) charts.push(drawExposureChart(breadthEl, axis, buildExposureSeries(research, axis, 'breadth20'), [thresholdSeries]));
    if (trendEl) {
        const ma60Series = {name: '60日均线', type: 'line', connectNulls: false, showSymbol: false,
            lineStyle: {width: 1.5, type: 'dashed'},
            data: alignSeries(axis, mapByDate(research.dates, research.ew_ma60))};
        charts.push(drawExposureChart(trendEl, axis, buildExposureSeries(research, axis, 'ew_nav'), [ma60Series]));
    }
    const liveCharts = charts.filter(Boolean);
    liveCharts.forEach(chart => { chart.group = 'exposure-charts'; });
    chartManager.replaceAll(liveCharts);
    if (window.echarts && liveCharts.length) echarts.connect('exposure-charts');
}

window.PlatformMonitor = {
    pages: {dashboard: monitorPage(renderDashboard), batches: monitorPage(renderBatches), predictions: monitorPage(renderPredictions), exposure: monitorPage(renderExposure)},
    clear() {
        chartManager.clear();
        ledgerControl.hidden = !monitorPages.includes(navigationTracker.currentPage());
    },
    _chartManager: chartManager,
};
})();
