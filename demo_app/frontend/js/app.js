/* ===========================================================================
   ColdScale — Demo Application Frontend Logic
   Handles navigation, WebSocket, Chart.js, and all interactive features
   =========================================================================== */

// ===========================================================================
// CONFIGURATION
// ===========================================================================
// Allow dynamic dashboard API URL override via query params (e.g. ?dashboard=https://your-dash-tunnel.ngrok-free.app)
// Fallback: replace demo app port (e.g. 8001 or 8000) with 5000 for standard local run
const urlParams = new URLSearchParams(window.location.search);
const DASHBOARD_API = urlParams.get('dashboard') || window.location.origin.replace(/:\d+$/, ':5000');
const WS_URL = DASHBOARD_API;
const POLL_INTERVAL = 5000;
const MAX_CHART_POINTS = 120;

// ===========================================================================
// STATE
// ===========================================================================
const state = {
    connected: false,
    engineRunning: false,
    hpaEnabled: false,
    locustRunning: false,
    selectedScenario: 'spike',
    // Time series data
    ts: { labels: [], rps: [], predRps: [], pods: [], p95: [], p99: [], cpu: [], mem: [], sla: [], cost: [] },
    // SLA violations
    violations: [],
    totalViolations: 0,
    // Scaling decisions
    decisions: [],
    // Cost data
    hpaCost: 0,
    coldscaleCost: 0,
};

// ===========================================================================
// NAVIGATION
// ===========================================================================
function navigateTo(pageName) {
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    document.querySelectorAll('.nav-link').forEach(n => n.classList.remove('active'));
    const page = document.getElementById('page-' + pageName);
    const nav = document.querySelector(`.nav-link[data-page="${pageName}"]`);
    if (page) page.classList.add('active');
    if (nav) nav.classList.add('active');
}

document.addEventListener('DOMContentLoaded', () => {
    // Nav click handlers
    document.querySelectorAll('.nav-link').forEach(link => {
        link.addEventListener('click', (e) => {
            e.preventDefault();
            navigateTo(link.dataset.page);
        });
    });
    // Hash routing
    const hash = window.location.hash.replace('#', '');
    if (hash) navigateTo(hash);
    // Init
    initCharts();
    connectWebSocket();
    loadInitialData();
});

// ===========================================================================
// WEBSOCKET
// ===========================================================================
let socket = null;

function connectWebSocket() {
    try {
        socket = io(WS_URL, { transports: ['websocket', 'polling'], reconnection: true, reconnectionDelay: 2000 });

        socket.on('connect', () => {
            state.connected = true;
            updateConnectionBadge('connected');
        });

        socket.on('disconnect', () => {
            state.connected = false;
            updateConnectionBadge('disconnected');
        });

        socket.on('connect_error', () => {
            updateConnectionBadge('error');
        });

        socket.on('metrics_update', (data) => {
            handleMetricsUpdate(data);
        });

        socket.on('coldstart_result', (data) => {
            console.log('Cold start result:', data);
        });
    } catch (e) {
        console.warn('WebSocket unavailable, falling back to polling');
        setInterval(pollMetrics, POLL_INTERVAL);
    }
}

function updateConnectionBadge(status) {
    const badge = document.getElementById('connection-badge');
    const dot = badge.querySelector('.conn-dot');
    const text = badge.querySelector('.conn-text');
    dot.className = 'conn-dot ' + (status === 'connected' ? 'connected' : status === 'error' ? 'error' : '');
    text.textContent = status === 'connected' ? 'Connected' : status === 'error' ? 'Connection Error' : 'Reconnecting...';
}

async function pollMetrics() {
    try {
        const resp = await fetch(DASHBOARD_API + '/api/metrics');
        if (resp.ok) {
            const data = await resp.json();
            handleMetricsUpdate(data);
        }
    } catch (e) { /* silent */ }
}

