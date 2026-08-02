/* Prix Carburants France — logique frontend */
const state = {
    snap: null,
    histJours: 30,
    charts: { prix: null, baril: null },
    map: null,
    mapLayer: null,
    mapCarburant: 'Gazole',
};

const COULEURS = {
    'Gazole': '#f59e0b',
    'SP95': '#3b82f6',
    'E10': '#10b981',
    'SP98': '#ef4444',
    'E85': '#a855f7',
    'GPLc': '#14b8a6',
};

const fmt = (v, d = 3) => (v === null || v === undefined) ? '—' : v.toFixed(d).replace('.', ',') + ' €';
const fmtUsd = v => (v === null || v === undefined) ? '—' : v.toFixed(2) + ' $';

/* ─────────────────── Chargement initial ─────────────────── */
async function loadStats() {
    try {
        const res = await fetch('/api/stats?jours=' + state.histJours);
        const data = await res.json();
        state.snap = data.snapshot;
        renderStrip(data.snapshot);
        renderPrixChart(data.historique);
        renderBarilChart(data.baril);
        renderTop(data.top_meilleur_prix);
        renderHeader(data);
        loadMap();
    } catch (e) {
        console.error('Erreur chargement stats:', e);
    }
}

/* ─────────────────── Header ─────────────────── */
function renderHeader(data) {
    const d = data.snapshot.date || '';
    const nb = data.snapshot.nb_stations || 0;
    const b = data.baril.dernier;
    const bd = data.baril.derniere_date || '';
    document.getElementById('header-meta').innerHTML =
        `<strong>${nb.toLocaleString('fr-FR')}</strong> stations · MAJ ${d}<br>
         🛢️ Brent ${fmtUsd(b)} <small>(${bd})</small>`;
}

/* ─────────────────── Bandeau prix ─────────────────── */
function renderStrip(snap) {
    const strip = document.getElementById('price-strip');
    if (!snap || !snap.carburants || !snap.carburants.length) {
        strip.innerHTML = '<div class="strip-loading">Aucune donnée — première collecte en cours…</div>';
        return;
    }
    const diff = snap.date;
    strip.innerHTML = snap.carburants.map(c => `
        <div class="price-card">
            <div class="name" style="color:${COULEURS[c.carburant] || '#94a3b8'}">${c.carburant}</div>
            <div class="value">${fmt(c.moyen)}</div>
            <div class="sub">${c.nb.toLocaleString('fr-FR')} stations</div>
            <div class="range">min ${fmt(c.min)} · max ${fmt(c.max)}</div>
        </div>`).join('') + `<div style="display:none">${diff}</div>`;
}

/* ─────────────────── Graphique prix ─────────────────── */
function renderPrixChart(hist) {
    const ctx = document.getElementById('chartPrix');
    const labels = hist.dates.map(d => {
        const [y, m, dd] = d.split('-');
        return dd + '/' + m;
    });
    const datasets = Object.entries(hist.series)
        .filter(([, vals]) => vals.some(v => v !== null))
        .map(([name, vals]) => ({
            label: name,
            data: vals,
            borderColor: COULEURS[name] || '#94a3b8',
            backgroundColor: COULEURS[name] + '18' || '#94a3b818',
            borderWidth: 2.5,
            tension: 0.35,
            pointRadius: 0,
            pointHoverRadius: 5,
            fill: false,
        }));

    if (state.charts.prix) state.charts.prix.destroy();
    state.charts.prix = new Chart(ctx, {
        type: 'line',
        data: { labels, datasets },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            plugins: {
                legend: { labels: { color: '#e2e8f0', usePointStyle: true, pointStyle: 'circle', padding: 16 } },
                tooltip: {
                    backgroundColor: '#16223c',
                    borderColor: '#1e2c4a',
                    borderWidth: 1,
                    titleColor: '#e2e8f0',
                    bodyColor: '#94a3b8',
                    callbacks: {
                        label: ctx => ` ${ctx.dataset.label}: ${fmt(ctx.parsed.y)}`
                    }
                }
            },
            scales: {
                x: { ticks: { color: '#94a3b8', maxRotation: 0, autoSkip: true, maxTicksLimit: 12 }, grid: { color: '#1e2c4a33' } },
                y: {
                    ticks: { color: '#94a3b8', callback: v => v.toFixed(2) + ' €' },
                    grid: { color: '#1e2c4a33' },
                }
            }
        }
    });
}

