/* ======================================================================
   ColdScale — Dashboard Client-Side Logic
   Chart.js charts, Socket.IO live updates, tab switching, controls
   ====================================================================== */

// ---------------------------------------------------------------------------
// Globals
// ---------------------------------------------------------------------------
let socket = null;
let selectedScenario = 'spike';
let locustStartTime = null;

// Chart instances
let chartRpsLive = null;
let chartLatencyLive = null;
let chartPredVsActual = null;
let chartHpaPods = null;
let chartCsPods = null;

const MAX_DATA_POINTS = 60; // 10 minutes at 5s intervals

// Chart.js defaults
Chart.defaults.color = '#8b8fa8';
Chart.defaults.borderColor = 'rgba(42, 45, 58, 0.6)';
Chart.defaults.font.family = "system-ui, -apple-system, sans-serif";
Chart.defaults.font.size = 11;

// ---------------------------------------------------------------------------
// Initialization
// ---------------------------------------------------------------------------
document.addEventListener('DOMContentLoaded', () => {
    initCharts();
    connectSocket();
    setupTabs();
    loadColdStartData();

    // Fallback polling every 5s
    setInterval(pollMetrics, 5000);
});

// ---------------------------------------------------------------------------
// Socket.IO
// ---------------------------------------------------------------------------
function connectSocket() {
    try {
        socket = io();

        socket.on('connect', () => {
            console.log('Socket.IO connected');
        });

        socket.on('disconnect', () => {
            console.log('Socket.IO disconnected');
        });

        socket.on('metrics_update', (data) => {
            updateMetricCards(data);
            updateLiveCharts(data);
            updateStatusIndicators(data);
        });

        socket.on('coldstart_result', (data) => {
            showColdStartResult(data);
        });
    } catch (e) {
        console.error('Socket.IO connection failed:', e);
    }
}

// ---------------------------------------------------------------------------
// Fallback polling
// ---------------------------------------------------------------------------
async function pollMetrics() {
    try {
        const resp = await fetch('/api/metrics');
        if (resp.ok) {
            const data = await resp.json();
            updateMetricCards(data);
            updateLiveCharts(data);
            updateStatusIndicators(data);
        }
    } catch (e) {
        // Silent fail — socket handles primary updates
    }
}

// ---------------------------------------------------------------------------
// Metric card updates
// ---------------------------------------------------------------------------
function updateMetricCards(data) {
    setText('metric-rps', (data.rps || 0).toFixed(2));
    setText('metric-pods', data.pod_count || 0);

    // P95 with color coding
    const p95El = document.getElementById('metric-p95');
    if (p95El) {
        const p95 = data.p95_latency_ms || 0;
        p95El.innerHTML = p95.toFixed(2) + '<span class="metric-unit">ms</span>';
        p95El.className = 'metric-value';
        if (p95 > 500) p95El.classList.add('text-red');
        else if (p95 > 400) p95El.classList.add('text-amber');
    }

    setText('metric-cost', '$' + (data.cost_total || 0).toFixed(4));

    // SLA violations with color
    const slaEl = document.getElementById('metric-sla');
    if (slaEl) {
        const violations = data.sla_violations || 0;
        slaEl.textContent = violations.toFixed(1);
        slaEl.className = 'metric-value';
        if (violations > 0) slaEl.classList.add('text-red');
    }

    // MAPE
    const mapeEl = document.getElementById('metric-mape');
    if (mapeEl) {
        if (data.mape != null) {
            mapeEl.innerHTML = data.mape.toFixed(1) + '<span class="metric-unit">%</span>';
        } else {
            mapeEl.innerHTML = '—<span class="metric-unit">%</span>';
        }
    }
}

function setText(id, value) {
    const el = document.getElementById(id);
    if (el) el.textContent = value;
}

