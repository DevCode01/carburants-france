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
import os
import sqlite3
from datetime import date, timedelta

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
        "couleurs": COULEURS,
    })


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
    return {"date": last, "carburants": [dict(r) for r in rows]}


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