/* ─────────────────── Graphique baril ─────────────────── */
function renderBarilChart(baril) {
    const ctx = document.getElementById('chartBaril');
    const labels = baril.dates.map(d => {
        const [y, m, dd] = d.split('-');
        return dd + '/' + m;
    });
    const b = baril.dernier;
    document.getElementById('baril-info').innerHTML =
        b !== null ? `<span style="font-size:0.85rem;color:#94a3b8">Brent : <strong style="color:#f59e0b">${fmtUsd(b)}</strong> (${baril.derniere_date})</span>` : '';

    if (state.charts.baril) state.charts.baril.destroy();
    state.charts.baril = new Chart(ctx, {
        type: 'line',
        data: {
            labels,
            datasets: [{
                label: 'Baril Brent (USD)',
                data: baril.prix,
                borderColor: '#f59e0b',
                backgroundColor: '#f59e0b22',
                borderWidth: 2.5,
                tension: 0.35,
                pointRadius: 0,
                pointHoverRadius: 5,
                fill: true,
                yAxisID: 'y',
            }]
        },
        options: {
            responsive: true,
            maintainAspectRatio: false,
            interaction: { mode: 'index', intersect: false },
            plugins: {
                legend: { labels: { color: '#e2e8f0', usePointStyle: true, pointStyle: 'circle' } },
                tooltip: {
                    backgroundColor: '#16223c',
                    borderColor: '#1e2c4a',
                    borderWidth: 1,
                    titleColor: '#e2e8f0',
                    bodyColor: '#94a3b8',
                    callbacks: { label: ctx => ` ${ctx.dataset.label}: ${fmtUsd(ctx.parsed.y)}` }
                }
            },
            scales: {
                x: { ticks: { color: '#94a3b8', maxRotation: 0, autoSkip: true, maxTicksLimit: 12 }, grid: { color: '#1e2c4a33' } },
                y: {
                    ticks: { color: '#94a3b8', callback: v => v + ' $' },
                    grid: { color: '#1e2c4a33' },
                }
            }
        }
    });
}

/* ─────────────────── Carte Leaflet ─────────────────── */
function loadMap() {
    if (state.map) {
        fetchStations();
        return;
    }
    state.map = L.map('map', { zoomControl: true, attributionControl: true })
        .setView([46.9, 2.4], 6);
    L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
        attribution: '© OpenStreetMap © CARTO',
        subdomains: 'abcd',
        maxZoom: 19,
    }).addTo(state.map);
    state.mapLayer = L.layerGroup().addTo(state.map);
    fetchStations();
}

async function fetchStations() {
    const carb = state.mapCarburant;
    try {
        const res = await fetch('/api/stations?carburant=' + encodeURIComponent(carb) + '&limit=200');
        const data = await res.json();
        renderMarkers(data.stations, carb);
    } catch (e) {
        console.error('Erreur stations:', e);
    }
}

function renderMarkers(stations, carb) {
    state.mapLayer.clearLayers();
    const prixList = stations.map(s => s.valeur).filter(v => v !== null);
    const min = Math.min(...prixList), max = Math.max(...prixList);
    const color = COULEURS[carb] || '#3b82f6';

    stations.forEach(s => {
        if (!s.lat || !s.lon) return;
        const t = prixList.length > 1 ? (s.valeur - min) / (max - min) : 0.5;
        // couleur interpolée : meilleur prix = couleur du carburant, plus cher = rouge
        const r = Math.round(239 * t), g = Math.round(68 * t + (68 * (1 - t))), b = Math.round(68 * t + (186 * (1 - t)));
        const fill = `rgb(${r},${g},${b})`;
        const marker = L.circleMarker([s.lat, s.lon], {
            radius: 6,
            fillColor: fill,
            fillOpacity: 0.9,
            color: '#0b1120',
            weight: 1,
        });
        marker.bindPopup(`
            <b>${s.ville}</b><br>
            ${s.adresse || ''}<br>
            <span style="color:${color};font-weight:700">${fmt(s.valeur)}</span>
            <small>${carb}</small><br>
            ${s.pop === 'A' ? '🛣️ Autoroute' : ''} ${s.automate24 ? '⏰ 24/24' : ''}
        `);
        state.mapLayer.addLayer(marker);
    });
}

/* ─────────────────── Top meilleurs prix ─────────────────── */
function renderTop(top) {
    const grid = document.getElementById('top-grid');
    grid.innerHTML = Object.entries(top).map(([carb, list]) => `
        <div class="top-col">
            <h3><span class="dot" style="background:${COULEURS[carb]}"></span>${carb}</h3>
            ${list.length ? list.map((s, i) => `
                <div class="top-item">
                    <div class="where"><span class="ville">${i + 1}. ${s.ville}</span><small>${s.adresse || ''}</small></div>
                    <div class="prix" style="color:${COULEURS[carb]}">${fmt(s.valeur)}</div>
                </div>`).join('')
            : '<div class="top-item"><span class="where" style="color:#64748b">Aucune station</span></div>'}
        </div>`).join('');
}

/* ─────────────────── Events ─────────────────── */
document.querySelectorAll('.range-picker button').forEach(btn => {
    btn.addEventListener('click', async () => {
        document.querySelectorAll('.range-picker button').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.histJours = parseInt(btn.dataset.jours, 10);
        const res = await fetch('/api/stats?jours=' + state.histJours);
        const data = await res.json();
        renderPrixChart(data.historique);
        renderBarilChart(data.baril);
    });
});

document.getElementById('mapCarburant').addEventListener('change', e => {
    state.mapCarburant = e.target.value;
    fetchStations();
});

/* ─────────────────── Polling (1 min) ─────────────────── */
loadStats();
setInterval(loadStats, 60_000);