// ===========================================================================
// DATA HANDLING
// ===========================================================================
function handleMetricsUpdate(data) {
    const now = new Date().toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });

    // Push to timeseries
    pushTS('labels', now);
    pushTS('rps', data.rps || 0);
    pushTS('predRps', data.predicted_rps || 0);
    pushTS('pods', data.pod_count || 0);
    pushTS('p95', data.p95_latency_ms || 0);
    pushTS('p99', data.p99_latency_ms || data.p95_latency_ms * 1.3 || 0);
    pushTS('cpu', data.cpu_pct || 0);
    pushTS('mem', data.memory_mb || 0);
    pushTS('sla', data.sla_violations || 0);
    pushTS('cost', data.cost_total || 0);

    // Update engine/locust status
    state.engineRunning = data.engine_status === 'running';
    state.locustRunning = data.locust_status === 'running';

    // Update all UI elements
    updateKPIs(data);
    updateMetricsPage(data);
    updateCharts();
    checkSLAViolations(data);
    updateLoadTestStatus(data);
}

function pushTS(key, value) {
    state.ts[key].push(value);
    if (state.ts[key].length > MAX_CHART_POINTS) state.ts[key].shift();
}

function updateKPIs(data) {
    setText('kpi-rps', (data.rps || 0).toFixed(1));
    setText('kpi-pods', data.pod_count || 0);
    setText('kpi-p95', (data.p95_latency_ms || 0).toFixed(0) + 'ms');
    setText('kpi-sla', state.totalViolations);
    setText('kpi-cost', '$' + (data.cost_total || 0).toFixed(4));
    setText('kpi-mape', data.mape != null ? data.mape.toFixed(1) + '%' : '—');

    // SLA color
    const p95El = document.getElementById('kpi-p95');
    if (p95El) {
        const v = data.p95_latency_ms || 0;
        p95El.style.color = v > 500 ? '#ef4444' : v > 400 ? '#f59e0b' : '#10b981';
    }

    // Engine button label
    const btn = document.getElementById('btn-toggle-engine');
    if (btn) {
        const label = btn.querySelector('.action-label');
        label.textContent = state.engineRunning ? 'Stop Engine' : 'Start Engine';
    }
}

function updateMetricsPage(data) {
    setText('m-rps', (data.rps || 0).toFixed(1));
    setText('m-pred-rps', (data.predicted_rps || 0).toFixed(1));
    setText('m-pods', data.pod_count || 0);
    setText('m-p95', (data.p95_latency_ms || 0).toFixed(0) + 'ms');
    setText('m-p99', ((data.p99_latency_ms || data.p95_latency_ms * 1.3) || 0).toFixed(0) + 'ms');
    setText('m-cpu', (data.cpu_pct || 0).toFixed(0) + '%');
    setText('m-mem', (data.memory_mb || 0).toFixed(0) + 'Mi');
    setText('m-sla', data.sla_violations || 0);

    // Cost page
    setText('cost-total', '$' + (data.cost_total || 0).toFixed(4));
}

function checkSLAViolations(data) {
    const p95 = data.p95_latency_ms || 0;
    if (p95 > 500) {
        state.totalViolations++;
        state.violations.push({
            time: new Date().toLocaleTimeString(),
            type: 'P95 Latency',
            value: p95.toFixed(0),
            threshold: '500ms',
            severity: p95 > 1000 ? 'Critical' : 'Warning',
        });
        // Keep last 100
        if (state.violations.length > 100) state.violations.shift();
        updateSLATable();

        // Show alert
        const banner = document.getElementById('alert-banner');
        const alertText = document.getElementById('alert-text');
        if (banner && alertText) {
            alertText.textContent = `SLA Violation: P95 latency ${p95.toFixed(0)}ms exceeds 500ms threshold`;
            banner.style.display = 'flex';
            setTimeout(() => { banner.style.display = 'none'; }, 10000);
        }
    }

    setText('sla-total', state.totalViolations);
    setText('sla-avail', state.totalViolations === 0 ? '100%' : (100 - Math.min(state.totalViolations * 0.1, 10)).toFixed(1) + '%');
}