// ---------------------------------------------------------------------------
// Status indicators
// ---------------------------------------------------------------------------
function updateStatusIndicators(data) {
    updateStatus('engine', data.engine_status === 'running');
    updateStatus('locust', data.locust_status === 'running');

    // Update locust buttons
    const btnStart = document.getElementById('btn-start-locust');
    const btnStop = document.getElementById('btn-stop-locust');
    const liveSection = document.getElementById('locust-live-section');

    if (data.locust_status === 'running') {
        if (btnStart) btnStart.disabled = true;
        if (btnStop) btnStop.disabled = false;
        if (liveSection) liveSection.style.display = 'block';
    } else {
        if (btnStart) btnStart.disabled = false;
        if (btnStop) btnStop.disabled = true;
    }
}

function updateStatus(name, isActive) {
    const dot = document.getElementById(`status-${name}-dot`);
    const label = document.getElementById(`status-${name}-label`);
    if (!dot || !label) return;

    const activeClass = name === 'engine' ? 'running' : (name === 'hpa' ? 'active' : 'running');
    const inactiveClass = name === 'engine' ? 'stopped' : (name === 'hpa' ? 'off' : 'idle');
    const activeText = name === 'engine' ? 'Running' : (name === 'hpa' ? 'Active' : 'Running');
    const inactiveText = name === 'engine' ? 'Stopped' : (name === 'hpa' ? 'Off' : 'Idle');

    dot.className = 'status-dot ' + (isActive ? activeClass : inactiveClass);
    label.className = 'status-label ' + (isActive ? activeClass : inactiveClass);
    label.textContent = isActive ? activeText : inactiveText;
}

// ---------------------------------------------------------------------------
// Charts — initialization
// ---------------------------------------------------------------------------
function initCharts() {
    // Live RPS chart
    const rpsCtx = document.getElementById('chart-rps-live');
    if (rpsCtx) {
        chartRpsLive = new Chart(rpsCtx.getContext('2d'), {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    {
                        label: 'Actual RPS',
                        data: [],
                        borderColor: '#3b82f6',
                        backgroundColor: 'rgba(59, 130, 246, 0.1)',
                        fill: true,
                        tension: 0.3,
                        pointRadius: 0,
                        borderWidth: 2,
                        yAxisID: 'y',
                    },
                    {
                        label: 'Predicted RPS',
                        data: [],
                        borderColor: '#f59e0b',
                        borderDash: [6, 3],
                        fill: false,
                        tension: 0.3,
                        pointRadius: 0,
                        borderWidth: 2,
                        yAxisID: 'y',
                    },
                    {
                        label: 'Pod Count',
                        data: [],
                        borderColor: '#22c55e',
                        backgroundColor: 'rgba(34, 197, 94, 0.08)',
                        fill: true,
                        stepped: true,
                        pointRadius: 0,
                        borderWidth: 2,
                        yAxisID: 'y1',
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: { intersect: false, mode: 'index' },
                plugins: { legend: { position: 'top', labels: { boxWidth: 12, padding: 16 } } },
                scales: {
                    x: { display: true, grid: { display: false }, ticks: { maxTicksLimit: 10 } },
                    y: { position: 'left', title: { display: true, text: 'RPS' }, beginAtZero: true },
                    y1: { position: 'right', title: { display: true, text: 'Pods' }, beginAtZero: true, grid: { drawOnChartArea: false } },
                },
            },
        });
    }

    // Latency chart
    const latCtx = document.getElementById('chart-latency-live');
    if (latCtx) {
        chartLatencyLive = new Chart(latCtx.getContext('2d'), {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: 'P95 Latency (ms)',
                    data: [],
                    borderColor: '#f59e0b',
                    backgroundColor: 'rgba(245, 158, 11, 0.08)',
                    fill: true,
                    tension: 0.3,
                    pointRadius: 0,
                    borderWidth: 2,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    annotation: {
                        annotations: {
                            slaLine: {
                                type: 'line',
                                yMin: 500,
                                yMax: 500,
                                borderColor: '#ef4444',
                                borderWidth: 2,
                                borderDash: [6, 4],
                                label: { display: true, content: 'SLA 500ms', position: 'end', backgroundColor: 'rgba(239,68,68,0.8)', font: { size: 10 } },
                            },
                        },
                    },
                },
                scales: {
                    x: { display: true, grid: { display: false }, ticks: { maxTicksLimit: 10 } },
                    y: { beginAtZero: true, title: { display: true, text: 'ms' } },
                },
            },
        });
    }

    // Predicted vs actual chart (scaler tab)
    const pvCtx = document.getElementById('chart-pred-vs-actual');
    if (pvCtx) {
        chartPredVsActual = new Chart(pvCtx.getContext('2d'), {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    {
                        label: 'Actual RPS',
                        data: [],
                        borderColor: '#3b82f6',
                        tension: 0.3,
                        pointRadius: 0,
                        borderWidth: 2,
                    },
                    {
                        label: 'Predicted RPS',
                        data: [],
                        borderColor: '#f59e0b',
                        borderDash: [6, 3],
                        tension: 0.3,
                        pointRadius: 0,
                        borderWidth: 2,
                    },
                ],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { position: 'top', labels: { boxWidth: 12 } } },
                scales: {
                    x: { display: true, grid: { display: false }, ticks: { maxTicksLimit: 12 } },
                    y: { beginAtZero: true, title: { display: true, text: 'RPS' } },
                },
            },
        });
    }

    // Evaluation pod count charts (initialized empty)
    const hpaCtx = document.getElementById('chart-hpa-pods');
    if (hpaCtx) {
        chartHpaPods = new Chart(hpaCtx.getContext('2d'), {
            type: 'line',
            data: { labels: [], datasets: [{ label: 'Pods', data: [], borderColor: '#6b7280', stepped: true, borderWidth: 2, fill: true, backgroundColor: 'rgba(107,114,128,0.1)' }] },
            options: { responsive: true, maintainAspectRatio: false, scales: { x: { display: true }, y: { beginAtZero: true, max: 12 } }, plugins: { legend: { display: false } } },
        });
    }

    const csCtx = document.getElementById('chart-cs-pods');
    if (csCtx) {
        chartCsPods = new Chart(csCtx.getContext('2d'), {
            type: 'line',
            data: { labels: [], datasets: [{ label: 'Pods', data: [], borderColor: '#3b82f6', stepped: true, borderWidth: 2, fill: true, backgroundColor: 'rgba(59,130,246,0.1)' }] },
            options: { responsive: true, maintainAspectRatio: false, scales: { x: { display: true }, y: { beginAtZero: true, max: 12 } }, plugins: { legend: { display: false } } },
        });
    }
}

