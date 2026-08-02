#!/usr/bin/env python3
"""
Collecteur autonome — Prix des carburants en France + cours du baril.

Sources :
  1. Prix carburants (fichier national officiel, ~12 000 stations) :
     https://donnees.roulez-eco.fr/opendata/instantane
     ZIP → XML ISO-8859-1, mis à jour en continu par les stations.
  2. Cours du baril Brent (BZ=F) via Yahoo Finance (JSON public).

Stockage SQLite :
  - stations(id, adresse, ville, cp, lat, lon, pop, automate24, services)
  - prix(station_id, carburant, valeur, maj, date_snapshot)
  - historique(date, carburant, prix_moyen, prix_min, prix_max, nb_stations)
  - baril(date, prix_brent)

Usage :
  python3 collector.py [--full]     # snapshot complet + baril (+ agrégat journalier si --full)
  python3 collector.py --baril      # cours du baril seul
  python3 collector.py --init       # init schema + premier snapshot complet
"""
from __future__ import annotations

import io
import json
import os
import sqlite3
import sys
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from datetime import datetime, date, timezone

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "carburants.db")
SNAPSHOT_CACHE = os.path.join(DATA_DIR, "dernier_snapshot.json")
BARIL_CACHE = os.path.join(DATA_DIR, "baril.json")

URL_INSTANTANE = "https://donnees.roulez-eco.fr/opendata/instantane"
URL_BARIL = (
    "https://query1.finance.yahoo.com/v8/finance/chart/BZ=F"
    "?interval=1d&range=1y"
)
UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

# Identifiants officiels des carburants (fichier roulez-eco)
CARBURANTS = {1: "Gazole", 2: "SP95", 3: "E85", 4: "GPLc", 5: "E10", 6: "SP98"}
POP_LABELS = {"R": "Route", "A": "Autoroute", "N": "N/A"}


def http_get(url: str, timeout: int = 90) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


# ─────────────────────────── Schéma SQLite ───────────────────────────

SCHEMA = """
CREATE TABLE IF NOT EXISTS stations (
    id          INTEGER PRIMARY KEY,
    adresse     TEXT,
    ville       TEXT,
    cp          TEXT,
    lat         REAL,
    lon         REAL,
    pop         TEXT,
    automate24  INTEGER DEFAULT 0,
    services    TEXT,
    maj         TEXT
);
CREATE TABLE IF NOT EXISTS prix (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    station_id  INTEGER NOT NULL REFERENCES stations(id),
    carburant   TEXT NOT NULL,
    valeur      REAL NOT NULL,
    maj         TEXT,
    date_snap   TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_prix_carb_date ON prix(carburant, date_snap);
CREATE INDEX IF NOT EXISTS idx_prix_station ON prix(station_id);
CREATE TABLE IF NOT EXISTS historique (
    date        TEXT NOT NULL,
    carburant   TEXT NOT NULL,
    prix_moyen  REAL NOT NULL,
    prix_min    REAL NOT NULL,
    prix_max    REAL NOT NULL,
    nb_stations INTEGER NOT NULL,
    PRIMARY KEY (date, carburant)
);
CREATE TABLE IF NOT EXISTS historique_stations (
    station_id  INTEGER NOT NULL REFERENCES stations(id),
    carburant   TEXT NOT NULL,
    date        TEXT NOT NULL,
    valeur      REAL NOT NULL,
    PRIMARY KEY (station_id, carburant, date)
);
CREATE INDEX IF NOT EXISTS idx_hist_station_carb ON historique_stations(station_id, carburant, date);
CREATE TABLE IF NOT EXISTS baril (
    date        TEXT PRIMARY KEY,
    prix_brent  REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS collect_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    ts          TEXT NOT NULL,
    type        TEXT NOT NULL,
    nb_stations INTEGER,
    detail      TEXT
);
"""