function updateSLATable() {
    const tbody = document.getElementById('sla-violations-tbody');
    if (!tbody) return;
    const recent = state.violations.slice(-20).reverse();
    if (recent.length === 0) {
        tbody.innerHTML = '<tr><td colspan="5" class="empty-state">No violations recorded</td></tr>';
        return;
    }
    tbody.innerHTML = recent.map(v =>
        `<tr>
            <td>${v.time}</td>
            <td>${v.type}</td>
            <td>${v.value}ms</td>
            <td>${v.threshold}</td>
            <td><span class="badge ${v.severity === 'Critical' ? 'badge-down' : 'badge-hold'}">${v.severity}</span></td>
        </tr>`
    ).join('');
}

function updateLoadTestStatus(data) {
    const section = document.getElementById('loadtest-live');
    const startBtn = document.getElementById('btn-start-load');
    const stopBtn = document.getElementById('btn-stop-load');
    if (state.locustRunning) {
        if (section) section.style.display = 'block';
        if (startBtn) startBtn.disabled = true;
        if (stopBtn) stopBtn.disabled = false;
    } else {
        if (startBtn) startBtn.disabled = false;
        if (stopBtn) stopBtn.disabled = true;
    }
}

// ===========================================================================
// CHARTS (Chart.js)
// ===========================================================================
const charts = {};