// ---------------------------------------------------------------------------
// Charts — live update
// ---------------------------------------------------------------------------
function updateLiveCharts(data) {
    const now = new Date().toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' });

    // RPS chart
    if (chartRpsLive) {
        pushDataPoint(chartRpsLive, now, [
            data.rps || 0,
            data.predicted_rps || 0,
            data.pod_count || 0,
        ]);
    }

    // Latency chart
    if (chartLatencyLive) {
        pushDataPoint(chartLatencyLive, now, [data.p95_latency_ms || 0]);
    }
}

function pushDataPoint(chart, label, values) {
    chart.data.labels.push(label);
    values.forEach((val, i) => {
        if (chart.data.datasets[i]) {
            chart.data.datasets[i].data.push(val);
        }
    });

    // Trim to max data points
    while (chart.data.labels.length > MAX_DATA_POINTS) {
        chart.data.labels.shift();
        chart.data.datasets.forEach(ds => ds.data.shift());
    }

    chart.update('none'); // No animation for performance
}

// ---------------------------------------------------------------------------
// Tab switching
// ---------------------------------------------------------------------------
function setupTabs() {
    document.querySelectorAll('.nav-item').forEach(item => {
        item.addEventListener('click', () => {
            const tab = item.dataset.tab;
            switchTab(tab);
        });
    });
}

function switchTab(tabName) {
    // Update nav items
    document.querySelectorAll('.nav-item').forEach(el => el.classList.remove('active'));
    const navEl = document.querySelector(`[data-tab="${tabName}"]`);
    if (navEl) navEl.classList.add('active');

    // Show/hide tab content
    document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
    const tabEl = document.getElementById(`tab-${tabName}`);
    if (tabEl) tabEl.classList.add('active');

    // Load data for specific tabs
    if (tabName === 'scaler') loadDecisions();
    if (tabName === 'evaluation') loadComparison();
    if (tabName === 'settings') loadColdStartData();
}

