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