function initCharts() {
    Chart.defaults.color = '#9ca3af';
    Chart.defaults.borderColor = 'rgba(255,255,255,0.06)';
    Chart.defaults.font.family = 'Inter';
    Chart.defaults.font.size = 11;

    const commonOptions = {
        responsive: true,
        maintainAspectRatio: false,
        animation: { duration: 400 },
        plugins: { legend: { labels: { boxWidth: 10, padding: 12 } } },
        scales: {
            x: { grid: { display: false }, ticks: { maxTicksLimit: 10, maxRotation: 0 } },
            y: { grid: { color: 'rgba(255,255,255,0.04)' }, beginAtZero: true }
        },
    };

    // Home — Traffic Overview
    charts.homeTraffic = createChart('chart-home-traffic', 'line', {
        datasets: [
            { label: 'RPS', borderColor: '#6366f1', backgroundColor: 'rgba(99,102,241,0.1)', fill: true, tension: 0.3 },
            { label: 'Pods', borderColor: '#10b981', borderDash: [4, 4], tension: 0.3, yAxisID: 'y1' },
        ],
    }, {
        ...commonOptions,
        scales: {
            ...commonOptions.scales,
            y1: { position: 'right', grid: { display: false }, beginAtZero: true },
        },
    });

    // Live Metrics — RPS detail
    charts.rpsDetail = createChart('chart-rps-detail', 'line', {
        datasets: [
            { label: 'Actual RPS', borderColor: '#6366f1', backgroundColor: 'rgba(99,102,241,0.08)', fill: true, tension: 0.3 },
            { label: 'Predicted RPS', borderColor: '#8b5cf6', borderDash: [6, 3], tension: 0.3 },
        ],
    }, commonOptions);

    // Latency detail
    charts.latencyDetail = createChart('chart-latency-detail', 'line', {
        datasets: [
            { label: 'P95', borderColor: '#f59e0b', tension: 0.3 },
            { label: 'P99', borderColor: '#ef4444', borderDash: [4, 4], tension: 0.3 },
            { label: 'SLA (500ms)', borderColor: 'rgba(239,68,68,0.3)', borderDash: [2, 6], pointRadius: 0 },
        ],
    }, commonOptions);

    // Pods detail
    charts.podsDetail = createChart('chart-pods-detail', 'line', {
        datasets: [
            { label: 'Active Pods', borderColor: '#10b981', backgroundColor: 'rgba(16,185,129,0.1)', fill: true, stepped: true },
        ],
    }, commonOptions);

    // Resources detail
    charts.resourcesDetail = createChart('chart-resources-detail', 'line', {
        datasets: [
            { label: 'CPU %', borderColor: '#06b6d4', tension: 0.3 },
            { label: 'Memory MB', borderColor: '#ec4899', tension: 0.3, yAxisID: 'y1' },
        ],
    }, {
        ...commonOptions,
        scales: {
            ...commonOptions.scales,
            y1: { position: 'right', grid: { display: false }, beginAtZero: true },
        },
    });

    // Analytics — Pred vs Actual
    charts.predActual = createChart('chart-pred-actual', 'line', {
        datasets: [
            { label: 'Actual RPS', borderColor: '#6366f1', tension: 0.3 },
            { label: 'Predicted RPS', borderColor: '#f59e0b', borderDash: [6, 3], tension: 0.3 },
        ],
    }, commonOptions);

    // MAPE trend
    charts.mapeTrend = createChart('chart-mape-trend', 'line', {
        datasets: [
            { label: 'MAPE %', borderColor: '#8b5cf6', backgroundColor: 'rgba(139,92,246,0.1)', fill: true, tension: 0.3 },
        ],
    }, commonOptions);

    // Error distribution
    charts.errorDist = createChart('chart-error-dist', 'bar', {
        datasets: [
            { label: 'Prediction Error %', backgroundColor: 'rgba(99,102,241,0.6)', borderRadius: 4 },
        ],
    }, commonOptions);

    // SLA timeline
    charts.slaTimeline = createChart('chart-sla-timeline', 'bar', {
        datasets: [
            { label: 'Violations', backgroundColor: 'rgba(239,68,68,0.6)', borderRadius: 4 },
        ],
    }, commonOptions);

    // Scaling timeline
    charts.scalingTimeline = createChart('chart-scaling-timeline', 'line', {
        datasets: [
            { label: 'Pod Count', borderColor: '#10b981', backgroundColor: 'rgba(16,185,129,0.1)', fill: true, stepped: true },
            { label: 'RPS', borderColor: '#6366f1', tension: 0.3, yAxisID: 'y1' },
        ],
    }, {
        ...commonOptions,
        scales: {
            ...commonOptions.scales,
            y1: { position: 'right', grid: { display: false }, beginAtZero: true },
        },
    });

    // Cost compare
    charts.costCompare = createChart('chart-cost-compare', 'bar', {
        labels: ['Total Cost', 'Wasted Resources', 'SLA Violation Cost', 'Scaling Overhead'],
        datasets: [
            { label: 'HPA', backgroundColor: 'rgba(239,68,68,0.6)', borderRadius: 4 },
            { label: 'ColdScale', backgroundColor: 'rgba(99,102,241,0.6)', borderRadius: 4 },
        ],
    }, commonOptions);

    // Cost timeline
    charts.costTimeline = createChart('chart-cost-timeline', 'line', {
        datasets: [
            { label: 'Running Cost ($)', borderColor: '#06b6d4', backgroundColor: 'rgba(6,182,212,0.1)', fill: true, tension: 0.3 },
        ],
    }, commonOptions);

    // Utilization
    charts.utilization = createChart('chart-utilization', 'doughnut', {
        labels: ['Utilized', 'Idle'],
        datasets: [
            { data: [70, 30], backgroundColor: ['rgba(99,102,241,0.7)', 'rgba(255,255,255,0.06)'], borderWidth: 0 },
        ],
    }, {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { position: 'bottom' } },
        cutout: '70%',
    });
}