// ---------------------------------------------------------------------------
// Load decisions (Scaler tab)
// ---------------------------------------------------------------------------
async function loadDecisions() {
    try {
        const resp = await fetch('/api/decisions');
        if (!resp.ok) return;
        const decisions = await resp.json();

        // Update decision count
        setText('metric-decisions-count', decisions.length);

        // Update cold start info from decisions
        if (decisions.length > 0) {
            const last = decisions[decisions.length - 1];
            const lookahead = last.lookahead_sec || 0;
            document.getElementById('metric-lookahead').innerHTML = lookahead.toFixed(1) + '<span class="metric-unit">s</span>';
        }

        // Populate decisions table
        const tbody = document.getElementById('decisions-tbody');
        if (!tbody) return;

        if (decisions.length === 0) {
            tbody.innerHTML = '<tr><td colspan="6" style="text-align:center;color:var(--text-muted);">No decisions yet</td></tr>';
            return;
        }

        // Reverse to show most recent first
        const reversed = [...decisions].reverse();
        tbody.innerHTML = reversed.map((d, i) => {
            const time = new Date(d.timestamp).toLocaleTimeString('en-US', { hour12: false });
            const badgeClass = d.decision === 'SCALE_UP' ? 'badge-scale-up' :
                               d.decision === 'SCALE_DOWN' ? 'badge-scale-down' : 'badge-hold';
            const highlight = i === 0 ? ' class="highlight"' : '';
            const costDelta = d.cost_delta >= 0 ? `+$${d.cost_delta.toFixed(4)}` : `-$${Math.abs(d.cost_delta).toFixed(4)}`;
            return `<tr${highlight}>
                <td>${time}</td>
                <td><span class="badge ${badgeClass}">${d.decision}</span></td>
                <td>${d.current_pods}→${d.target_pods}</td>
                <td>${(d.predicted_rps || 0).toFixed(1)}</td>
                <td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;">${d.reason}</td>
                <td>${costDelta}</td>
            </tr>`;
        }).join('');

        // Update pred vs actual chart
        if (chartPredVsActual && decisions.length > 0) {
            chartPredVsActual.data.labels = decisions.map(d =>
                new Date(d.timestamp).toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit' })
            );
            chartPredVsActual.data.datasets[0].data = decisions.map(d => d.current_rps || 0);
            chartPredVsActual.data.datasets[1].data = decisions.map(d => d.predicted_rps || 0);
            chartPredVsActual.update();
        }

    } catch (e) {
        console.error('Failed to load decisions:', e);
    }
}

// ---------------------------------------------------------------------------
// Load cold start data
// ---------------------------------------------------------------------------
async function loadColdStartData() {
    try {
        const resp = await fetch('/api/coldstart');
        if (!resp.ok) return;
        const data = await resp.json();

        if (data.p95) {
            document.getElementById('metric-coldstart-p95').innerHTML = data.p95.toFixed(3) + '<span class="metric-unit">s</span>';
            const lookahead = data.p95 + 30;
            document.getElementById('metric-lookahead').innerHTML = lookahead.toFixed(1) + '<span class="metric-unit">s</span>';
        }

        if (data.timestamp) {
            setText('coldstart-last-time', new Date(data.timestamp).toLocaleString());
            setText('coldstart-last-p95', data.p95 ? data.p95.toFixed(3) + 's' : '—');
        }
    } catch (e) {
        // Silent
    }
}

// ---------------------------------------------------------------------------
// Scenario selection
// ---------------------------------------------------------------------------
function selectScenario(name) {
    selectedScenario = name;
    document.querySelectorAll('.scenario-card').forEach(el => el.classList.remove('selected'));
    const card = document.getElementById(`scenario-${name}`);
    if (card) card.classList.add('selected');
}

