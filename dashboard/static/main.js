/* ======================================================================
   ColdScale — Dashboard Client-Side Logic (SaaS Light-Theme Edition)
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
let chartRpsAccuracy = null;
let chartPodTimeline = null;

const MAX_DATA_POINTS = 60; // 10 minutes at 5s intervals

// Chart.js defaults (SaaS Light Theme)
Chart.defaults.color = '#475569'; // Slate 600
Chart.defaults.borderColor = '#e2e8f0'; // Slate 200
Chart.defaults.font.family = "'Inter', system-ui, -apple-system, sans-serif";
Chart.defaults.font.size = 11;

// ---------------------------------------------------------------------------
// Initialization
// ---------------------------------------------------------------------------
document.addEventListener('DOMContentLoaded', () => {
    initCharts();
    connectSocket();
    setupTabs();
    loadColdStartData();
    setupSidebarToggle();

    // Fallback polling every 5s
    setInterval(pollMetrics, 5000);
});

// ---------------------------------------------------------------------------
// Sidebar Toggle (Collapsible)
// ---------------------------------------------------------------------------
function setupSidebarToggle() {
    const sidebar = document.querySelector('.sidebar');
    const toggleBtn = document.getElementById('sidebar-toggle');
    
    if (sidebar && toggleBtn) {
        // Restore state
        const isCollapsed = localStorage.getItem('sidebar-collapsed') === 'true';
        if (isCollapsed) {
            sidebar.classList.add('collapsed');
        }

        toggleBtn.addEventListener('click', () => {
            sidebar.classList.toggle('collapsed');
            localStorage.setItem('sidebar-collapsed', sidebar.classList.contains('collapsed'));
            
            // Resize charts after transition finishes
            setTimeout(() => {
                const charts = [
                    chartRpsLive, 
                    chartLatencyLive, 
                    chartPredVsActual, 
                    chartHpaPods, 
                    chartCsPods, 
                    chartRpsAccuracy, 
                    chartPodTimeline
                ];
                charts.forEach(chart => {
                    if (chart) chart.resize();
                });
            }, 250);
        });
    }
}

// ---------------------------------------------------------------------------
// Cost Formatting Utility (Fixes negative cost bug & formats cents nicely)
// ---------------------------------------------------------------------------
function formatCost(val) {
    const numericVal = parseFloat(val) || 0;
    const nonNegative = Math.max(0, numericVal);
    
    if (nonNegative === 0) {
        return '$0.00';
    }
    // For microscopic fractional costs (e.g. less than 1 cent)
    if (nonNegative < 0.01) {
        return '$' + nonNegative.toFixed(4);
    }
    // Standard cents formatting
    return '$' + nonNegative.toFixed(2);
}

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

    // Apply negative cost guard & readable format
    setText('metric-cost', formatCost(data.cost_total));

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

    // Update 7th Card: Scaling Events (last 5 min)
    updateScalingEvents();
}

// ---------------------------------------------------------------------------
// Scaling Events (last 5 min) calculation
// ---------------------------------------------------------------------------
async function updateScalingEvents() {
    try {
        const resp = await fetch('/api/decisions');
        if (!resp.ok) return;
        const decisions = await resp.json();
        
        const now = Date.now();
        const fiveMinAgo = now - (5 * 60 * 1000);
        
        const scaleUpEvents = decisions.filter(d => {
            const timestamp = new Date(d.timestamp).getTime();
            return d.decision === 'SCALE_UP' && timestamp >= fiveMinAgo;
        });

        setText('metric-scaling-events', scaleUpEvents.length);
    } catch (e) {
        console.error('Failed to compute Scaling Events metric:', e);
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
        const ctx = rpsCtx.getContext('2d');
        
        // Premium Gradients
        const rpsGradient = ctx.createLinearGradient(0, 0, 0, 200);
        rpsGradient.addColorStop(0, 'rgba(14, 165, 233, 0.15)');
        rpsGradient.addColorStop(1, 'rgba(14, 165, 233, 0.0)');

        const podGradient = ctx.createLinearGradient(0, 0, 0, 200);
        podGradient.addColorStop(0, 'rgba(16, 185, 129, 0.1)');
        podGradient.addColorStop(1, 'rgba(16, 185, 129, 0.0)');

        chartRpsLive = new Chart(ctx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [
                    {
                        label: 'Actual RPS',
                        data: [],
                        borderColor: '#0ea5e9',
                        backgroundColor: rpsGradient,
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
                        borderColor: '#10b981',
                        backgroundColor: podGradient,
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
                    y: { position: 'left', title: { display: true, text: 'RPS' }, beginAtZero: true, grid: { color: '#e2e8f0' } },
                    y1: { position: 'right', title: { display: true, text: 'Pods' }, beginAtZero: true, grid: { drawOnChartArea: false } },
                },
            },
        });
    }

    // Latency chart
    const latCtx = document.getElementById('chart-latency-live');
    if (latCtx) {
        const ctx = latCtx.getContext('2d');
        const latGradient = ctx.createLinearGradient(0, 0, 0, 100);
        latGradient.addColorStop(0, 'rgba(245, 158, 11, 0.15)');
        latGradient.addColorStop(1, 'rgba(245, 158, 11, 0.0)');

        chartLatencyLive = new Chart(ctx, {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: 'P95 Latency (ms)',
                    data: [],
                    borderColor: '#f59e0b',
                    backgroundColor: latGradient,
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
                                label: { display: true, content: 'SLA 500ms', position: 'end', backgroundColor: 'rgba(239,68,68,0.85)', font: { size: 10, weight: 'bold' } },
                            },
                        },
                    },
                },
                scales: {
                    x: { display: true, grid: { display: false }, ticks: { maxTicksLimit: 10 } },
                    y: { beginAtZero: true, title: { display: true, text: 'ms' }, grid: { color: '#e2e8f0' } },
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
                        borderColor: '#0ea5e9',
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
                    y: { beginAtZero: true, title: { display: true, text: 'RPS' }, grid: { color: '#e2e8f0' } },
                },
            },
        });
    }

    // Prediction error accuracy bar chart (scaler tab)
    const accCtx = document.getElementById('chart-rps-accuracy');
    if (accCtx) {
        chartRpsAccuracy = new Chart(accCtx.getContext('2d'), {
            type: 'bar',
            data: {
                labels: [],
                datasets: [{
                    label: 'MAPE Error (%)',
                    data: [],
                    backgroundColor: 'rgba(79, 70, 229, 0.75)',
                    hoverBackgroundColor: '#4f46e5',
                    borderColor: '#4f46e5',
                    borderWidth: 1,
                    borderRadius: 4, // rounded bars
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: { legend: { display: false } },
                scales: {
                    x: { display: true, grid: { display: false }, ticks: { maxTicksLimit: 12 } },
                    y: { beginAtZero: true, title: { display: true, text: 'Error (%)' }, grid: { color: '#e2e8f0' } },
                }
            }
        });
    }

    // Pod scaling timeline step chart (scaler tab)
    const timelineCtx = document.getElementById('chart-pod-timeline');
    if (timelineCtx) {
        chartPodTimeline = new Chart(timelineCtx.getContext('2d'), {
            type: 'line',
            data: {
                labels: [],
                datasets: [{
                    label: 'Replica Count',
                    data: [],
                    borderColor: '#4f46e5',
                    backgroundColor: 'rgba(79, 70, 229, 0.06)',
                    fill: true,
                    stepped: true, // stepped line chart
                    tension: 0,
                    pointRadius: 4,
                    pointBackgroundColor: '#4f46e5',
                    pointHoverRadius: 6,
                    borderWidth: 2.5
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    annotation: {
                        annotations: {} // dynamically added decisions reasons
                    }
                },
                scales: {
                    x: { display: true, grid: { display: false }, ticks: { maxTicksLimit: 12 } },
                    y: { beginAtZero: true, min: 0, max: 12, title: { display: true, text: 'Pods' }, ticks: { stepSize: 1 }, grid: { color: '#e2e8f0' } },
                }
            }
        });
    }

    // Evaluation pod count charts (initialized empty)
    const hpaCtx = document.getElementById('chart-hpa-pods');
    if (hpaCtx) {
        chartHpaPods = new Chart(hpaCtx.getContext('2d'), {
            type: 'line',
            data: { labels: [], datasets: [{ label: 'Pods', data: [], borderColor: '#64748b', stepped: true, borderWidth: 2, fill: true, backgroundColor: 'rgba(100,116,139,0.06)' }] },
            options: { responsive: true, maintainAspectRatio: false, scales: { x: { display: true }, y: { beginAtZero: true, max: 12, grid: { color: '#e2e8f0' } } }, plugins: { legend: { display: false } } },
        });
    }

    const csCtx = document.getElementById('chart-cs-pods');
    if (csCtx) {
        chartCsPods = new Chart(csCtx.getContext('2d'), {
            type: 'line',
            data: { labels: [], datasets: [{ label: 'Pods', data: [], borderColor: '#4f46e5', stepped: true, borderWidth: 2, fill: true, backgroundColor: 'rgba(79, 70, 229, 0.06)' }] },
            options: { responsive: true, maintainAspectRatio: false, scales: { x: { display: true }, y: { beginAtZero: true, max: 12, grid: { color: '#e2e8f0' } } }, plugins: { legend: { display: false } } },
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

// Helper to shorten the reasons for annotations
function getShortReason(reason) {
    if (!reason) return 'Manual';
    const lower = reason.toLowerCase();
    if (lower.includes('spike')) return 'Traffic Spike';
    if (lower.includes('cooldown')) return 'Cooldown active';
    if (lower.includes('sla')) return 'SLA Violation risk';
    if (lower.includes('predictive') || lower.includes('prophet')) return 'Predictive load';
    
    // Fallback to first few words
    return reason.split(' ').slice(0, 2).join(' ');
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
                <td style="max-width:200px;overflow:hidden;text-overflow:ellipsis;" title="${d.reason}">${d.reason}</td>
                <td>${costDelta}</td>
            </tr>`;
        }).join('');

        // 1. Update pred vs actual chart
        if (chartPredVsActual && decisions.length > 0) {
            chartPredVsActual.data.labels = decisions.map(d =>
                new Date(d.timestamp).toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit' })
            );
            chartPredVsActual.data.datasets[0].data = decisions.map(d => d.current_rps || 0);
            chartPredVsActual.data.datasets[1].data = decisions.map(d => d.predicted_rps || 0);
            chartPredVsActual.update();
        }

        // 2. Update prediction accuracy MAPE error bar chart
        if (chartRpsAccuracy && decisions.length > 0) {
            chartRpsAccuracy.data.labels = decisions.map(d =>
                new Date(d.timestamp).toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit' })
            );
            chartRpsAccuracy.data.datasets[0].data = decisions.map(d => {
                const actual = d.current_rps || 0;
                const pred = d.predicted_rps || 0;
                if (actual === 0 && pred === 0) return 0;
                return (Math.abs(actual - pred) / Math.max(1, actual)) * 100;
            });
            chartRpsAccuracy.update();
        }

        // 3. Update Pod Scaling Timeline chart & annotations
        if (chartPodTimeline && decisions.length > 0) {
            chartPodTimeline.data.labels = decisions.map(d =>
                new Date(d.timestamp).toLocaleTimeString('en-US', { hour12: false, hour: '2-digit', minute: '2-digit' })
            );
            chartPodTimeline.data.datasets[0].data = decisions.map(d => d.target_pods || 0);

            // Construct annotations for scaling events
            const annotations = {};
            decisions.forEach((d, idx) => {
                if (d.decision && d.decision !== 'HOLD') {
                    const isUp = d.decision === 'SCALE_UP';
                    const shortReason = getShortReason(d.reason);
                    
                    annotations[`event_${idx}`] = {
                        type: 'label',
                        xValue: idx,
                        yValue: d.target_pods,
                        backgroundColor: isUp ? '#10b981' : '#4f46e5',
                        borderColor: '#ffffff',
                        borderWidth: 1.5,
                        color: '#ffffff',
                        content: (isUp ? '▲' : '▼') + ' ' + shortReason,
                        font: { size: 9, weight: 'bold', family: 'Inter' },
                        padding: 4,
                        borderRadius: 4,
                        position: 'center',
                        yAdjust: isUp ? -18 : 18, // offset label above or below the point
                    };
                }
            });

            chartPodTimeline.options.plugins.annotation.annotations = annotations;
            chartPodTimeline.update();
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

// ---------------------------------------------------------------------------
// Stop Locust
// ---------------------------------------------------------------------------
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
        resultEl.className = 'connection-result connected';
    } else {
        resultEl.textContent = '✗ Failed';
        resultEl.className = 'connection-result failed';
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
        users: 30,
        spawn_rate: 3,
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
            
            // Format comparison values properly if they represent costs
            let hpaVal = row.hpa_value;
            let csVal = row.coldscale_value;
            if (row.metric === 'total_cost_usd') {
                hpaVal = formatCost(row.hpa_value).substring(1); // remove leading $ since table has header or we can include it
                csVal = formatCost(row.coldscale_value).substring(1);
            }

            return `<tr>
                <td>${row.metric}</td>
                <td>${hpaVal}</td>
                <td>${csVal}</td>
                <td class="${colorClass}">${improvementStr}</td>
            </tr>`;
        }).join('');

        // Show cost summary (fixed negative cost & formatted properly)
        const costRow = data.comparison.find(r => r.metric === 'total_cost_usd');
        if (costRow) {
            document.getElementById('cost-summary').style.display = 'block';
            setText('cost-hpa', formatCost(costRow.hpa_value));
            setText('cost-cs', formatCost(costRow.coldscale_value));
            const saved = (parseFloat(costRow.hpa_value) || 0) - (parseFloat(costRow.coldscale_value) || 0);
            setText('cost-saved', saved > 0 ? formatCost(saved) : 'Cost neutral — benefit is reliability');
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