function createChart(canvasId, type, dataConfig, options) {
    const canvas = document.getElementById(canvasId);
    if (!canvas) return null;
    // Set default borderWidth and pointRadius
    if (dataConfig.datasets) {
        dataConfig.datasets.forEach(ds => {
            if (ds.borderWidth === undefined && type === 'line') ds.borderWidth = 2;
            if (ds.pointRadius === undefined && type === 'line') ds.pointRadius = 0;
            if (ds.pointHoverRadius === undefined && type === 'line') ds.pointHoverRadius = 4;
        });
    }
    return new Chart(canvas, { type, data: { labels: dataConfig.labels || [], ...dataConfig }, options });
}

function updateCharts() {
    const labels = state.ts.labels;

    updateChartData(charts.homeTraffic, labels, [state.ts.rps, state.ts.pods]);
    updateChartData(charts.rpsDetail, labels, [state.ts.rps, state.ts.predRps]);
    updateChartData(charts.latencyDetail, labels, [state.ts.p95, state.ts.p99, state.ts.p95.map(() => 500)]);
    updateChartData(charts.podsDetail, labels, [state.ts.pods]);
    updateChartData(charts.resourcesDetail, labels, [state.ts.cpu, state.ts.mem]);
    updateChartData(charts.predActual, labels, [state.ts.rps, state.ts.predRps]);
    updateChartData(charts.scalingTimeline, labels, [state.ts.pods, state.ts.rps]);
    updateChartData(charts.costTimeline, labels, [state.ts.cost]);
    updateChartData(charts.slaTimeline, labels, [state.ts.sla]);

    // MAPE trend (compute rolling)
    const mapeData = [];
    for (let i = 0; i < state.ts.rps.length; i++) {
        const actual = state.ts.rps[i];
        const pred = state.ts.predRps[i];
        if (actual > 0) {
            mapeData.push(Math.abs(pred - actual) / actual * 100);
        } else {
            mapeData.push(0);
        }
    }
    updateChartData(charts.mapeTrend, labels, [mapeData]);

    // Update heatmap
    updateHeatmap();
}

function updateChartData(chart, labels, datasets) {
    if (!chart) return;
    chart.data.labels = [...labels];
    datasets.forEach((data, i) => {
        if (chart.data.datasets[i]) {
            chart.data.datasets[i].data = [...data];
        }
    });
    chart.update('none');
}

function updateHeatmap() {
    const container = document.getElementById('sla-heatmap');
    if (!container) return;
    const data = state.ts.p95.slice(-60);
    if (data.length === 0) return;

    container.innerHTML = '';
    data.forEach(v => {
        const cell = document.createElement('div');
        cell.className = 'heatmap-cell';
        const ratio = Math.min(v / 1000, 1);
        if (v <= 200) cell.style.background = 'rgba(16, 185, 129, 0.6)';
        else if (v <= 400) cell.style.background = 'rgba(245, 158, 11, 0.6)';
        else if (v <= 500) cell.style.background = 'rgba(245, 158, 11, 0.9)';
        else cell.style.background = `rgba(239, 68, 68, ${0.4 + ratio * 0.6})`;
        cell.title = v.toFixed(0) + 'ms';
        container.appendChild(cell);
    });
}

// ===========================================================================
// API CALLS
// ===========================================================================
async function apiControl(action, params = {}) {
    try {
        const resp = await fetch(DASHBOARD_API + '/api/control', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action, ...params }),
        });
        return await resp.json();
    } catch (e) {
        console.error('API call failed:', e);
        return { status: 'error', message: e.message };
    }
}

async function toggleEngine() {
    const action = state.engineRunning ? 'stop_engine' : 'start_engine';
    await apiControl(action);
}

async function toggleHPA() {
    const action = state.hpaEnabled ? 'stop_hpa' : 'start_hpa';
    const result = await apiControl(action);
    if (result.status === 'hpa_enabled') state.hpaEnabled = true;
    if (result.status === 'hpa_disabled') state.hpaEnabled = false;
    const label = document.getElementById('btn-hpa-label');
    if (label) label.textContent = state.hpaEnabled ? 'Disable HPA' : 'Enable HPA';
}

