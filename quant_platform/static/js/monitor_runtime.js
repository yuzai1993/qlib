/* Dependency-free runtime primitives for the live-monitor SPA. */
(function (root, factory) {
    const api = factory();
    if (typeof module === 'object' && module.exports) module.exports = api;
    if (root) root.MonitorRuntime = api;
}(typeof globalThis === 'undefined' ? null : globalThis, function () {
    'use strict';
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
    function createNavigationTracker() {
        let generation = 0;
        let page = null;
        return {
            begin(nextPage) {
                page = nextPage;
                generation += 1;
                return Object.freeze({ page, generation });
            },
            isCurrent(token) {
                return Boolean(token) && token.page === page
                    && token.generation === generation;
            },
            currentPage() { return page; },
        };
    }
    function createLazyResource(loader) {
        let promise = null;
        return {
            load() {
                if (!promise) promise = Promise.resolve().then(loader);
                return promise;
            },
        };
    }
    async function loadPredictionPage(options) {
        const dates = await options.loadDates();
        if (!options.isCurrent()) return;
        if (options.renderShell(dates) === false) return;
        options.instrumentResource.load().then(
            rows => {
                if (options.isCurrent()) options.acceptInstruments(rows);
            },
            error => {
                if (options.isCurrent()) options.rejectInstruments(error);
            },
        );
        await options.loadPrimary();
    }
    return {
        createChartManager,
        createLazyResource,
        createNavigationTracker,
        loadPredictionPage,
    };
}));
