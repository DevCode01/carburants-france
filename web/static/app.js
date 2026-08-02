/* Prix Carburants France — logique frontend */
const state = {
    snap: null,
    histJours: 30,
    charts: { prix: null, baril: null },
    map: null,
    mapLayer: null,
    mapCarburant: 'Gazole',
    nearby: { pos: null, layer: null },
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
        initNearby();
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
            ${s.pop === 'A' ? '🛣️ Autoroute' : ''} ${s.automate24 ? '⏰ 24/24' : ''}<br>
            <button class="hist-btn" data-id="${s.id}" data-carb="${encodeURIComponent(carb)}" data-ville="${encodeURIComponent(s.ville)}">📈 Historique</button>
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

/* ─────────────────── Station la plus rentable ─────────────────── */
function initNearby() {
    if (state.nearby.layer) return;  // déjà initialisé (polling)
    const btn = document.getElementById('btnLocate');
    btn.addEventListener('click', locateMe);

    // Recalcul auto si une position est déjà choisie
    ['nearbyCarburant', 'nearbyLitres', 'nearbyConso', 'nearbyRayon'].forEach(id => {
        document.getElementById(id).addEventListener('change', () => {
            if (state.nearby.pos) searchNearby(state.nearby.pos.lat, state.nearby.pos.lon);
        });
    });

    // Clic sur la carte = choisir sa position
    state.map.on('click', e => {
        state.nearby.pos = { lat: e.latlng.lat, lon: e.latlng.lng };
        searchNearby(e.latlng.lat, e.latlng.lng);
    });

    state.nearbyLayer = L.layerGroup().addTo(state.map);
}

function locateMe() {
    if (!navigator.geolocation) {
        setNearbyStatus('⚠️ Géolocalisation non supportée — clique sur la carte pour choisir ta position.');
        return;
    }
    const btn = document.getElementById('btnLocate');
    btn.disabled = true;
    btn.textContent = '📍 Localisation…';
    setNearbyStatus('📍 Recherche de ta position…');
    navigator.geolocation.getCurrentPosition(
        pos => {
            btn.disabled = false;
            btn.textContent = '📍 Me localiser';
            state.nearby.pos = { lat: pos.coords.latitude, lon: pos.coords.longitude };
            searchNearby(pos.coords.latitude, pos.coords.longitude);
            state.map.setView([pos.coords.latitude, pos.coords.longitude], 12);
        },
        err => {
            btn.disabled = false;
            btn.textContent = '📍 Me localiser';
            setNearbyStatus('⚠️ Géolocalisation refusée (' + err.message + ') — clique sur la carte pour choisir ta position.');
        },
        { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
    );
}

async function searchNearby(lat, lon) {
    const carb = document.getElementById('nearbyCarburant').value;
    const litres = document.getElementById('nearbyLitres').value;
    const conso = document.getElementById('nearbyConso').value;
    const rayon = document.getElementById('nearbyRayon').value;
    const status = document.getElementById('nearby-status');
    status.innerHTML = '🔎 Recherche de la station la plus rentable autour de toi…';

    try {
        const res = await fetch(`/api/nearby?lat=${lat}&lon=${lon}&carburant=${encodeURIComponent(carb)}&litres=${litres}&conso=${conso}&rayon=${rayon}`);
        const data = await res.json();
        if (data.total === 0) {
            setNearbyStatus(`😕 Aucune station vendant du <b>${carb}</b> dans un rayon de ${rayon} km. Augmente le rayon ou clique ailleurs sur la carte.`);
            document.getElementById('nearby-result').classList.add('hidden');
            state.nearbyLayer.clearLayers();
            return;
        }
        setNearbyStatus(`✅ <b>${data.total}</b> stations vendant du ${carb} dans ${rayon} km — plein de ${data.litres} L, conso ${data.conso} L/100 km.`);
        renderNearby(data);
        renderNearbyMap(data);
    } catch (e) {
        setNearbyStatus('❌ Erreur de recherche : ' + e.message);
    }
}

function setNearbyStatus(html) {
    document.getElementById('nearby-status').innerHTML = html;
}

function renderNearby(data) {
    const el = document.getElementById('nearby-result');
    el.classList.remove('hidden');

    const m = data.meilleure, p = data.plus_proche, c = data.moins_chere;
    const econ = data.economie_vs_proche;

    el.innerHTML = `
        <div class="winner">
            <div class="w-info">
                <div class="w-ville">${m.ville} <span class="badge">MEILLEUR COMPROMIS</span></div>
                <div class="w-adr">${m.adresse || ''}${m.cp ? ' — ' + m.cp : ''}</div>
                <div class="w-meta">
                    <span>📍 ${m.distance_km.toLocaleString('fr-FR')} km</span>
                    <span>⛽ ${fmt(m.prix)}</span>
                    <span>🧾 Total : <b>${m.cout_total.toLocaleString('fr-FR')} €</b></span>
                    ${econ > 0 ? `<span class="w-save">💰 ${econ.toLocaleString('fr-FR')} € d'économie vs la station la plus proche</span>` : '<span>Plus proche ET pas chère 🎉</span>'}
                </div>
            </div>
            <div class="w-price">${fmt(m.prix)}</div>
        </div>

        <div class="nearby-alts">
            <div class="alt">
                <span class="alt-tag">📍 La plus proche</span>
                <span class="alt-ville">${p.ville}</span><br>
                ${p.distance_km.toLocaleString('fr-FR')} km · ${fmt(p.prix)}
            </div>
            <div class="alt">
                <span class="alt-tag">💸 La moins chère</span>
                <span class="alt-ville">${c.ville}</span><br>
                ${fmt(c.prix)} · ${c.distance_km.toLocaleString('fr-FR')} km
            </div>
        </div>

        <table class="nearby-table">
            <thead><tr><th>#</th><th>Station</th><th>Distance</th><th>Prix</th><th>Total plein</th><th>Dont trajet</th></tr></thead>
            <tbody>
                ${data.stations.map((s, i) => `
                    <tr class="${i === 0 ? 'best' : ''}">
                        <td class="num">${i + 1}</td>
                        <td>${s.ville}${s.automate24 ? ' ⏰' : ''}</td>
                        <td class="num">${s.distance_km.toLocaleString('fr-FR')} km</td>
                        <td class="num">${fmt(s.prix)}</td>
                        <td class="num">${s.cout_total.toLocaleString('fr-FR')} €</td>
                        <td class="num">${s.cout_trajet.toLocaleString('fr-FR')} €</td>
                    </tr>`).join('')}
            </tbody>
        </table>`;
}

function renderNearbyMap(data) {
    state.nearbyLayer.clearLayers();
    const pos = data.position;
    const color = COULEURS[data.carburant] || '#22c55e';

    // Position utilisateur
    const userIcon = L.divIcon({
        className: '',
        html: `<div style="width:18px;height:18px;border-radius:50%;background:#3b82f6;border:3px solid #fff;box-shadow:0 0 0 6px rgba(59,130,246,.35)"></div>`,
        iconSize: [18, 18],
        iconAnchor: [9, 9],
    });
    L.marker([pos.lat, pos.lon], { icon: userIcon, zIndexOffset: 1000 })
        .bindPopup('<b>📍 Ta position</b>')
        .addTo(state.nearbyLayer);

    // Stations candidates
    data.stations.forEach((s, i) => {
        const icon = L.divIcon({
            className: '',
            html: `<div style="width:${i === 0 ? 22 : 14}px;height:${i === 0 ? 22 : 14}px;border-radius:50%;background:${i === 0 ? color : '#1e293b'};border:${i === 0 ? '3px solid #fff' : '2px solid ' + color};box-shadow:0 0 8px rgba(0,0,0,.5)"></div>`,
            iconSize: [i === 0 ? 22 : 14, i === 0 ? 22 : 14],
            iconAnchor: [i === 0 ? 11 : 7, i === 0 ? 11 : 7],
        });
        L.marker([s.lat, s.lon], { icon, zIndexOffset: i === 0 ? 900 : 0 })
            .bindPopup(`<b>${i === 0 ? '⭐ ' : ''}${s.ville}</b><br>${s.adresse || ''}<br><span style="color:${color};font-weight:700">${fmt(s.prix)}</span><br>${s.distance_km.toLocaleString('fr-FR')} km · total ${s.cout_total.toLocaleString('fr-FR')} €`)
            .addTo(state.nearbyLayer);
    });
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

/* ─────────────────── Historique station (modale) ─────────────────── */
let histChart = null;

async function openStationHistory(id, carb, ville) {
    const modal = document.getElementById('hist-modal');
    const title = document.getElementById('hist-title');
    const meta = document.getElementById('hist-meta');
    const empty = document.getElementById('hist-empty');
    modal.classList.remove('hidden');
    empty.classList.add('hidden');
    title.textContent = '📈 Historique — ' + (ville || 'station');
    meta.textContent = 'Chargement…';

    try {
        const res = await fetch('/api/station?id=' + id + '&carburant=' + encodeURIComponent(carb));
        const data = await res.json();
        if (data.error) throw new Error(data.error);

        const pts = data.historique || [];
        const actuel = data.prix_actuel;
        meta.innerHTML = `<b>${data.station.ville}</b> — ${data.station.adresse || ''} · ${data.carburant}` +
            (actuel ? ` · prix actuel <b style="color:${data.couleur}">${fmt(actuel)}</b>` : '');

        if (pts.length < 2) {
            empty.textContent = 'Pas encore assez de données (moins de 2 relevés). Reviens dans quelques jours !';
            empty.classList.remove('hidden');
            if (histChart) { histChart.destroy(); histChart = null; }
            return;
        }

        if (histChart) histChart.destroy();
        const ctx = document.getElementById('hist-chart').getContext('2d');
        histChart = new Chart(ctx, {
            type: 'line',
            data: {
                labels: pts.map(p => p.date),
                datasets: [{
                    label: data.carburant + ' (€/L)',
                    data: pts.map(p => p.valeur),
                    borderColor: data.couleur,
                    backgroundColor: data.couleur + '22',
                    fill: true,
                    tension: 0.25,
                    pointRadius: 3,
                    pointHoverRadius: 5,
                }],
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                plugins: {
                    legend: { display: false },
                    tooltip: {
                        callbacks: {
                            label: c => ' ' + c.parsed.y.toFixed(3).replace('.', ',') + ' €/L',
                        },
                    },
                },
                scales: {
                    x: {
                        ticks: { color: '#7d8597', maxTicksLimit: 8, font: { size: 10 } },
                        grid: { color: 'rgba(255,255,255,.04)' },
                    },
                    y: {
                        ticks: {
                            color: '#7d8597', font: { size: 10 },
                            callback: v => v.toFixed(2).replace('.', ',') + ' €',
                        },
                        grid: { color: 'rgba(255,255,255,.06)' },
                    },
                },
            },
        });
    } catch (e) {
        meta.textContent = '❌ Erreur : ' + e.message;
    }
}

// Délégation : clic sur n'importe quel bouton .hist-btn (popups inclus)
document.addEventListener('click', e => {
    const btn = e.target.closest('.hist-btn');
    if (btn) openStationHistory(btn.dataset.id, decodeURIComponent(btn.dataset.carb), decodeURIComponent(btn.dataset.ville));
    const close = e.target.closest('#hist-close');
    if (close) document.getElementById('hist-modal').classList.add('hidden');
});
document.getElementById('hist-modal').addEventListener('click', e => {
    if (e.target === e.currentTarget) e.currentTarget.classList.add('hidden');
});
document.addEventListener('keydown', e => {
    if (e.key === 'Escape') document.getElementById('hist-modal').classList.add('hidden');
});

/* ─────────────────── Polling (1 min) ─────────────────── */
loadStats();
setInterval(loadStats, 60_000);