async function triggerSpike() {
    await apiControl('trigger_spike', { host: document.getElementById('lg-host')?.value || 'http://localhost:8000' });
}

async function startLoadTest() {
    const result = await apiControl('start_locust', {
        scenario: state.selectedScenario,
        users: parseInt(document.getElementById('lg-users')?.value || '50'),
        spawn_rate: parseInt(document.getElementById('lg-spawn')?.value || '5'),
        host: document.getElementById('lg-host')?.value || 'http://localhost:8000',
        duration: document.getElementById('lg-duration')?.value || '40m',
    });
    if (result.status === 'started') {
        state.locustRunning = true;
        updateLoadTestStatus({});
    }
}

async function stopLoadTest() {
    await apiControl('stop_locust');
    state.locustRunning = false;
    updateLoadTestStatus({});
}

// ===========================================================================
// INITIAL DATA LOAD
// ===========================================================================
async function loadInitialData() {
    // Load decisions
    try {
        const resp = await fetch(DASHBOARD_API + '/api/decisions');
        if (resp.ok) {
            const decisions = await resp.json();
            state.decisions = decisions;
            renderDecisionsTable(decisions);
        }
    } catch (e) { /* silent */ }

    // Load pods
    try {
        const resp = await fetch(DASHBOARD_API + '/api/pods');
        if (resp.ok) {
            const pods = await resp.json();
            renderPodGrid(pods);
        }
    } catch (e) { /* silent */ }

    // Load comparison
    try {
        const resp = await fetch(DASHBOARD_API + '/api/comparison');
        if (resp.ok) {
            const data = await resp.json();
            if (data.comparison && data.comparison.length > 0) {
                renderCostComparison(data.comparison);
            }
        }
    } catch (e) { /* silent */ }

    // Load cold start
    try {
        const resp = await fetch(DASHBOARD_API + '/api/coldstart');
        if (resp.ok) {
            const data = await resp.json();
            setText('sc-coldstart', (data.p95 || 45).toFixed(1) + 's');
            setText('sc-lookahead', ((data.p95 || 45) + 30).toFixed(0) + 's');
        }
    } catch (e) { /* silent */ }

    // Periodic refresh
    setInterval(async () => {
        try {
            const resp = await fetch(DASHBOARD_API + '/api/decisions');
            if (resp.ok) {
                const decisions = await resp.json();
                renderDecisionsTable(decisions);
            }
        } catch (e) { /* silent */ }
        try {
            const resp = await fetch(DASHBOARD_API + '/api/pods');
            if (resp.ok) renderPodGrid(await resp.json());
        } catch (e) { /* silent */ }
    }, 10000);
}

// ===========================================================================
// RENDERERS
// ===========================================================================
function renderDecisionsTable(decisions) {
    const tbody = document.getElementById('scaling-tbody');
    if (!tbody) return;
    if (!decisions || decisions.length === 0) {
        tbody.innerHTML = '<tr><td colspan="6" class="empty-state">No scaling decisions yet</td></tr>';
        return;
    }
    const recent = decisions.slice(-30).reverse();
    setText('sc-events', decisions.filter(d => d.decision !== 'HOLD').length);
    tbody.innerHTML = recent.map(d => {
        const time = d.timestamp ? new Date(d.timestamp).toLocaleTimeString() : '—';
        const badge = d.decision === 'SCALE_UP' ? 'badge-up' : d.decision === 'SCALE_DOWN' ? 'badge-down' : 'badge-hold';
        return `<tr>
            <td>${time}</td>
            <td><span class="badge ${badge}">${d.decision}</span></td>
            <td>${d.current_pods} → ${d.target_pods}</td>
            <td>${(d.predicted_rps || 0).toFixed(1)}</td>
            <td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;" title="${d.reason || ''}">${d.reason || '—'}</td>
            <td>${d.cost_delta ? '$' + d.cost_delta.toFixed(4) : '—'}</td>
        </tr>`;
    }).join('');
}