def init_db() -> sqlite3.Connection:
    os.makedirs(DATA_DIR, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    # WAL : lectures concurrentes (app web) pendant les écritures (collecte)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    conn.commit()
    return conn


def log_collect(conn, type_: str, nb_stations: int | None = None, detail: str = ""):
    conn.execute(
        "INSERT INTO collect_log (ts, type, nb_stations, detail) VALUES (?,?,?,?)",
        (datetime.now().isoformat(timespec="seconds"), type_, nb_stations, detail),
    )
    conn.commit()


# ─────────────────────── Collecte carburants ────────────────────────

def parse_instantane(data: bytes) -> list[dict]:
    """Parse le ZIP officiel → liste de stations avec leurs prix."""
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        xml_name = z.namelist()[0]
        raw = z.read(xml_name)

    root = ET.fromstring(raw)  # XML ISO-8859-1 géré via .text unicode
    stations = []
    for pdv in root.findall("pdv"):
        try:
            lat = float(pdv.get("latitude", "0")) / 100000.0
            lon = float(pdv.get("longitude", "0")) / 100000.0
        except ValueError:
            continue
        if lat == 0 and lon == 0:
            continue

        addr = pdv.findtext("adresse") or ""
        ville = pdv.findtext("ville") or ""
        cp = pdv.get("cp", "")
        pop = pdv.get("pop", "")

        horaires = pdv.find("horaires")
        automate = 1 if (horaires is not None and horaires.get("automate-24-24") == "1") else 0

        services = [s.text for s in pdv.findall("services/service") if s.text]

        prix_list = []
        for p in pdv.findall("prix"):
            cid = int(p.get("id", "0"))
            nom = CARBURANTS.get(cid)
            if nom is None:
                continue
            try:
                valeur = float(p.get("valeur", "0"))
            except ValueError:
                continue
            if valeur <= 0:
                continue
            prix_list.append({
                "carburant": nom,
                "valeur": valeur,
                "maj": p.get("maj", ""),
            })

        if not prix_list:
            continue

        stations.append({
            "id": int(pdv.get("id", "0")),
            "adresse": addr,
            "ville": ville,
            "cp": cp,
            "lat": round(lat, 6),
            "lon": round(lon, 6),
            "pop": pop,
            "automate24": automate,
            "services": services,
            "prix": prix_list,
        })
    return stations


def collect_carburants(conn: sqlite3.Connection) -> int:
    """Snapshot complet : télécharge, parse et stocke."""
    raw = http_get(URL_INSTANTANE)
    stations = parse_instantane(raw)
    today = date.today().isoformat()

    with conn:  # transaction
        # Idempotence : on remplace le snapshot du jour (évite l'accumulation)
        conn.execute("DELETE FROM prix WHERE date_snap = ?", (today,))
        for s in stations:
            conn.execute(
                """INSERT OR REPLACE INTO stations
                   (id, adresse, ville, cp, lat, lon, pop, automate24, services, maj)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (s["id"], s["adresse"], s["ville"], s["cp"], s["lat"], s["lon"],
                 s["pop"], s["automate24"], "|".join(s["services"]),
                 datetime.now().isoformat(timespec="seconds")),
            )
            for p in s["prix"]:
                conn.execute(
                    """INSERT INTO prix (station_id, carburant, valeur, maj, date_snap)
                       VALUES (?,?,?,?,?)""",
                    (s["id"], p["carburant"], p["valeur"], p["maj"], today),
                )

    # Cache JSON du dernier snapshot (pour l'API instantanée)
    cache = {
        "date": today,
        "nb_stations": len(stations),
        "collecte": datetime.now().isoformat(timespec="seconds"),
        "stations": [
            {**{k: v for k, v in s.items() if k != "prix"}, "prix": s["prix"]}
            for s in stations
        ],
    }
    with open(SNAPSHOT_CACHE, "w", encoding="utf-8") as f:
        json.dump(cache, f, ensure_ascii=False)

    # Historique station par station : un point par changement de prix
    maj_historique_stations(conn, stations)

    log_collect(conn, "carburants", len(stations))
    return len(stations)


def compute_historique(conn: sqlite3.Connection, jours: int = 1) -> int:
    """Agrège les prix du jour → table historique (prix moyen/min/max par carburant)."""
    today = date.today().isoformat()
    rows = conn.execute(
        """SELECT carburant,
                  ROUND(AVG(valeur), 3),
                  ROUND(MIN(valeur), 3),
                  ROUND(MAX(valeur), 3),
                  COUNT(*)
           FROM prix WHERE date_snap = ? GROUP BY carburant""",
        (today,),
    ).fetchall()

    n = 0
    with conn:
        for carb, moy, mn, mx, nb in rows:
            conn.execute(
                """INSERT OR REPLACE INTO historique
                   (date, carburant, prix_moyen, prix_min, prix_max, nb_stations)
                   VALUES (?,?,?,?,?,?)""",
                (today, carb, moy, mn, mx, nb),
            )
            n += 1
    if n:
        log_collect(conn, "historique", detail=f"{jours}j agrégé ({n} carburants)")
    return n


# ─────────────────────────── Backfill historique ──────────────────────

URL_ANNEE = "https://donnees.roulez-eco.fr/opendata/annee"


def backfill_historique(conn: sqlite3.Connection) -> int:
    """
    Construit l'historique des prix moyens journaliers depuis le fichier
    annuel officiel (/opendata/annee). Chaque événement <prix> est un
    changement de prix daté ; un balayage incrémental maintient la somme /
    min / max / compteur des prix en vigueur pour chaque carburant.
    """
    print("⬇️  Téléchargement du fichier annuel (~23 Mo)…")
    raw = http_get(URL_ANNEE, timeout=300)
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        xml_name = z.namelist()[0]
        print(f"📄 Parsing {xml_name}…")
        # événements groupés par jour : {jour: [(station, carburant, valeur)]}
        events: dict[str, list[tuple[int, str, float]]] = {}
        ctx = ET.iterparse(io.BytesIO(z.read(xml_name)), events=("start", "end"))
        station_courante = 0
        for evt, elem in ctx:
            if evt == "start" and elem.tag == "pdv":
                station_courante = int(elem.get("id", "0"))
            elif evt == "end" and elem.tag == "prix":
                cid = int(elem.get("id", "0"))
                nom = CARBURANTS.get(cid)
                if nom is None:
                    elem.clear()
                    continue
                try:
                    valeur = float(elem.get("valeur", "0"))
                except ValueError:
                    elem.clear()
                    continue
                if valeur <= 0:
                    elem.clear()
                    continue
                jour = (elem.get("maj") or "")[:10]
                if not jour:
                    elem.clear()
                    continue
                events.setdefault(jour, []).append((station_courante, nom, valeur))
                elem.clear()
            elif evt == "end" and elem.tag == "pdv":
                elem.clear()

    # État courant des prix en vigueur par (station, carburant)
    etat: dict[tuple[int, str], float] = {}
    # Agrégats par carburant
    somme: dict[str, float] = {}
    minv: dict[str, float] = {}
    maxv: dict[str, float] = {}
    nb: dict[str, int] = {}

    def _add(station: int, carb: str, valeur: float):
        key = (station, carb)
        if key in etat:
            somme[carb] -= etat[key]
            nb[carb] -= 1
        etat[key] = valeur
        somme[carb] = somme.get(carb, 0.0) + valeur
        nb[carb] = nb.get(carb, 0) + 1
        minv[carb] = min(minv.get(carb, valeur), valeur)
        maxv[carb] = max(maxv.get(carb, valeur), valeur)

    jours = sorted(events)
    n_jours = 0
    with conn:
        for jour in jours:
            for station, carb, valeur in events[jour]:
                _add(station, carb, valeur)
            for carb, count in nb.items():
                if count == 0:
                    continue
                conn.execute(
                    """INSERT OR REPLACE INTO historique
                       (date, carburant, prix_moyen, prix_min, prix_max, nb_stations)
                       VALUES (?,?,?,?,?,?)""",
                    (jour, carb, round(somme[carb] / count, 3),
                     round(minv[carb], 3), round(maxv[carb], 3), count),
                )
            n_jours += 1

    log_collect(conn, "backfill", detail=f"{n_jours} jours d'historique construits")
    print(f"✅ Historique construit : {n_jours} jours, {len(etat)} prix en vigueur")
    return n_jours


# ─────────────────────── Historique station par station ────────────────────────

def backfill_historique_stations(conn: sqlite3.Connection, zip_path: str | None = None) -> int:
    """Construit l'historique des prix par station depuis le fichier annuel.

    Chaque événement <prix> (station, carburant, date maj, valeur) devient un
    point de la série de la station. Un seul point par (station, carburant,
    date) : le dernier événement du jour gagne (INSERT OR REPLACE).
    """
    if zip_path and os.path.exists(zip_path):
        print(f"📂 Lecture du fichier annuel local {zip_path}…")
        raw = open(zip_path, "rb").read()
    else:
        print("⬇️  Téléchargement du fichier annuel (~23 Mo)…")
        raw = http_get(URL_ANNEE, timeout=300)

    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        xml_name = z.namelist()[0]
        print(f"📄 Parsing {xml_name}…")

        batch: list[tuple[int, str, str, float]] = []
        n_total = 0
        ctx = ET.iterparse(io.BytesIO(z.read(xml_name)), events=("start", "end"))
        station_courante = 0
        with conn:
            for evt, elem in ctx:
                if evt == "start" and elem.tag == "pdv":
                    station_courante = int(elem.get("id", "0"))
                elif evt == "end" and elem.tag == "prix":
                    cid = int(elem.get("id", "0"))
                    nom = CARBURANTS.get(cid)
                    if nom is None:
                        elem.clear()
                        continue
                    try:
                        valeur = float(elem.get("valeur", "0"))
                    except ValueError:
                        elem.clear()
                        continue
                    if valeur <= 0:
                        elem.clear()
                        continue
                    jour = (elem.get("maj") or "")[:10]
                    if not jour:
                        elem.clear()
                        continue
                    batch.append((station_courante, nom, jour, valeur))
                    elem.clear()
                    if len(batch) >= 20_000:
                        conn.executemany(
                            """INSERT OR REPLACE INTO historique_stations
                               (station_id, carburant, date, valeur) VALUES (?,?,?,?)""",
                            batch,
                        )
                        n_total += len(batch)
                        batch.clear()
                elif evt == "end" and elem.tag == "pdv":
                    elem.clear()
            if batch:
                conn.executemany(
                    """INSERT OR REPLACE INTO historique_stations
                       (station_id, carburant, date, valeur) VALUES (?,?,?,?)""",
                    batch,
                )
                n_total += len(batch)

    n_lignes = conn.execute("SELECT COUNT(*) FROM historique_stations").fetchone()[0]
    log_collect(conn, "backfill_stations", detail=f"{n_total} événements → {n_lignes} points (station, carburant, date)")
    print(f"✅ Historique stations : {n_total} événements insérés → {n_lignes} points uniques")
    return n_lignes


def maj_historique_stations(conn: sqlite3.Connection, stations: list[dict]) -> int:
    """Mise à jour incrémentale : insère un point quand le prix d'une station a changé.

    Compare le prix actuel au dernier prix connu de la station/carburant ;
    si différent, on ajoute un point daté d'aujourd'hui (et on met à jour
    l'état courant). N'insère rien si le prix est inchangé.
    """
    today = date.today().isoformat()
    # Dernier prix connu par (station, carburant)
    rows = conn.execute(
        """SELECT h.station_id, h.carburant, h.valeur
           FROM historique_stations h
           JOIN (SELECT station_id, carburant, MAX(date) AS d
                 FROM historique_stations GROUP BY station_id, carburant) m
             ON m.station_id = h.station_id AND m.carburant = h.carburant AND m.d = h.date"""
    ).fetchall()
    dernier: dict[tuple[int, str], float] = {(r[0], r[1]): r[2] for r in rows}

    inserts = 0
    with conn:
        for s in stations:
            for p in s["prix"]:
                key = (s["id"], p["carburant"])
                if abs(dernier.get(key, -1.0) - p["valeur"]) > 1e-9:
                    conn.execute(
                        """INSERT OR REPLACE INTO historique_stations
                           (station_id, carburant, date, valeur) VALUES (?,?,?,?)""",
                        (s["id"], p["carburant"], today, p["valeur"]),
                    )
                    dernier[key] = p["valeur"]
                    inserts += 1
    if inserts:
        log_collect(conn, "hist_stations", detail=f"{inserts} changements de prix enregistrés")
    return inserts


# ─────────────────────────── Cours du baril ──────────────────────────

def collect_baril(conn: sqlite3.Connection) -> float | None:
    """Cours du baril Brent (Yahoo Finance BZ=F)."""
    data = http_get(URL_BARIL)
    j = json.loads(data)
    result = j["chart"]["result"][0]
    ts = result["timestamp"]
    closes = result["indicators"]["quote"][0]["close"]
    today = date.today().isoformat()

    prix = None
    dernier = None
    with conn:
        for t, c in zip(ts, closes):
            if c is None:
                continue
            d = datetime.fromtimestamp(t, timezone.utc).date().isoformat()
            dernier = round(float(c), 2)
            conn.execute(
                "INSERT OR REPLACE INTO baril (date, prix_brent) VALUES (?,?)",
                (d, round(float(c), 2)),
            )
            if d == today:
                prix = round(float(c), 2)

    # Si pas de cotation aujourd'hui (week-end/jour férié), on garde la dernière cote
    if prix is None:
        prix = dernier

    # Cache JSON
    if prix is not None:
        with open(BARIL_CACHE, "w", encoding="utf-8") as f:
            json.dump({"date": today, "prix_brent": prix,
                       "collecte": datetime.now().isoformat(timespec="seconds")}, f)
    log_collect(conn, "baril", detail=f"brent={prix}")
    return prix


# ─────────────────────────────── Main ────────────────────────────────

def main():
    args = sys.argv[1:]
    conn = init_db()

    if "--init" in args:
        print("📦 Schéma initialisé, premier snapshot complet…")
        n = collect_carburants(conn)
        compute_historique(conn)
        b = collect_baril(conn)
        print(f"✅ {n} stations importées | baril Brent : {b} USD")
    elif "--backfill" in args:
        n = backfill_historique(conn)
        print(f"✅ Backfill terminé : {n} jours d'historique")
    elif "--backfill-stations" in args:
        # Réutilise le ZIP annuel déjà téléchargé si présent (sinon re-télécharge)
        zip_path = "/tmp/carb_annee.bin" if os.path.exists("/tmp/carb_annee.bin") else None
        n = backfill_historique_stations(conn, zip_path=zip_path)
        print(f"✅ Backfill stations terminé : {n} points")
    elif "--baril" in args:
        b = collect_baril(conn)
        print(f"🛢️  Baril Brent : {b} USD")
    else:
        n = collect_carburants(conn)
        compute_historique(conn)
        b = collect_baril(conn)
        print(f"✅ Snapshot : {n} stations | historique agrégé | Brent : {b} USD")

    conn.close()


if __name__ == "__main__":
    main()