// ---------------------------------------------------------------------------
// Locust controls
// ---------------------------------------------------------------------------
async function startLocust() {
    const users = document.getElementById('locust-users').value;
    const spawnRate = document.getElementById('locust-spawn').value;
    const host = document.getElementById('locust-host').value;

    try {
        const resp = await fetch('/api/control', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                action: 'start_locust',
                scenario: selectedScenario,
                users: parseInt(users),
                spawn_rate: parseInt(spawnRate),
                host: host,
            }),
        });
        const data = await resp.json();
        if (data.status === 'started') {
            locustStartTime = Date.now();
            document.getElementById('btn-start-locust').disabled = true;
            document.getElementById('btn-stop-locust').disabled = false;
            document.getElementById('locust-live-section').style.display = 'block';
        }
    } catch (e) {
        alert('Failed to start Locust: ' + e.message);
    }
}

async function stopLocust() {
    try {
        await fetch('/api/control', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({ action: 'stop_locust' }),
        });
        document.getElementById('btn-start-locust').disabled = false;
        document.getElementById('btn-stop-locust').disabled = true;
        locustStartTime = null;
    } catch (e) {
        alert('Failed to stop Locust: ' + e.message);
    }
}

// ---------------------------------------------------------------------------
// Engine controls (from sidebar status or control buttons)
// ---------------------------------------------------------------------------
async function sendControl(action, extraParams) {
    try {
        const body = { action, ...extraParams };
        const resp = await fetch('/api/control', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        return await resp.json();
    } catch (e) {
        console.error('Control action failed:', e);
        return { status: 'error', message: e.message };
    }
}

// ---------------------------------------------------------------------------
// Settings — save config
// ---------------------------------------------------------------------------
async function saveConfig() {
    const config = {
        min_pods: parseInt(document.getElementById('cfg-min-pods').value),
        max_pods: parseInt(document.getElementById('cfg-max-pods').value),
        sla_threshold_ms: parseFloat(document.getElementById('cfg-sla').value),
        cooldown_sec: parseInt(document.getElementById('cfg-cooldown').value),
        engine_interval_sec: parseInt(document.getElementById('cfg-interval').value),
        capacity_per_pod_rps: parseFloat(document.getElementById('cfg-capacity').value),
        prometheus_url: document.getElementById('cfg-prometheus-url').value,
        k8s_namespace: document.getElementById('cfg-namespace').value,
        k8s_deployment: document.getElementById('cfg-deployment').value,
    };

    const result = await sendControl('save_config', { config });
    if (result.status === 'saved') {
        alert('Configuration saved successfully!');
    } else {
        alert('Failed to save configuration.');
    }
}

// ---------------------------------------------------------------------------
// Settings — test connection
// ---------------------------------------------------------------------------
async function testConnection() {
    const url = document.getElementById('cfg-prometheus-url').value;
    const resultEl = document.getElementById('connection-result');
    resultEl.style.display = 'inline-block';
    resultEl.textContent = 'Testing...';
    resultEl.className = 'connection-result';

    const result = await sendControl('test_connection', { prometheus_url: url });
    if (result.status === 'connected') {
        resultEl.textContent = '✓ Connected';
        resultEl.classList.add('connected');
    } else {
        resultEl.textContent = '✗ Failed';
        resultEl.classList.add('failed');
    }
}

// ---------------------------------------------------------------------------
// Cold start measurement
// ---------------------------------------------------------------------------
async function runColdStart() {
    document.getElementById('btn-run-coldstart').disabled = true;
    document.getElementById('coldstart-progress').style.display = 'block';
    document.getElementById('coldstart-result').style.display = 'none';
    setText('coldstart-progress-text', 'Starting measurement (20 iterations)...');

    await sendControl('run_coldstart', { iterations: 20 });
}

function showColdStartResult(data) {
    document.getElementById('btn-run-coldstart').disabled = false;
    document.getElementById('coldstart-progress').style.display = 'none';

    const resultEl = document.getElementById('coldstart-result');
    resultEl.style.display = 'block';

    if (data.error) {
        resultEl.innerHTML = `<span style="color:var(--red);">Error: ${data.error}</span>`;
        return;
    }

    resultEl.innerHTML = `
        <div class="metrics-grid" style="grid-template-columns: repeat(4, 1fr);">
            <div class="metric-card">
                <div class="metric-label">Mean</div>
                <div class="metric-value">${data.mean.toFixed(3)}<span class="metric-unit">s</span></div>
            </div>
            <div class="metric-card">
                <div class="metric-label">Std Dev</div>
                <div class="metric-value">${data.std_dev.toFixed(3)}<span class="metric-unit">s</span></div>
            </div>
            <div class="metric-card">
                <div class="metric-label">P95</div>
                <div class="metric-value text-amber">${data.p95.toFixed(3)}<span class="metric-unit">s</span></div>
            </div>
            <div class="metric-card">
                <div class="metric-label">Count</div>
                <div class="metric-value">${data.count}</div>
            </div>
        </div>
    `;

    // Update settings display
    setText('coldstart-last-time', new Date(data.timestamp).toLocaleString());
    setText('coldstart-last-p95', data.p95.toFixed(3) + 's');

    loadColdStartData(); // Refresh scaler tab data too
}

// ---------------------------------------------------------------------------
// Evaluation controls
// ---------------------------------------------------------------------------
async function runExperiment(mode) {
    const statusEl = document.getElementById(mode === 'hpa' ? 'eval-hpa-status' : 'eval-cs-status');
    statusEl.textContent = 'Running...';
    statusEl.style.color = 'var(--amber)';

    if (mode === 'hpa') {
        await sendControl('stop_engine');
        await sendControl('start_hpa');
    } else {
        await sendControl('stop_hpa');
        await sendControl('start_engine');
    }

    // Start locust with spike scenario
    await sendControl('start_locust', {
        scenario: 'spike',
        users: 100,
        spawn_rate: 10,
        host: document.getElementById('locust-host')?.value || 'http://localhost:8000',
        duration: '40m',
    });

    statusEl.textContent = 'Running (40 min)';
}

async function loadComparison() {
    try {
        const resp = await fetch('/api/comparison');
        if (!resp.ok) return;
        const data = await resp.json();

        if (!data.comparison || data.comparison.length === 0) {
            document.getElementById('eval-comp-status').textContent = data.message || 'No data';
            return;
        }

        document.getElementById('eval-comp-status').textContent = 'Ready';
        document.getElementById('eval-comp-status').style.color = 'var(--green)';
        document.getElementById('comparison-table-container').style.display = 'block';

        const tbody = document.getElementById('comparison-tbody');
        tbody.innerHTML = data.comparison.map(row => {
            const improvement = row.improvement_pct;
            let colorClass = 'comparison-tie';
            if (typeof improvement === 'number') {
                colorClass = improvement > 0 ? 'comparison-win' : (improvement < 0 ? 'comparison-lose' : 'comparison-tie');
            }
            const improvementStr = typeof improvement === 'number' ? improvement.toFixed(1) + '%' : improvement;
            return `<tr>
                <td>${row.metric}</td>
                <td>${row.hpa_value}</td>
                <td>${row.coldscale_value}</td>
                <td class="${colorClass}">${improvementStr}</td>
            </tr>`;
        }).join('');

        // Show cost summary
        const costRow = data.comparison.find(r => r.metric === 'total_cost_usd');
        if (costRow) {
            document.getElementById('cost-summary').style.display = 'block';
            setText('cost-hpa', '$' + costRow.hpa_value);
            setText('cost-cs', '$' + costRow.coldscale_value);
            const saved = (parseFloat(costRow.hpa_value) - parseFloat(costRow.coldscale_value));
            setText('cost-saved', saved > 0 ? '$' + saved.toFixed(4) : 'Cost neutral — benefit is reliability');
        }

    } catch (e) {
        console.error('Failed to load comparison:', e);
    }
}

// ---------------------------------------------------------------------------
// Danger zone
// ---------------------------------------------------------------------------
function confirmAction(action, message) {
    if (confirm(message)) {
        sendControl(action);
    }
}

function killAll() {
    if (confirm('Kill ALL running processes? This will stop the engine, Locust, and all managed processes.')) {
        sendControl('kill_all');
    }
}