function renderPodGrid(pods) {
    const grid = document.getElementById('pod-grid');
    if (!grid) return;
    if (!pods || pods.length === 0) {
        grid.innerHTML = '<div class="pod-placeholder">No pods detected</div>';
        return;
    }
    grid.innerHTML = pods.map(p => {
        const statusClass = p.ready ? 'ready' : 'pending';
        return `<div class="pod-item ${statusClass}">
            <div class="pod-dot ${statusClass}"></div>
            <div class="pod-name">${p.name || 'unknown'}</div>
            <div class="pod-age">${p.age || '—'} · ${p.status || '?'}</div>
        </div>`;
    }).join('');
}

function renderCostComparison(comparison) {
    const tbody = document.getElementById('cost-comparison-tbody');
    const container = document.getElementById('cost-comparison-table');
    if (!tbody || !comparison) return;
    if (container) container.style.display = 'block';

    tbody.innerHTML = comparison.map(m => {
        const improvement = typeof m.improvement_pct === 'number' ? m.improvement_pct.toFixed(1) + '%' : m.improvement_pct;
        const color = typeof m.improvement_pct === 'number' && m.improvement_pct > 0 ? 'text-green' : '';
        return `<tr>
            <td>${m.metric}</td>
            <td>${m.hpa_value}</td>
            <td>${m.coldscale_value}</td>
            <td class="${color}">${improvement}</td>
        </tr>`;
    }).join('');

    // Update cost comparison chart
    if (charts.costCompare) {
        const costRow = comparison.find(m => m.metric === 'total_cost_usd');
        const violRow = comparison.find(m => m.metric === 'sla_violations_count');
        if (costRow) {
            charts.costCompare.data.labels = ['Total Cost ($)', 'SLA Violations'];
            charts.costCompare.data.datasets[0].data = [costRow.hpa_value || 0, violRow?.hpa_value || 0];
            charts.costCompare.data.datasets[1].data = [costRow.coldscale_value || 0, violRow?.coldscale_value || 0];
            charts.costCompare.update();
        }
    }
}

function pickScenario(el) {
    document.querySelectorAll('.scenario-option').forEach(s => s.classList.remove('selected'));
    el.classList.add('selected');
    state.selectedScenario = el.dataset.scenario;
}

// ===========================================================================
// UTILITIES
// ===========================================================================
function setText(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = value;
}

// Send standard or heavy requests to the FastAPI backend dynamically
async function sendDemoRequest(endpoint) {
    const statusEl = document.getElementById('demo-request-status');
    if (statusEl) {
        statusEl.style.display = 'block';
        statusEl.style.color = '#8b5cf6'; // Violet/purple loading text
        statusEl.textContent = `Sending request to ${endpoint}...`;
    }
    try {
        const start = performance.now();
        // Send request to the demo app's backend origin
        const resp = await fetch(window.location.origin + endpoint);
        const duration = (performance.now() - start).toFixed(0);
        if (statusEl) {
            if (resp.ok) {
                statusEl.style.color = '#10b981'; // Green success text
                statusEl.textContent = `Success! Response from ${endpoint} received in ${duration}ms`;
            } else {
                statusEl.style.color = '#ef4444'; // Red error text
                statusEl.textContent = `Error: Server returned status ${resp.status}`;
            }
        }
    } catch (e) {
        if (statusEl) {
            statusEl.style.color = '#ef4444';
            statusEl.textContent = `Error: Connection failed (${e.message})`;
        }
    }
    setTimeout(() => {
        if (statusEl && (statusEl.textContent.includes('Success') || statusEl.textContent.includes('Error'))) {
            statusEl.style.display = 'none';
        }
    }, 4000);
}
