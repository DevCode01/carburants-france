#!/usr/bin/env python3
"""
API Flask — Prix des carburants en France + cours du baril.

Endpoints :
  /                     → page d'accueil (graphiques)
  /api/snapshot         → dernier snapshot (moyennes par carburant, nb stations)
  /api/historique       → évolution des prix moyens (jours paramétrable)
  /api/baril            → cours du baril Brent (jours paramétrable)
  /api/stations         → stations avec prix (filtres : carburant, cp, ville, limit)
  /api/stats            → agrégat complet pour la page
  /api/collectes        → log des collectes
"""
from __future__ import annotations

import json
import math
import os
import sqlite3
import urllib.request
from datetime import date, datetime, timedelta

from flask import Flask, jsonify, render_template, request

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DB_PATH = os.path.join(BASE_DIR, "data", "carburants.db")

app = Flask(__name__)

CARBURANTS = ["Gazole", "SP95", "E10", "SP98", "E85", "GPLc"]
COULEURS = {
    "Gazole": "#f59e0b",
    "SP95": "#3b82f6",
    "E10": "#10b981",
    "SP98": "#ef4444",
    "E85": "#a855f7",
    "GPLc": "#14b8a6",
}


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    return conn


def jours_iso(n: int) -> list[str]:
    return [(date.today() - timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


# ─────────────────────────────── Pages ───────────────────────────────

@app.route("/")
def index():
    return render_template("index.html")


@app.route("/robots.txt")
def robots():
    return "User-agent: *\nAllow: /\n", 200, {"Content-Type": "text/plain"}


# ─────────────────────────────── API ─────────────────────────────────

@app.route("/api/snapshot")
def api_snapshot():
    """Moyennes actuelles par carburant + dernière collecte."""
    with db() as conn:
        rows = conn.execute(
            """SELECT carburant, ROUND(AVG(valeur),3) AS moyen,
                      ROUND(MIN(valeur),3) AS min, ROUND(MAX(valeur),3) AS max,
                      COUNT(*) AS nb
               FROM prix WHERE date_snap = (SELECT MAX(date_snap) FROM prix)
               GROUP BY carburant ORDER BY moyen"""
        ).fetchall()
        last = conn.execute("SELECT MAX(date_snap) AS d FROM prix").fetchone()["d"]
        nb_stations = conn.execute("SELECT COUNT(*) AS n FROM stations").fetchone()["n"]
        nb_prix = conn.execute(
            "SELECT COUNT(*) AS n FROM prix WHERE date_snap = ?", (last,)
        ).fetchone()["n"]

    return jsonify({
        "date": last,
        "nb_stations": nb_stations,
        "nb_prix": nb_prix,
        "carburants": [dict(r) for r in rows],
    })


@app.route("/api/historique")
def api_historique():
    """Séries temporelles des prix moyens par carburant."""
    jours = min(int(request.args.get("jours", 30)), 365)
    debut = (date.today() - timedelta(days=jours - 1)).isoformat()

    with db() as conn:
        rows = conn.execute(
            """SELECT date, carburant, prix_moyen
               FROM historique WHERE date >= ? ORDER BY date""",
            (debut,),
        ).fetchall()

    series = {c: [] for c in CARBURANTS}
    dates = sorted({r["date"] for r in rows})
    for d in dates:
        for c in CARBURANTS:
            series[c].append(None)
    by_key = {(r["date"], r["carburant"]): r["prix_moyen"] for r in rows}
    for i, d in enumerate(dates):
        for c in CARBURANTS:
            if (d, c) in by_key:
                series[c][i] = by_key[(d, c)]

    return jsonify({"dates": dates, "series": series, "couleurs": COULEURS})


@app.route("/api/baril")
def api_baril():
    """Cours du baril Brent."""
    jours = min(int(request.args.get("jours", 90)), 730)
    debut = (date.today() - timedelta(days=jours - 1)).isoformat()

    with db() as conn:
        rows = conn.execute(
            "SELECT date, prix_brent FROM baril WHERE date >= ? ORDER BY date",
            (debut,),
        ).fetchall()

    return jsonify({
        "dates": [r["date"] for r in rows],
        "prix": [r["prix_brent"] for r in rows],
        "dernier": rows[-1]["prix_brent"] if rows else None,
        "derniere_date": rows[-1]["date"] if rows else None,
    })


@app.route("/api/nearby")
def api_nearby():
    """Stations les plus rentables autour d'une position (compromis distance × prix).

    Coût total = litres × prix + aller-retour × conso/100 × prix.
    """
    try:
        lat = float(request.args.get("lat"))
        lon = float(request.args.get("lon"))
    except (TypeError, ValueError):
        return jsonify({"error": "paramètres lat et lon requis"}), 400

    carb = request.args.get("carburant", "Gazole")
    litres = min(max(float(request.args.get("litres", 40)), 5), 100)
    conso = min(max(float(request.args.get("conso", 6)), 3), 15)  # L/100 km
    rayon = min(max(float(request.args.get("rayon", 25)), 2), 100)  # km

    # Bounding box : 1° lat ≈ 111 km, 1° lon ≈ 111 × cos(lat)
    dlat = rayon / 111.0
    dlon = rayon / (111.0 * max(math.cos(math.radians(lat)), 0.05))

    with db() as conn:
        rows = conn.execute(
            """SELECT s.id, s.adresse, s.ville, s.cp, s.lat, s.lon, s.automate24, p.valeur, p.maj
               FROM prix p JOIN stations s ON s.id = p.station_id
               WHERE p.carburant = ?
                 AND p.date_snap = (SELECT MAX(date_snap) FROM prix)
                 AND s.lat BETWEEN ? AND ?
                 AND s.lon BETWEEN ? AND ?""",
            (carb, lat - dlat, lat + dlat, lon - dlon, lon + dlon),
        ).fetchall()

    resultats = []
    for r in rows:
        dist = haversine_km(lat, lon, r["lat"], r["lon"])
        if dist > rayon:
            continue
        cout_achat = litres * r["valeur"]
        cout_trajet = 2 * dist * (conso / 100.0) * r["valeur"]
        resultats.append({
            "id": r["id"],
            "adresse": r["adresse"],
            "ville": r["ville"],
            "cp": r["cp"],
            "lat": r["lat"],
            "lon": r["lon"],
            "automate24": bool(r["automate24"]),
            "prix": r["valeur"],
            "maj": r["maj"],
            "distance_km": round(dist, 2),
            "cout_achat": round(cout_achat, 2),
            "cout_trajet": round(cout_trajet, 2),
            "cout_total": round(cout_achat + cout_trajet, 2),
        })

    if not resultats:
        return jsonify({"carburant": carb, "position": {"lat": lat, "lon": lon},
                        "rayon_km": rayon, "total": 0, "stations": []})

    # Tri : coût total croissant = meilleur compromis distance × prix
    resultats.sort(key=lambda x: x["cout_total"])
    plus_proche = min(resultats, key=lambda x: x["distance_km"])
    moins_chere = min(resultats, key=lambda x: x["prix"])
    meilleure = resultats[0]

    # Économie de la meilleure vs la plus proche (en € pour ce plein)
    economie = round(plus_proche["cout_total"] - meilleure["cout_total"], 2)

    return jsonify({
        "carburant": carb,
        "litres": litres,
        "conso": conso,
        "position": {"lat": round(lat, 6), "lon": round(lon, 6)},
        "rayon_km": rayon,
        "total": len(resultats),
        "plus_proche": plus_proche,
        "moins_chere": moins_chere,
        "meilleure": meilleure,
        "economie_vs_proche": economie,
        "stations": resultats[:12],
    })


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance en km entre deux points (formule de Haversine)."""
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


@app.route("/api/stations")
def api_stations():
    """Stations avec prix — filtres : carburant, cp, ville, limit, min_prix."""
    carb = request.args.get("carburant", "Gazole")
    cp = request.args.get("cp")
    ville = request.args.get("ville")
    limit = min(int(request.args.get("limit", 200)), 1000)

    where = "p.carburant = ? AND p.date_snap = (SELECT MAX(date_snap) FROM prix)"
    params: list = [carb]
    if cp:
        where += " AND s.cp LIKE ?"
        params.append(f"{cp}%")
    if ville:
        where += " AND UPPER(s.ville) LIKE ?"
        params.append(f"%{ville.upper()}%")

    with db() as conn:
        rows = conn.execute(
            f"""SELECT s.id, s.adresse, s.ville, s.cp, s.lat, s.lon, s.pop,
                       s.automate24, p.valeur, p.maj
                FROM prix p JOIN stations s ON s.id = p.station_id
                WHERE {where}
                ORDER BY p.valeur ASC, s.ville ASC
                LIMIT ?""",
            (*params, limit),
        ).fetchall()

    return jsonify({"carburant": carb, "stations": [dict(r) for r in rows]})


@app.route("/api/station")
def api_station():
    """Historique des prix d'une station (station par station).

    Paramètres : id (station), carburant (défaut Gazole), jours (défaut 365).
    """
    try:
        sid = int(request.args.get("id"))
    except (TypeError, ValueError):
        return jsonify({"error": "paramètre id requis"}), 400
    carb = request.args.get("carburant", "Gazole")
    jours = min(int(request.args.get("jours", 365)), 730)
    debut = (date.today() - timedelta(days=jours - 1)).isoformat()

    with db() as conn:
        station = conn.execute(
            "SELECT id, adresse, ville, cp, lat, lon FROM stations WHERE id = ?",
            (sid,),
        ).fetchone()
        if station is None:
            return jsonify({"error": "station inconnue"}), 404

        rows = conn.execute(
            """SELECT date, valeur FROM historique_stations
               WHERE station_id = ? AND carburant = ? AND date >= ?
               ORDER BY date""",
            (sid, carb, debut),
        ).fetchall()

        actuel = conn.execute(
            """SELECT valeur, maj FROM prix
               WHERE station_id = ? AND carburant = ? AND date_snap = (SELECT MAX(date_snap) FROM prix)""",
            (sid, carb),
        ).fetchone()

    return jsonify({
        "station": dict(station),
        "carburant": carb,
        "couleur": COULEURS.get(carb, "#3b82f6"),
        "historique": [{"date": r["date"], "valeur": r["valeur"]} for r in rows],
        "prix_actuel": actuel["valeur"] if actuel else None,
        "maj": actuel["maj"] if actuel else None,
    })


@app.route("/api/departements")
def api_departements():
    """Prix moyen par département (dernier snapshot).

    Retourne {code_departement: {carburant: {moyen, nb}}}. La Corse est
    séparée en 2A/2B (heuristique CP < 20200 → 2A), les DOM regroupés en 97.
    """
    with db() as conn:
        rows = conn.execute(
            """SELECT s.cp, p.carburant, p.valeur
               FROM prix p JOIN stations s ON s.id = p.station_id
               WHERE p.date_snap = (SELECT MAX(date_snap) FROM prix)
                 AND s.cp IS NOT NULL"""
        ).fetchall()

    agg: dict[str, dict[str, list[float]]] = {}
    for r in rows:
        cp = r["cp"].strip()
        dep = None
        if len(cp) >= 2:
            if cp.startswith("20") and len(cp) >= 3:
                dep = "2A" if int(cp[2]) <= 1 else "2B"
            elif cp.startswith("97") and len(cp) >= 3:
                dep = "97"  # Outre-mer (regroupé)
            else:
                dep = cp[:2]
        if dep is None:
            continue
        agg.setdefault(dep, {}).setdefault(r["carburant"], []).append(r["valeur"])

    out: dict[str, dict[str, dict]] = {}
    for dep, carbs in agg.items():
        out[dep] = {}
        for carb, vals in carbs.items():
            out[dep][carb] = {
                "moyen": round(sum(vals) / len(vals), 3),
                "nb": len(vals),
            }
    return jsonify(out)


@app.route("/api/stats")
def api_stats():
    """Agrégat complet pour la page d'accueil."""
    jours = min(int(request.args.get("jours", 60)), 365)
    hist = _historique(jours)
    baril = _baril(jours)
    snap = _snapshot()

    # Top 5 stations les moins chères par carburant
    with db() as conn:
        top = {}
        for c in ["Gazole", "SP95", "E10", "SP98", "E85"]:
            rows = conn.execute(
                """SELECT s.ville, s.adresse, p.valeur
                   FROM prix p JOIN stations s ON s.id = p.station_id
                   WHERE p.carburant = ?
                     AND p.date_snap = (SELECT MAX(date_snap) FROM prix)
                   ORDER BY p.valeur ASC LIMIT 3""",
                (c,),
            ).fetchall()
            top[c] = [dict(r) for r in rows]

    return jsonify({
        "snapshot": snap,
        "historique": hist,
        "baril": baril,
        "top_meilleur_prix": top,
        "tendances": _tendances(jours),
        "couleurs": COULEURS,
    })


@app.route("/api/top_series")
def api_top_series():
    """Top 3 stations par carburant + leur série de prix (30 jours).

    Série journalière reconstruite (valeur en vigueur chaque jour).
    """
    out = {}
    with db() as conn:
        for carb in ["Gazole", "SP95", "E10", "SP98", "E85"]:
            top = conn.execute(
                """SELECT s.id, s.ville, s.adresse, p.valeur
                   FROM prix p JOIN stations s ON s.id = p.station_id
                   WHERE p.carburant = ? AND p.date_snap = (SELECT MAX(date_snap) FROM prix)
                   ORDER BY p.valeur ASC LIMIT 3""",
                (carb,),
            ).fetchall()
            stations = []
            for st in top:
                # valeur en vigueur chaque jour : dernier prix connu <= date
                series = conn.execute(
                    """WITH RECURSIVE jours(d) AS (
                           SELECT date('now', ?)
                           UNION ALL SELECT date(d, '+1 day') FROM jours WHERE d < date('now')
                       )
                       SELECT j.d AS date,
                              (SELECT h.valeur FROM historique_stations h
                               WHERE h.station_id = ? AND h.carburant = ?
                                 AND h.date <= j.d
                               ORDER BY h.date DESC LIMIT 1) AS valeur
                       FROM jours j""",
                    (f'-{29} days', st["id"], carb),
                ).fetchall()
                ech = series[::2]
                stations.append({
                    "id": st["id"], "ville": st["ville"], "adresse": st["adresse"],
                    "prix": st["valeur"], "serie": [r["valeur"] for r in ech if r["valeur"] is not None],
                    "dates": [r["date"] for r in ech if r["valeur"] is not None],
                })
            out[carb] = stations
    return jsonify(out)


@app.route("/api/villes")
def api_villes():
    """Autocomplete de villes (distinctes, avec nb de stations)."""
    q = (request.args.get("q") or "").strip()
    if len(q) < 2:
        return jsonify([])
    with db() as conn:
        rows = conn.execute(
            """SELECT ville, COUNT(*) AS nb, MIN(cp) AS cp
               FROM stations WHERE ville LIKE ? COLLATE NOCASE
               GROUP BY ville COLLATE NOCASE ORDER BY nb DESC LIMIT 10""",
            (q + "%",),
        ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/villes_top")
def api_villes_top():
    """Top 10 villes les moins chères (≥ 3 stations au snapshot) par carburant."""
    carb = request.args.get("carburant", "Gazole")
    with db() as conn:
        rows = conn.execute(
            """SELECT s.ville, ROUND(AVG(p.valeur),3) AS moyen,
                      ROUND(MIN(p.valeur),3) AS min, COUNT(*) AS nb
               FROM prix p JOIN stations s ON s.id = p.station_id
               WHERE p.carburant = ? AND p.date_snap = (SELECT MAX(date_snap) FROM prix)
               GROUP BY s.ville HAVING COUNT(*) >= 3
               ORDER BY moyen LIMIT 10""",
            (carb,),
        ).fetchall()
    return jsonify([dict(r) for r in rows])


@app.route("/api/geo")
def api_geo():
    """Géocode une ville (centroïde des stations de cette ville)."""
    ville = request.args.get("ville", "").strip()
    if not ville:
        return jsonify({"error": "ville requise"}), 400
    with db() as conn:
        rows = conn.execute(
            "SELECT lat, lon, COUNT(*) OVER() AS nb FROM stations WHERE ville = ? COLLATE NOCASE",
            (ville,),
        ).fetchall()
    if not rows:
        return jsonify({"error": "ville inconnue"}), 404
    lat = sum(r["lat"] for r in rows) / len(rows)
    lon = sum(r["lon"] for r in rows) / len(rows)
    return jsonify({"ville": ville, "lat": round(lat, 5), "lon": round(lon, 5), "nb": rows[0]["nb"]})


@app.route("/api/trajet")
def api_trajet():
    """Coût optimisé d'un trajet : où faire le plein pour payer le moins cher.

    Paramètres : a_lat/a_lon, b_lat/b_lon, carburant (défaut Gazole),
    conso (L/100km, défaut 6), litres_reservoir (défaut 50), marge (km autour du
    trajet pour chercher les stations, défaut 6).

    Itinéraire réel via OSRM public, stations proches du trajet échantillonné
    tous les ~8 km. Résultat : coût si plein à domicile vs coût optimisé en
    s'arrêtant aux stations les moins chères, économie estimée.
    """
    try:
        a_lat, a_lon = float(request.args["a_lat"]), float(request.args["a_lon"])
        b_lat, b_lon = float(request.args["b_lat"]), float(request.args["b_lon"])
    except (KeyError, ValueError):
        return jsonify({"error": "a_lat, a_lon, b_lat, b_lon requis"}), 400
    carb = request.args.get("carburant", "Gazole")
    conso = min(max(float(request.args.get("conso", 6)), 3), 15)
    reservoir = min(max(float(request.args.get("litres_reservoir", 50)), 20), 80)
    marge = min(max(float(request.args.get("marge", 6)), 2), 15)

    # 1) Itinéraire OSRM
    try:
        url = (f"https://router.project-osrm.org/route/v1/driving/"
               f"{a_lon},{a_lat};{b_lon},{b_lat}?overview=full&geometries=polyline&steps=false")
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            osrm = json.loads(resp.read())
    except Exception as e:
        return jsonify({"error": f"Routage OSRM indisponible : {e}"}), 502
    if osrm.get("code") != "Ok" or not osrm.get("routes"):
        return jsonify({"error": "Aucun itinéraire trouvé"}), 404

    route = osrm["routes"][0]
    distance_km = route["distance"] / 1000
    duree_h = route["duration"] / 3600
    pts = decode_polyline(route["geometry"])
    geometry_encoded = route["geometry"]

    # 2) Stations à proximité du trajet (échantillon tous les ~8 km)
    pas = 8  # km entre deux points échantillonnés
    echant = []
    acc = 0.0
    for i in range(len(pts) - 1):
        x1, y1 = pts[i]; x2, y2 = pts[i + 1]
        d = haversine_km(y1, x1, y2, x2)
        acc += d
        if acc >= pas:
            t = 1 - (acc - pas) / d if d else 0
            echant.append((y1 + (y2 - y1) * t, x1 + (x2 - x1) * t))
            acc = 0.0
    if pts:  # toujours inclure l'arrivée
        echant.append((pts[-1][1], pts[-1][0]))

    station_ids = set()
    conn = db()
    try:
        for lat, lon in echant:
            dlat = marge / 111.0
            dlon = marge / (111.0 * math.cos(math.radians(lat)))
            rows = conn.execute(
                """SELECT DISTINCT s.id, s.adresse, s.ville, s.cp, s.lat, s.lon
                   FROM stations s JOIN prix p ON p.station_id = s.id
                   WHERE p.carburant = ? AND p.date_snap = (SELECT MAX(date_snap) FROM prix)
                     AND s.lat BETWEEN ? AND ? AND s.lon BETWEEN ? AND ?""",
                (carb, lat - dlat, lat + dlat, lon - dlon, lon + dlon),
            ).fetchall()
            for r in rows:
                if haversine_km(lat, lon, r["lat"], r["lon"]) <= marge:
                    station_ids.add(r["id"])
    finally:
        conn.close()

    # 3) Prix des stations trouvées
    stations = []
    if station_ids:
        placeholders = ",".join("?" * len(station_ids))
        with db() as conn:
            rows = conn.execute(
                f"""SELECT s.id, s.adresse, s.ville, s.cp, s.lat, s.lon, p.valeur
                    FROM stations s JOIN prix p ON p.station_id = s.id
                    WHERE p.carburant = ? AND p.date_snap = (SELECT MAX(date_snap) FROM prix)
                      AND s.id IN ({placeholders})""",
                (carb, *station_ids),
            ).fetchall()
        stations = [dict(r) for r in rows]

    # 4) Coûts
    litre_total = distance_km / 100 * conso
    prix_national = _prix_national(carb)
    cout_domicile = litre_total * prix_national if prix_national else None

    # Optimisation : plein aux 3 stations les moins chères du trajet (hypothèse
    # simplifiée : on s'arrête aux moins chères rencontrées, le réservoir est
    # rempli sur les plus proches du départ parmi le top).
    stations.sort(key=lambda s: s["valeur"])
    top = stations[:5]
    cout_opti = None
    if top:
        prix_opti = top[0]["valeur"]  # la moins chère sur le trajet
        cout_opti = litre_total * prix_opti

    # distance depuis le départ pour chaque station du top
    for s in top:
        s["dist_depart"] = round(haversine_km(a_lat, a_lon, s["lat"], s["lon"]), 1)

    economie = (cout_domicile - cout_opti) if (cout_domicile and cout_opti) else None

    return jsonify({
        "distance_km": round(distance_km, 1),
        "duree_h": round(duree_h, 1),
        "conso": conso,
        "litres_necessaires": round(litre_total, 1),
        "carburant": carb,
        "prix_national": prix_national,
        "cout_domicile": round(cout_domicile, 2) if cout_domicile else None,
        "cout_optimise": round(cout_opti, 2) if cout_opti else None,
        "economie": round(economie, 2) if economie else None,
        "geometry": geometry_encoded,
        "stations_proches": len(stations),
        "top_stations": [{
            "ville": s["ville"], "adresse": s["adresse"], "cp": s["cp"],
            "prix": s["valeur"], "lat": s["lat"], "lon": s["lon"],
            "dist_depart": s.get("dist_depart"),
        } for s in top],
    })


def _prix_national(carb: str) -> float | None:
    with db() as conn:
        r = conn.execute(
            "SELECT AVG(valeur) AS m FROM prix WHERE carburant = ? AND date_snap = (SELECT MAX(date_snap) FROM prix)",
            (carb,),
        ).fetchone()
    return round(r["m"], 3) if r and r["m"] else None


def decode_polyline(encoded: str) -> list:
    """Décode une polyline encodée Google/OSRM en liste (lon, lat)."""
    pts, idx, lat, lon = [], 0, 0, 0
    while idx < len(encoded):
        b, shift, res = 0, 0, 0
        while True:
            b = ord(encoded[idx]) - 63
            idx += 1
            res |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlat = ~(res >> 1) if (res & 1) else (res >> 1)
        lat += dlat
        shift = 0
        res = 0
        while True:
            b = ord(encoded[idx]) - 63
            idx += 1
            res |= (b & 0x1F) << shift
            shift += 5
            if b < 0x20:
                break
        dlon = ~(res >> 1) if (res & 1) else (res >> 1)
        lon += dlon
        pts.append((lon / 1e5, lat / 1e5))
    return pts


@app.route("/api/collectes")
def api_collectes():
    with db() as conn:
        rows = conn.execute(
            "SELECT ts, type, nb_stations, detail FROM collect_log ORDER BY id DESC LIMIT 10"
        ).fetchall()
    return jsonify([dict(r) for r in rows])


# ─────────────────────── Helpers (réutilisés) ────────────────────────

def _snapshot() -> dict:
    with db() as conn:
        rows = conn.execute(
            """SELECT carburant, ROUND(AVG(valeur),3) AS moyen,
                      ROUND(MIN(valeur),3) AS min, ROUND(MAX(valeur),3) AS max,
                      COUNT(*) AS nb
              FROM prix WHERE date_snap = (SELECT MAX(date_snap) FROM prix)
              GROUP BY carburant ORDER BY moyen"""
        ).fetchall()
        last = conn.execute("SELECT MAX(date_snap) AS d FROM prix").fetchone()["d"]
        nb_stations = conn.execute(
            """SELECT COUNT(DISTINCT station_id) AS n
               FROM prix WHERE date_snap = (SELECT MAX(date_snap) FROM prix)"""
        ).fetchone()["n"]
    return {
        "date": last,
        "nb_stations": nb_stations,
        "carburants": [dict(r) for r in rows],
    }


def _tendances(jours: int = 7) -> dict:
    """Variation du prix moyen sur la période demandée.

    Compare le dernier jour dispo au point le plus proche d'il y a `jours`
    jours (table historique, moyennes journalières) : {carburant: variation €/L}.
    """
    with db() as conn:
        last = conn.execute("SELECT MAX(date) AS d FROM historique").fetchone()["d"]
        if not last:
            return {}
        maintn = conn.execute(
            "SELECT carburant, prix_moyen AS m FROM historique WHERE date = ?",
            (last,),
        ).fetchall()
        cible = (datetime.fromisoformat(last).date() - timedelta(days=jours)).isoformat()
        avant = conn.execute(
            """SELECT carburant, prix_moyen AS m FROM historique
               WHERE date = (SELECT MAX(date) FROM historique WHERE date <= ?)""",
            (cible,),
        ).fetchall()
    out = {}
    m_map = {r["carburant"]: r["m"] for r in maintn}
    a_map = {r["carburant"]: r["m"] for r in avant}
    for c, m in m_map.items():
        a = a_map.get(c)
        out[c] = {
            "variation": round(m - a, 3) if a else None,
            "maintenant": round(m, 3),
            "avant": round(a, 3) if a else None,
        }
    return out


def _historique(jours: int) -> dict:
    debut = (date.today() - timedelta(days=jours - 1)).isoformat()
    with db() as conn:
        rows = conn.execute(
            "SELECT date, carburant, prix_moyen FROM historique WHERE date >= ? ORDER BY date",
            (debut,),
        ).fetchall()
    series = {c: [] for c in CARBURANTS}
    dates = sorted({r["date"] for r in rows})
    by_key = {(r["date"], r["carburant"]): r["prix_moyen"] for r in rows}
    for d in dates:
        for c in CARBURANTS:
            series[c].append(by_key.get((d, c)))
    return {"dates": dates, "series": series}


def _baril(jours: int) -> dict:
    debut = (date.today() - timedelta(days=jours - 1)).isoformat()
    with db() as conn:
        rows = conn.execute(
            "SELECT date, prix_brent FROM baril WHERE date >= ? ORDER BY date",
            (debut,),
        ).fetchall()
    return {
        "dates": [r["date"] for r in rows],
        "prix": [r["prix_brent"] for r in rows],
        "dernier": rows[-1]["prix_brent"] if rows else None,
        "derniere_date": rows[-1]["date"] if rows else None,
    }


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5001, debug=True)
