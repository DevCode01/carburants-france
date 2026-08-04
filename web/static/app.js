/* Prix Carburants France — logique frontend */
const state = {
    snap: null,
    histJours: 30,
    charts: { prix: null, baril: null },
    map: null,
    mapLayer: null,
    mapCarburant: 'Gazole',
    nearby: { pos: null, layer: null },
    sparkLoaded: false,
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
        renderStrip(data.snapshot, data.tendances, state.histJours);
        renderPrixChart(data.historique);
        renderBarilChart(data.baril);
        renderTop(data.top_meilleur_prix);
        renderHeader(data);
        loadMap();
        initNearby();
        loadDepMap();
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
function renderStrip(snap, tendances, periode) {
    const strip = document.getElementById('price-strip');
    if (!snap || !snap.carburants || !snap.carburants.length) {
        strip.innerHTML = '<div class="strip-loading">Aucune donnée — première collecte en cours…</div>';
        return;
    }
    const diff = snap.date;
    const per = periode === 365 ? '1 an' : (periode || 7) + ' j';
    strip.innerHTML = snap.carburants.map(c => {
        const t = (tendances || {})[c.carburant];
        let trend = '';
        if (t && t.variation !== null) {
            const up = t.variation > 0;
            const cls = up ? 'trend-up' : 'trend-down';
            trend = `<div class="trend ${cls}">${up ? '▲' : '▼'} ${Math.abs(t.variation).toFixed(3).replace('.', ',')} € / ${per}</div>`;
        }
        return `
        <div class="price-card">
            <div class="name" style="color:${COULEURS[c.carburant] || '#94a3b8'}">${c.carburant}</div>
            <div class="value">${fmt(c.moyen)}</div>
            ${trend}
            <div class="sub">${c.nb.toLocaleString('fr-FR')} stations</div>
            <div class="range">min ${fmt(c.min)} · max ${fmt(c.max)}</div>
        </div>`;
    }).join('') + `<div style="display:none">${diff}</div>`;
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

    // sparklines : séries 30 j des top 3 (charge une seule fois)
    if (!state.sparkLoaded) {
        state.sparkLoaded = true;
        fetch('/api/top_series').then(r => r.json()).then(d => renderSparklines(d)).catch(() => {});
    }
}

function renderSparklines(data) {
    Object.entries(data).forEach(([carb, stations]) => {
        const col = [...document.querySelectorAll('.top-col')].find(c => c.querySelector('h3')?.textContent === carb);
        if (!col) return;
        const items = [...col.querySelectorAll('.top-item')];
        stations.forEach((s, i) => {
            const item = items[i];
            if (!item || !s.serie || s.serie.length < 2) return;
            const svg = sparkSvg(s.serie, COULEURS[carb] || '#94a3b8');
            const wrap = document.createElement('div');
            wrap.className = 'spark';
            wrap.title = 'Évolution 30 j';
            wrap.innerHTML = svg;
            item.appendChild(wrap);
        });
    });
}

function sparkSvg(vals, color) {
    const w = 56, h = 16, pad = 1;
    const min = Math.min(...vals), max = Math.max(...vals);
    const span = (max - min) || 1;
    const pts = vals.map((v, i) => {
        const x = pad + (i / (vals.length - 1)) * (w - 2 * pad);
        const y = h - pad - ((v - min) / span) * (h - 2 * pad);
        return x.toFixed(1) + ',' + y.toFixed(1);
    }).join(' ');
    const up = vals[vals.length - 1] >= vals[0];
    return `<svg width="${w}" height="${h}" viewBox="0 0 ${w} ${h}" class="spark-svg">
        <polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.5" stroke-linejoin="round" stroke-linecap="round"/>
        <circle cx="${pts.split(' ').pop().split(',')[0]}" cy="${pts.split(' ').pop().split(',')[1]}" r="2" fill="${up ? color : color}" opacity="1"/>
    </svg>`;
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

/* ─────────────────── Carte choroplèthe par département ─────────────────── */
let depMap = null, depGeo = null, depData = null, depState = { carb: 'Gazole' };

function depColor(v, min, max) {
    // interpolation : vert (bas) → orange → rouge (haut)
    const t = max === min ? 0.5 : (v - min) / (max - min);
    const r = Math.round(34 + (239 - 34) * t);
    const g = Math.round(197 - 153 * t);
    const b = Math.round(94 - 26 * t);
    return `rgb(${r},${g},${b})`;
}

function renderDepLegend(min, max) {
    const el = document.getElementById('depLegend');
    const stops = [0, 0.25, 0.5, 0.75, 1];
    el.innerHTML = '<div class="lg-row">Moins cher</div>' +
        stops.map(t => {
            const r = Math.round(34 + (239 - 34) * t);
            const g = Math.round(197 - 153 * t);
            const b = Math.round(94 - 26 * t);
            const v = min + t * (max - min);
            return `<div class="lg-row"><span class="lg-swatch" style="background:rgb(${r},${g},${b})"></span>${v.toFixed(3).replace('.', ',')} €</div>`;
        }).join('') +
        '<div class="lg-row">Plus cher</div>';
}

async function loadDepMap() {
    if (!depGeo) {
        const res = await fetch('/static/departements.geojson');
        depGeo = await res.json();
    }
    const res = await fetch('/api/departements');
    depData = await res.json();

    if (!depMap) {
        depMap = L.map('depMap', { zoomControl: true, attributionControl: false }).setView([46.6, 2.5], 6);
        L.tileLayer('https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png', {
            subdomains: 'abcd', maxZoom: 19,
        }).addTo(depMap);
    }
    paintDepMap();
}

function paintDepMap() {
    if (!depGeo || !depMap) return;
    const carb = depState.carb;
    const vals = Object.values(depData)
        .map(d => d[carb] && d[carb].moyen)
        .filter(v => v !== undefined && v !== null);
    if (!vals.length) return;
    const min = Math.min(...vals), max = Math.max(...vals);

    // legend
    renderDepLegend(min, max);

    // suppression des anciennes couches
    depMap.eachLayer(l => {
        if (l.feature && l.feature.properties && l.feature.properties.code) depMap.removeLayer(l);
    });

    L.geoJSON(depGeo, {
        style: f => {
            const code = f.properties.code;
            const d = depData[code];
            const v = d && d[carb] ? d[carb].moyen : null;
            return {
                fillColor: v !== null ? depColor(v, min, max) : '#1e293b',
                weight: 0.8,
                opacity: 0.6,
                color: '#0b1120',
                fillOpacity: v !== null ? 0.85 : 0.25,
            };
        },
        onEachFeature: (f, layer) => {
            const code = f.properties.code;
            const nom = f.properties.nom;
            const d = depData[code];
            const v = d && d[carb] ? d[carb].moyen : null;
            layer.bindPopup(`<b>${code} — ${nom}</b><br>` +
                (v !== null
                    ? `${carb} : <b style="color:${COULEURS[carb]}">${fmt(v)}</b> moyen · ${d[carb].nb} stations`
                    : 'Aucune station déclarée'));
            layer.on('click', () => showDepStations(code, nom));
            layer.on('mouseover', e => { layer.setStyle({ weight: 1.6, color: '#fff', fillOpacity: 0.95 }); layer.bringToFront(); });
            layer.on('mouseout', () => paintDepMap());
        },
    }).addTo(depMap);
}

async function showDepStations(code, nom) {
    const info = document.getElementById('dep-info');
    const result = document.getElementById('dep-result');
    info.innerHTML = `📂 Chargement des stations du <b>${nom}</b> (${code})…`;
    result.classList.remove('hidden');
    try {
        const res = await fetch(`/api/stations?carburant=${encodeURIComponent(depState.carb)}&cp=${code}&limit=30`);
        const data = await res.json();
        const color = COULEURS[depState.carb] || '#3b82f6';
        if (!data.stations.length) {
            info.innerHTML = `Aucune station vendant du <b>${depState.carb}</b> dans le ${nom} (${code}).`;
            result.innerHTML = '';
            return;
        }
        info.innerHTML = `<b>${nom}</b> (${code}) — ${data.stations.length} stations au <b>${depState.carb}</b> :`;
        result.innerHTML = '<div class="dep-list">' + data.stations.map(s => `
            <div class="dep-item">
                <div>
                    <div class="d-ville">${s.ville}</div>
                    <div class="d-adresse">${s.adresse || ''}</div>
                </div>
                <div class="d-prix" style="color:${color}">${fmt(s.valeur)}</div>
            </div>`).join('') + '</div>';
    } catch (e) {
        info.innerHTML = '❌ Erreur : ' + e.message;
    }
}

/* ─────────────────── Events ─────────────────── */
document.querySelectorAll('.range-picker button').forEach(btn => {
    btn.addEventListener('click', async () => {
        document.querySelectorAll('.range-picker button').forEach(b => b.classList.remove('active'));
        btn.classList.add('active');
        state.histJours = parseInt(btn.dataset.jours, 10);
        const res = await fetch('/api/stats?jours=' + state.histJours);
        const data = await res.json();
        renderStrip(data.snapshot, data.tendances, state.histJours);
        renderPrixChart(data.historique);
        renderBarilChart(data.baril);
    });
});

document.getElementById('mapCarburant').addEventListener('change', e => {
    state.mapCarburant = e.target.value;
    fetchStations();
});

document.getElementById('depCarburant').addEventListener('change', e => {
    depState.carb = e.target.value;
    paintDepMap();
});

/* ─────────────────── Recherche par ville + Simulateur de trajet ─────────────────── */
async function loadVillesTop() {
    const el = document.getElementById('villesTop');
    try {
        const r = await fetch('/api/villes_top?carburant=Gazole');
        const villes = await r.json();
        if (!villes.length) return;
        el.innerHTML = `<h4>🏆 Villes les moins chères (Gazole, ≥ 3 stations)</h4>
            <div class="top-grid villes-top-grid">` + villes.map((v, i) => `
                <div class="top-col" style="cursor:pointer" data-ville="${v.ville.replace(/"/g, '&quot;')}">
                    <div style="display:flex;justify-content:space-between;align-items:center">
                        <span class="ville" style="font-weight:700">${i + 1}. ${v.ville}</span>
                        <span class="prix" style="font-weight:800;color:${COULEURS['Gazole']}">${fmt(v.moyen)}</span>
                    </div>
                    <small style="color:var(--muted)">min ${fmt(v.min)} · ${v.nb} stations</small>
                </div>`).join('') + `</div>`;
        el.querySelectorAll('.villes-top-grid .top-col').forEach(c => {
            c.addEventListener('click', () => {
                document.getElementById('villeInput').value = c.dataset.ville;
                chercherVille(c.dataset.ville);
            });
        });
    } catch (e) { /* silencieux */ }
}
loadVillesTop();

function bindAutocomplete(inputId, listId, onSelect) {
    const input = document.getElementById(inputId);
    const list = document.getElementById(listId);
    let tmr = null;

    input.addEventListener('input', () => {
        clearTimeout(tmr);
        const q = input.value.trim();
        if (q.length < 2) { list.classList.add('hidden'); list.innerHTML = ''; return; }
        tmr = setTimeout(async () => {
            try {
                const r = await fetch('/api/villes?q=' + encodeURIComponent(q));
                const villes = await r.json();
                if (!villes.length) { list.classList.add('hidden'); list.innerHTML = ''; return; }
                list.innerHTML = villes.map(v =>
                    `<div class="ac-item" data-v="${v.ville.replace(/"/g, '&quot;')}">
                        <span>${v.ville}</span><span class="ac-nb">${v.nb} st.</span>
                    </div>`).join('');
                list.classList.remove('hidden');
                list.querySelectorAll('.ac-item').forEach(el => {
                    el.addEventListener('click', () => {
                        input.value = el.dataset.v;
                        list.classList.add('hidden');
                        onSelect(el.dataset.v);
                    });
                });
            } catch (e) { /* silencieux */ }
        }, 250);
    });
    input.addEventListener('blur', () => setTimeout(() => list.classList.add('hidden'), 200));
    input.addEventListener('keydown', e => {
        if (e.key === 'Enter' && input.value.trim().length >= 2) onSelect(input.value.trim());
    });
}

bindAutocomplete('villeInput', 'villeList', ville => chercherVille(ville));
bindAutocomplete('trajetDepart', 'trajetDepartList', () => {});
bindAutocomplete('trajetArrivee', 'trajetArriveeList', () => {});

document.getElementById('villeCarburant').addEventListener('change', () => {
    const v = document.getElementById('villeInput').value.trim();
    if (v) chercherVille(v);
});

async function chercherVille(ville) {
    const status = document.getElementById('ville-status');
    const result = document.getElementById('ville-result');
    const carb = document.getElementById('villeCarburant').value;
    status.textContent = 'Recherche de « ' + ville + ' »…';
    result.classList.add('hidden');
    try {
        const r = await fetch('/api/stations?carburant=' + encodeURIComponent(carb) + '&ville=' + encodeURIComponent(ville) + '&limit=200');
        const d = await r.json();
        const st = d.stations || [];
        if (!st.length) { status.textContent = `❌ Aucune station à « ${ville} » (ou ville inconnue).`; return; }
        const tri = [...st].sort((a, b) => a.valeur - b.valeur);
        status.innerHTML = `<b>${ville}</b> — ${st.length} station(s) au ${carb} · meilleur prix <b style="color:${COULEURS[carb]}">${fmt(tri[0].valeur)}</b>`;
        result.innerHTML = `<div class="ville-grid">` + tri.map(s =>
            `<div class="v-item">
                <div><div class="v-adresse">${s.adresse || ''}</div><div style="font-size:11px;color:var(--muted)">${s.cp || ''} ${s.ville}</div></div>
                <div class="v-prix" style="color:${COULEURS[carb]}">${fmt(s.valeur)}</div>
            </div>`).join('') + `</div>`;
        result.classList.remove('hidden');
    } catch (e) {
        status.textContent = '❌ Erreur : ' + e.message;
    }
}

document.getElementById('btnTrajet').addEventListener('click', calculerTrajet);

async function calculerTrajet() {
    const status = document.getElementById('trajet-status');
    const result = document.getElementById('trajet-result');
    const dep = document.getElementById('trajetDepart').value.trim();
    const arr = document.getElementById('trajetArrivee').value.trim();
    const carb = document.getElementById('trajetCarburant').value;
    const conso = parseFloat(document.getElementById('trajetConso').value) || 6;
    if (!dep || !arr) { status.textContent = '❌ Entre la ville de départ et d\'arrivée.'; return; }

    status.textContent = 'Calcul de l\'itinéraire…';
    result.classList.add('hidden');
    try {
        const [gd, ga] = await Promise.all([
            fetch('/api/geo?ville=' + encodeURIComponent(dep)).then(r => r.json()),
            fetch('/api/geo?ville=' + encodeURIComponent(arr)).then(r => r.json()),
        ]);
        if (gd.error) { status.textContent = '❌ Départ : ' + gd.error; return; }
        if (ga.error) { status.textContent = '❌ Arrivée : ' + ga.error; return; }

        status.textContent = 'Itinéraire trouvé, analyse des stations…';
        const r = await fetch(`/api/trajet?a_lat=${gd.lat}&a_lon=${gd.lon}&b_lat=${ga.lat}&b_lon=${ga.lon}&carburant=${encodeURIComponent(carb)}&conso=${conso}`);
        const d = await r.json();
        if (d.error) { status.textContent = '❌ ' + d.error; return; }

        // résumé
        const eco = d.economie;
        result.innerHTML = `
            <div class="t-summary">
                <div class="t-box"><div class="t-label">Distance</div><div class="t-val">${d.distance_km.toLocaleString('fr-FR')} km</div><div class="t-label">≈ ${d.duree_h} h</div></div>
                <div class="t-box"><div class="t-label">Carburant nécessaire</div><div class="t-val">${d.litres_necessaires.toLocaleString('fr-FR')} L</div><div class="t-label">${d.carburant}</div></div>
                <div class="t-box"><div class="t-label">Coût au prix national</div><div class="t-val">${d.cout_domicile ? fmt(d.cout_domicile, 2) : '—'}</div><div class="t-label">${fmt(d.prix_national)}/L</div></div>
                <div class="t-box t-win"><div class="t-label">💡 En t'arrêtant aux moins chères</div><div class="t-val">${d.cout_optimise ? fmt(d.cout_optimise, 2) : '—'}</div>${eco ? `<div class="t-label" style="color:${eco > 0 ? '#4ade80' : '#f87171'}">${eco > 0 ? '▼' : '▲'} ${fmt(Math.abs(eco), 2)} d'économie</div>` : ''}</div>
            </div>`;
        if (d.top_stations && d.top_stations.length) {
            result.innerHTML += `<div class="t-stations"><h4>⛽ Stations les moins chères le long du trajet</h4>
                <table><thead><tr><th>#</th><th>Station</th><th>Prix</th><th>Km depuis départ</th></tr></thead><tbody>` +
                d.top_stations.map((s, i) =>
                    `<tr><td>${i + 1}</td><td>${s.ville} — ${s.adresse || ''}</td><td class="t-prix" style="color:${COULEURS[carb]}">${fmt(s.prix)}</td><td>${s.dist_depart != null ? Math.round(s.dist_depart).toLocaleString('fr-FR') : '—'}</td></tr>`).join('') +
                `</tbody></table></div>`;
        }
        result.classList.remove('hidden');
        status.textContent = `✅ Trajet ${dep} → ${arr} : ${d.stations_proches} stations analysées le long du parcours.`;

        // trace l'itinéraire + stations sur la carte principale
        drawTrajet(d);
    } catch (e) {
        status.textContent = '❌ Erreur : ' + e.message;
    }
}

let trajetLayer = null;

function drawTrajet(d) {
    if (trajetLayer) { trajetLayer.remove(); trajetLayer = null; }
    const pts = decodePolylineJs(d.geometry);
    trajetLayer = L.layerGroup();
    L.polyline(pts, { color: '#6366f1', weight: 4, opacity: .85 }).addTo(trajetLayer);
    (d.top_stations || []).slice(0, 5).forEach(s => {
        L.circleMarker([s.lat, s.lon], {
            radius: 6, color: '#fff', weight: 1.5, fillColor: '#ef4444', fillOpacity: .9,
        }).bindPopup(`<b>${s.ville}</b><br>${s.adresse || ''}<br>${fmt(s.prix)} /L`).addTo(trajetLayer);
    });
    trajetLayer.addTo(state.map);
    if (pts.length) state.map.fitBounds(L.latLngBounds(pts), { padding: [30, 30] });
}

function decodePolylineJs(encoded) {
    const pts = [];
    let idx = 0, lat = 0, lon = 0;
    while (idx < encoded.length) {
        let b, shift = 0, res = 0;
        do { b = encoded.charCodeAt(idx++) - 63; res |= (b & 0x1f) << shift; shift += 5; } while (b >= 0x20);
        lat += (res & 1) ? ~(res >> 1) : (res >> 1);
        shift = 0; res = 0;
        do { b = encoded.charCodeAt(idx++) - 63; res |= (b & 0x1f) << shift; shift += 5; } while (b >= 0x20);
        lon += (res & 1) ? ~(res >> 1) : (res >> 1);
        pts.push([lat / 1e5, lon / 1e5]);
    }
    return pts;
}

/* ─────────────────── Historique station (modale) ─────────────────── */
let histChart = null;
let histCurrent = null;  // { id, carb, ville, data }

async function openStationHistory(id, carb, ville) {
    const modal = document.getElementById('hist-modal');
    const title = document.getElementById('hist-title');
    const meta = document.getElementById('hist-meta');
    const empty = document.getElementById('hist-empty');
    document.getElementById('hist-carb').value = carb;
    modal.classList.remove('hidden');
    empty.classList.add('hidden');
    title.textContent = '📈 Historique — ' + (ville || 'station');
    meta.textContent = 'Chargement…';
    histCurrent = { id, carb, ville };

    try {
        const res = await fetch('/api/station?id=' + id + '&carburant=' + encodeURIComponent(carb));
        const data = await res.json();
        if (data.error) throw new Error(data.error);
        histCurrent.data = data;
        renderHistModal(data);
    } catch (e) {
        meta.textContent = '❌ Erreur : ' + e.message;
    }
}

function renderHistModal(data) {
    const meta = document.getElementById('hist-meta');
    const empty = document.getElementById('hist-empty');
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
}

function exportHistCsv() {
    if (!histCurrent || !histCurrent.data) return;
    const d = histCurrent.data;
    const rows = [['station_id', 'ville', 'adresse', 'carburant', 'date', 'prix_euro_l']];
    (d.historique || []).forEach(p => {
        rows.push([d.station.id, d.station.ville, (d.station.adresse || '').replace(/"/g, '""'),
            d.carburant, p.date, p.valeur.toFixed(3).replace('.', ',')]);
    });
    const csv = rows.map(r => r.map(c => /[",;\n]/.test(String(c)) ? `"${c}"` : c).join(';')).join('\n');
    const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8' });
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = `historique_${d.station.ville.replace(/\s+/g, '_')}_${d.carburant}.csv`;
    a.click();
    URL.revokeObjectURL(a.href);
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
document.getElementById('hist-carb').addEventListener('change', e => {
    if (histCurrent) openStationHistory(histCurrent.id, e.target.value, histCurrent.ville);
});
document.getElementById('hist-csv').addEventListener('click', exportHistCsv);

/* ─────────────────── Polling (1 min) ─────────────────── */
loadStats();
setInterval(loadStats, 60_000);
